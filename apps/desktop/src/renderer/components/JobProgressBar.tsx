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
    <section className="border-b border-line bg-panel px-6 py-3" aria-label="后台作业进度">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className="flex size-7 items-center justify-center rounded-lg bg-tide-soft text-tide-ink" aria-hidden="true">
          <LoaderCircle className="animate-spin motion-reduce:animate-none" size={15} strokeWidth={1.6} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2.5 text-sm font-medium text-ink">
            <span>{label}</span>
            <span className="text-xs font-medium text-tide-ink">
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
      <progress className="job-progress mt-2.5" max={100} value={percent ?? undefined} aria-label={`${label}进度`} />
    </section>
  );
}
