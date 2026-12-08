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
