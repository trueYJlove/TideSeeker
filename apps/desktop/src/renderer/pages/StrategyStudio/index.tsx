import { FormDialog } from '../../components/FormDialog';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { archiveError } from '../../lib/archive-error';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, ChevronRight, Copy, MoreHorizontal, Play, Plus, RefreshCw, Save, Search, ShieldAlert, ShieldCheck, X } from 'lucide-react';
import type { ApiError } from '../../../shared/ipc-contract';
import { ErrorBanner } from '../../components/ErrorBanner';
import { requireApiData, requireDeletion } from '../../lib/api-client';
import { useJobStore } from '../../lib/job-store';
import type { NavigationGuard } from '../../lib/navigation';
import { useConfirmation } from '../../components/ConfirmationDialog';
import { FocusedRegimeEditor } from './FocusedRegimeEditor';
import { StrategyRiskPanel } from './StrategyRiskPanel';
import { UniverseFilterTable } from './UniverseFilterTable';
import {
  EMPTY_STRATEGY_ITEMS,
  REASON_MESSAGES,
  cloneConfig,
  displayApiError,
  validationPath,
  type RegimeKey,
  type StrategyConfig,
  type StrategyMetadata,
  type ValidatedStrategy,
  type ValidationIssue,
  type WorkspaceTab,
} from './helpers';

