import type { components, paths } from './api-types';

type Operation<Path extends keyof paths, Method extends keyof paths[Path]> = NonNullable<paths[Path][Method]>;
type JsonResponse<Op, Code extends number> = Op extends { responses: infer Responses }
  ? Code extends keyof Responses
    ? Responses[Code] extends { content: { 'application/json': infer Body } } ? Body : never
    : never
  : never;
type SuccessResponse<Op> = JsonResponse<Op, 200> | JsonResponse<Op, 202>;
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

export interface ApiMethods {
  getSystemHealth(): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/system/health', 'get'>>>>;
  getSystemStatus(): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/system/status', 'get'>>>>;
  getJob(jobId: PathParams<Operation<'/api/v1/jobs/{job_id}', 'get'>>['job_id']): Promise<ApiResult<JobResponse>>;
  cancelJob(jobId: PathParams<Operation<'/api/v1/jobs/{job_id}/cancel', 'post'>>['job_id']): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/jobs/{job_id}/cancel', 'post'>>>>;
  getDataCoverage(): Promise<ApiResult<DataCoverageResponse>>;
  startDataSync(body: JsonRequest<Operation<'/api/v1/data/sync', 'post'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/data/sync', 'post'>>>>;
  getLatestRegime(): Promise<ApiResult<RegimeResponse>>;
  runScreening(body: JsonRequest<Operation<'/api/v1/screening/run', 'post'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/screening/run', 'post'>>>>;
  listScreeningSnapshots(query?: QueryParams<Operation<'/api/v1/screening/snapshots', 'get'>>): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/screening/snapshots', 'get'>>>>;
  getScreeningSnapshot(snapshotId: PathParams<Operation<'/api/v1/screening/snapshots/{snapshot_id}', 'get'>>['snapshot_id']): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/screening/snapshots/{snapshot_id}', 'get'>>>>;
  listStrategies(): Promise<ApiResult<SuccessResponse<Operation<'/api/v1/strategies', 'get'>>>>;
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
}

export interface DesktopBridge {
  api: ApiMethods;
  engine: {
    getLifecycleState(): Promise<EngineLifecycleState>;
    restart(): Promise<EngineLifecycleState>;
    onLifecycleChange(callback: (state: EngineLifecycleState) => void): () => void;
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
