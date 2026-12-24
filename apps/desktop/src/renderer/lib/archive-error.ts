import type { ApiError } from '../../shared/ipc-contract';
import { ApiRequestError } from './api-client';

const reasons: Record<string, string> = {
  BACKTEST_IN_PROGRESS: '该策略的回测正在运行或排队，请等待完成后再移除。',
  STALE_RECORD: '记录已变更，已请求刷新。请核对最新状态后重试。',
  LEGACY_REFERENCE_UNKNOWN: '有旧回测缺少策略标识，无法确认引用关系。请先核对旧回测记录。',
  STRATEGY_IN_USE: '该策略仍被历史记录引用（包括回收站中的回测或候选快照），请保留归档。',
  STRATEGY_SOURCE_EXISTS: '工作区中仍有该策略的 YAML 源文件。为防止误删，已保留归档和源文件。',
  BUILTIN_STRATEGY_IMMUTABLE: '内置策略受保护，不可删除。',
  ARTIFACT_CONFLICT: '回测文件与记录不匹配。请先核对本地回测产物，系统不会删除不明文件。',
  ARTIFACT_BUSY: '回测文件清理未完成。请关闭占用文件的程序后重试永久删除。',
  ARTIFACT_CLEANUP_PENDING: '永久删除尚未完成，无法恢复。请关闭占用文件的程序后重试永久删除。',
  SYNC_BUSY: '同步任务正在运行或排队，请等待任务结束后再清理记录。',
  SYNC_CHANGED: '同步记录已变更，请核对刷新后的状态再试。',
  SYNC_STATUS: '该同步任务尚不支持删除，请核对任务状态。',
  SYNC_REVIEW_REQUIRED: '该同步记录包含待核验的异常行情项，请确认放弃核验后再删除。',
  SYNC_STAGING: '无法确认暂存目录是否安全，请核对本地文件后再试。',
};

export function archiveError(error: unknown): ApiError {
  if (!(error instanceof ApiRequestError)) {
    return { code: 'API_ERROR', message: '操作未确认，请刷新列表后重试。', details: null };
  }
  const { apiError } = error;
  if (apiError.code === 'RESOURCE_NOT_FOUND') {
    return { ...apiError, message: '记录已不存在，请核对刷新后的列表。' };
  }
  const details = apiError.details;
  if (details && typeof details === 'object' && 'reason' in details && typeof details.reason === 'string') {
    const message = reasons[details.reason];
    if (typeof message === 'string') return { ...apiError, message };
  }
  return apiError;
}