function ValidationIssues({ issues, invalid = false }: { issues: ValidationIssue[]; invalid?: boolean }) {
  if (!invalid && issues.length === 0) return null;
  return (
    <section className="rounded-xl border border-status-danger/30 bg-status-danger-soft px-4 py-3 text-xs text-ink" role="alert" aria-live="assertive">
      <h3 className="font-semibold">配置未通过校验</h3>
      {issues.length === 0 ? (
        <p className="mt-1">引擎未返回具体字段错误，请检查配置后重试。</p>
      ) : (
        <ul className="mt-2 space-y-1.5">
          {issues.map((issue, index) => (
            <li className="break-words" key={validationPath(issue) + issue.code + String(index)}>
              <code className="rounded bg-status-danger-soft px-1 py-0.5">{validationPath(issue)}</code>
              <span className="ml-2 font-semibold">{issue.code}</span>
              <span className="ml-2">{issue.message}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function StrategyListItem({
  strategy,
  selected,
  dirty,
  onSelect,
}: {
  strategy: StrategyMetadata;
  selected: boolean;
  dirty: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      className={
        'run-row w-full flex-col px-3.5 py-2.5 text-left ' +
        (selected ? 'run-row-selected' : '')
      }
      type="button"
      aria-current={selected ? 'true' : undefined}
      onClick={onSelect}
    >
      <span className="flex min-w-0 items-center gap-1.5">
        <span
          className={'h-1.5 w-1.5 shrink-0 rounded-full ' + (strategy.is_active ? 'bg-status-ok' : 'bg-warning')}
          aria-hidden="true"
        />
        <span className="min-w-0 flex-1 truncate text-xs font-semibold text-ink">{strategy.id}</span>
        {dirty && <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-warning" title="有未保存草稿" aria-hidden="true" />}
        {selected && <ChevronRight size={14} className="shrink-0 text-tide-ink" aria-hidden="true" />}
      </span>
      <span className="mt-1 flex items-center gap-1.5 pl-3 text-xs text-muted">
        <span className="font-mono">v{strategy.version}</span>
        <span>·</span>
        <span className={strategy.is_builtin ? 'text-secondary' : 'text-tide-ink'}>
          {strategy.is_builtin ? '内置只读' : '自定义'}
        </span>
        <span>·</span>
        <span className={strategy.is_active ? 'text-status-ok' : 'text-warning-ink'}>
          {strategy.is_active ? '已启用' : '已停用'}
        </span>
      </span>
    </button>
  );
}

export function StrategyStudioPage({
  onRegisterNavigationGuard,
  onGoToBacktest,
}: {
  onRegisterNavigationGuard?: (guard: NavigationGuard | null) => void;
  onGoToBacktest?: (strategyId: string) => void;
}) {
  const { engine } = useJobStore();
  const { confirmation, requestConfirmation } = useConfirmation();
  const ready = engine.status === 'READY';
  const queryClient = useQueryClient();
  const loadedDetailKeyRef = useRef<string | null>(null);
  const loadedStrategyIdRef = useRef<string | null>(null);
  const moreMenuRef = useRef<HTMLDivElement | null>(null);
  const [moreMenuOpen, setMoreMenuOpen] = useState(false);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [configDraft, setConfigDraft] = useState<StrategyConfig | null>(null);
  const [savedConfig, setSavedConfig] = useState<StrategyConfig | null>(null);
  const [yamlDraft, setYamlDraft] = useState('');
  const [savedYaml, setSavedYaml] = useState('');
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('regimes');
  const [focusedRegime, setFocusedRegime] = useState<RegimeKey>('BULL_LARGE');
  const [validationIssues, setValidationIssues] = useState<ValidationIssue[]>([]);
  const [validationInvalid, setValidationInvalid] = useState(false);
  const [operationError, setOperationError] = useState<ApiError | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [yamlOverwriteNotice, setYamlOverwriteNotice] = useState(false);
  const [busy, setBusy] = useState<'validating' | 'saving' | 'toggling' | 'creating' | 'archiving' | null>(null);
  const [showArchive, setShowArchive] = useState(false);
  const [archiveIssue, setArchiveIssue] = useState<ApiError | null>(null);
  const [archiveStatus, setArchiveStatus] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [createMode, setCreateMode] = useState<'new' | 'copy'>('new');
  const [newId, setNewId] = useState('');
  const [templateId, setTemplateId] = useState('');
  const [createError, setCreateError] = useState<ApiError | null>(null);
  const [createIssues, setCreateIssues] = useState<ValidationIssue[]>([]);
  const [createInvalid, setCreateInvalid] = useState(false);

  const strategies = useQuery({
    queryKey: ['strategies'],
    queryFn: () => requireApiData(window.tideseeker.api.listStrategies()),
    enabled: ready,
    retry: false,
  });
  const strategyItems = strategies.data?.items ?? EMPTY_STRATEGY_ITEMS;
  const archive = useQuery({
    queryKey: ['strategies', 'archived'],
    queryFn: () => requireApiData(window.tideseeker.api.listStrategies({ archived: true })),
    enabled: ready && showArchive,
    retry: false,
  });
  const selectedFromList = strategyItems.find((item) => item.id === selectedId);

  useEffect(() => {
    if (selectedId === null && strategyItems.length > 0) setSelectedId(strategyItems[0]?.id ?? null);
  }, [selectedId, strategyItems]);

  const detail = useQuery({
    queryKey: ['strategy-detail', selectedId],
    queryFn: () => requireApiData(window.tideseeker.api.getStrategyDetail(selectedId ?? '')),
    enabled: ready && Boolean(selectedId),
    retry: false,
  });
  const templateDetail = useQuery({
    queryKey: ['strategy-detail', templateId],
    queryFn: () => requireApiData(window.tideseeker.api.getStrategyDetail(templateId)),
    enabled: ready && createOpen && Boolean(templateId),
    retry: false,
  });

  const currentDetail = detail.data?.metadata.id === selectedId ? detail.data : undefined;
  const metadata = currentDetail?.metadata ?? selectedFromList;
  const isBuiltin = metadata?.is_builtin === true;
  const configDirty = !isBuiltin && Boolean(configDraft && savedConfig && JSON.stringify(configDraft) !== JSON.stringify(savedConfig));
  const yamlDirty = !isBuiltin && yamlDraft !== savedYaml;
  const hasDraft = configDirty || yamlDirty || (createOpen && newId.trim().length > 0);
  const filterCount = configDraft?.universe_filters?.length ?? 0;
  const hasRiskOrRouting = Boolean(
    configDraft && (
      configDraft.macro_routes
      || configDraft.sentiment_routes
      || configDraft.exposure_overlay
      || configDraft.etf_allocation
    ),
  );

  const filteredStrategies = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    return query ? strategyItems.filter((item) => item.id.toLocaleLowerCase().includes(query)) : strategyItems;
  }, [search, strategyItems]);

  const createTemplates = useMemo(() => {
    const allowed = strategyItems.filter((item) => item.is_builtin || item.id === selectedId);
    return [...new Map(allowed.map((item) => [item.id, item])).values()];
  }, [selectedId, strategyItems]);

  const navigationGuard = useCallback<NavigationGuard>((proceed) => {
    if (!hasDraft) return proceed();
    requestConfirmation({
      title: '放弃未保存的草稿？',
      description: '继续后，尚未保存的策略修改将丢失。',
      destructive: true,
      confirmLabel: '放弃并继续',
      onConfirm: proceed,
    });
  }, [hasDraft, requestConfirmation]);

  useEffect(() => {
    onRegisterNavigationGuard?.(navigationGuard);
    return () => onRegisterNavigationGuard?.(null);
  }, [navigationGuard, onRegisterNavigationGuard]);

  useEffect(() => {
    if (!hasDraft) return undefined;
    const warnBeforeClose = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', warnBeforeClose);
    return () => window.removeEventListener('beforeunload', warnBeforeClose);
  }, [hasDraft]);

  useEffect(() => {
    setMoreMenuOpen(false);
  }, [selectedId]);

  useEffect(() => {
    if (!moreMenuOpen) return;
    const handlePointerDown = (event: MouseEvent) => {
      if (moreMenuRef.current && !moreMenuRef.current.contains(event.target as Node)) {
        setMoreMenuOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setMoreMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', handlePointerDown);
    window.addEventListener('keydown', handleKeyDown, true);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      window.removeEventListener('keydown', handleKeyDown, true);
    };
  }, [moreMenuOpen]);

  useEffect(() => {
    if (!currentDetail) return;
    const detailKey = `${currentDetail.metadata.id}:${currentDetail.metadata.content_hash}`;
    if (loadedDetailKeyRef.current === detailKey) return;
    const sameStrategy = loadedStrategyIdRef.current === currentDetail.metadata.id;
    loadedDetailKeyRef.current = detailKey;
    loadedStrategyIdRef.current = currentDetail.metadata.id;
    setConfigDraft(cloneConfig(currentDetail.parsed_config));
    setSavedConfig(cloneConfig(currentDetail.parsed_config));
    setYamlDraft(currentDetail.yaml_content);
    setSavedYaml(currentDetail.yaml_content);
    setValidationIssues([]);
    setValidationInvalid(false);
    setOperationError(null);
    setYamlOverwriteNotice(false);
    if (!sameStrategy) {
      setActiveTab('regimes');
      setFocusedRegime('BULL_LARGE');
      setStatusMessage(null);
    } else if (!currentDetail.parsed_config.macro_routes
      && !currentDetail.parsed_config.sentiment_routes
      && !currentDetail.parsed_config.exposure_overlay
      && !currentDetail.parsed_config.etf_allocation) {
      setActiveTab((tab) => (tab === 'risk' ? 'regimes' : tab));
    }
  }, [currentDetail]);

  const sourceDetail = templateDetail.data?.metadata.id === templateId ? templateDetail.data : undefined;

  const requestValidation = async (source: 'structured' | 'yaml'): Promise<ValidatedStrategy | null> => {
    if (!ready || !configDraft) return null;
    setValidationIssues([]);
    setValidationInvalid(false);
    setOperationError(null);
    setStatusMessage(null);
    const result = await requireApiData(window.tideseeker.api.validateStrategy(
      source === 'structured' ? { parsed_config: configDraft } : { yaml_content: yamlDraft },
    ));
    const parsedConfig = result.parsed_config;
    const normalizedYaml = result.normalized_yaml;
    if (!result.valid || parsedConfig === null || normalizedYaml === null) {
      setValidationIssues(result.errors);
      setValidationInvalid(true);
      return null;
    }
    const validated: ValidatedStrategy = { ...result, parsed_config: parsedConfig, normalized_yaml: normalizedYaml };
    const wasConfigDirty = !isBuiltin && Boolean(savedConfig && JSON.stringify(configDraft) !== JSON.stringify(savedConfig));
    const preserveCustomYaml = source === 'structured' && !isBuiltin && !wasConfigDirty && yamlDraft === savedYaml;
    if (source === 'structured' && wasConfigDirty && normalizedYaml !== savedYaml) {
      setYamlOverwriteNotice(true);
    }
    setConfigDraft(cloneConfig(parsedConfig));
    if (!preserveCustomYaml) {
      setYamlDraft(normalizedYaml);
    }
    setValidationIssues([]);
    setValidationInvalid(false);
    return validated;
  };

  const validateCurrent = async () => {
    setBusy('validating');
    try {
      const source = activeTab === 'yaml' ? 'yaml' : 'structured';
      const result = await requestValidation(source);
      if (result) setStatusMessage('策略配置通过引擎校验。');
    } catch (error) {
      setOperationError(displayApiError(error));
    } finally {
      setBusy(null);
    }
  };

  const switchTab = async (nextTab: WorkspaceTab) => {
    if (nextTab === activeTab || busy) return;
    const crossingYamlBoundary = activeTab === 'yaml' || nextTab === 'yaml';
    if (!crossingYamlBoundary) {
      setActiveTab(nextTab);
      return;
    }
    setBusy('validating');
    try {
      const source = activeTab === 'yaml' ? 'yaml' : 'structured';
      const result = await requestValidation(source);
      if (result) {
        setActiveTab(nextTab);
        setStatusMessage(null);
      }
    } catch (error) {
      setOperationError(displayApiError(error));
    } finally {
      setBusy(null);
    }
  };

  const updateConfig = (update: (current: StrategyConfig) => StrategyConfig) => {
    setConfigDraft((current) => (current ? update(current) : current));
    setValidationIssues([]);
    setValidationInvalid(false);
    setOperationError(null);
    setStatusMessage(null);
  };

  const saveStrategy = async () => {
    if (!ready || !selectedId || isBuiltin || !configDraft || !hasDraft) return;
    setBusy('saving');
    try {
      const source = activeTab === 'yaml' ? 'yaml' : 'structured';
      const result = await requestValidation(source);
      if (!result) return;
      await requireApiData(window.tideseeker.api.updateStrategy(selectedId, { yaml_content: result.normalized_yaml }));
      setConfigDraft(cloneConfig(result.parsed_config));
      setSavedConfig(cloneConfig(result.parsed_config));
      setYamlDraft(result.normalized_yaml);
      setSavedYaml(result.normalized_yaml);
      setValidationIssues([]);
      setValidationInvalid(false);
      setYamlOverwriteNotice(false);
      setStatusMessage('策略变更已保存。');
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['strategies'] }),
        queryClient.invalidateQueries({ queryKey: ['strategy-detail', selectedId] }),
      ]);
    } catch (error) {
      setOperationError(displayApiError(error));
    } finally {
      setBusy(null);
    }
  };

  const toggleStrategy = async () => {
    if (!ready || !selectedId || isBuiltin || !metadata || hasDraft) return;
    setBusy('toggling');
    setOperationError(null);
    setStatusMessage(null);
    try {
      await requireApiData(window.tideseeker.api.updateStrategy(selectedId, { is_active: !metadata.is_active }));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['strategies'] }),
        queryClient.invalidateQueries({ queryKey: ['strategy-detail', selectedId] }),
      ]);
      setStatusMessage(metadata.is_active ? '策略已停用。' : '策略已启用。');
    } catch (error) {
      setOperationError(displayApiError(error));
    } finally {
      setBusy(null);
    }
  };

  const changeStrategy = async (item: StrategyMetadata, action: 'archive' | 'restore' | 'purge') => {
    if (!ready || item.is_builtin || busy || hasDraft) return;
    if (action === 'purge' && !item.archived_at) return;
    setBusy('archiving');
    setArchiveStatus('');
    setArchiveIssue(null);
    try {
      const version = { expected_revision: item.record_revision ?? 0, expected_content_hash: item.content_hash };
      if (action === 'purge') {
        await requireDeletion(item.id, window.tideseeker.api.deleteStrategy(item.id, version));
        setArchiveStatus(`已永久删除策略 ${item.id}。`);
      } else {
        await requireApiData(window.tideseeker.api.setStrategyArchive(item.id, { archived: action === 'archive', ...version }));
      }
      await queryClient.invalidateQueries({ queryKey: ['strategies'] });
      queryClient.removeQueries({ queryKey: ['strategy-detail', item.id], type: 'inactive' });
      if (action !== 'purge') {
        loadedDetailKeyRef.current = null;
        setSelectedId(action === 'archive' ? null : item.id);
        setSearch('');
        setArchiveStatus(action === 'archive' ? `已归档 ${item.id}，可从“已归档”恢复。` : `已恢复 ${item.id}，保留原启停状态。`);
      }
    } catch (error) {
      setArchiveIssue(archiveError(error));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['strategies'] }),
        queryClient.invalidateQueries({ queryKey: ['strategy-detail', item.id] }),
      ]);
    } finally {
      setBusy(null);
    }
  };

  const confirmStrategy = (item: StrategyMetadata, action: 'archive' | 'purge') => {
    const purge = action === 'purge';
    requestConfirmation({
      title: purge ? '永久删除此策略？' : '归档此策略？',
      subject: `${item.id} · v${item.version}`,
      description: purge
        ? '将永久删除本地保存的策略配置，无法恢复。仍被历史回测或候选快照引用的策略会保留在归档中。'
        : '此策略将从运行列表移除，历史回测与候选快照不受影响。恢复时保留原启停状态。',
      destructive: purge,
      confirmLabel: purge ? '永久删除' : '确认归档',
      onConfirm: () => changeStrategy(item, action),
    });
  };

  const openCreateDialog = (copy: boolean) => navigationGuard(() => {
    const nextTemplateId = selectedId && strategyItems.some((item) => item.id === selectedId)
      ? selectedId
      : strategyItems.find((item) => item.is_builtin)?.id ?? '';
    setCreateMode(copy ? 'copy' : 'new');
    setNewId('');
    setTemplateId(nextTemplateId);
    setCreateError(null);
    setCreateIssues([]);
    setCreateInvalid(false);
    setCreateOpen(true);
    setOperationError(null);
  });

  const closeCreateDialog = () => {
    setCreateOpen(false);
    setNewId('');
  };

  const createStrategy = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const id = newId.trim();
    if (!ready || busy) return;
    if (!/^[a-z][a-z0-9_]{2,47}$/.test(id)) {
      setCreateError({ code: 'INVALID_ARGUMENT', message: '策略 ID 须符合 ^[a-z][a-z0-9_]{2,47}$（3–48 位小写字母、数字或下划线）。', details: null });
      return;
    }
    if (id === 'validate') {
      setCreateError({ code: 'INVALID_ARGUMENT', message: 'validate 是保留字，不能用作策略 ID。', details: null });
      return;
    }
    if (strategyItems.some((item) => item.id === id)) {
      setCreateError({ code: 'CONFLICT', message: REASON_MESSAGES.STRATEGY_ALREADY_EXISTS ?? '策略 ID 已存在，请换一个 ID。', details: { reason: 'STRATEGY_ALREADY_EXISTS' } });
      return;
    }
    if (!templateId || !sourceDetail) {
      setCreateError({ code: 'INVALID_ARGUMENT', message: '请选择可用的内置策略或当前策略作为模板。', details: null });
      return;
    }
    setBusy('creating');
    setCreateError(null);
    setCreateIssues([]);
    setCreateInvalid(false);
    try {
      const config = cloneConfig(sourceDetail.parsed_config);
      config.id = id;
      const validation = await requireApiData(window.tideseeker.api.validateStrategy({ parsed_config: config }));
      if (!validation.valid || !validation.parsed_config || !validation.normalized_yaml) {
        setCreateIssues(validation.errors);
        setCreateInvalid(true);
        return;
      }
      await requireApiData(window.tideseeker.api.createStrategy({
        id,
        yaml_content: validation.normalized_yaml,
        is_active: true,
      }));
      await queryClient.invalidateQueries({ queryKey: ['strategies'] });
      await queryClient.invalidateQueries({ queryKey: ['strategy-detail', id] });
      loadedDetailKeyRef.current = null;
      setSelectedId(id);
      setNewId('');
      setCreateOpen(false);
      setStatusMessage('自定义策略已创建。');
    } catch (error) {
      setCreateError(displayApiError(error));
    } finally {
      setBusy(null);
    }
  };

  const selectStrategy = (id: string) => {
    if (id === selectedId || busy) return;
    navigationGuard(() => {
      setSelectedId(id);
      setValidationIssues([]);
      setValidationInvalid(false);
      setOperationError(null);
      setStatusMessage(null);
    });
  };

  const goToBacktest = () => {
    if (!metadata?.is_active || !selectedId) return;
    onGoToBacktest?.(selectedId);
  };

  const listError = strategies.error ? displayApiError(strategies.error) : null;
  const detailError = detail.error ? displayApiError(detail.error) : null;
  const templateError = templateDetail.error ? displayApiError(templateDetail.error) : null;
  const listBusy = strategies.isLoading || strategies.isFetching;

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-baseline gap-x-4 gap-y-2">
        <h1 className="page-title">策略工坊</h1>
        <p className="text-sm text-muted">声明式定义五态路由、选股因子与股票池规则，由本地引擎校验。</p>
      </header>

      {statusMessage && (
        <p className="rounded-xl border border-status-ok/30 bg-status-ok-soft px-4 py-2.5 text-xs font-medium text-ink" role="status">
          <Check size={14} className="mr-2 inline" aria-hidden="true" />
          {statusMessage}
        </p>
      )}

      {!ready && (
        <section className="panel-surface px-6 py-5 text-center" role="status">
          <h2 className="text-base font-semibold text-ink">策略配置暂不可用</h2>
          <p className="mt-1.5 text-xs text-muted">本地引擎就绪后，策略查询、校验和保存操作会自动开放。</p>
        </section>
      )}

      {listError && <ErrorBanner error={listError} />}

      <div className="strategy-shell">
        <div className="strategy-shell-grid">
          <aside
            className="strategy-list-aside panel-surface min-w-0 overflow-hidden"
            aria-labelledby="strategy-list-title"
          >
          <div className="p-3.5">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-ink" id="strategy-list-title">
                  策略列表
                </h2>
                <p className="text-xs tabular-nums text-muted">{strategyItems.length} 条本地策略</p>
              </div>
              <button
                className="button-primary button-sm"
                type="button"
                onClick={() => openCreateDialog(false)}
                disabled={!ready || Boolean(busy)}
              >
                <Plus size={13} aria-hidden="true" />
                新建策略
              </button>
            </div>

            <button className="mt-2.5 text-xs font-medium text-tide-ink hover:underline" type="button"
              disabled={!ready || Boolean(busy)} aria-expanded={showArchive} onClick={() => setShowArchive((open) => !open)}>
              {showArchive ? '收起已归档' : '查看已归档'}
            </button>
            {showArchive && (
              <section aria-label="已归档策略" className="mt-2 max-h-64 space-y-2 overflow-y-auto rounded-xl bg-surface p-2.5 text-xs">
                {archive.isLoading ? '正在读取…' : archive.error ? <ErrorBanner error={displayApiError(archive.error)} />
                  : !archive.data?.items.length ? '暂无已归档策略。' : archive.data.items.map((item) => (
                    <div key={item.id} className="space-y-1.5 border-b border-line pb-2 last:border-0 last:pb-0">
                      <p className="break-all">{item.id} · v{item.version}</p>
                      {item.archived_at && !item.is_builtin && (
                        <div className="flex flex-wrap items-center gap-2">
                          <button className="button-secondary button-sm" type="button" aria-label={`恢复策略 ${item.id}`}
                            onClick={() => void changeStrategy(item, 'restore')} disabled={!ready || Boolean(busy) || hasDraft}>恢复</button>
                          <button className="button-secondary button-sm !text-status-danger" type="button" aria-label={`永久删除策略 ${item.id}`}
                            onClick={() => confirmStrategy(item, 'purge')} disabled={!ready || Boolean(busy) || hasDraft || archive.isFetching}>永久删除</button>
                        </div>
                      )}
                    </div>
                  ))}
              </section>
            )}
            {archiveStatus && <p className="mt-2 break-all text-xs leading-5 text-tide-ink" role="status">{archiveStatus}</p>}
            {archiveIssue && <div className="mt-2"><ErrorBanner error={archiveIssue} onDismiss={() => setArchiveIssue(null)} /></div>}

            <label className="relative mt-2.5 block">
              <span className="sr-only">搜索策略</span>
              <Search size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" aria-hidden="true" />
              <input
                className="field-input !min-h-8 !pl-8 text-xs"
                aria-label="搜索策略"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="按策略 ID 搜索"
                disabled={!ready}
              />
            </label>
          </div>

          {listBusy ? (
            <p className="border-t border-line px-3 py-8 text-center text-xs text-muted" role="status">
              正在读取策略列表…
            </p>
          ) : strategyItems.length === 0 ? (
            <div className="border-t border-line bg-surface/50 px-4 py-6 text-center">
              <ShieldCheck size={20} className="mx-auto text-tide-ink" aria-hidden="true" />
              <p className="mt-2 text-xs font-semibold text-ink">还没有本地策略</p>
              <p className="mt-1 text-xs text-muted">创建策略时可从内置模板开始。</p>
              {strategies.error && (
                <button className="button-secondary button-sm mt-2" type="button" onClick={() => void strategies.refetch()}>
                  重新读取
                </button>
              )}
            </div>
          ) : filteredStrategies.length === 0 ? (
            <p className="border-t border-line px-3 py-6 text-center text-xs text-muted">没有匹配的策略。</p>
          ) : (
            <div className="max-h-[calc(100vh-260px)] divide-y divide-line overflow-y-auto border-t border-line">
              {filteredStrategies.map((strategy) => (
                <StrategyListItem
                  key={strategy.id}
                  strategy={strategy}
                  selected={strategy.id === selectedId}
                  dirty={strategy.id === selectedId && (configDirty || yamlDirty)}
                  onSelect={() => selectStrategy(strategy.id)}
                />
              ))}
            </div>
          )}
        </aside>

        <section className="strategy-workspace min-w-0 space-y-3" aria-labelledby="strategy-workspace-title">
          {!selectedId ? (
            <div className="panel-surface px-6 py-16 text-center">
              <h2 className="text-sm font-semibold text-ink">选择一条策略开始编辑</h2>
              <p className="mt-2 text-xs text-muted">也可以从左侧创建自定义策略。</p>
            </div>
          ) : detail.isLoading ? (
            <div className="panel-surface px-6 py-12 text-center text-sm text-muted" role="status">
              正在读取策略详情…
            </div>
          ) : detailError ? (
            <div className="space-y-3">
              <ErrorBanner error={detailError} />
              <button className="button-secondary" type="button" onClick={() => void detail.refetch()}>
                重新读取详情
              </button>
            </div>
          ) : currentDetail && metadata ? (
            <>
              <section
                className="panel-surface sticky top-0 z-20 px-5 pt-4 backdrop-blur-sm"
                aria-labelledby="strategy-workspace-title"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h2 className="break-all text-base font-semibold tracking-tight text-ink" id="strategy-workspace-title">
                      {metadata.id}
                    </h2>
                    <div className="meta-row mt-1">
                      <span className="font-mono">v{metadata.version}</span>
                      <span className="h-3 w-px bg-line" aria-hidden="true" />
                      <span className={isBuiltin ? 'text-secondary' : 'font-medium text-tide-ink'}>
                        {isBuiltin ? '内置只读' : '自定义'}
                      </span>
                      <span className="h-3 w-px bg-line" aria-hidden="true" />
                      <span className={'font-medium ' + (metadata.is_active ? 'text-status-ok' : 'text-warning-ink')}>
                        {metadata.is_active ? '已启用' : '已停用'}
                      </span>
                      {hasDraft && (
                        <>
                          <span className="h-3 w-px bg-line" aria-hidden="true" />
                          <span className="font-medium text-warning-ink">未保存草稿</span>
                        </>
                      )}
                      <span className="hidden font-mono xl:inline">
                        #{metadata.content_hash.slice(0, 8)}
                      </span>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      className="button-secondary button-sm"
                      type="button"
                      onClick={() => void validateCurrent()}
                      disabled={!ready || Boolean(busy)}
                    >
                      <RefreshCw size={13} aria-hidden="true" />
                      校验配置
                    </button>
                    {isBuiltin ? (
                      <button
                        className="button-primary button-sm"
                        type="button"
                        onClick={() => openCreateDialog(true)}
                        disabled={!ready || Boolean(busy)}
                      >
                        <Copy size={13} aria-hidden="true" />
                        复制为自定义策略
                      </button>
                    ) : (
                      <button
                        className="button-primary button-sm"
                        type="button"
                        onClick={() => void saveStrategy()}
                        disabled={!ready || Boolean(metadata.archived_at) || !hasDraft || Boolean(busy)}
                      >
                        <Save size={13} aria-hidden="true" />
                        保存变更
                      </button>
                    )}
                    <button
                      className="button-secondary button-sm"
                      type="button"
                      onClick={goToBacktest}
                      disabled={!ready || !metadata.is_active || Boolean(busy)}
                    >
                      <Play size={13} aria-hidden="true" />
                      去回测实验室验证
                    </button>
                    {!isBuiltin && (
                      <div className="relative" ref={moreMenuRef}>
                        <button
                          className="icon-button !min-h-[30px] !min-w-[30px] border border-control-border"
                          type="button"
                          aria-label="更多操作"
                          aria-expanded={moreMenuOpen}
                          aria-haspopup="menu"
                          onClick={() => setMoreMenuOpen((open) => !open)}
                        >
                          <MoreHorizontal size={15} aria-hidden="true" />
                        </button>
                        {moreMenuOpen && (
                          <div className="absolute right-0 top-full z-30 mt-1.5 w-44 rounded-xl border border-line bg-panel p-1 shadow-panel">
                            <button
                              className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-ink transition-colors hover:bg-surface disabled:cursor-not-allowed disabled:opacity-45"
                              type="button"
                              onClick={() => {
                                setMoreMenuOpen(false);
                                openCreateDialog(true);
                              }}
                              disabled={!ready || Boolean(busy)}
                            >
                              <Copy size={13} className="text-muted" aria-hidden="true" />
                              复制为自定义策略
                            </button>
                            <button
                              className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-ink transition-colors hover:bg-surface disabled:cursor-not-allowed disabled:opacity-45"
                              type="button"
                              onClick={() => {
                                setMoreMenuOpen(false);
                                void toggleStrategy();
                              }}
                              disabled={!ready || Boolean(metadata.archived_at) || hasDraft || Boolean(busy)}
                            >
                              {metadata.is_active ? '停用策略' : '启用策略'}
                            </button>
                            <button
                              className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-status-danger transition-colors hover:bg-status-danger-soft disabled:cursor-not-allowed disabled:opacity-45"
                              type="button"
                              onClick={() => {
                                setMoreMenuOpen(false);
                                confirmStrategy(metadata, 'archive');
                              }}
                              disabled={!ready || hasDraft || Boolean(busy) || Boolean(metadata.archived_at)}
                            >
                              归档策略
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-1">
                  <div className="tab-bar border-b-0" role="tablist" aria-label="策略配置视图">
                    <button
                      type="button"
                      role="tab"
                      aria-selected={activeTab === 'regimes'}
                      className={'tab-item ' + (activeTab === 'regimes' ? 'tab-item-active' : '')}
                      onClick={() => void switchTab('regimes')}
                      disabled={!ready || Boolean(busy)}
                    >
                      五态与因子
                    </button>
                    {hasRiskOrRouting && (
                      <button
                        type="button"
                        role="tab"
                        aria-selected={activeTab === 'risk'}
                        className={'tab-item ' + (activeTab === 'risk' ? 'tab-item-active' : '')}
                        onClick={() => void switchTab('risk')}
                        disabled={!ready || Boolean(busy)}
                      >
                        调度与风控
                      </button>
                    )}
                    <button
                      type="button"
                      role="tab"
                      aria-selected={activeTab === 'filters'}
                      className={'tab-item ' + (activeTab === 'filters' ? 'tab-item-active' : '')}
                      onClick={() => void switchTab('filters')}
                      disabled={!ready || Boolean(busy)}
                    >
                      股票池过滤 ({filterCount})
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={activeTab === 'yaml'}
                      className={'tab-item ' + (activeTab === 'yaml' ? 'tab-item-active' : '')}
                      onClick={() => void switchTab('yaml')}
                      disabled={!ready || Boolean(busy)}
                    >
                      YAML 源码
                    </button>
                  </div>

                  <div className="flex flex-wrap items-center gap-3 pb-2 text-xs">
                    {isBuiltin && (
                      <p className="inline-flex items-center gap-1.5 text-secondary" role="note">
                        <ShieldAlert size={14} className="shrink-0 text-tide-ink" aria-hidden="true" />
                        <span>内置策略受保护，请先复制为自定义策略后再编辑。</span>
                      </p>
                    )}
                    {!isBuiltin && !metadata.is_active && (
                      <p className="font-medium text-warning-ink" role="note">
                        该策略已停用，不能发起新的回测；启用后可继续验证。
                      </p>
                    )}
                    {hasDraft && (
                      <p className="font-medium text-warning-ink" role="status">
                        有未保存草稿。离开本页或关闭窗口时会先提醒。
                      </p>
                    )}
                  </div>
                </div>
              </section>

              <ValidationIssues issues={validationIssues} invalid={validationInvalid} />

              {yamlOverwriteNotice && (
                <p className="rounded-xl border border-warning/30 bg-warning-soft px-4 py-2.5 text-xs text-ink" role="note">
                  结构化视图保存会使用引擎规范化 YAML，原手写注释可能被覆盖。
                </p>
              )}

              {operationError && <ErrorBanner error={operationError} />}

              {activeTab === 'regimes' && configDraft ? (
                <FocusedRegimeEditor
                  config={configDraft}
                  factors={currentDetail.available_factors}
                  focusedRegime={focusedRegime}
                  readOnly={isBuiltin || Boolean(metadata.archived_at) || busy === 'archiving'}
                  busy={Boolean(busy)}
                  hasRiskOrRouting={hasRiskOrRouting}
                  onSelectRegime={setFocusedRegime}
                  onOpenFilters={() => void switchTab('filters')}
                  onOpenRisk={() => void switchTab('risk')}
                  onConfigChange={updateConfig}
                />
              ) : activeTab === 'risk' && configDraft && hasRiskOrRouting ? (
                <StrategyRiskPanel
                  config={configDraft}
                  readOnly={isBuiltin || Boolean(metadata.archived_at) || busy === 'archiving'}
                  busy={Boolean(busy)}
                  onConfigChange={updateConfig}
                />
              ) : activeTab === 'filters' && configDraft ? (
                <UniverseFilterTable
                  config={configDraft}
                  schema={currentDetail.universe_filter_schema}
                  readOnly={isBuiltin || Boolean(metadata.archived_at) || busy === 'archiving'}
                  busy={Boolean(busy)}
                  onConfigChange={updateConfig}
                />
              ) : activeTab === 'yaml' ? (
                <section className="panel-surface p-5" aria-labelledby="yaml-title">
                  <div className="mb-3">
                    <h3 className="text-base font-semibold text-ink" id="yaml-title">
                      YAML 源码
                    </h3>
                    <p className="mt-0.5 text-xs text-muted">粘贴或编辑声明式配置（只允许策略配置，不执行代码）；保存与校验会交由本地引擎处理。</p>
                  </div>
                  <label className="sr-only" htmlFor="strategy-yaml-editor">
                    策略 YAML 源码
                  </label>
                  <textarea
                    id="strategy-yaml-editor"
                    aria-label="策略 YAML 源码"
                    className="field-input min-h-[420px] resize-y !rounded-xl !px-4 !py-3 font-mono text-xs leading-6"
                    spellCheck={false}
                    value={yamlDraft}
                    onChange={(event) => {
                      setYamlDraft(event.target.value);
                      setValidationIssues([]);
                      setValidationInvalid(false);
                      setOperationError(null);
                      setStatusMessage(null);
                    }}
                    readOnly={isBuiltin || Boolean(metadata.archived_at) || busy === 'archiving'}
                    disabled={!ready || Boolean(busy)}
                  />
                </section>
              ) : (
                <div className="rounded-2xl border border-line bg-panel px-6 py-12 text-center text-sm text-muted" role="status">
                  等待策略配置…
                </div>
              )}
            </>
          ) : (
            <div className="rounded-2xl border border-dashed border-line bg-panel px-6 py-16 text-center">
              <h2 className="text-sm font-semibold text-ink">选择一条策略开始编辑</h2>
              <p className="mt-2 text-xs text-muted">策略详情会由本地引擎按需读取。</p>
            </div>
          )}
        </section>
        </div>
      </div>

      {confirmation}
      {createOpen && (
        <FormDialog titleId="create-strategy-title" onDismiss={closeCreateDialog} busy={busy === 'creating'}>
            <div className="flex items-start justify-between gap-4">
              <div>
                <h2 className="text-lg font-semibold text-ink" id="create-strategy-title">
                  {createMode === 'copy' ? '复制为自定义策略' : '新建策略'}
                </h2>
                <p className="mt-1 text-xs leading-5 text-muted">新策略先经过本地引擎校验，再以独立 ID 保存。</p>
              </div>
              <button
                className="icon-button border border-line"
                type="button"
                aria-label="关闭新建策略"
                onClick={closeCreateDialog}
                disabled={busy === 'creating'}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>
            <form className="mt-5 space-y-4" onSubmit={(event) => void createStrategy(event)}>
              <label className="field-label">
                策略 ID
                <input
                  className="field-input font-mono"
                  aria-label="新策略 ID"
                  value={newId}
                  onChange={(event) => {
                    setNewId(event.target.value);
                    setCreateError(null);
                  }}
                  placeholder="例如 alpha_quality_v1"
                  autoComplete="off"
                  maxLength={48}
                  required
                  disabled={!ready || busy === 'creating'}
                />
              </label>
              <p className="-mt-2 text-xs leading-4 text-muted">
                3–48 位，以小写字母开头；仅支持小写字母、数字和下划线。validate 为保留字。
              </p>
              <label className="field-label">
                初始化模板
                <select
                  className="field-input"
                  aria-label="初始化模板"
                  value={templateId}
                  onChange={(event) => {
                    setTemplateId(event.target.value);
                    setCreateError(null);
                  }}
                  disabled={!ready || busy === 'creating' || createTemplates.length === 0}
                >
                  <option value="">选择策略模板</option>
                  {createTemplates.map((item) => (
                    <option value={item.id} key={item.id}>
                      {item.id} · {item.is_builtin ? '内置模板' : '当前策略'}
                    </option>
                  ))}
                </select>
              </label>
              {templateDetail.isLoading && (
                <p className="text-xs text-muted" role="status">
                  正在读取模板详情…
                </p>
              )}
              {templateError && <ErrorBanner error={templateError} />}
              {createError && <ErrorBanner error={createError} />}
              <ValidationIssues issues={createIssues} invalid={createInvalid} />
              <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-4">
                <button
                  className="button-secondary"
                  type="button"
                  onClick={closeCreateDialog}
                  disabled={busy === 'creating'}
                >
                  取消
                </button>
                <button
                  className="button-primary"
                  type="submit"
                  disabled={!ready || busy === 'creating' || !templateId || !newId.trim() || templateDetail.isLoading || Boolean(templateError)}
                >
                  {busy === 'creating' ? '正在校验并创建…' : '校验并创建'}
                </button>
              </div>
            </form>
        </FormDialog>
      )}
    </div>
  );
}
