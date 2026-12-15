import { ApiRequestError, requireApiData } from '../../lib/api-client';

// The history handoff and the visible report must use identical query keys.
export function detailQuery(runId: string) {
  return {
    queryKey: ['backtest', runId, 'detail'],
    queryFn: async () => {
      const data = await requireApiData(window.tideseeker.api.getBacktestDetail(runId));
      if (data.run_id !== runId) {
        throw new ApiRequestError({ code: 'API_ERROR', message: '回测详情与所选记录不符，请重新加载。', details: null });
      }
      return data;
    },
    retry: false,
  };
}

export function navQuery(runId: string, benchmark: '000300.SH' | '000985.CSI') {
  return {
    queryKey: ['backtest', runId, 'nav', benchmark],
    queryFn: async () => {
      const data = await requireApiData(window.tideseeker.api.getBacktestNav(runId, { benchmark, downsample: 1000 }));
      if (data.run_id !== runId || data.benchmark !== benchmark) {
        throw new ApiRequestError({ code: 'API_ERROR', message: '净值与所选回测或基准不符，请重新加载。', details: null });
      }
      return data;
    },
    retry: false,
  };
}

export function quantilesQuery(runId: string, universe: 'tradable' | 'theoretical' = 'tradable',
  scope: 'ALL' | 'REGIME' | 'YEAR' = 'ALL', horizon: 3 | 5 | 10 | 20 = 5) {
  return {
    queryKey: ['backtest', runId, 'quantiles', universe, scope, horizon],
    queryFn: () => requireApiData(window.tideseeker.api.getBacktestQuantiles(runId, { universe, scope, horizon })),
    retry: false,
  };
}

export function tradesQuery(runId: string, limit: number,
  code = '', side: '' | 'BUY' | 'SELL' = '', reason = '', offset = 0) {
  return {
    queryKey: ['backtest', runId, 'trades', code, side, reason, offset],
    queryFn: () => requireApiData(window.tideseeker.api.listBacktestTrades(runId, {
      limit,
      offset,
      ...(code ? { ts_code: code } : {}),
      ...(side ? { side } : {}),
      ...(reason ? { reason } : {}),
    })),
    retry: false,
  };
}
