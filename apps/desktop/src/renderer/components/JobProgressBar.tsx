import { Ban, LoaderCircle } from 'lucide-react';
import { jobStore, useJobStore } from '../lib/job-store';

const STATUS_LABELS: Record<string, string> = {
  QUEUED: '排队中',
  RUNNING: '进行中',
  CANCELLING: '正在取消',
  UNKNOWN: '恢复中',
};

export function JobProgressBar() {
  const { jobs } = useJobStore();
  const job = [...jobs].reverse().find((item) => !['SUCCEEDED', 'FAILED', 'CANCELLED'].includes(item.status));
  if (!job) return null;
  const percent = job.progressPct === null ? null : Math.max(0, Math.min(100, job.progressPct));
  const label = job.jobType === 'SYNC' ? '行情同步' : '回测任务';

  return (
    <section className="mx-6 mt-4 rounded-xl border border-line bg-panel px-5 py-3.5 shadow-card" aria-label="后台作业进度">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className="flex size-8 items-center justify-center rounded-lg bg-tide-soft text-tide-ink" aria-hidden="true">
          <LoaderCircle className="animate-spin motion-reduce:animate-none" size={16} strokeWidth={1.5} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 text-sm font-medium text-ink">
            <span>{label}</span>
            <span className="rounded-md bg-surface-raised px-2 py-0.5 text-xs font-medium text-secondary">
              {STATUS_LABELS[job.status] ?? job.status}
            </span>
          </div>
          <p className="mt-0.5 truncate text-xs text-muted">{job.message ?? job.stage ?? '正在读取作业状态…'}</p>
        </div>
        <div className="flex items-center gap-3">
          <span className="min-w-12 text-right font-mono text-sm tabular-nums text-muted">
            {percent === null ? '—' : `${Math.round(percent)}%`}
          </span>
          {!job.cancelling && (
            <button className="button-secondary button-sm" type="button" onClick={() => void jobStore.cancelJob(job.jobId)}>
              <Ban size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>取消</span>
            </button>
          )}
        </div>
      </div>
      <progress className="job-progress mt-3" max={100} value={percent ?? undefined} aria-label={`${label}进度`} />
    </section>
  );
}
