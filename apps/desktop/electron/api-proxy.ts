import type { ApiError, ApiMethods, ApiResult } from '../src/shared/ipc-contract';
import { EngineManager } from './engine-manager';

type Fetcher = (input: string, init?: RequestInit) => Promise<Response>;

const engineUnavailableError: ApiError = {
  code: 'ENGINE_UNAVAILABLE',
  message: '本地引擎当前不可用，请检查状态后重试。',
  details: null,
};

const engineTimeoutError: ApiError = {
  code: 'ENGINE_TIMEOUT',
  message: '本地引擎请求超时，请稍后重试。',
  details: null,
};

const apiResponseError: ApiError = {
  code: 'API_ERROR',
  message: '本地引擎返回了无法识别的响应。',
  details: null,
};

function queryString(query?: object): string {
  if (!query) return '';
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null) continue;
    params.set(key, String(value));
  }
  const serialized = params.toString();
  return serialized ? `?${serialized}` : '';
}

function unavailable(): ApiResult<never> {
  return { error: { ...engineUnavailableError } };
}

function timeout(): ApiResult<never> {
  return { error: { ...engineTimeoutError } };
}

function apiError(): ApiResult<never> {
  return { error: { ...apiResponseError } };
}

function isTimeoutError(error: unknown): boolean {
  if (!error || typeof error !== 'object' || !('name' in error)) return false;
  return error.name === 'TimeoutError' || error.name === 'AbortError';
}

async function apiRequest<T>(
  engine: EngineManager,
  fetcher: Fetcher,
  method: 'GET' | 'POST',
  path: string,
  body?: unknown,
  timeoutMs = 15_000,
): Promise<ApiResult<T>> {
  const connection = engine.getConnection();
  if (!connection) return unavailable();
  const headers: Record<string, string> = {
    Host: `${connection.host}:${connection.port}`,
    'X-Session-Token': connection.sessionToken,
  };
  const init: RequestInit = {
    method,
    headers,
    redirect: 'error',
    signal: AbortSignal.timeout(timeoutMs),
  };
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  try {
    const response = await fetcher(`http://${connection.host}:${connection.port}${path}`, init);
    const bodyText = await response.text();
    let payload: unknown;
    try {
      payload = JSON.parse(bodyText) as unknown;
    } catch {
      return apiError();
    }
    if (response.ok) return { data: payload as T };
    if (payload && typeof payload === 'object' && 'error' in payload) {
      return payload as ApiResult<T>;
    }
    return apiError();
  } catch (error) {
    if (isTimeoutError(error)) return timeout();
    return unavailable();
  }
}

export function createApiProxy(
  engine: EngineManager,
  fetcher: Fetcher = globalThis.fetch.bind(globalThis),
): ApiMethods {
  return {
    getSystemHealth: () => apiRequest(engine, fetcher, 'GET', '/api/v1/system/health'),
    getSystemStatus: () => apiRequest(engine, fetcher, 'GET', '/api/v1/system/status'),
    getJob: (jobId) => apiRequest(engine, fetcher, 'GET', `/api/v1/jobs/${encodeURIComponent(jobId)}`),
    cancelJob: (jobId) => apiRequest(engine, fetcher, 'POST', `/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`),
    getDataCoverage: () => apiRequest(engine, fetcher, 'GET', '/api/v1/data/coverage', undefined, 60_000),
    startDataSync: (body) => apiRequest(engine, fetcher, 'POST', '/api/v1/data/sync', body),
    getLatestRegime: () => apiRequest(engine, fetcher, 'GET', '/api/v1/regime/latest'),
    runScreening: (body) => apiRequest(engine, fetcher, 'POST', '/api/v1/screening/run', body, 60_000),
    listScreeningSnapshots: (query) => apiRequest(engine, fetcher, 'GET', `/api/v1/screening/snapshots${queryString(query)}`),
    getScreeningSnapshot: (snapshotId) => apiRequest(engine, fetcher, 'GET', `/api/v1/screening/snapshots/${encodeURIComponent(snapshotId)}`),
    listStrategies: () => apiRequest(engine, fetcher, 'GET', '/api/v1/strategies'),
    startBacktest: (body) => apiRequest(engine, fetcher, 'POST', '/api/v1/backtests', body),
    listBacktests: (query) => apiRequest(engine, fetcher, 'GET', `/api/v1/backtests${queryString(query)}`),
    getBacktestDetail: (runId) => apiRequest(engine, fetcher, 'GET', `/api/v1/backtests/${encodeURIComponent(runId)}`, undefined, 60_000),
    getBacktestNav: (runId, query) => apiRequest(engine, fetcher, 'GET', `/api/v1/backtests/${encodeURIComponent(runId)}/nav${queryString(query)}`, undefined, 60_000),
    getBacktestQuantiles: (runId, query) => apiRequest(engine, fetcher, 'GET', `/api/v1/backtests/${encodeURIComponent(runId)}/quantiles${queryString(query)}`),
    listBacktestTrades: (runId, query) => apiRequest(engine, fetcher, 'GET', `/api/v1/backtests/${encodeURIComponent(runId)}/trades${queryString(query)}`, undefined, 60_000),
  };
}
