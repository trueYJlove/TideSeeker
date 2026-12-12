import { useEffect, useState } from 'react';
import type { ApiError, ApiMethods } from '../../shared/ipc-contract';
import { jobStore } from '../lib/job-store';
import { ApiRequestError, requireApiData } from '../lib/api-client';
import { ErrorBanner } from './ErrorBanner';

type SyncRequest = Parameters<ApiMethods['startDataSync']>[0];
type Provider = SyncRequest['provider'];

interface SyncFormProps {
  dateBounds: { start: string; end: string } | null;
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

function today(): string {
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, '0');
  const day = String(now.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

export function SyncForm({ dateBounds, tushareConfigured, ready, syncBlocked, onCancel }: SyncFormProps) {
  const [provider, setProvider] = useState<Provider>('baostock');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    setStart((value) => value || dateBounds?.start || today());
    setEnd((value) => value || dateBounds?.end || today());
  }, [dateBounds]);

  useEffect(() => {
    if (tushareConfigured === false && provider === 'tushare_pro') setProvider('baostock');
  }, [provider, tushareConfigured]);

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ready || syncBlocked || submitting) return;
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

      <div className="grid gap-4 sm:grid-cols-2">
        <label className="field-label">
          开始日期
          <input className="field-input" type="date" value={start} max={end || undefined} required onChange={(event) => setStart(event.target.value)} disabled={disabled} />
        </label>
        <label className="field-label">
          结束日期
          <input className="field-input" type="date" value={end} min={start || undefined} required onChange={(event) => setEnd(event.target.value)} disabled={disabled} />
        </label>
      </div>

      {!ready && <p className="rounded-lg bg-surface px-3 py-2 text-xs text-muted" role="status">本地引擎就绪后可提交同步。</p>}
      <ErrorBanner error={error} />
      <div className="flex items-center justify-end gap-3 border-t border-line pt-5">
        {onCancel && <button className="button-secondary" type="button" onClick={onCancel}>关闭</button>}
        <button className="button-primary" type="submit" disabled={disabled || !start || !end || start > end}>
          {submitting ? '正在提交…' : syncBlocked ? '已有同步任务' : !ready ? '引擎未就绪' : '开始同步'}
        </button>
      </div>
    </form>
  );
}
