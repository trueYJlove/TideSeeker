import { useEffect, useState } from 'react';
import { ArrowDownToLine, X } from 'lucide-react';
import type { ApiMethods } from '../../shared/ipc-contract';
import { jobStore } from '../lib/job-store';
import { ApiRequestError, requireApiData } from '../lib/api-client';
import { ErrorBanner } from './ErrorBanner';

type SyncRequest = Parameters<ApiMethods['startDataSync']>[0];
type Provider = SyncRequest['provider'];

interface SyncDialogProps {
  open: boolean;
  onClose: () => void;
  dateBounds: { start: string; end: string } | null;
  tushareConfigured: boolean | undefined;
  syncBlocked: boolean;
}

const PROVIDERS: Array<{ value: Provider; label: string; detail: string }> = [
  { value: 'baostock', label: 'BaoStock', detail: '全市场日线行情' },
  { value: 'tushare_pro', label: 'Tushare Pro', detail: '需要配置访问令牌' },
  { value: 'akshare', label: 'AKShare', detail: '公开数据适配器' },
];

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

export function SyncDialog({ open, onClose, dateBounds, tushareConfigured, syncBlocked }: SyncDialogProps) {
  const [provider, setProvider] = useState<Provider>('baostock');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<import('../../shared/ipc-contract').ApiError | null>(null);

  useEffect(() => {
    setStart((value) => value || dateBounds?.start || today());
    setEnd((value) => value || dateBounds?.end || today());
  }, [dateBounds]);

  useEffect(() => {
    if (tushareConfigured === false && provider === 'tushare_pro') setProvider('baostock');
  }, [provider, tushareConfigured]);

  useEffect(() => {
    if (!open) return undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (syncBlocked || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const response = await requireApiData(window.tideseeker.api.startDataSync({ provider, start, end }));
      jobStore.trackJob(response.job);
      onClose();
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

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/35 p-5 backdrop-blur-[2px]"
      role="presentation"
      onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}
    >
      <section className="w-full max-w-xl rounded-3xl border border-white/70 bg-white p-7 shadow-2xl" role="dialog" aria-modal="true" aria-labelledby="sync-title">
        <div className="flex items-start justify-between gap-5">
          <div>
            <div className="mb-3 flex size-11 items-center justify-center rounded-2xl bg-tide-soft text-tide">
              <ArrowDownToLine size={20} aria-hidden="true" />
            </div>
            <h2 className="text-xl font-semibold tracking-tight text-ink" id="sync-title">增量同步</h2>
            <p className="mt-1 text-sm text-muted">任务在本机后台执行，可在窗口顶部查看进度。</p>
          </div>
          <button className="icon-button" type="button" onClick={onClose} aria-label="关闭同步窗口">
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <form className="mt-7 space-y-5" onSubmit={(event) => void submit(event)}>
          <fieldset disabled={submitting || syncBlocked}>
            <legend className="mb-2 text-sm font-medium text-ink">数据来源</legend>
            <div className="grid gap-2 sm:grid-cols-3">
              {PROVIDERS.map((item) => (
                <label
                  className={`cursor-pointer rounded-xl border p-3 transition-colors ${provider === item.value ? 'border-tide bg-tide-soft/50' : 'border-line hover:border-slate-300'} ${item.value === 'tushare_pro' && tushareConfigured === false ? 'cursor-not-allowed opacity-50' : ''}`}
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
                  <span className="mt-1 block text-[11px] leading-4 text-muted">{item.detail}</span>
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
              <input className="field-input" type="date" value={start} max={end || undefined} required onChange={(event) => setStart(event.target.value)} disabled={submitting || syncBlocked} />
            </label>
            <label className="field-label">
              结束日期
              <input className="field-input" type="date" value={end} min={start || undefined} required onChange={(event) => setEnd(event.target.value)} disabled={submitting || syncBlocked} />
            </label>
          </div>

          <ErrorBanner error={error} />
          <div className="flex items-center justify-end gap-3 border-t border-line pt-5">
            <button className="button-secondary" type="button" onClick={onClose}>关闭</button>
            <button className="button-primary" type="submit" disabled={submitting || syncBlocked || !start || !end || start > end}>
              {submitting ? '正在提交…' : syncBlocked ? '已有同步任务' : '开始同步'}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
