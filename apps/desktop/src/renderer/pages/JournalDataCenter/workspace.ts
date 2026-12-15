import type { ApiError } from '../../../shared/ipc-contract';
import { formatDateRange, formatNullableNumber } from '../../../shared/formatters';
import { ApiRequestError } from '../../lib/api-client';
import { terminal, type JobStoreSnapshot } from '../../lib/job-store';

export function workspaceBlocker({ engine, syncBlocked, jobs }: JobStoreSnapshot): string {
  if (engine.status !== 'READY') return '本地引擎未就绪，请稍后再试。';
  if (syncBlocked || jobs.some((job) => !terminal(job.status))) return '请等待同步和回测任务结束后再操作。';
  return '';
}

export function workspaceError(error: unknown, fallback: string): ApiError {
  return error instanceof ApiRequestError ? error.apiError : { code: 'API_ERROR', message: fallback, details: null };
}

export function marketRange(data: { start_date: string | null; end_date: string | null }): string {
  return formatDateRange({ start: data.start_date, end: data.end_date });
}

const localTime = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'medium' });

export function modifiedTime(value: string): string {
  const time = Date.parse(value);
  return Number.isFinite(time) ? localTime.format(time) : '时间未知';
}

export function formatBytes(bytes: number): string {
  if (!Number.isSafeInteger(bytes) || bytes < 0) return '大小未知';
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
  let unit = 0;
  while (bytes >= 1024 && unit < units.length - 1) {
    unit += 1;
    bytes /= 1024;
  }
  return `${formatNullableNumber(bytes)} ${units[unit]}`;
}
