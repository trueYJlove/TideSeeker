import type { ApiError, ApiResult } from '../../shared/ipc-contract';

export class ApiRequestError extends Error {
  public constructor(public readonly apiError: ApiError) {
    super(apiError.message);
    this.name = 'ApiRequestError';
  }
}

export async function requireApiData<T>(result: ApiResult<T> | Promise<ApiResult<T>>): Promise<T> {
  const resolved = await result;
  if ('error' in resolved) throw new ApiRequestError(resolved.error);
  return resolved.data;
}

// A batch may advance only on an explicit acknowledgement for the requested row.
export async function requireDeletion<T extends { id: string | number; deleted: boolean }>(
  id: T['id'], result: Promise<ApiResult<T>>,
): Promise<T> {
  const response = await requireApiData(result);
  if (response?.deleted !== true || response.id !== id) {
    throw new ApiRequestError({ code: 'API_ERROR', message: '未能确认删除结果，请刷新列表核对。', details: null });
  }
  return response;
}
