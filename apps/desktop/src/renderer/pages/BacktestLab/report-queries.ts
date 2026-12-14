import { requireApiData } from '../../lib/api-client';

// The history handoff and the visible report must use identical query keys.
export function detailQuery(runId: string) {
  return {
    queryKey: ['backtest', runId, 'detail'],
    queryFn: () => requireApiData(window.tideseeker.api.getBacktestDetail(runId)),
    retry: false,
  };
}

export function navQuery(runId: string, benchmark: '000300.SH' | '000985.CSI') {
  return {
    queryKey: ['backtest', runId, 'nav', benchmark],
    queryFn: () => requireApiData(window.tideseeker.api.getBacktestNav(runId, { benchmark, downsample: 1000 })),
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
