import type { ApiError, ApiMethods, ApiResult, WorkspaceBackupPreview } from '../src/shared/ipc-contract';
import type { WorkspacePicker } from './workspace-picker';
import { EngineManager } from './engine-manager';
import { PortableWorkspaceError } from './portable';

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

const invalidArgumentError: ApiError = {
  code: 'INVALID_ARGUMENT',
  message: '请求参数无效。',
  details: null,
};

const strategyIdPattern = /^[a-z][a-z0-9_]{2,47}$/;
const tsCodePattern = /^[0-9]{6}\.(SH|SZ|BJ)$/;
const maxYamlBytes = 256 * 1024;

function queryString(query?: object): string {
  if (!query) return '';
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue;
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

function invalidArgument(): ApiResult<never> {
  return { error: { ...invalidArgumentError } };
}

function isTimeoutError(error: unknown): boolean {
  if (!error || typeof error !== 'object' || !('name' in error)) return false;
  return error.name === 'TimeoutError' || error.name === 'AbortError';
}

function isPositiveInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 1;
}

function isIsoDay(value: unknown): value is string {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value);
}

function isRunId(value: unknown): value is string {
  return typeof value === 'string' && /^[a-zA-Z0-9_-]{1,128}$/.test(value);
}

function isRecordRevision(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
}

function isStrategyId(value: unknown): value is string {
  return typeof value === 'string' && value !== 'validate' && strategyIdPattern.test(value);
}

function isTsCode(value: unknown): value is string {
  return typeof value === 'string' && tsCodePattern.test(value);
}

function hasYamlSize(body: unknown): boolean {
  if (!body || typeof body !== 'object' || !('yaml_content' in body)) return true;
  const yamlContent = body.yaml_content;
  return typeof yamlContent !== 'string' || new TextEncoder().encode(yamlContent).byteLength <= maxYamlBytes;
}

function hasSafeStrategyId(body: unknown): boolean {
  if (!body || typeof body !== 'object') return true;
  if ('id' in body && typeof body.id === 'string' && !isStrategyId(body.id)) return false;
  if (
    'parsed_config' in body
    && body.parsed_config
    && typeof body.parsed_config === 'object'
    && 'id' in body.parsed_config
    && typeof body.parsed_config.id === 'string'
    && !isStrategyId(body.parsed_config.id)
  ) return false;
  return true;
}

function safeStrategyBody(body: unknown): boolean {
  return hasYamlSize(body) && hasSafeStrategyId(body);
}

function queryHasSafeAttributionParams(query?: object): boolean {
  if (!query) return true;
  if ('strategy_id' in query) {
    const strategyId = (query as { strategy_id?: unknown }).strategy_id;
    if (strategyId != null && !isStrategyId(strategyId)) return false;
  }
  if ('snapshot_id' in query) {
    const snapshotId = (query as { snapshot_id?: unknown }).snapshot_id;
    if (snapshotId != null && !isPositiveInteger(snapshotId)) return false;
  }
  return true;
}

