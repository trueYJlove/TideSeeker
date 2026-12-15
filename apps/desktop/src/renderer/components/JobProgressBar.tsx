import { Ban, LoaderCircle } from 'lucide-react';
import { jobStore, terminal, useJobStore, type ManagedJob } from '../lib/job-store';

const STATUS_LABELS: Record<string, string> = {
  QUEUED: '排队中',
  RUNNING: '进行中',
  CANCELLING: '正在取消',
  UNKNOWN: '恢复中',
};

export function JobProgressBar() {
  const { jobs } = useJobStore();
  const active = jobs.filter((job) => !terminal(job.status));
  if (!active.length) return null;
  return (
    <section className="divide-y divide-line border-b border-line bg-panel" aria-label="后台作业进度">
      {active.map((job) => <JobRow job={job} key={job.jobId} />)}
    </section>
  );
}

function JobRow({ job }: { job: ManagedJob }) {
  const percent = job.progressPct === null ? null : Math.max(0, Math.min(100, job.progressPct));
  const label = job.jobType === 'SYNC' ? '行情同步' : '回测任务';

  return (
    <div className="px-6 py-3" role="group" aria-label={`${label} ${job.jobId}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className="flex size-7 items-center justify-center rounded-lg bg-tide-soft text-tide-ink" aria-hidden="true">
          <LoaderCircle className="animate-spin motion-reduce:animate-none" size={15} strokeWidth={1.6} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2.5 text-sm font-medium text-ink">
            <span>{label}</span>
            <span className="truncate font-mono text-xs text-muted" title={job.jobId}>{job.jobId}</span>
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
          <button
            className="button-secondary button-sm"
            type="button"
            disabled={job.cancelling}
            aria-label={`取消${label} ${job.jobId}`}
            onClick={() => void jobStore.cancelJob(job.jobId)}
          >
            <Ban size={14} strokeWidth={1.5} aria-hidden="true" />
            <span>{job.cancelling ? '正在取消' : `取消${label}`}</span>
          </button>
        </div>
      </div>
      <progress className="job-progress mt-2.5" max={100} value={percent ?? undefined} aria-label={`${label} ${job.jobId} 进度`} />
    </div>
  );
}
