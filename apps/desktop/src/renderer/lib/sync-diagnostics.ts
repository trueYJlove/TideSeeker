import type { JobResponse } from '../../shared/ipc-contract';

const ERROR_LABELS = new Map<string, string>([
  ['SYNC_RATE_LIMITED', '数据源触发限流'],
  ['SYNC_DISCONNECTED', '数据源连接中断'],
  ['SYNC_FETCH_FAILED', '分区拉取失败'],
  ['SYNC_PLAN_FAILED', '同步规划失败'],
  ['SYNC_PUBLISH_FAILED', '数据落库校验失败'],
  ['SYNC_REPAIR_UNAVAILABLE', '原同步记录或暂存数据已变化'],
  ['SYNC_REPAIR_EVIDENCE_MISMATCH', '更正证据与原始行情不匹配'],
  ['SYNC_INVALID_PRICE', '行情价格异常'],
  ['SYNC_INVALID_UNITS', '成交量或成交金额单位异常'],
  ['SYNC_ADJUSTMENT_DISCONTINUITY', '复权连续性校验未通过'],
  ['SYNC_CALENDAR_INCOMPLETE', '交易日历不完整'],
  ['SYNC_DISCLOSURE_CONFLICT', '财报披露信息冲突'],
  ['SYNC_FAILED', '同步失败'],
]);

export function formatSyncErrorMessage(value: string | null): string {
  if (!value) return '—';
  const label = ERROR_LABELS.get(value);
  return label ? `${value}（${label}）` : value;
}

// The wrapper completing is not proof the engine published a new snapshot.
export function unpublishedSync(result: JobResponse['result']): boolean {
  return result?.status === 'PARTIAL' || result?.status === 'FAILED'
    || result?.status === 'REVIEW_REQUIRED';
}

export function syncIssueMessage(result: JobResponse['result']): string | null {
  if (!unpublishedSync(result)) return null;
  if (result?.status === 'REVIEW_REQUIRED') return '重试结果已暂存，等待独立数据核验。当前行情未更新。';
  const status = result?.status === 'PARTIAL' ? '同步部分完成' : '同步失败';
  const failures: unknown[] = Array.isArray(result?.failures) ? result.failures : [];
  const first = failures[0];
  // The generic job payload is untyped. Never forward raw provider text to the banner.
  const code = first && typeof first === 'object' && 'message' in first && typeof first.message === 'string'
    ? first.message : '';
  const symbol = first && typeof first === 'object' && 'key' in first && typeof first.key === 'string'
    && /^\d{6}\.(SH|SZ|BJ)$/.test(first.key) ? first.key + ' ' : '';
  const count = failures.length > 1 ? `共 ${failures.length} 项失败，首项：` : '';
  const reason = ERROR_LABELS.get(code) ?? '请展开同步运行历史查看失败原因';
  const action = code === 'SYNC_DISCONNECTED' || code === 'SYNC_RATE_LIMITED'
    ? '请稍后在同步运行历史中点击“继续同步”。'
    : code === 'SYNC_ADJUSTMENT_DISCONTINUITY' || code === 'SYNC_INVALID_PRICE' || code === 'SYNC_INVALID_UNITS'
      ? '请在同步运行历史中核对失败项；有已核实的更正记录时可定向修复。'
      : '';
  return `${status}，本次未更新本地行情。${count}${symbol}${reason}。${action}`;
}
