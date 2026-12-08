import { useEffect, useState } from 'react';
import { Activity, AlertTriangle, ArrowDownToLine, RotateCw, X } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { formatDateRange } from '../../shared/formatters';
import { jobStore, useJobStore } from '../lib/job-store';
import { queryClient } from '../lib/query-client';
import { ApiRequestError, requireApiData } from '../lib/api-client';
import { ErrorBanner } from './ErrorBanner';
import { RegimeBadge } from './RegimeBadge';
import { SyncDialog } from './SyncDialog';

export function TopStatusBar() {
  const { engine, syncBlocked, notice } = useJobStore();
  const [syncOpen, setSyncOpen] = useState(false);
  const [coverageOpen, setCoverageOpen] = useState(false);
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
  const coverageError = coverage.error instanceof ApiRequestError ? coverage.error.apiError : null;

  useEffect(() => {
    if (!coverageOpen) return undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setCoverageOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [coverageOpen]);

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
            <button className="button-secondary min-h-10" type="button" onClick={() => setCoverageOpen(true)} disabled={!ready}>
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
        syncBlocked={syncBlocked}
      />

      {coverageOpen && (
        <div
          className="fixed inset-0 z-30 flex items-center justify-center bg-slate-950/35 p-5 backdrop-blur-[2px]"
          role="presentation"
          onMouseDown={(event) => { if (event.target === event.currentTarget) setCoverageOpen(false); }}
        >
          <section className="w-full max-w-2xl rounded-3xl border border-white/70 bg-white p-7 shadow-2xl" role="dialog" aria-modal="true" aria-labelledby="coverage-title">
            <div className="flex items-start justify-between gap-4">
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.16em] text-tide">数据健康</p>
                <h2 className="mt-2 text-xl font-semibold text-ink" id="coverage-title">覆盖率与数据告警</h2>
              </div>
              <button className="icon-button" type="button" aria-label="关闭数据覆盖面板" onClick={() => setCoverageOpen(false)}>
                <X size={18} aria-hidden="true" />
              </button>
            </div>
            {coverage.isLoading ? (
              <p className="mt-6 text-sm text-muted">正在读取引擎数据覆盖信息…</p>
            ) : coverage.error ? (
              <div className="mt-6"><ErrorBanner error={coverageError ?? { code: 'ENGINE_UNAVAILABLE', message: '无法读取数据覆盖信息。', details: null }} /></div>
            ) : coverage.data?.warnings.length ? (
              <ul className="mt-6 space-y-3">
                {coverage.data.warnings.map((warning, index) => (
                  <li className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4" key={`${warning.code}-${index}`}>
                    <div className="flex items-center justify-between gap-3">
                      <span className="text-sm font-semibold text-ink">{warning.code}</span>
                      <span className="rounded-full bg-white px-2 py-0.5 text-[11px] font-medium text-warning">{warning.severity}</span>
                    </div>
                    <p className="mt-2 text-sm leading-5 text-muted">{warning.message}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="mt-6 rounded-2xl border border-emerald-200 bg-emerald-50 p-5 text-sm text-emerald-900" role="status">
                当前数据覆盖接口没有返回告警。
              </div>
            )}
            <div className="mt-6 flex justify-end border-t border-line pt-5">
              <button className="button-secondary" type="button" onClick={() => setCoverageOpen(false)}>完成</button>
            </div>
          </section>
        </div>
      )}
    </>
  );
}
