import type { components, paths } from './api-types';

type Operation<Path extends keyof paths, Method extends keyof paths[Path]> = NonNullable<paths[Path][Method]>;
type JsonResponse<Op, Code extends number> = Op extends { responses: infer Responses }
  ? Code extends keyof Responses
    ? Responses[Code] extends { content: { 'application/json': infer Body } } ? Body : never
    : never
  : never;
type StockDailyRecords = Operation<'/api/v1/stocks/{ts_code}/daily-records', 'get'>;
type DeleteBacktest = Operation<'/api/v1/backtests/{run_id}', 'delete'>;
type DeleteStrategy = Operation<'/api/v1/strategies/{strategy_id}', 'delete'>;
type DeleteDataSyncRun = Operation<'/api/v1/data/sync-runs/{run_id}', 'delete'>;
type SuccessResponse<Op> = JsonResponse<Op, 200> | JsonResponse<Op, 201> | JsonResponse<Op, 202>;
type QueryParams<Op> = Op extends { parameters: { query?: infer Query } }
  ? NonNullable<Query>
  : Record<string, never>;
type PathParams<Op> = Op extends { parameters: { path: infer Params } } ? Params : never;
type JsonRequest<Op> = Op extends { requestBody: { content: { 'application/json': infer Body } } }
  ? Body
  : never;

export type HealthResponse = SuccessResponse<Operation<'/api/v1/system/health', 'get'>>;
export type SystemStatusResponse = SuccessResponse<Operation<'/api/v1/system/status', 'get'>>;
export type JobResponse = SuccessResponse<Operation<'/api/v1/jobs/{job_id}', 'get'>>;
export type DataCoverageResponse = SuccessResponse<Operation<'/api/v1/data/coverage', 'get'>>;
export type RegimeResponse = SuccessResponse<Operation<'/api/v1/regime/latest', 'get'>>;
export type ApiError = components['schemas']['ErrorResponse']['error'] | {
  code: 'ENGINE_UNAVAILABLE' | 'ENGINE_TIMEOUT' | 'API_ERROR';
  message: string;
  details: unknown | null;
};

/** Success payloads remain identical to the API body; failures retain their exact error envelope. */
export type ApiResult<T> = { data: T } | { error: ApiError };

export type WorkspaceBackupPreview = components['schemas']['WorkspaceBackupPreview'];
export type MarketVersions = components['schemas']['MarketVersions'];
export type MarketVersion = components['schemas']['MarketVersion'];
export type MarketCleanup = components['schemas']['MarketCleanup'];

