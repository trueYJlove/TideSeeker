import { useSyncExternalStore } from 'react';
import type { JobResponse } from '../../shared/ipc-contract';
import type { ApiError, EngineLifecycleState } from '../../shared/ipc-contract';
import { queryClient } from './query-client';
import { syncIssueMessage, unpublishedSync } from './sync-diagnostics';
import { requireApiData, ApiRequestError } from './api-client';

const STORAGE_KEY = 'tideseeker:active-jobs:v1';
const TERMINAL_STATUSES = new Set(['SUCCEEDED', 'FAILED', 'CANCELLED']);

export type ManagedJob = {
  jobId: string;
  jobType: JobResponse['job_type'];
  status: JobResponse['status'] | 'CANCELLING' | 'UNKNOWN';
  progressPct: number | null;
  stage: string | null;
  message: string | null;
  errorMessage: string | null;
  result: JobResponse['result'];
  cancelling: boolean;
};

export interface JobStoreSnapshot {
  jobs: ManagedJob[];
  engine: EngineLifecycleState;
  windowActive: boolean;
  syncBlocked: boolean;
  syncIssue: string | null;
  notice: ApiError | null;
}

type PersistedJob = { jobId: string; jobType: JobResponse['job_type'] };

export function terminal(status: ManagedJob['status']): boolean {
  return TERMINAL_STATUSES.has(status);
}

function viewJob(job: JobResponse, cancelling = false): ManagedJob {
  const isCancelling = cancelling && !terminal(job.status);
  return {
    jobId: job.id,
    jobType: job.job_type,
    status: isCancelling ? 'CANCELLING' : job.status,
    progressPct: Number.isFinite(job.progress_pct) ? job.progress_pct : null,
    stage: job.stage,
    message: job.message,
    errorMessage: job.error_message,
    result: job.result,
    cancelling: isCancelling,
  };
}

function persistedJob(value: unknown): value is PersistedJob {
  if (!value || typeof value !== 'object') return false;
  const item = value as Record<string, unknown>;
  return typeof item.jobId === 'string'
    && (item.jobType === 'SYNC' || item.jobType === 'BACKTEST');
}

function desktopApi() {
  if (typeof window === 'undefined') return null;
  return window.tideseeker?.api ?? null;
}

function desktopEngine() {
  if (typeof window === 'undefined') return null;
  return window.tideseeker?.engine ?? null;
}

export class GlobalJobStore {
  private snapshot: JobStoreSnapshot = {
    jobs: [],
    engine: { status: 'STARTING', message: null },
    windowActive: typeof document !== 'undefined' && document.visibilityState === 'visible',
    syncBlocked: false,
    syncIssue: null,
    notice: null,
  };
  private readonly listeners = new Set<() => void>();
  private pollTimer: ReturnType<typeof setTimeout> | null = null;
  private conflictTimer: ReturnType<typeof setTimeout> | null = null;
  private polling = false;
  private repollRequested = false;
  private disposed = false;
  private syncConflictBlocked = false;
  private removeLifecycleListener: () => void = () => undefined;

