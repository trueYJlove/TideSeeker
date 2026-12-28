import { describe, expect, it, vi } from 'vitest';

import { createApiProxy } from '../../electron/api-proxy';
import type { EngineManager } from '../../electron/engine-manager';

function setup() {
  const engine = {
    getConnection: () => ({ host: '127.0.0.1', port: 12345, sessionToken: 'local-token' }),
  } as EngineManager;
  const requests: Array<{ url: string; init?: RequestInit }> = [];
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    requests.push(init === undefined ? { url } : { url, init });
    return {
      ok: true,
      status: 201,
      text: async () => JSON.stringify({ accepted: true }),
    } as Response;
  });
  return { proxy: createApiProxy(engine, fetcher), fetcher, requests };
}

describe('Local API main-process proxy', () => {
  it('scopes archive writes to one validated record and forwards list filters', async () => {
    const { proxy, requests } = setup();
    const command = { archived: true, expected_revision: 0 };
    const strategy = { ...command, expected_content_hash: '0'.repeat(64) };
    await proxy.setStrategyArchive('custom_v1', strategy);
    await proxy.setBacktestArchive('run-abc', command);
    await proxy.listStrategies({ archived: true });
    await proxy.listBacktests({ archived: true, limit: 10 });
    await proxy.setStrategyArchive('..', strategy);
    await proxy.setBacktestArchive('..', command);
    expect(requests.map(({ url, init }) => [init?.method, new URL(url).pathname + new URL(url).search])).toEqual([
      ['PUT', '/api/v1/strategies/custom_v1/archive'],
      ['PUT', '/api/v1/backtests/run-abc/archive'],
      ['GET', '/api/v1/strategies?archived=true'],
      ['GET', '/api/v1/backtests?archived=true&limit=10'],
    ]);
    expect(JSON.parse(String(requests[1]?.init?.body))).toEqual(command);
  });

  it('forwards explicit revisions for record removal and rejects invalid targets', async () => {
    const { proxy, requests } = setup();
    const revision = { expected_revision: 0 };
    const hash = 'a'.repeat(64);
    await proxy.deleteBacktest('run-1', revision);
    await proxy.deleteStrategy('custom_v1', { ...revision, expected_content_hash: hash });
    await proxy.deleteDataSyncRun('sync-1', { expected_revision: 2 });
    await proxy.deleteDataSyncRun('sync-1', { expected_revision: 2, discard_review: true });

    const invalid = { error: expect.objectContaining({ code: 'INVALID_ARGUMENT' }) };
    expect(await proxy.deleteBacktest('..', revision)).toEqual(invalid);
    expect(await proxy.deleteBacktest('run-1', { expected_revision: -1 })).toEqual(invalid);
    expect(await proxy.deleteStrategy('validate', { ...revision, expected_content_hash: hash })).toEqual(invalid);
    expect(await proxy.deleteStrategy('custom_v1', { ...revision, expected_content_hash: 'short' })).toEqual(invalid);
    expect(await proxy.deleteDataSyncRun('sync-1', undefined as never)).toEqual(invalid);
    expect(await proxy.deleteDataSyncRun('sync-1', { expected_revision: 2, discard_review: 'yes' as never })).toEqual(invalid);
    expect(requests.map(({ url, init }) => [init?.method, new URL(url).pathname + new URL(url).search])).toEqual([
      ['DELETE', '/api/v1/backtests/run-1?expected_revision=0'],
      ['DELETE', `/api/v1/strategies/custom_v1?expected_revision=0&expected_content_hash=${hash}`],
      ['DELETE', '/api/v1/data/sync-runs/sync-1?expected_revision=2'],
      ['DELETE', '/api/v1/data/sync-runs/sync-1?expected_revision=2&discard_review=true'],
    ]);
    expect(requests.every(({ init }) => init?.body === undefined)).toBe(true);
  });

  it('only requests read-only daily records for one stock and an explicit range', async () => {
    const { proxy, requests } = setup();
    const dates = { start: '2025-01-02', end: '2025-01-31' };
    await proxy.getStockDailyRecords('000001.SZ', { ...dates, extra: 'ignored' } as never);
    await proxy.getStockDailyRecords('../secret', dates);
    await proxy.getStockDailyRecords('000001.SZ', { ...dates, end: '' });
    await proxy.getStockDailyRecords('000001.SZ', undefined as never);
    expect(requests.map(({ url, init }) => [init?.method, new URL(url).pathname + new URL(url).search])).toEqual([
      ['GET', '/api/v1/stocks/000001.SZ/daily-records?start=2025-01-02&end=2025-01-31'],
    ]);
  });

  it('supports 201 and all write verbs', async () => {
    const { proxy, requests } = setup();
    const created = await proxy.createStrategy({ id: 'custom_v1', yaml_content: 'id: custom_v1' } as never);
    await proxy.updateStrategy('custom_v1', { is_active: false } as never);
    await proxy.updateJournalTrade(5, { note: null } as never);
    await proxy.deleteJournalTrade(5);

    expect(created).toEqual({ data: { accepted: true } });
    expect(requests.map(({ init }) => init?.method)).toEqual(['POST', 'PUT', 'PATCH', 'DELETE']);
  });

  it('filters empty query values and blocks unsafe runtime parameters', async () => {
    const { proxy, fetcher, requests } = setup();
    await proxy.getStockBars('000001.SZ', { start: '', end: null, limit: 1 } as never);
    expect(requests[0]?.url).toContain('limit=1');
    expect(requests[0]?.url).not.toContain('start=');
    expect(requests[0]?.url).not.toContain('end=');

    const before = fetcher.mock.calls.length;
    const invalidCode = await proxy.getStockBars('../secret' as never);
    const invalidId = await proxy.deleteJournalTrade(0);
    const invalidSnapshot = await proxy.getScreeningSnapshot(0);
    const invalidAttribution = await proxy.getStockAttribution(
      '000001.SZ',
      { snapshot_id: 0 } as never,
    );
    const invalidStrategy = await proxy.getStrategyDetail('validate' as never);
    const oversized = await proxy.validateStrategy({ yaml_content: 'x'.repeat(262_145) } as never);
    expect([invalidCode, invalidId, invalidSnapshot, invalidAttribution, invalidStrategy, oversized].map((item) =>
      'error' in item ? item.error.code : 'unexpected-success',
    ))
      .toEqual([
        'INVALID_ARGUMENT',
        'INVALID_ARGUMENT',
        'INVALID_ARGUMENT',
        'INVALID_ARGUMENT',
        'INVALID_ARGUMENT',
        'INVALID_ARGUMENT',
      ]);
    expect(fetcher).toHaveBeenCalledTimes(before);
  });

  it('rejects path-traversal run or job identifiers on all parameterized routes', async () => {
    const { proxy, fetcher } = setup();
    const calls = [
      proxy.getJob('..'),
      proxy.cancelJob('../other'),
      proxy.getBacktestDetail('..'),
      proxy.getBacktestNav('..'),
      proxy.getBacktestQuantiles('..'),
      proxy.listBacktestTrades('..'),
      proxy.getDataSyncRun('..'),
    ];
    const results = await Promise.all(calls);
    expect(results.map((item) => ('error' in item ? item.error.code : 'unexpected-success'))).toEqual(
      Array(7).fill('INVALID_ARGUMENT'),
    );
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('forwards account_capital on snapshot queries and validates partialCloseJournalTrade', async () => {
    const { proxy, requests } = setup();
    await proxy.getScreeningSnapshot(42);
    await proxy.getScreeningSnapshot(42, { account_capital: 200000 });
    await proxy.partialCloseJournalTrade(9, { exit_date: '2025-06-30', exit_price: 12.5, exit_shares: 400 });

    const invalidCap = await proxy.getScreeningSnapshot(42, { account_capital: -100 });
    const invalidTrade = await proxy.partialCloseJournalTrade(0, { exit_date: '2025-06-30', exit_price: 12.5, exit_shares: 400 });
    expect('error' in invalidCap ? invalidCap.error.code : '').toBe('INVALID_ARGUMENT');
    expect('error' in invalidTrade ? invalidTrade.error.code : '').toBe('INVALID_ARGUMENT');
    expect(requests.map(({ url, init }) => [init?.method, new URL(url).pathname + new URL(url).search])).toEqual([
      ['GET', '/api/v1/screening/snapshots/42'],
      ['GET', '/api/v1/screening/snapshots/42?account_capital=200000'],
      ['POST', '/api/v1/journal/trades/9/partial-close'],
    ]);
  });

  it('forwards getJournalPerformance and batchCreateJournalTrades with validation', async () => {
    const { proxy, requests } = setup();
    await proxy.getJournalPerformance({ strategy_id: 'custom_v1', account_id: 3, initial_capital: 100000, benchmark: '000985.CSI', include_fees: false });
    await proxy.listJournalTrades({ strategy_id: 'custom_v1', account_id: 3, status: 'OPEN' });
    await proxy.batchCreateJournalTrades({ items: [{ ts_code: '000001.SZ', entry_date: '2025-06-03', entry_price: 10, entry_shares: 1000, account_id: 3 }], mark_candidates_bought: true });

    const badStrategy = await proxy.getJournalPerformance({ strategy_id: '../bad' });
    const badAccount = await proxy.getJournalPerformance({ account_id: 0 });
    const badCapital = await proxy.getJournalPerformance({ initial_capital: 0 });
    const badBenchmark = await proxy.getJournalPerformance({ benchmark: 'BAD' as '000300.SH' });
    const badFees = await proxy.getJournalPerformance({ include_fees: 'yes' as unknown as boolean });
    expect('error' in badStrategy ? badStrategy.error.code : '').toBe('INVALID_ARGUMENT');
    expect('error' in badAccount ? badAccount.error.code : '').toBe('INVALID_ARGUMENT');
    expect('error' in badCapital ? badCapital.error.code : '').toBe('INVALID_ARGUMENT');
    expect('error' in badBenchmark ? badBenchmark.error.code : '').toBe('INVALID_ARGUMENT');
    expect('error' in badFees ? badFees.error.code : '').toBe('INVALID_ARGUMENT');
    expect(requests.map(({ url, init }) => [init?.method, new URL(url).pathname + new URL(url).search])).toEqual([
      ['GET', '/api/v1/journal/performance?strategy_id=custom_v1&account_id=3&initial_capital=100000&benchmark=000985.CSI&include_fees=false'],
      ['GET', '/api/v1/journal/trades?strategy_id=custom_v1&account_id=3&status=OPEN'],
      ['POST', '/api/v1/journal/trades/batch'],
    ]);
  });

  it('forwards trading account endpoints and validates positive ids', async () => {
    const { proxy, requests } = setup();
    await proxy.listTradingAccounts();
    await proxy.createTradingAccount({ name: '主力户', initial_capital: 100000, include_fees: true, is_default: false, claim_unassigned_trades: false });
    await proxy.updateTradingAccount(1, { name: '主力户B' });
    await proxy.listAccountCashFlows(1);
    await proxy.createAccountCashFlow(1, { flow_date: '2025-06-03', flow_type: 'DEPOSIT', amount: 50000 });
    await proxy.calibrateTradingAccount(1, { as_of_date: '2025-06-04', mode: 'equity', target_value: 152000 });
    await proxy.deleteAccountCashFlow(1, 2);
    await proxy.claimUnassignedTrades(1, {});
    await proxy.deleteTradingAccount(1);

    expect('error' in (await proxy.updateTradingAccount(0, { name: 'x' }))).toBe(true);
    expect('error' in (await proxy.deleteAccountCashFlow(1, 0))).toBe(true);
    expect('error' in (await proxy.getScreeningSnapshot(42, { account_id: 0 }))).toBe(true);
    expect(requests.map(({ url, init }) => [init?.method, new URL(url).pathname + new URL(url).search])).toEqual([
      ['GET', '/api/v1/accounts'],
      ['POST', '/api/v1/accounts'],
      ['PATCH', '/api/v1/accounts/1'],
      ['GET', '/api/v1/accounts/1/cash-flows'],
      ['POST', '/api/v1/accounts/1/cash-flows'],
      ['POST', '/api/v1/accounts/1/calibrate'],
      ['DELETE', '/api/v1/accounts/1/cash-flows/2'],
      ['POST', '/api/v1/accounts/1/claim-trades'],
      ['DELETE', '/api/v1/accounts/1'],
    ]);
  });
});
