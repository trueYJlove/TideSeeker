import { EventEmitter } from 'node:events';
import { PassThrough } from 'node:stream';
import type { ChildProcessWithoutNullStreams } from 'node:child_process';
import { afterEach, describe, expect, it, vi } from 'vitest';

const { mockCreateConnection } = vi.hoisted(() => ({
  mockCreateConnection: vi.fn(),
}));

vi.mock('node:net', () => ({
  createConnection: mockCreateConnection,
}));

import { createApiProxy } from '../../electron/api-proxy';
import { attachQuitHandlers, EngineManager } from '../../electron/engine-manager';
import type { QuitApp, QuitSignalSource } from '../../electron/engine-manager';

class FakeControlSocket extends EventEmitter {
  public closed = false;
  public readonly setEncoding = vi.fn();
  public readonly write = vi.fn();
  public readonly end = vi.fn(() => {
    this.closed = true;
    this.emit('close');
  });
  public readonly destroy = vi.fn(() => {
    this.closed = true;
    this.emit('close');
  });
}

class FakeChild extends EventEmitter {
  public readonly stdin = new PassThrough();
  public readonly stdout = new PassThrough();
  public readonly stderr = new PassThrough();
  public readonly pid = 321;
  public readonly kill = vi.fn(() => true);
}

function createManager(overrides: Partial<ConstructorParameters<typeof EngineManager>[0]> = {}) {
  const child = new FakeChild();
  const spawnProcess = vi.fn(() => child as unknown as ChildProcessWithoutNullStreams);
  const killProcessTree = vi.fn();
  const manager = new EngineManager({
    repoRoot: 'C:/test/repository',
    spawnProcess,
    killProcessTree,
    ...overrides,
  });
  return { child, killProcessTree, manager, spawnProcess };
}

function sendReady(child: FakeChild, pid = child.pid): void {
  child.stdout.write('engine startup log, not JSON\n');
  child.stdout.write(`prefix {"event":"ENGINE_READY","host":"127.0.0.1","port":43123,"session_token":"private-session-token","pid":${pid}}\n`);
}

function makeApp() {
  const listeners = new Map<string, (event?: { preventDefault(): void }) => void>();
  return {
    app: {
      on: (event: string, listener: (event?: { preventDefault(): void }) => void) => listeners.set(event, listener),
      quit: vi.fn(),
    } as unknown as QuitApp,
    emit: (event: string, payload?: { preventDefault(): void }) => listeners.get(event)?.(payload),
  };
}