async function apiRequest<T>(
  engine: EngineManager,
  fetcher: Fetcher,
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE',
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
  picker?: WorkspacePicker,
): ApiMethods {
  const workspace = '/api/v1/workspace';
  const timeout = 15 * 60_000;
  const validToken = (token: string) => typeof token === 'string' && /^[a-f0-9]{64}$/.test(token);
  let selected: { file: string; token: string } | null = null;
  let pending = false;
  async function withPicker<T>(
    action: Parameters<WorkspacePicker>[0],
    request: (picked: string) => Promise<ApiResult<T>>,
  ): Promise<ApiResult<T | null>> {
    if (!picker || pending) return invalidArgument();
    pending = true;
    if (action !== 'restore') selected = null;
    try {
      const picked = await picker(action);
      if (picked === null) return { data: null };
      return await request(picked);
    } catch (error) {
      if (error instanceof PortableWorkspaceError) {
        return {
          error: { code: 'INVALID_ARGUMENT', message: '请选择安装目录以外的位置。', details: null },
        };
      }
      return apiError();
    } finally {
      pending = false;
    }
  }
  return {
    listMarketVersions: () => apiRequest(engine, fetcher, 'GET', workspace + '/versions', undefined, 120_000),
    cleanupMarketVersions: (token) => validToken(token)
      ? apiRequest(engine, fetcher, 'POST', workspace + '/versions/cleanup', { preview_token: token }, timeout)
      : Promise.resolve(invalidArgument()),
    exportWorkspaceBackup: () => withPicker<WorkspaceBackupPreview>('export', (file) =>
      apiRequest(engine, fetcher, 'POST', workspace + '/backup/export', { file }, timeout)),
    previewWorkspaceBackup: () => withPicker<WorkspaceBackupPreview>('preview', async (file) => {
      const result = await apiRequest<WorkspaceBackupPreview>(
        engine, fetcher, 'POST', workspace + '/backup/preview', { file }, timeout,
      );
      if ('data' in result && validToken(result.data.preview_token)) selected = { file, token: result.data.preview_token };
      return result;
    }),
    restoreWorkspaceBackup: (token) => {
      if (!validToken(token) || !selected || selected.token !== token) return Promise.resolve(invalidArgument());
      const file = selected.file;
      return withPicker<{ folder_name: string }>('restore', async (parent) => {
        const result = await apiRequest<{ folder_name: string }>(
          engine, fetcher, 'POST', workspace + '/backup/restore', { file, parent, preview_token: token }, timeout,
        );
        if ('data' in result) selected = null;
        return result;
      });
    },
    getSystemHealth: () => apiRequest(engine, fetcher, 'GET', '/api/v1/system/health'),
    getSystemStatus: () => apiRequest(engine, fetcher, 'GET', '/api/v1/system/status'),
    getJob: (jobId) => isRunId(jobId)
      ? apiRequest(engine, fetcher, 'GET', `/api/v1/jobs/${encodeURIComponent(jobId)}`)
      : Promise.resolve(invalidArgument()),
    cancelJob: (jobId) => isRunId(jobId)
      ? apiRequest(engine, fetcher, 'POST', `/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`)
      : Promise.resolve(invalidArgument()),
    getDataCoverage: () => apiRequest(engine, fetcher, 'GET', '/api/v1/data/coverage', undefined, 60_000),
    startDataSync: (body) => apiRequest(engine, fetcher, 'POST', '/api/v1/data/sync', body),
    getLatestRegime: () => apiRequest(engine, fetcher, 'GET', '/api/v1/regime/latest'),
    runScreening: (body) => apiRequest(engine, fetcher, 'POST', '/api/v1/screening/run', body, 60_000),
    listScreeningSnapshots: (query) => apiRequest(engine, fetcher, 'GET', `/api/v1/screening/snapshots${queryString(query)}`),
    getScreeningSnapshot: (snapshotId, query) => {
      if (!isPositiveInteger(snapshotId)) return Promise.resolve(invalidArgument());
      if (query !== undefined && (typeof query !== 'object' || query === null || Array.isArray(query))) {
        return Promise.resolve(invalidArgument());
      }
      const params: Record<string, number> = {};
      if (query?.account_id !== undefined && query.account_id !== null) {
        if (!isPositiveInteger(query.account_id)) return Promise.resolve(invalidArgument());
        params.account_id = query.account_id;
      }
      if (query?.account_capital !== undefined && query.account_capital !== null) {
        if (
          typeof query.account_capital !== 'number'
          || !Number.isFinite(query.account_capital)
          || query.account_capital <= 0
          || query.account_capital > 1e12
        ) {
          return Promise.resolve(invalidArgument());
        }
        params.account_capital = query.account_capital;
      }
      return apiRequest(
        engine,
        fetcher,
        'GET',
        `/api/v1/screening/snapshots/${encodeURIComponent(snapshotId)}${queryString(params)}`,
      );
    },
    listStrategies: (query) => apiRequest(engine, fetcher, 'GET', `/api/v1/strategies${queryString(query)}`),
    deleteBacktest: (id, query) => isRunId(id) && isRecordRevision(query?.expected_revision)
      ? apiRequest(engine, fetcher, 'DELETE', `/api/v1/backtests/${encodeURIComponent(id)}${queryString({
        expected_revision: query.expected_revision,
      })}`, undefined, 60_000)
      : Promise.resolve(invalidArgument()),
    deleteStrategy: (id, query) => isStrategyId(id) && isRecordRevision(query?.expected_revision)
      && typeof query?.expected_content_hash === 'string' && /^[a-f0-9]{64}$/.test(query.expected_content_hash)
      ? apiRequest(engine, fetcher, 'DELETE', `/api/v1/strategies/${encodeURIComponent(id)}${queryString({
        expected_revision: query.expected_revision,
        expected_content_hash: query.expected_content_hash,
      })}`)
      : Promise.resolve(invalidArgument()),
    deleteDataSyncRun: (id, query) => isRunId(id) && isRecordRevision(query?.expected_revision)
      && (query.discard_review === undefined || typeof query.discard_review === 'boolean')
      ? apiRequest(engine, fetcher, 'DELETE', `/api/v1/data/sync-runs/${encodeURIComponent(id)}${queryString({
        expected_revision: query.expected_revision,
        ...(query.discard_review ? { discard_review: true } : {}),
      })}`)
      : Promise.resolve(invalidArgument()),
    setStrategyArchive: (id, body) => isStrategyId(id)
      ? apiRequest(engine, fetcher, 'PUT', `/api/v1/strategies/${encodeURIComponent(id)}/archive`, body)
      : Promise.resolve(invalidArgument()),
    setBacktestArchive: (id, body) => isRunId(id)
      ? apiRequest(engine, fetcher, 'PUT', `/api/v1/backtests/${encodeURIComponent(id)}/archive`, body)
      : Promise.resolve(invalidArgument()),
    startBacktest: (body) => apiRequest(engine, fetcher, 'POST', '/api/v1/backtests', body),
    listBacktests: (query) => apiRequest(engine, fetcher, 'GET', `/api/v1/backtests${queryString(query)}`),
    getBacktestDetail: (runId) => isRunId(runId)
      ? apiRequest(engine, fetcher, 'GET', `/api/v1/backtests/${encodeURIComponent(runId)}`, undefined, 60_000)
      : Promise.resolve(invalidArgument()),
    getBacktestNav: (runId, query) => isRunId(runId)
      ? apiRequest(engine, fetcher, 'GET', `/api/v1/backtests/${encodeURIComponent(runId)}/nav${queryString(query)}`, undefined, 60_000)
      : Promise.resolve(invalidArgument()),
    getBacktestQuantiles: (runId, query) => isRunId(runId)
      ? apiRequest(engine, fetcher, 'GET', `/api/v1/backtests/${encodeURIComponent(runId)}/quantiles${queryString(query)}`)
      : Promise.resolve(invalidArgument()),
    listBacktestTrades: (runId, query) => isRunId(runId)
      ? apiRequest(engine, fetcher, 'GET', `/api/v1/backtests/${encodeURIComponent(runId)}/trades${queryString(query)}`, undefined, 60_000)
      : Promise.resolve(invalidArgument()),
    listDataSyncRuns: (query) => apiRequest(engine, fetcher, 'GET', `/api/v1/data/sync-runs${queryString(query)}`),
    getDataSyncRun: (runId, query) => isRunId(runId)
      ? apiRequest(engine, fetcher, 'GET', `/api/v1/data/sync-runs/${encodeURIComponent(runId)}${queryString(query)}`, undefined, 60_000)
      : Promise.resolve(invalidArgument()),
    listJournalTrades: (query) => {
      if (query !== undefined && (typeof query !== 'object' || query === null || Array.isArray(query))) {
        return Promise.resolve(invalidArgument());
      }
      const params: Record<string, string | number | boolean> = {};
      if (query?.strategy_id !== undefined && query.strategy_id !== null && query.strategy_id !== '') {
        if (!isStrategyId(query.strategy_id)) return Promise.resolve(invalidArgument());
        params.strategy_id = query.strategy_id;
      }
      if (query?.account_id !== undefined && query.account_id !== null) {
        if (!isPositiveInteger(query.account_id)) return Promise.resolve(invalidArgument());
        params.account_id = query.account_id;
      }
      if (query?.ts_code !== undefined && query.ts_code !== null) params.ts_code = query.ts_code;
      if (query?.status !== undefined && query.status !== null) params.status = query.status;
      if (query?.regime !== undefined && query.regime !== null) params.regime = query.regime;
      if (query?.limit !== undefined && query.limit !== null) params.limit = query.limit;
      if (query?.offset !== undefined && query.offset !== null) params.offset = query.offset;
      return apiRequest(engine, fetcher, 'GET', `/api/v1/journal/trades${queryString(params)}`);
    },
    getJournalPerformance: (query) => {
      if (query !== undefined && (typeof query !== 'object' || query === null || Array.isArray(query))) {
        return Promise.resolve(invalidArgument());
      }
      const params: Record<string, string | number | boolean> = {};
      if (query?.strategy_id !== undefined && query.strategy_id !== null && query.strategy_id !== '') {
        if (!isStrategyId(query.strategy_id)) return Promise.resolve(invalidArgument());
        params.strategy_id = query.strategy_id;
      }
      if (query?.account_id !== undefined && query.account_id !== null) {
        if (!isPositiveInteger(query.account_id)) return Promise.resolve(invalidArgument());
        params.account_id = query.account_id;
      }
      if (query?.initial_capital !== undefined && query.initial_capital !== null) {
        if (
          typeof query.initial_capital !== 'number'
          || !Number.isFinite(query.initial_capital)
          || query.initial_capital <= 0
          || query.initial_capital > 1e12
        ) {
          return Promise.resolve(invalidArgument());
        }
        params.initial_capital = query.initial_capital;
      }
      if (query?.benchmark !== undefined && query.benchmark !== null) {
        if (query.benchmark !== '000300.SH' && query.benchmark !== '000985.CSI') {
          return Promise.resolve(invalidArgument());
        }
        params.benchmark = query.benchmark;
      }
      if (query?.include_fees !== undefined && query.include_fees !== null) {
        if (typeof query.include_fees !== 'boolean') {
          return Promise.resolve(invalidArgument());
        }
        params.include_fees = query.include_fees;
      }
      return apiRequest(engine, fetcher, 'GET', `/api/v1/journal/performance${queryString(params)}`, undefined, 60_000);
    },
    createJournalTrade: (body) => apiRequest(engine, fetcher, 'POST', '/api/v1/journal/trades', body),
    batchCreateJournalTrades: (body) => apiRequest(engine, fetcher, 'POST', '/api/v1/journal/trades/batch', body, 60_000),
    updateJournalTrade: (tradeId, body) => isPositiveInteger(tradeId)
      ? apiRequest(engine, fetcher, 'PATCH', `/api/v1/journal/trades/${tradeId}`, body)
      : Promise.resolve(invalidArgument()),
    partialCloseJournalTrade: (tradeId, body) => isPositiveInteger(tradeId)
      ? apiRequest(engine, fetcher, 'POST', `/api/v1/journal/trades/${tradeId}/partial-close`, body)
      : Promise.resolve(invalidArgument()),
    deleteJournalTrade: (tradeId) => isPositiveInteger(tradeId)
      ? apiRequest(engine, fetcher, 'DELETE', `/api/v1/journal/trades/${tradeId}`)
      : Promise.resolve(invalidArgument()),
    listTradingAccounts: () => apiRequest(engine, fetcher, 'GET', '/api/v1/accounts', undefined, 60_000),
    createTradingAccount: (body) => apiRequest(engine, fetcher, 'POST', '/api/v1/accounts', body, 60_000),
    updateTradingAccount: (accountId, body) => isPositiveInteger(accountId)
      ? apiRequest(engine, fetcher, 'PATCH', `/api/v1/accounts/${accountId}`, body, 60_000)
      : Promise.resolve(invalidArgument()),
    deleteTradingAccount: (accountId) => isPositiveInteger(accountId)
      ? apiRequest(engine, fetcher, 'DELETE', `/api/v1/accounts/${accountId}`)
      : Promise.resolve(invalidArgument()),
    listAccountCashFlows: (accountId) => isPositiveInteger(accountId)
      ? apiRequest(engine, fetcher, 'GET', `/api/v1/accounts/${accountId}/cash-flows`)
      : Promise.resolve(invalidArgument()),
    createAccountCashFlow: (accountId, body) => isPositiveInteger(accountId)
      ? apiRequest(engine, fetcher, 'POST', `/api/v1/accounts/${accountId}/cash-flows`, body, 60_000)
      : Promise.resolve(invalidArgument()),
    calibrateTradingAccount: (accountId, body) => isPositiveInteger(accountId)
      ? apiRequest(engine, fetcher, 'POST', `/api/v1/accounts/${accountId}/calibrate`, body, 60_000)
      : Promise.resolve(invalidArgument()),
    deleteAccountCashFlow: (accountId, flowId) => isPositiveInteger(accountId) && isPositiveInteger(flowId)
      ? apiRequest(engine, fetcher, 'DELETE', `/api/v1/accounts/${accountId}/cash-flows/${flowId}`, undefined, 60_000)
      : Promise.resolve(invalidArgument()),
    claimUnassignedTrades: (accountId, body) => isPositiveInteger(accountId)
      ? apiRequest(engine, fetcher, 'POST', `/api/v1/accounts/${accountId}/claim-trades`, body, 60_000)
      : Promise.resolve(invalidArgument()),
    updateScreeningCandidate: (snapshotId, tsCode, body) => isPositiveInteger(snapshotId) && isTsCode(tsCode)
      ? apiRequest(engine, fetcher, 'PATCH', `/api/v1/screening/snapshots/${snapshotId}/candidates/${encodeURIComponent(tsCode)}`, body)
      : Promise.resolve(invalidArgument()),
    listStockDirectory: () => apiRequest(engine, fetcher, 'GET', '/api/v1/stocks/directory'),
    getStockDailyRecords: (tsCode, query) => isTsCode(tsCode)
      && isIsoDay(query?.start) && isIsoDay(query?.end) && query.start <= query.end
      ? apiRequest(engine, fetcher, 'GET', `/api/v1/stocks/${encodeURIComponent(tsCode)}/daily-records${queryString({
        start: query.start, end: query.end,
      })}`, undefined, 60_000)
      : Promise.resolve(invalidArgument()),
    getStockBars: (tsCode, query) => isTsCode(tsCode)
      ? apiRequest(engine, fetcher, 'GET', `/api/v1/stocks/${encodeURIComponent(tsCode)}/bars${queryString(query)}`, undefined, 60_000)
      : Promise.resolve(invalidArgument()),
    getStockAttribution: (tsCode, query) => isTsCode(tsCode) && queryHasSafeAttributionParams(query)
      ? apiRequest(engine, fetcher, 'GET', `/api/v1/stocks/${encodeURIComponent(tsCode)}/attribution${queryString(query)}`, undefined, 60_000)
      : Promise.resolve(invalidArgument()),
    getStrategyDetail: (strategyId) => isStrategyId(strategyId)
      ? apiRequest(engine, fetcher, 'GET', `/api/v1/strategies/${encodeURIComponent(strategyId)}`)
      : Promise.resolve(invalidArgument()),
    validateStrategy: (body) => safeStrategyBody(body)
      ? apiRequest(engine, fetcher, 'POST', '/api/v1/strategies/validate', body)
      : Promise.resolve(invalidArgument()),
    createStrategy: (body) => safeStrategyBody(body)
      ? apiRequest(engine, fetcher, 'POST', '/api/v1/strategies', body)
      : Promise.resolve(invalidArgument()),
    updateStrategy: (strategyId, body) => isStrategyId(strategyId) && safeStrategyBody(body)
      ? apiRequest(engine, fetcher, 'PUT', `/api/v1/strategies/${encodeURIComponent(strategyId)}`, body)
      : Promise.resolve(invalidArgument()),
  };
}
