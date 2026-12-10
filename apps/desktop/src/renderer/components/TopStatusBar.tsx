import { useState } from 'react';
import { Activity, AlertTriangle, ArrowDownToLine, RotateCw } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { formatDateRange } from '../../shared/formatters';
import { jobStore, useJobStore } from '../lib/job-store';
import { queryClient } from '../lib/query-client';
import { ApiRequestError, requireApiData } from '../lib/api-client';
import { useTheme, type ThemePreference } from '../lib/theme';
import { ErrorBanner } from './ErrorBanner';
import { RegimeBadge } from './RegimeBadge';
import { SyncDialog } from './SyncDialog';

const THEME_OPTIONS: Array<{ value: ThemePreference; label: string }> = [
  { value: 'system', label: '跟随系统' },
  { value: 'light', label: '浅色' },
  { value: 'dark', label: '深色' },
];

export function TopStatusBar({
  activePageLabel,
  onOpenDataCenter,
}: {
  activePageLabel?: string | undefined;
  onOpenDataCenter: () => void;
}) {
  const { engine, syncBlocked, notice } = useJobStore();
  const { preference, setPreference } = useTheme();
  const [syncOpen, setSyncOpen] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const ready = engine.status === 'READY';
  const isWinOverlay = typeof window !== 'undefined' && window.tideseeker?.window?.platform === 'win32';

  const health = useQuery({
    queryKey: ['system-health'],
    queryFn: () => requireApiData(window.tideseeker.api.getSystemHealth()),
    enabled: ready,
    refetchInterval: ready ? jobStore.pollInterval(15_000) : false,
    retry: false,
  });
  const system = useQuery({
    queryKey: ['system-status'],
    queryFn: () => requireApiData(window.tideseeker.api.getSystemStatus()),
    enabled: ready,
    refetchInterval: ready ? jobStore.pollInterval(30_000) : false,
    retry: false,
  });
  const coverage = useQuery({
    queryKey: ['data-coverage'],
    queryFn: () => requireApiData(window.tideseeker.api.getDataCoverage()),
    enabled: ready,
    refetchInterval: ready ? jobStore.pollInterval(60_000) : false,
    retry: false,
  });

  const warningCount = coverage.data?.warnings.length ?? 0;
  const lifecycleTone = ready && health.data?.status === 'ok'
    ? 'bg-fall'
    : engine.status === 'FAILED'
      ? 'bg-rise'
      : 'bg-warning';
  const lifecycleLabel = ready && health.data?.status === 'ok'
    ? '引擎就绪'
    : engine.status === 'FAILED'
      ? '引擎异常'
      : engine.status === 'STOPPED'
        ? '引擎已停止'
        : engine.status === 'STOPPING'
          ? '正在关闭'
          : '正在连接';

  const restart = async () => {
    if (restarting) return;
    setRestarting(true);
    try {
      await window.tideseeker.engine.restart();
      await queryClient.invalidateQueries();
    } finally {
      setRestarting(false);
    }
  };

  const queryError = health.error ?? system.error ?? coverage.error;
  const apiError = queryError instanceof ApiRequestError ? queryError.apiError : null;

  return (
    <>
      <header className="sticky top-0 z-20 border-b border-line bg-panel/95 backdrop-blur-sm">
        <div
          className={`titlebar-drag flex min-h-12 flex-wrap items-center justify-between gap-3 px-6 py-1.5 ${isWinOverlay ? 'titlebar-win-overlay' : ''}`}
        >
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            {activePageLabel && (
              <>
                <span className="text-sm font-semibold tracking-tight text-ink">{activePageLabel}</span>
                <span className="h-3.5 w-px bg-line" aria-hidden="true" />
              </>
            )}

            <RegimeBadge regime={system.data?.latest_regime?.confirmed_regime} />

            <div className="flex items-center gap-1.5 text-xs text-muted">
              <Activity size={14} strokeWidth={1.5} className="text-muted" aria-hidden="true" />
              <span className="font-mono tabular-nums">{formatDateRange(system.data?.market_date_bounds)}</span>
            </div>

            <span className="hidden h-3.5 w-px bg-line lg:block" aria-hidden="true" />

            <div className="flex items-center gap-1.5" aria-live="polite">
              <span className={`size-2 rounded-full ${lifecycleTone}`} aria-hidden="true" />
              <span className="text-xs font-medium text-secondary">{lifecycleLabel}</span>
              {(engine.status === 'FAILED' || engine.status === 'STOPPED') && (
                <button className="icon-button ml-0.5 text-tide" type="button" onClick={() => void restart()} disabled={restarting} aria-label="重启本地引擎">
                  <RotateCw className={restarting ? 'animate-spin motion-reduce:animate-none' : ''} size={15} strokeWidth={1.5} aria-hidden="true" />
                </button>
              )}
            </div>

            {system.data && (
              <span className="hidden rounded-md border border-line bg-surface px-2 py-0.5 text-xs font-medium text-muted xl:inline-flex">
                Tushare {system.data.tushare_configured ? '已配置' : '未配置'}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            <div className="segmented" role="group" aria-label="界面主题">
              {THEME_OPTIONS.map((option) => (
                <button
                  key={option.value}
                  type="button"
                  className={`segmented-btn ${preference === option.value ? 'segmented-btn-active' : ''}`}
                  aria-pressed={preference === option.value}
                  onClick={() => setPreference(option.value)}
                >
                  {option.label}
                </button>
              ))}
            </div>

            <button className="button-secondary button-sm" type="button" onClick={onOpenDataCenter} disabled={!ready}>
              <AlertTriangle size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>数据覆盖</span>
              {warningCount > 0 && (
                <span className="rounded bg-warning-soft px-1.5 py-0.5 font-mono text-xs font-medium tabular-nums text-warning">
                  {warningCount}
                </span>
              )}
            </button>

            <button className="button-primary button-sm" type="button" onClick={() => setSyncOpen(true)} disabled={!ready || syncBlocked}>
              <ArrowDownToLine size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>{syncBlocked ? '同步进行中' : '增量同步'}</span>
            </button>
          </div>
        </div>

        {(engine.message && engine.status !== 'READY') || apiError || notice ? (
          <div className="px-6 pb-2">
            {engine.message && engine.status !== 'READY' && (
              <p className="mt-1 text-xs text-muted" role="status">{engine.message}</p>
            )}
            {apiError && <div className="mt-2"><ErrorBanner error={apiError} /></div>}
            {notice && <div className="mt-2"><ErrorBanner error={notice} onDismiss={() => jobStore.dismissNotice()} /></div>}
          </div>
        ) : null}
      </header>

      <SyncDialog
        open={syncOpen}
        onClose={() => setSyncOpen(false)}
        dateBounds={system.data?.market_date_bounds ?? null}
        tushareConfigured={system.data?.tushare_configured}
        ready={ready}
        syncBlocked={syncBlocked}
      />
    </>
  );
}
