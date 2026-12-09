import { useState } from 'react';
import { Activity, AlertTriangle, ArrowDownToLine, RotateCw } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { formatDateRange } from '../../shared/formatters';
import { jobStore, useJobStore } from '../lib/job-store';
import { queryClient } from '../lib/query-client';
import { ApiRequestError, requireApiData } from '../lib/api-client';
import { ErrorBanner } from './ErrorBanner';
import { RegimeBadge } from './RegimeBadge';
import { SyncDialog } from './SyncDialog';

export function TopStatusBar({ onOpenDataCenter }: { onOpenDataCenter: () => void }) {
  const { engine, syncBlocked, notice } = useJobStore();
  const [syncOpen, setSyncOpen] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const ready = engine.status === 'READY';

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
    ? 'bg-emerald-500'
    : engine.status === 'FAILED'
      ? 'bg-rose-500'
      : 'bg-amber-400';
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
      <header className="sticky top-0 z-20 border-b border-line bg-white/90 px-7 py-3.5 backdrop-blur-xl">
        <div className="flex min-h-10 flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <div className="flex items-center gap-2.5" aria-live="polite">
              <span className={`size-2.5 rounded-full ring-4 ring-slate-100 ${lifecycleTone}`} aria-hidden="true" />
              <span className="text-sm font-semibold text-ink">{lifecycleLabel}</span>
              {(engine.status === 'FAILED' || engine.status === 'STOPPED') && (
                <button className="icon-button ml-0.5 text-tide" type="button" onClick={() => void restart()} disabled={restarting} aria-label="重启本地引擎">
                  <RotateCw className={restarting ? 'animate-spin motion-reduce:animate-none' : ''} size={15} aria-hidden="true" />
                </button>
              )}
            </div>

            <span className="hidden h-5 w-px bg-line lg:block" aria-hidden="true" />
            <div className="flex items-center gap-2 text-sm text-muted">
              <Activity size={15} className="text-slate-400" aria-hidden="true" />
              <span>{formatDateRange(system.data?.market_date_bounds)}</span>
            </div>
            <RegimeBadge regime={system.data?.latest_regime?.confirmed_regime} />
            {system.data && (
              <span className="rounded-full border border-line px-2.5 py-1 text-[11px] font-medium text-muted">
                Tushare {system.data.tushare_configured ? '已配置' : '未配置'}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button className="button-secondary min-h-10" type="button" onClick={onOpenDataCenter} disabled={!ready}>
              <span className="relative inline-flex" aria-hidden="true">
                <AlertTriangle size={16} />
                {warningCount > 0 && <span className="absolute -right-1.5 -top-1.5 flex size-4 items-center justify-center rounded-full bg-amber-500 text-[9px] font-bold text-white">{warningCount}</span>}
              </span>
              <span>数据覆盖</span>
            </button>
            <button className="button-primary min-h-10" type="button" onClick={() => setSyncOpen(true)} disabled={!ready || syncBlocked}>
              <ArrowDownToLine size={16} aria-hidden="true" />
              <span>{syncBlocked ? '同步进行中' : '增量同步'}</span>
            </button>
          </div>
        </div>
        {engine.message && engine.status !== 'READY' && (
          <p className="mt-2 text-xs text-muted" role="status">{engine.message}</p>
        )}
        {apiError && <div className="mt-3"><ErrorBanner error={apiError} /></div>}
        {notice && <div className="mt-3"><ErrorBanner error={notice} onDismiss={() => jobStore.dismissNotice()} /></div>}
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