function makeSignals() {
  const listeners = new Map<'SIGINT' | 'SIGTERM', () => void>();
  return {
    source: {
      once: (signal: 'SIGINT' | 'SIGTERM', listener: () => void) => listeners.set(signal, listener),
    } as QuitSignalSource,
    emit: (signal: 'SIGINT' | 'SIGTERM') => listeners.get(signal)?.(),
  };
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('EngineManager', () => {
  it('parses ENGINE_READY after noisy lines and continuously drains both pipes', async () => {
    const { child, manager, spawnProcess } = createManager({ platform: 'win32' });
    const starting = manager.start();
    expect(spawnProcess).toHaveBeenCalledWith(
      expect.any(String),
      expect.any(Array),
      expect.objectContaining({ stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true, shell: false }),
    );
    child.stderr.write(`${'x'.repeat(70_000)}\n`);
    sendReady(child);
    await expect(starting).resolves.toEqual({ status: 'READY', message: null });
    child.stdout.write(`${'later output '.repeat(8_000)}\n`);
    child.stderr.write(`${'later error '.repeat(8_000)}\n`);
    await new Promise((resolve) => setImmediate(resolve));
    expect(child.stdout.readableLength).toBe(0);
    expect(child.stderr.readableLength).toBe(0);
    expect(manager.getConnection()).toEqual({
      host: '127.0.0.1',
      port: 43123,
      sessionToken: 'private-session-token',
    });
  });

  it('fails startup after the 15 second hard timeout', async () => {
    vi.useFakeTimers();
    const { child, manager } = createManager();
    const starting = manager.start();
    let settled = false;
    void starting.then(() => { settled = true; });
    await vi.advanceTimersByTimeAsync(14_999);
    expect(settled).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    await expect(starting).resolves.toMatchObject({ status: 'FAILED' });
    expect(manager.getConnection()).toBeNull();
    expect(child.kill).toHaveBeenCalledWith('SIGKILL');
  });

  it('clears a failed pre-handshake child so shutdown completes without waiting for its deadline', async () => {
    vi.useFakeTimers();
    const { child, manager } = createManager();
    const starting = manager.start();
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    child.emit('error', Object.assign(new Error('spawn failed'), { code: 'ENOENT' }));

    await expect(starting).resolves.toMatchObject({ status: 'FAILED' });
    await expect(manager.shutdown()).resolves.toBeUndefined();
    expect(manager.getLifecycleState().status).toBe('STOPPED');
    expect(vi.getTimerCount()).toBe(0);
  });

  it('clears credentials on unexpected exit and broadcasts only public lifecycle state', async () => {
    const { child, manager } = createManager();
    const starting = manager.start();
    sendReady(child);
    await starting;
    const changes: unknown[] = [];
    const unsubscribe = manager.onLifecycleChange((state) => changes.push(state));
    child.emit('exit', 1, null);
    expect(manager.getConnection()).toBeNull();
    expect(manager.getLifecycleState().status).toBe('FAILED');
    expect(JSON.stringify(changes)).not.toContain('private-session-token');
    expect(JSON.stringify(manager.getLifecycleState())).not.toContain('43123');
    unsubscribe();
  });

  it('logs the exit code, signal, and stderr tail on an unexpected child exit', async () => {
    const { child, manager } = createManager();
    const starting = manager.start();
    sendReady(child);
    await starting;
    const errorLog = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const stderrTail = 'engine traceback: PermissionError';
    child.stderr.write(stderrTail);

    child.emit('exit', 17, 'SIGTERM');

    expect(errorLog).toHaveBeenCalledWith('[TideSeeker] Engine process exited unexpectedly', {
      code: 17,
      signal: 'SIGTERM',
      stderrTail,
    });
    expect(manager.getLifecycleState().status).toBe('FAILED');
  });

  it('closes stdin and lets the before-quit handler finish on graceful exit', async () => {
    vi.useFakeTimers();
    const { child, manager } = createManager();
    const starting = manager.start();
    sendReady(child);
    await starting;
    const { app, emit } = makeApp();
    const signals = makeSignals();
    const exit = vi.fn();
    attachQuitHandlers(app, manager, exit, signals.source);
    const preventDefault = vi.fn();
    emit('before-quit', { preventDefault });
    expect(preventDefault).toHaveBeenCalledOnce();
    const preventRepeatedQuit = vi.fn();
    emit('before-quit', { preventDefault: preventRepeatedQuit });
    expect(preventRepeatedQuit).toHaveBeenCalledOnce();
    expect(child.stdin.writableEnded).toBe(true);
    await vi.advanceTimersByTimeAsync(1_999);
    child.emit('exit', 0, null);
    await vi.runAllTimersAsync();
    expect(manager.getLifecycleState().status).toBe('STOPPED');
    expect(exit).toHaveBeenCalledWith(0);
  });

  it('uses only the owned child handle at the shutdown deadline without a control channel', async () => {
    vi.useFakeTimers();
    const { child, killProcessTree, manager } = createManager({ platform: 'win32' });
    const starting = manager.start();
    sendReady(child);
    await starting;
    const { app, emit } = makeApp();
    const signals = makeSignals();
    const exit = vi.fn();
    attachQuitHandlers(app, manager, exit, signals.source);
    emit('before-quit', { preventDefault: vi.fn() });
    await vi.advanceTimersByTimeAsync(2_000);
    expect(killProcessTree).toHaveBeenCalledWith(321);
    expect(child.kill).toHaveBeenCalledWith('SIGKILL');
    expect(exit).toHaveBeenCalledWith(0);
  });

  it('kills both the launcher child tree and authenticated control PID tree on win32 shutdown timeout', async () => {
    vi.useFakeTimers();
    const socket = new FakeControlSocket();
    mockCreateConnection.mockReturnValueOnce(socket);
    const { child, killProcessTree, manager } = createManager({ platform: 'win32' });
    const starting = manager.start();
    child.stdout.write('{"event": "ENGINE_CONTROL", "pid": 654, "port": 44444}\n');
    await Promise.resolve();
    socket.emit('connect');
    socket.emit('data', 'owned\n');
    sendReady(child, 654);
    await expect(starting).resolves.toEqual({ status: 'READY', message: null });

    const { app, emit } = makeApp();
    const signals = makeSignals();
    const exit = vi.fn();
    attachQuitHandlers(app, manager, exit, signals.source);
    emit('before-quit', { preventDefault: vi.fn() });
    await vi.advanceTimersByTimeAsync(2_000);
    expect(killProcessTree).toHaveBeenCalledWith(321);
    expect(killProcessTree).toHaveBeenCalledWith(654);
    expect(child.kill).toHaveBeenCalledWith('SIGKILL');
    expect(exit).toHaveBeenCalledWith(0);
  });

  it('rejects a different ready PID without the launch ownership channel', async () => {
    const { child, killProcessTree, manager } = createManager({ platform: 'win32' });
    const signal = vi.spyOn(process, 'kill');
    const starting = manager.start();
    sendReady(child, 987);
    await expect(starting).resolves.toMatchObject({ status: 'FAILED' });
    expect(killProcessTree).toHaveBeenCalledWith(321);
    expect(killProcessTree).not.toHaveBeenCalledWith(987);
    expect(child.kill).toHaveBeenCalledWith('SIGKILL');
    expect(signal).not.toHaveBeenCalled();
  });

  it('handles SIGINT and SIGTERM through one idempotent graceful shutdown', async () => {
    const { manager } = createManager();
    const shutdown = vi.spyOn(manager, 'shutdown').mockResolvedValue();
    const { app } = makeApp();
    const signals = makeSignals();
    const exit = vi.fn();
    attachQuitHandlers(app, manager, exit, signals.source);

    signals.emit('SIGINT');
    signals.emit('SIGTERM');
    expect(shutdown).toHaveBeenCalledOnce();
    await new Promise((resolve) => setImmediate(resolve));
    expect(exit).toHaveBeenCalledOnce();
    expect(exit).toHaveBeenCalledWith(0);
  });

  it('records a bounded stderr tail and reports the child error code', async () => {
    const { child, manager } = createManager();
    const starting = manager.start();
    sendReady(child);
    await starting;
    const errorLog = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    child.stderr.write(`start:${'x'.repeat(2_000)}`);
    child.emit('error', Object.assign(new Error('spawn failed'), { code: 'ENOENT' }));

    expect(manager.getLifecycleState().message).toContain('ENOENT');
    expect(errorLog).toHaveBeenCalledWith('[TideSeeker] Engine process error', {
      code: 'ENOENT', stderrTail: expect.stringMatching(/^x+$/),
    });
    const diagnostics = errorLog.mock.calls[0]?.[1] as { stderrTail: string };
    expect(diagnostics.stderrTail).toHaveLength(1_024);
  });

  it('keeps the API token in main-process requests and passes error envelopes without exposing credentials', async () => {
    const { child, manager } = createManager();
    const starting = manager.start();
    sendReady(child);
    await starting;
    const calls: Array<{ input: string; init?: RequestInit }> = [];
    const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
      calls.push(init ? { input, init } : { input });
      return { ok: true, text: async () => JSON.stringify({ status: 'ok' }) } as Response;
    });
    const proxy = createApiProxy(manager, fetcher);
    const result = await proxy.getSystemHealth();
    expect(result).toEqual({ data: { status: 'ok' } });
    expect(JSON.stringify(result)).not.toContain('private-session-token');
    expect(calls[0]?.input).toBe('http://127.0.0.1:43123/api/v1/system/health');
    expect(calls[0]?.init?.redirect).toBe('error');
    expect(calls[0]?.init?.signal).toBeDefined();
    expect((calls[0]?.init?.headers as Record<string, string>)['X-Session-Token']).toBe('private-session-token');

    const errorEnvelope = { error: { code: 'CONFLICT', message: '已有任务', details: null } };
    const errorProxy = createApiProxy(manager, async () => ({
      ok: false,
      text: async () => JSON.stringify(errorEnvelope),
    } as Response));
    await expect(errorProxy.getDataCoverage()).resolves.toEqual(errorEnvelope);
  });

  it('uses the long timeout for expensive reads and maps deadline aborts separately', async () => {
    const { child, manager } = createManager();
    const starting = manager.start();
    sendReady(child);
    await starting;
    const timeoutSpy = vi.spyOn(AbortSignal, 'timeout');
    const proxy = createApiProxy(manager, async () => ({ ok: true, text: async () => JSON.stringify({ items: [] }) } as Response));
    await proxy.getDataCoverage();
    await proxy.getBacktestNav('run-1', { benchmark: '000300.SH' });
    expect(timeoutSpy).toHaveBeenNthCalledWith(1, 60_000);
    expect(timeoutSpy).toHaveBeenNthCalledWith(2, 60_000);

    const timeoutProxy = createApiProxy(manager, async () => {
      throw new DOMException('deadline elapsed', 'TimeoutError');
    });
    await expect(timeoutProxy.runScreening({ strategy_id: 'a_share_mf_focus_v3', trade_date: '2025-01-02' }))
      .resolves.toMatchObject({ error: { code: 'ENGINE_TIMEOUT' } });
  });

  it('returns API_ERROR for malformed JSON instead of treating it as engine unavailability', async () => {
    const { child, manager } = createManager();
    const starting = manager.start();
    sendReady(child);
    await starting;
    const proxy = createApiProxy(manager, async () => ({ ok: true, text: async () => '{not-json' } as Response));
    await expect(proxy.getSystemHealth()).resolves.toMatchObject({ error: { code: 'API_ERROR' } });
  });

  it('preserves startup timeout diagnostics when the timed-out child exits', async () => {
    vi.useFakeTimers();
    try {
      const { child, manager } = createManager({ startupTimeoutMs: 500 });
      const starting = manager.start();
      await vi.advanceTimersByTimeAsync(500);
      const state = await starting;
      expect(state.status).toBe('FAILED');
      expect(state.message).toContain('超时');

      child.emit('exit', 1, null);
      expect(manager.getLifecycleState().message).toContain('超时');
    } finally {
      vi.useRealTimers();
    }
  });
});
