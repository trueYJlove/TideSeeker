import { useEffect, useState } from 'react';
import type { ApiError, ApiMethods } from '../../shared/ipc-contract';
import { incrementalWindow, syncCutoff } from '../lib/sync-window';
import { jobStore } from '../lib/job-store';
import { ApiRequestError, requireApiData } from '../lib/api-client';
import { ErrorBanner } from './ErrorBanner';

type SyncRequest = Parameters<ApiMethods['startDataSync']>[0];
type Provider = SyncRequest['provider'];

interface SyncFormProps {
  dateBounds: { start: string; end: string } | null | undefined;
  tushareConfigured: boolean | undefined;
  ready: boolean;
  syncBlocked: boolean;
  onCancel?: () => void;
}

const PROVIDERS: Array<{ value: Provider; label: string; detail: string }> = [
  { value: 'baostock', label: 'BaoStock', detail: '全市场日线行情' },
  { value: 'tushare_pro', label: 'Tushare Pro', detail: '需要配置访问令牌' },
  { value: 'akshare', label: 'AKShare', detail: '公开数据适配器' },
];

export function SyncForm({ dateBounds, tushareConfigured, ready, syncBlocked, onCancel }: SyncFormProps) {
  const [provider, setProvider] = useState<Provider>('baostock');
  const [cutoff, setCutoff] = useState(() => syncCutoff(new Date()));
  const [custom, setCustom] = useState(false);
  const [draft, setDraft] = useState<{ start: string; end: string } | null>(null);
  const manual = custom || dateBounds === null;
  const incremental = incrementalWindow(dateBounds ?? null, cutoff);
  const historical = draft ?? dateBounds ?? { start: cutoff, end: cutoff };
  const { start, end } = (manual ? historical : incremental) ?? { start: '', end: '' };
  const valid = Boolean(start && end && start <= end && end <= cutoff);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    // A data-center tab can remain open through the close or a laptop sleep.
    const refresh = () => setCutoff(syncCutoff(new Date()));
    const timer = window.setInterval(refresh, 60_000);
    window.addEventListener('focus', refresh);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus', refresh);
    };
  }, []);

  useEffect(() => {
    if (tushareConfigured === false && provider === 'tushare_pro') setProvider('baostock');
  }, [provider, tushareConfigured]);

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ready || syncBlocked || submitting || !valid) return;
    const current = syncCutoff(new Date());
    if (current !== cutoff) {
      setCutoff(current);
      setError({ code: 'INVALID_ARGUMENT', message: '可同步日期已变化，请核对区间后重新提交。', details: null });
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const response = await requireApiData(window.tideseeker.api.startDataSync({ provider, start, end }));
      jobStore.trackJob(response.job);
      onCancel?.();
    } catch (caught) {
      if (caught instanceof ApiRequestError && caught.apiError.code === 'CONFLICT') {
        jobStore.reportSyncConflict();
        return;
      }
      if (caught instanceof ApiRequestError) setError(caught.apiError);
      else setError({ code: 'ENGINE_UNAVAILABLE', message: '无法提交同步作业，请检查引擎状态。', details: null });
    } finally {
      setSubmitting(false);
    }
  };

  const disabled = !ready || syncBlocked || submitting;

  return (
    <form className="space-y-5" onSubmit={(event) => void submit(event)}>
      <fieldset disabled={disabled}>
        <legend className="mb-2 text-sm font-medium text-ink">数据来源</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {PROVIDERS.map((item) => (
            <label
              className={`cursor-pointer rounded-xl border p-3 transition-colors ${provider === item.value ? 'border-tide bg-tide-soft/50' : 'border-line hover:border-line-strong'} ${item.value === 'tushare_pro' && tushareConfigured === false ? 'cursor-not-allowed opacity-50' : ''}`}
              key={item.value}
            >
              <input
                className="sr-only"
                type="radio"
                name="provider"
                value={item.value}
                checked={provider === item.value}
                onChange={() => setProvider(item.value)}
                disabled={item.value === 'tushare_pro' && tushareConfigured === false}
              />
              <span className="block text-sm font-semibold text-ink">{item.label}</span>
              <span className="mt-1 block text-xs leading-4 text-muted">{item.detail}</span>
            </label>
          ))}
        </div>
        {tushareConfigured === false && (
          <p className="mt-2 text-xs text-muted">Tushare Pro 尚未配置；请先在本机环境设置访问令牌。</p>
        )}
      </fieldset>

      <div className="space-y-3">
        <div className="segmented" role="group" aria-label="同步方式">
          <button type="button" className={`segmented-btn ${!manual ? 'segmented-btn-active' : ''}`}
            aria-pressed={!manual} disabled={disabled || !dateBounds} onClick={() => setCustom(false)}>
            更新到最近
          </button>
          <button type="button" className={`segmented-btn ${manual ? 'segmented-btn-active' : ''}`}
            aria-pressed={manual} disabled={disabled} onClick={() => setCustom(true)}>
            自选区间 / 刷新历史
          </button>
        </div>
        <p className="text-xs leading-5 text-muted" role="status">
          {manual ? (dateBounds === null ? '本地暂无日线，请选择首次同步区间。' : '将重新请求所选区间，可用于补缺或更新已有行情。')
            : !dateBounds ? '暂未取得本地日线范围，可自选区间。'
            : !incremental ? `本地日线已至 ${dateBounds.end}，暂无新增日期。如需补缺，请刷新历史。`
            : `本地最新日线为 ${dateBounds.end}，从次日开始尝试更新，不补历史缺口。`}
        </p>
        {manual ? (
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="field-label">
              开始日期
              <input className="field-input" type="date" value={start} max={end && end < cutoff ? end : cutoff}
                required disabled={disabled}
                onChange={(event) => setDraft({ ...historical, start: event.target.value })} />
            </label>
            <label className="field-label">
              结束日期
              <input className="field-input" type="date" value={end} min={start || undefined} max={cutoff}
                required disabled={disabled}
                onChange={(event) => setDraft({ ...historical, end: event.target.value })} />
            </label>
          </div>
        ) : incremental ? (
          <p className="text-sm text-ink" role="status">
            <span className="text-muted">本次同步：</span>
            <time className="whitespace-nowrap tabular-nums" dateTime={start}>{start.replaceAll('-', '/')}</time>
            {' 至 '}
            <time className="whitespace-nowrap tabular-nums" dateTime={end}>{end.replaceAll('-', '/')}</time>
          </p>
        ) : null}
        <p className="text-xs leading-5 text-muted">
          北京时间 16:00 后可尝试更新当日，周末回退至周五。节假日和实际可用行情以数据源为准。
        </p>
      </div>

      {!ready && <p className="rounded-lg bg-surface px-3 py-2 text-xs text-muted" role="status">本地引擎就绪后可提交同步。</p>}
      <ErrorBanner error={error} />
      <div className="flex items-center justify-end gap-3 border-t border-line pt-5">
        {onCancel && <button className="button-secondary" type="button" onClick={onCancel}>关闭</button>}
        <button className="button-primary" type="submit" disabled={disabled || !valid}>
          {submitting ? '正在提交…' : syncBlocked ? '已有同步任务' : !ready ? '引擎未就绪' : '开始同步'}
        </button>
      </div>
    </form>
  );
}
