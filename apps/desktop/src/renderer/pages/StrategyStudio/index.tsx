import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { archiveError } from '../../lib/archive-error';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, ChevronRight, Copy, Play, Plus, RefreshCw, Save, Search, ShieldAlert, ShieldCheck, X } from 'lucide-react';
import type { ApiError } from '../../../shared/ipc-contract';
import { ErrorBanner } from '../../components/ErrorBanner';
import { requireApiData } from '../../lib/api-client';
import { useJobStore } from '../../lib/job-store';
import type { Page } from '../../lib/navigation';
import { FocusedRegimeEditor } from './FocusedRegimeEditor';
import { UniverseFilterTable } from './UniverseFilterTable';
import {
  EMPTY_STRATEGY_ITEMS,
  REASON_MESSAGES,
  cloneConfig,
  displayApiError,
  validationPath,
  type NavigationGuard,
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
    <section className="rounded-xl border border-rise/30 bg-rise-soft px-4 py-3 text-xs text-ink" role="alert" aria-live="assertive">
      <h3 className="font-semibold">配置未通过校验</h3>
      {issues.length === 0 ? (
        <p className="mt-1">引擎未返回具体字段错误，请检查配置后重试。</p>
      ) : (
        <ul className="mt-2 space-y-1.5">
          {issues.map((issue, index) => (
            <li className="break-words" key={validationPath(issue) + issue.code + String(index)}>
              <code className="rounded bg-rise-soft px-1 py-0.5">{validationPath(issue)}</code>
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
        'w-full rounded-xl border px-2.5 py-2 text-left transition-colors ' +
        (selected ? 'border-tide/30 bg-tide-soft/70' : 'border-transparent hover:border-line hover:bg-surface')
      }
      type="button"
      aria-current={selected ? 'true' : undefined}
      onClick={onSelect}
    >
      <span className="flex min-w-0 items-center gap-1.5">
        <span
          className={'h-1.5 w-1.5 shrink-0 rounded-full ' + (strategy.is_active ? 'bg-fall' : 'bg-warning')}
          aria-hidden="true"
        />
        <span className="min-w-0 flex-1 truncate text-xs font-semibold text-ink">{strategy.id}</span>
        {dirty && <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-warning" title="有未保存草稿" aria-hidden="true" />}
        {selected && <ChevronRight size={14} className="shrink-0 text-tide" aria-hidden="true" />}
      </span>
      <span className="mt-1 flex items-center gap-1.5 pl-3 text-[11px] text-muted">
        <span className="font-mono">v{strategy.version}</span>
        <span>·</span>
        <span className={strategy.is_builtin ? 'text-secondary' : 'text-tide-ink'}>
          {strategy.is_builtin ? '内置只读' : '自定义'}
        </span>
        <span>·</span>
        <span className={strategy.is_active ? 'text-fall' : 'text-warning'}>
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
  const ready = engine.status === 'READY';
  const queryClient = useQueryClient();
  const loadedDetailKeyRef = useRef<string | null>(null);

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

  const filteredStrategies = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    return query ? strategyItems.filter((item) => item.id.toLocaleLowerCase().includes(query)) : strategyItems;
  }, [search, strategyItems]);

  const createTemplates = useMemo(() => {
    const allowed = strategyItems.filter((item) => item.is_builtin || item.id === selectedId);
    return [...new Map(allowed.map((item) => [item.id, item])).values()];
  }, [selectedId, strategyItems]);

  const navigationGuard = useCallback((target: Page) => {
    if (target === 'strategies' && !hasDraft) return true;
    if (!hasDraft) return true;
    return window.confirm('策略配置有未保存的草稿。离开后将丢失这些修改，仍要继续吗？');
  }, [hasDraft]);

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
    if (!currentDetail) return;
    const detailKey = `${currentDetail.metadata.id}:${currentDetail.metadata.content_hash}`;
    if (loadedDetailKeyRef.current === detailKey) return;
    loadedDetailKeyRef.current = detailKey;
    setConfigDraft(cloneConfig(currentDetail.parsed_config));
    setSavedConfig(cloneConfig(currentDetail.parsed_config));
    setYamlDraft(currentDetail.yaml_content);
    setSavedYaml(currentDetail.yaml_content);
    setActiveTab('regimes');
    setFocusedRegime('BULL_LARGE');
    setValidationIssues([]);
    setValidationInvalid(false);
    setOperationError(null);
    setStatusMessage(null);
    setYamlOverwriteNotice(false);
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

  const moveStrategy = async (item: StrategyMetadata, archived: boolean) => {
    if (!ready || item.is_builtin || busy || hasDraft) return;
    if (archived && !window.confirm(
      `归档策略「${item.id}」？它将从运行列表移除，历史回测与候选快照会保留。恢复时保留原启停状态。`,
    )) return;
    setBusy('archiving');
    setArchiveStatus('');
    setArchiveIssue(null);
    try {
      await requireApiData(window.tideseeker.api.setStrategyArchive(item.id, {
        archived, expected_revision: item.record_revision ?? 0, expected_content_hash: item.content_hash,
      }));
      await queryClient.invalidateQueries({ queryKey: ['strategies'] });
      queryClient.removeQueries({ queryKey: ['strategy-detail', item.id], type: 'inactive' });
      loadedDetailKeyRef.current = null;
      setSelectedId(archived ? null : item.id);
      setSearch('');
      setArchiveStatus(archived ? `已归档 ${item.id}，可从“已归档”恢复。` : `已恢复 ${item.id}，保留原启停状态。`);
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

  const openCreateDialog = (copy: boolean) => {
    if ((configDirty || yamlDirty) && !navigationGuard('strategies')) return;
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
  };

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
    if (hasDraft && !navigationGuard('strategies')) return;
    setSelectedId(id);
    setValidationIssues([]);
    setValidationInvalid(false);
    setOperationError(null);
    setStatusMessage(null);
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
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-3">
          <h1 className="page-title">策略工坊</h1>
          <p className="text-xs text-muted">声明式定义五态路由、选股因子与股票池规则，由本地引擎校验。</p>
        </div>
        <span
          className={'rounded-md px-2.5 py-1 text-xs font-medium ' + (ready ? 'bg-fall-soft text-fall' : 'bg-warning-soft text-warning')}
          role="status"
        >
          {ready ? '本地引擎就绪' : '等待本地引擎'}
        </span>
      </header>

      {statusMessage && (
        <p className="rounded-xl border border-fall/30 bg-fall-soft px-4 py-2.5 text-xs font-medium text-ink" role="status">
          <Check size={14} className="mr-2 inline" aria-hidden="true" />
          {statusMessage}
        </p>
      )}

      {!ready && (
        <section className="rounded-2xl border border-line bg-panel px-6 py-5 text-center" role="status">
          <h2 className="text-sm font-semibold text-ink">策略配置暂不可用</h2>
          <p className="mt-2 text-xs text-muted">本地引擎就绪后，策略查询、校验和保存操作会自动开放。</p>
        </section>
      )}

      {listError && <ErrorBanner error={listError} />}

      <div className="grid min-w-0 items-start gap-4 xl:grid-cols-[clamp(232px,15vw,20rem)_minmax(0,1fr)]">
        <aside
          className="min-w-0 rounded-2xl border border-line bg-panel p-3 shadow-card xl:sticky xl:top-4"
          aria-labelledby="strategy-list-title"
        >
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="text-xs font-semibold text-ink" id="strategy-list-title">
                策略列表
              </h2>
              <p className="text-[11px] text-muted">{strategyItems.length} 条本地策略</p>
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

          <button className="mt-2 text-xs font-medium text-tide-ink hover:underline" type="button"
            disabled={!ready || Boolean(busy)} aria-expanded={showArchive} onClick={() => setShowArchive((open) => !open)}>
            {showArchive ? '收起已归档' : '查看已归档'}
          </button>
          {showArchive && (
            <section aria-label="已归档策略" className="mt-2 max-h-64 space-y-2 overflow-y-auto rounded-xl bg-surface p-2 text-xs">
              {archive.isLoading ? '正在读取…' : archive.error ? <ErrorBanner error={displayApiError(archive.error)} />
                : !archive.data?.items.length ? '暂无已归档策略。' : archive.data.items.map((item) => (
                  <div key={item.id} className="flex items-center justify-between gap-1.5">
                    <span className="min-w-0 break-all">{item.id} · v{item.version}</span>
                    <button className="button-secondary button-sm shrink-0" type="button" aria-label={`恢复策略 ${item.id}`}
                      onClick={() => void moveStrategy(item, false)} disabled={!ready || Boolean(busy) || hasDraft}>恢复</button>
                  </div>
                ))}
            </section>
          )}
          {archiveStatus && <p className="mt-2 break-all text-xs leading-5 text-tide-ink" role="status">{archiveStatus}</p>}
          {archiveIssue && <ErrorBanner error={archiveIssue} onDismiss={() => setArchiveIssue(null)} />}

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

          {listBusy ? (
            <p className="px-2 py-8 text-center text-xs text-muted" role="status">
              正在读取策略列表…
            </p>
          ) : strategyItems.length === 0 ? (
            <div className="mt-3 rounded-xl border border-dashed border-line bg-surface px-3 py-6 text-center">
              <ShieldCheck size={20} className="mx-auto text-tide" aria-hidden="true" />
              <p className="mt-2 text-xs font-semibold text-ink">还没有本地策略</p>
              <p className="mt-1 text-[11px] text-muted">创建策略时可从内置模板开始。</p>
              {strategies.error && (
                <button className="button-secondary button-sm mt-2" type="button" onClick={() => void strategies.refetch()}>
                  重新读取
                </button>
              )}
            </div>
          ) : filteredStrategies.length === 0 ? (
            <p className="px-2 py-6 text-center text-xs text-muted">没有匹配的策略。</p>
          ) : (
            <div className="mt-2.5 max-h-[calc(100vh-260px)] space-y-1 overflow-y-auto pr-0.5">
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

        <section className="min-w-0 space-y-3" aria-labelledby="strategy-workspace-title">
          {!selectedId ? (
            <div className="rounded-2xl border border-dashed border-line bg-panel px-6 py-16 text-center">
              <h2 className="text-sm font-semibold text-ink">选择一条策略开始编辑</h2>
              <p className="mt-2 text-xs text-muted">也可以从左侧创建自定义策略。</p>
            </div>
          ) : detail.isLoading ? (
            <div className="rounded-2xl border border-line bg-panel px-6 py-12 text-center text-sm text-muted" role="status">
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
                className="sticky top-0 z-20 rounded-2xl border border-line bg-panel/95 px-4 py-3 shadow-card backdrop-blur-sm"
                aria-labelledby="strategy-workspace-title"
              >
                <div className="flex flex-wrap items-center justify-between gap-2.5">
                  <div className="flex min-w-0 flex-wrap items-center gap-2">
                    <h2 className="break-all text-base font-semibold tracking-tight text-ink" id="strategy-workspace-title">
                      {metadata.id}
                    </h2>
                    <span className="rounded-md bg-surface-raised px-1.5 py-0.5 font-mono text-[11px] font-semibold text-secondary">
                      v{metadata.version}
                    </span>
                    <span
                      className={
                        'rounded-md px-1.5 py-0.5 text-[11px] font-medium ' +
                        (isBuiltin ? 'bg-surface-raised text-secondary' : 'bg-tide-soft text-tide-ink')
                      }
                    >
                      {isBuiltin ? '内置只读' : '自定义'}
                    </span>
                    <span
                      className={
                        'rounded-md px-1.5 py-0.5 text-[11px] font-medium ' +
                        (metadata.is_active ? 'bg-fall-soft text-fall' : 'bg-warning-soft text-warning')
                      }
                    >
                      {metadata.is_active ? '已启用' : '已停用'}
                    </span>
                    {hasDraft && (
                      <span className="rounded-md bg-warning-soft px-1.5 py-0.5 text-[11px] font-medium text-warning">
                        未保存草稿
                      </span>
                    )}
                    <span className="hidden font-mono text-[11px] text-muted xl:inline">
                      #{metadata.content_hash.slice(0, 8)}
                    </span>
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
                    <button
                      className="button-secondary button-sm"
                      type="button"
                      onClick={() => openCreateDialog(true)}
                      disabled={!ready || Boolean(busy)}
                    >
                      <Copy size={13} aria-hidden="true" />
                      复制为自定义策略
                    </button>
                    <button
                      className="button-primary button-sm"
                      type="button"
                      onClick={() => void saveStrategy()}
                      disabled={!ready || isBuiltin || Boolean(metadata.archived_at) || !hasDraft || Boolean(busy)}
                    >
                      <Save size={13} aria-hidden="true" />
                      保存变更
                    </button>
                    <button
                      className="button-secondary button-sm"
                      type="button"
                      onClick={() => void toggleStrategy()}
                      disabled={!ready || isBuiltin || Boolean(metadata.archived_at) || hasDraft || Boolean(busy)}
                    >
                      {metadata.is_active ? '停用策略' : '启用策略'}
                    </button>
                    {!isBuiltin && (
                      <button className="button-secondary button-sm" type="button"
                        onClick={() => void moveStrategy(metadata, true)}
                        disabled={!ready || hasDraft || Boolean(busy) || Boolean(metadata.archived_at)}>
                        归档策略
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
                  </div>
                </div>

                <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2.5 border-t border-line pt-2.5">
                  <div className="segmented" role="tablist" aria-label="策略配置视图">
                    <button
                      type="button"
                      role="tab"
                      aria-selected={activeTab === 'regimes'}
                      className={'segmented-btn ' + (activeTab === 'regimes' ? 'segmented-btn-active' : '')}
                      onClick={() => void switchTab('regimes')}
                      disabled={!ready || Boolean(busy)}
                    >
                      五态与因子
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={activeTab === 'filters'}
                      className={'segmented-btn ' + (activeTab === 'filters' ? 'segmented-btn-active' : '')}
                      onClick={() => void switchTab('filters')}
                      disabled={!ready || Boolean(busy)}
                    >
                      股票池过滤 ({filterCount})
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={activeTab === 'yaml'}
                      className={'segmented-btn ' + (activeTab === 'yaml' ? 'segmented-btn-active' : '')}
                      onClick={() => void switchTab('yaml')}
                      disabled={!ready || Boolean(busy)}
                    >
                      YAML 源码
                    </button>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    {isBuiltin && (
                      <p className="inline-flex items-center gap-1.5 text-secondary" role="note">
                        <ShieldAlert size={14} className="shrink-0 text-tide" aria-hidden="true" />
                        <span>内置策略受保护，请先复制为自定义策略后再编辑。</span>
                      </p>
                    )}
                    {!isBuiltin && !metadata.is_active && (
                      <p className="rounded-md bg-warning-soft px-2 py-1 text-ink" role="note">
                        该策略已停用，不能发起新的回测；启用后可继续验证。
                      </p>
                    )}
                    {hasDraft && (
                      <p className="rounded-md border border-warning/30 bg-warning-soft px-2 py-1 text-ink" role="status">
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
                  onSelectRegime={setFocusedRegime}
                  onOpenFilters={() => void switchTab('filters')}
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
                <section className="rounded-2xl border border-line bg-panel p-4 shadow-card" aria-labelledby="yaml-title">
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-ink" id="yaml-title">
                        YAML 源码
                      </h3>
                      <p className="mt-0.5 text-xs text-muted">粘贴或编辑声明式配置；保存与校验会交由本地引擎处理。</p>
                    </div>
                    <span className="rounded-md bg-surface px-2 py-0.5 text-xs font-medium text-muted">
                      只允许策略配置，不执行代码
                    </span>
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

      {createOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-black/45 p-6" role="presentation">
          <section
            className="my-auto w-full max-w-xl rounded-2xl border border-line bg-panel p-6 shadow-panel"
            role="dialog"
            aria-modal="true"
            aria-labelledby="create-strategy-title"
          >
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
          </section>
        </div>
      )}
    </div>
  );
}