export interface ApiMethods {
  exportWorkspaceBackup(): Promise<ApiResult<WorkspaceBackupPreview | null>>;
  previewWorkspaceBackup(): Promise<ApiResult<WorkspaceBackupPreview | null>>;
  restoreWorkspaceBackup(previewToken: string): Promise<ApiResult<components['schemas']['WorkspaceRestored'] | null>>;
  listMarketVersions(): Promise<ApiResult<MarketVersions>>;
  cleanupMarketVersions(previewToken: string): Promise<ApiResult<MarketCleanup>>;
  getSystemHealth(): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/system/health', 'get'>>>>;
  getSystemStatus(): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/system/status', 'get'>>>>;
  getJob(jobId: PathParams<Operation<'/api/v1/jobs/{job_id}', 'get'>>['job_id']): Promise<ApiResult<JobResponse>>;
  cancelJob(jobId: PathParams<Operation<'/api/v1/jobs/{job_id}/cancel', 'post'>>['job_id']): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/jobs/{job_id}/cancel', 'post'>>>>;
  getDataCoverage(): Promise<ApiResult<DataCoverageResponse>>;
  startDataSync(body: JsonRequest<Operation<'/api/v1/data/sync', 'post'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/data/sync', 'post'>>>>;
  getLatestRegime(): Promise<ApiResult<RegimeResponse>>;
  runScreening(body: JsonRequest<Operation<'/api/v1/screening/run', 'post'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/screening/run', 'post'>>>>;
  listScreeningSnapshots(query?: QueryParams<Operation<'/api/v1/screening/snapshots', 'get'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/screening/snapshots', 'get'>>>>;
  getScreeningSnapshot(
    snapshotId: PathParams<Operation<'/api/v1/screening/snapshots/{snapshot_id}', 'get'>>['snapshot_id'],
    query?: QueryParams<Operation<'/api/v1/screening/snapshots/{snapshot_id}', 'get'>>,
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/screening/snapshots/{snapshot_id}', 'get'>>>>;
  deleteBacktest(runId: string, query: QueryParams<DeleteBacktest>): Promise<ApiResult<SuccessResponse<DeleteBacktest>>>;
  deleteStrategy(strategyId: string, query: QueryParams<DeleteStrategy>): Promise<ApiResult<SuccessResponse<DeleteStrategy>>>;
  deleteDataSyncRun(runId: string, query: QueryParams<DeleteDataSyncRun>): Promise<ApiResult<SuccessResponse<DeleteDataSyncRun>>>;
  setBacktestArchive(
    runId: string, body: JsonRequest<Operation<'/api/v1/backtests/{run_id}/archive', 'put'>>,
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/backtests/{run_id}/archive', 'put'>>>>;
  setStrategyArchive(
    strategyId: string, body: JsonRequest<Operation<'/api/v1/strategies/{strategy_id}/archive', 'put'>>,
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/strategies/{strategy_id}/archive', 'put'>>>>;
  listStrategies(query?: QueryParams<Operation<'/api/v1/strategies', 'get'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/strategies', 'get'>>>>;
  startBacktest(body: JsonRequest<Operation<'/api/v1/backtests', 'post'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/backtests', 'post'>>>>;
  listBacktests(query?: QueryParams<Operation<'/api/v1/backtests', 'get'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/backtests', 'get'>>>>;
  getBacktestDetail(runId: PathParams<Operation<'/api/v1/backtests/{run_id}', 'get'>>['run_id']): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/backtests/{run_id}', 'get'>>>>;
  getBacktestNav(
    runId: PathParams<Operation<'/api/v1/backtests/{run_id}/nav', 'get'>>['run_id'],
    query?: QueryParams<Operation<'/api/v1/backtests/{run_id}/nav', 'get'>>,
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/backtests/{run_id}/nav', 'get'>>>>;
  getBacktestQuantiles(
    runId: PathParams<Operation<'/api/v1/backtests/{run_id}/quantiles', 'get'>>['run_id'],
    query?: QueryParams<Operation<'/api/v1/backtests/{run_id}/quantiles', 'get'>>,
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/backtests/{run_id}/quantiles', 'get'>>>>;
  listBacktestTrades(
    runId: PathParams<Operation<'/api/v1/backtests/{run_id}/trades', 'get'>>['run_id'],
    query?: QueryParams<Operation<'/api/v1/backtests/{run_id}/trades', 'get'>>,
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/backtests/{run_id}/trades', 'get'>>>>;
  listDataSyncRuns(query?: QueryParams<Operation<'/api/v1/data/sync-runs', 'get'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/data/sync-runs', 'get'>>>>;
  getDataSyncRun(runId: PathParams<Operation<'/api/v1/data/sync-runs/{run_id}', 'get'>>['run_id'], query?: QueryParams<Operation<'/api/v1/data/sync-runs/{run_id}', 'get'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/data/sync-runs/{run_id}', 'get'>>>>;
  listJournalTrades(query?: QueryParams<Operation<'/api/v1/journal/trades', 'get'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/journal/trades', 'get'>>>>;
  getJournalPerformance(query?: QueryParams<Operation<'/api/v1/journal/performance', 'get'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/journal/performance', 'get'>>>>;
  createJournalTrade(body: JsonRequest<Operation<'/api/v1/journal/trades', 'post'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/journal/trades', 'post'>>>>;
  batchCreateJournalTrades(body: JsonRequest<Operation<'/api/v1/journal/trades/batch', 'post'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/journal/trades/batch', 'post'>>>>;
  updateJournalTrade(tradeId: PathParams<Operation<'/api/v1/journal/trades/{trade_id}', 'patch'>>['trade_id'], body: JsonRequest<Operation<'/api/v1/journal/trades/{trade_id}', 'patch'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/journal/trades/{trade_id}', 'patch'>>>>;
  partialCloseJournalTrade(
    tradeId: PathParams<Operation<'/api/v1/journal/trades/{trade_id}/partial-close', 'post'>>['trade_id'],
    body: JsonRequest<Operation<'/api/v1/journal/trades/{trade_id}/partial-close', 'post'>>,
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/journal/trades/{trade_id}/partial-close', 'post'>>>>;
  deleteJournalTrade(tradeId: PathParams<Operation<'/api/v1/journal/trades/{trade_id}', 'delete'>>['trade_id']): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/journal/trades/{trade_id}', 'delete'>>>>;
  listTradingAccounts(): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/accounts', 'get'>>>>;
  createTradingAccount(body: JsonRequest<Operation<'/api/v1/accounts', 'post'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/accounts', 'post'>>>>;
  updateTradingAccount(
    accountId: PathParams<Operation<'/api/v1/accounts/{account_id}', 'patch'>>['account_id'],
    body: JsonRequest<Operation<'/api/v1/accounts/{account_id}', 'patch'>>,
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/accounts/{account_id}', 'patch'>>>>;
  deleteTradingAccount(accountId: PathParams<Operation<'/api/v1/accounts/{account_id}', 'delete'>>['account_id']): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/accounts/{account_id}', 'delete'>>>>;
  listAccountCashFlows(accountId: PathParams<Operation<'/api/v1/accounts/{account_id}/cash-flows', 'get'>>['account_id']): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/accounts/{account_id}/cash-flows', 'get'>>>>;
  createAccountCashFlow(
    accountId: PathParams<Operation<'/api/v1/accounts/{account_id}/cash-flows', 'post'>>['account_id'],
    body: JsonRequest<Operation<'/api/v1/accounts/{account_id}/cash-flows', 'post'>>,
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/accounts/{account_id}/cash-flows', 'post'>>>>;
  calibrateTradingAccount(
    accountId: PathParams<Operation<'/api/v1/accounts/{account_id}/calibrate', 'post'>>['account_id'],
    body: JsonRequest<Operation<'/api/v1/accounts/{account_id}/calibrate', 'post'>>,
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/accounts/{account_id}/calibrate', 'post'>>>>;
  deleteAccountCashFlow(
    accountId: PathParams<Operation<'/api/v1/accounts/{account_id}/cash-flows/{flow_id}', 'delete'>>['account_id'],
    flowId: PathParams<Operation<'/api/v1/accounts/{account_id}/cash-flows/{flow_id}', 'delete'>>['flow_id'],
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/accounts/{account_id}/cash-flows/{flow_id}', 'delete'>>>>;
  claimUnassignedTrades(
    accountId: PathParams<Operation<'/api/v1/accounts/{account_id}/claim-trades', 'post'>>['account_id'],
    body: JsonRequest<Operation<'/api/v1/accounts/{account_id}/claim-trades', 'post'>>,
  ): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/accounts/{account_id}/claim-trades', 'post'>>>>;
  updateScreeningCandidate(snapshotId: PathParams<Operation<'/api/v1/screening/snapshots/{snapshot_id}/candidates/{ts_code}', 'patch'>>['snapshot_id'], tsCode: PathParams<Operation<'/api/v1/screening/snapshots/{snapshot_id}/candidates/{ts_code}', 'patch'>>['ts_code'], body: JsonRequest<Operation<'/api/v1/screening/snapshots/{snapshot_id}/candidates/{ts_code}', 'patch'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/screening/snapshots/{snapshot_id}/candidates/{ts_code}', 'patch'>>>>;
  listStockDirectory(): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/stocks/directory', 'get'>>>>;
  getStockDailyRecords(
    tsCode: PathParams<StockDailyRecords>['ts_code'], query: QueryParams<StockDailyRecords>,
  ): Promise<ApiResult<SuccessResponse<StockDailyRecords>>>;
  getStockBars(tsCode: PathParams<Operation<'/api/v1/stocks/{ts_code}/bars', 'get'>>['ts_code'], query?: QueryParams<Operation<'/api/v1/stocks/{ts_code}/bars', 'get'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/stocks/{ts_code}/bars', 'get'>>>>;
  getStockAttribution(tsCode: PathParams<Operation<'/api/v1/stocks/{ts_code}/attribution', 'get'>>['ts_code'], query?: QueryParams<Operation<'/api/v1/stocks/{ts_code}/attribution', 'get'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/stocks/{ts_code}/attribution', 'get'>>>>;
  getStrategyDetail(strategyId: PathParams<Operation<'/api/v1/strategies/{strategy_id}', 'get'>>['strategy_id']): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/strategies/{strategy_id}', 'get'>>>>;
  validateStrategy(body: JsonRequest<Operation<'/api/v1/strategies/validate', 'post'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/strategies/validate', 'post'>>>>;
  createStrategy(body: JsonRequest<Operation<'/api/v1/strategies', 'post'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/strategies', 'post'>>>>;
  updateStrategy(strategyId: PathParams<Operation<'/api/v1/strategies/{strategy_id}', 'put'>>['strategy_id'], body: JsonRequest<Operation<'/api/v1/strategies/{strategy_id}', 'put'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/strategies/{strategy_id}', 'put'>>>>;
}

export interface DesktopBridge {
  api: ApiMethods;
  engine: {
    getLifecycleState(): Promise<EngineLifecycleState>;
    restart(): Promise<EngineLifecycleState>;
    onLifecycleChange(callback: (state: EngineLifecycleState) => void): () => void;
  };
  window?: {
    platform: string;
    setTheme(theme: 'light' | 'dark'): Promise<{ status: string }>;
  };
}

export interface EngineLifecycleState {
  status: 'STARTING' | 'READY' | 'FAILED' | 'STOPPING' | 'STOPPED';
  message: string | null;
}

declare global {
  interface Window {
    tideseeker: DesktopBridge;
  }
}