  public constructor() {
    const jobs = this.restorePersistedJobs();
    this.snapshot = { ...this.snapshot, jobs, syncBlocked: this.hasActiveSync(jobs) };
    const engine = desktopEngine();
    if (engine) {
      this.removeLifecycleListener = engine.onLifecycleChange((state) => this.setEngine(state));
      void engine.getLifecycleState().then((state) => this.setEngine(state));
    }
    if (typeof window !== 'undefined') {
      window.addEventListener('focus', this.handleWindowActivity);
      window.addEventListener('blur', this.handleWindowActivity);
    }
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', this.handleWindowActivity);
    }
  }

  public getSnapshot = (): JobStoreSnapshot => this.snapshot;

  public subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  public setNotice(notice: ApiError | null): void {
    this.snapshot = { ...this.snapshot, notice };
    this.publish();
  }

  public dismissNotice(): void {
    this.setNotice(null);
  }

  public dismissSyncIssue(): void {
    this.snapshot = { ...this.snapshot, syncIssue: null };
    this.publish();
  }

  public reportSyncConflict(): void {
    this.syncConflictBlocked = true;
    this.snapshot = {
      ...this.snapshot,
      syncBlocked: true,
      notice: {
        code: 'CONFLICT',
        message: '已有后台同步作业运行中，检测到服务端作业状态恢复后会重新开放提交。',
        details: null,
      },
    };
    this.publish();
    void this.checkSyncConflict();
  }

  public trackJob(job: JobResponse): void {
    // A short job can finish before its submission response arrives.
    this.applyJobResponse(job);
    if (!terminal(job.status)) void this.pollOnce();
  }

  public async cancelJob(jobId: string): Promise<void> {
    const current = this.snapshot.jobs.find((job) => job.jobId === jobId);
    if (!current || current.cancelling || terminal(current.status)) return;
    const api = desktopApi();
    if (!api) return;
    this.updateJob({ ...current, status: 'CANCELLING', cancelling: true });
    try {
      const result = await requireApiData(api.cancelJob(jobId));
      this.applyJobResponse(result);
      void this.pollOnce();
    } catch (error) {
      const latest = this.snapshot.jobs.find((job) => job.jobId === jobId);
      if (!latest || terminal(latest.status)) return;
      const apiError = error instanceof ApiRequestError ? error.apiError : null;
      if (apiError?.code === 'ENGINE_TIMEOUT') {
        // The cancel request may have reached the engine; keep the cancelling state and reconcile by polling.
        this.setNotice(apiError);
        void this.pollOnce();
        return;
      }
      this.updateJob({ ...latest, status: current.status, cancelling: false });
      if (apiError?.code === 'CONFLICT') {
        // A rejected cancellation is not a cancellation in progress.
        const details = apiError.details;
        const publishing = details && typeof details === 'object'
          && 'reason' in details && details.reason === 'SYNC_PUBLISHING';
        this.setNotice(publishing
          ? { ...apiError, message: '数据已开始发布，无法再取消。请等待同步结果。' }
          : apiError);
        void this.pollOnce();
        return;
      }
      if (apiError) this.setNotice(apiError);
    }
  }

  public pollInterval(baseMs: number): number {
    return this.snapshot.windowActive ? baseMs : baseMs * 5;
  }

  public dispose(): void {
    this.disposed = true;
    this.removeLifecycleListener();
    if (typeof window !== 'undefined') {
      window.removeEventListener('focus', this.handleWindowActivity);
      window.removeEventListener('blur', this.handleWindowActivity);
    }
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', this.handleWindowActivity);
    }
    this.clearPollTimer();
    if (this.conflictTimer) clearTimeout(this.conflictTimer);
  }

  private restorePersistedJobs(): ManagedJob[] {
    try {
      const parsed: unknown = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? '[]');
      if (!Array.isArray(parsed)) return [];
      return parsed.filter(persistedJob).map(({ jobId, jobType }) => ({
        jobId,
        jobType,
        status: 'UNKNOWN',
        progressPct: null,
        stage: null,
        message: '正在恢复作业状态…',
        errorMessage: null,
        result: null,
        cancelling: false,
      }));
    } catch {
      return [];
    }
  }

  private persistInFlightJobs(): void {
    const active = this.snapshot.jobs
      .filter((job) => !terminal(job.status))
      .map(({ jobId, jobType }) => ({ jobId, jobType }));
    try {
      sessionStorage.setItem(STORAGE_KEY, JSON.stringify(active));
    } catch {
      // Keep the in-memory job store usable if the desktop session storage is unavailable.
    }
  }

  private setEngine(engine: EngineLifecycleState): void {
    const wasReady = this.snapshot.engine.status === 'READY';
    this.snapshot = { ...this.snapshot, engine };
    if (engine.status !== 'READY') {
      this.clearPollTimer();
      if (this.conflictTimer) clearTimeout(this.conflictTimer);
      this.conflictTimer = null;
      void queryClient.cancelQueries();
    } else if (!wasReady || this.snapshot.jobs.some((job) => !terminal(job.status))) {
      void this.pollOnce();
    }
    if (engine.status === 'READY' && this.syncConflictBlocked) void this.checkSyncConflict();
    this.publish();
  }

  private readonly handleWindowActivity = (): void => {
    if (typeof document === 'undefined') return;
    const active = document.visibilityState === 'visible' && document.hasFocus();
    if (active === this.snapshot.windowActive) return;
    this.snapshot = { ...this.snapshot, windowActive: active };
    this.publish();
    void this.pollOnce();
  };

  private async pollOnce(): Promise<void> {
    this.clearPollTimer();
    if (this.disposed || this.snapshot.engine.status !== 'READY') return;
    if (this.polling) {
      this.repollRequested = true;
      return;
    }
    const api = desktopApi();
    if (!api) return;
    const activeJobs = this.snapshot.jobs.filter((job) => !terminal(job.status));
    if (activeJobs.length === 0) return;
    this.polling = true;
    try {
      await Promise.all(activeJobs.map(async (job) => {
        try {
          const response = await queryClient.fetchQuery({
            queryKey: ['job', job.jobId],
            queryFn: () => requireApiData(api.getJob(job.jobId)),
            staleTime: 0,
            retry: false,
          });
          this.applyJobResponse(response);
        } catch (error) {
          // An engine lifecycle event will stop polling while unavailable.
          if (error instanceof ApiRequestError && error.apiError.code === 'RESOURCE_NOT_FOUND') {
            if (this.snapshot.jobs.some((item) => item.jobId === job.jobId && terminal(item.status))) return;
            this.updateJob({
              ...job,
              status: 'FAILED',
              cancelling: false,
              errorMessage: '本地引擎未找到该作业，已停止状态恢复。',
            });
            this.setNotice({
              code: 'RESOURCE_NOT_FOUND',
              message: '有一项此前保存的作业无法从本地引擎恢复，已停止对该作业轮询。',
              details: null,
            });
          }
          // Timeout and transient connection errors leave the job in flight; the next poll reconciles its state.
        }
      }));
    } finally {
      this.polling = false;
    }
    if (this.repollRequested) {
      this.repollRequested = false;
      void this.pollOnce();
      return;
    }
    this.scheduleNextPoll();
    void this.checkSyncConflict();
  }

  private applyJobResponse(job: JobResponse): void {
    const previous = this.snapshot.jobs.find((item) => item.jobId === job.id);
    // Poll and cancellation replies may arrive out of order. A terminal job
    // must neither return to the in-flight list nor invalidate caches twice.
    if (previous && terminal(previous.status)) return;
    this.updateJob(viewJob(job, previous?.cancelling ?? false));
    if (job.status === 'FAILED') {
      this.setNotice({
        code: 'INTERNAL_ERROR',
        message: job.job_type === 'BACKTEST'
          && job.error_message === 'No daily bars in the requested backtest period. Sync data or adjust the dates.'
          ? '指定回测区间内没有本地日线行情，请先同步数据或调整日期。'
          : job.error_message || '后台作业失败，请查看引擎工作区日志。',
        details: null,
      });
    }
    if (job.job_type === 'SYNC' && terminal(job.status)) {
      const invalidations = [
        queryClient.invalidateQueries({ queryKey: ['data-sync-runs'] }),
        queryClient.invalidateQueries({ queryKey: ['data-sync-run'] }),
        queryClient.invalidateQueries({ queryKey: ['system-status'] }),
      ];
      if (job.status === 'SUCCEEDED' && !unpublishedSync(job.result)) {
        invalidations.push(
          queryClient.invalidateQueries({ queryKey: ['data-coverage'] }),
          queryClient.invalidateQueries({ queryKey: ['latest-regime'] }),
          // The first directory read may still be building its old pinyin index.
          queryClient.cancelQueries({ queryKey: ['stock-directory'] })
            .then(() => queryClient.invalidateQueries({ queryKey: ['stock-directory'] })),
          queryClient.invalidateQueries({ queryKey: ['stock-bars'] }),
          // Snapshot details include live names and daily quotes.
          queryClient.invalidateQueries({ queryKey: ['screening-snapshot'] }),
          queryClient.invalidateQueries({ queryKey: ['stock-attribution'] }),
        );
      }
      void Promise.all(invalidations);
    }
    if (job.job_type === 'BACKTEST' && job.status === 'SUCCEEDED') {
      void queryClient.invalidateQueries({ queryKey: ['backtests'] });
    }
  }

  private updateJob(next: ManagedJob): void {
    // A poll changes progress, never the physical order of cancellation targets.
    const jobs = this.snapshot.jobs.slice();
    const index = jobs.findIndex((item) => item.jobId === next.jobId);
    if (index === -1) jobs.push(next);
    else jobs[index] = next;
    const active = jobs.filter((item) => !terminal(item.status));
    const finished = jobs.filter((item) => terminal(item.status)).slice(-50);
    const bounded = [...active, ...finished];
    this.snapshot = {
      ...this.snapshot,
      jobs: bounded,
      syncBlocked: this.syncConflictBlocked || this.hasActiveSync(bounded),
      syncIssue: next.jobType !== 'SYNC' ? this.snapshot.syncIssue
        : next.status === 'SUCCEEDED' ? syncIssueMessage(next.result) : null,
    };
    this.persistInFlightJobs();
    this.publish();
  }

  private scheduleNextPoll(): void {
    this.clearPollTimer();
    if (this.disposed) return;
    const activeJobs = this.snapshot.jobs.filter((job) => !terminal(job.status));
    if (activeJobs.length === 0 || this.snapshot.engine.status !== 'READY') return;
    const hasBacktest = activeJobs.some((job) => job.jobType === 'BACKTEST');
    const interval = this.pollInterval(hasBacktest ? 500 : 1_000);
    this.pollTimer = setTimeout(() => void this.pollOnce(), interval);
  }

  private async checkSyncConflict(): Promise<void> {
    if (this.disposed || !this.syncConflictBlocked || this.snapshot.engine.status !== 'READY') return;
    const api = desktopApi();
    if (!api) return;
    try {
      const status = await requireApiData(api.getSystemStatus());
      if (this.disposed || !this.syncConflictBlocked || this.snapshot.engine.status !== 'READY') return;
      if (status.active_jobs_count === 0) {
        this.syncConflictBlocked = false;
        this.snapshot = {
          ...this.snapshot,
          syncBlocked: this.hasActiveSync(this.snapshot.jobs),
        };
        this.publish();
        if (this.conflictTimer) clearTimeout(this.conflictTimer);
        this.conflictTimer = null;
        return;
      }
    } catch {
      // Do not reopen submission while the authoritative active-job count is unavailable.
    }
    if (this.disposed || !this.syncConflictBlocked || this.snapshot.engine.status !== 'READY') return;
    if (this.conflictTimer) clearTimeout(this.conflictTimer);
    this.conflictTimer = setTimeout(
      () => void this.checkSyncConflict(),
      this.pollInterval(3_000),
    );
  }

  private clearPollTimer(): void {
    if (this.pollTimer) clearTimeout(this.pollTimer);
    this.pollTimer = null;
  }

  private hasActiveSync(jobs: ManagedJob[]): boolean {
    return jobs.some((job) => job.jobType === 'SYNC' && !terminal(job.status));
  }

  private publish(): void {
    for (const listener of this.listeners) listener();
  }
}

export const jobStore = new GlobalJobStore();

export function useJobStore(): JobStoreSnapshot {
  return useSyncExternalStore(jobStore.subscribe, jobStore.getSnapshot, jobStore.getSnapshot);
}

if (import.meta.hot) import.meta.hot.dispose(() => jobStore.dispose());
