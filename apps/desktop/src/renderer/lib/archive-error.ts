import type { ApiError } from '../../shared/ipc-contract';
import { ApiRequestError } from './api-client';

export function archiveError(error: unknown): ApiError {
  if (!(error instanceof ApiRequestError)) {
    return { code: 'API_ERROR', message: '操作未确认，请刷新列表后重试。', details: null };
  }
  const { apiError } = error;
  const details = apiError.details;
  if (details && typeof details === 'object' && 'reason' in details) {
    if (details.reason === 'BACKTEST_IN_PROGRESS') {
      return { ...apiError, message: '该策略的回测正在运行或排队，请等待完成后再移除。' };
    }
    if (details.reason === 'STALE_RECORD') {
      return { ...apiError, message: '记录已变更，已请求刷新。请核对最新状态后重试。' };
    }
  }
  return apiError;
}
