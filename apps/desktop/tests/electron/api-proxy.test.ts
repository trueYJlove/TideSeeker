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
});
