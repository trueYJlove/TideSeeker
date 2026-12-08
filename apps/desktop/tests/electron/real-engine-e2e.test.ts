// @vitest-environment node
import { spawn as nodeSpawn } from 'node:child_process';
import type { ChildProcessWithoutNullStreams, SpawnOptions } from 'node:child_process';
import { mkdtemp, rename, rm } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { components } from '../../src/shared/api-types';
import { EngineManager } from '../../electron/engine-manager';
import type { SpawnProcess } from '../../electron/engine-manager';

type IpcHandler = (event: unknown, ...args: unknown[]) => unknown;
const ipcHandlers = vi.hoisted(() => new Map<string, IpcHandler>());

vi.mock('electron', () => ({
  ipcMain: {
    handle: (channel: string, handler: IpcHandler) => { ipcHandlers.set(channel, handler); },
    removeHandler: (channel: string) => { ipcHandlers.delete(channel); },
  },
}));

import { registerIpcBridge } from '../../electron/ipc-bridge';

type Health = components['schemas']['HealthResponse'];
type SystemStatus = components['schemas']['SystemStatusResponse'];
type Job = components['schemas']['JobResponse'];
type BacktestDetail = components['schemas']['BacktestDetailResponse'];
type BacktestNav = components['schemas']['BacktestNavResponse'];
type BacktestQuantiles = components['schemas']['BacktestQuantilesResponse'];
type BacktestTrades = components['schemas']['BacktestTradesResponse'];
type ScreeningRun = components['schemas']['ScreeningRunResponse'];
type ScreeningSnapshot = components['schemas']['ScreeningSnapshotResponse'];

function unwrap<T>(response: unknown): T {
  if (!response || typeof response !== 'object') throw new Error('IPC returned an empty response');
  const result = response as { data?: unknown; error?: { code?: unknown; message?: unknown } };
  if (result.error) throw new Error(`${String(result.error.code)}: ${String(result.error.message)}`);
  return result.data as T;
}

function delay(milliseconds: number): Promise<void> {
  return new Promise((resolveDelay) => setTimeout(resolveDelay, milliseconds));
}

function pidIsRunning(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

function realPythonInvocation(repoRoot: string, workspace: string): { command: string; args: string[]; cwd: string } {
  const serviceDir = resolve(repoRoot, 'services/quant-engine');
  const pythonScript = resolve(repoRoot, 'apps/desktop/tests/fixtures/seed_real_engine_workspace.py');
  const configuredPython = process.env.TIDESEEKER_ENGINE_PYTHON;
  const localPython = resolve(serviceDir, '.venv', 'Scripts', 'python.exe');
  const envWorkspace = workspace;
  process.env.QUANT_WORKSPACE_DIR = envWorkspace;
  if (configuredPython) return { command: configuredPython, args: [pythonScript], cwd: serviceDir };
  if (existsSync(localPython)) return { command: localPython, args: [pythonScript], cwd: serviceDir };
  return {
    command: 'uv.exe',
    args: ['run', '--no-sync', '--quiet', '--directory', serviceDir, 'python', pythonScript],
    cwd: serviceDir,
  };
}

describe('real quant_engine.main desktop IPC E2E', () => {
  afterEach(() => ipcHandlers.clear());

  it('serves dashboard, backtest, screening and clean shutdown over the real engine process', async () => {
    const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../../../..');
    const workspace = await mkdtemp(resolve(repoRoot, '.tideseeker-real-engine-'));
    const previousWorkspace = process.env.QUANT_WORKSPACE_DIR;
    const invocation = realPythonInvocation(repoRoot, workspace);
    let seedStdout = '';
    let seedStderr = '';
    try {
      const seeded = nodeSpawn(invocation.command, invocation.args, {
        cwd: invocation.cwd,
        env: process.env,
        windowsHide: true,
        shell: false,
        stdio: ['ignore', 'pipe', 'pipe'],
      });
      seeded.stdout.setEncoding('utf8');
      seeded.stderr.setEncoding('utf8');
      seeded.stdout.on('data', (chunk: string) => { seedStdout += chunk; });
      seeded.stderr.on('data', (chunk: string) => { seedStderr += chunk; });
      const seedExit = await new Promise<number | null>((resolveExit, reject) => {
        seeded.once('error', reject);
        seeded.once('close', (code) => resolveExit(code));
      });
      if (seedExit !== 0) throw new Error(`Process exited with code ${String(seedExit)}`);
    } catch (cause) {
      if (previousWorkspace === undefined) delete process.env.QUANT_WORKSPACE_DIR;
      else process.env.QUANT_WORKSPACE_DIR = previousWorkspace;
      await rm(workspace, { recursive: true, force: true });
      const message = cause instanceof Error ? cause.message : String(cause);
      throw new Error(`Synthetic workspace seeding failed: ${message}\n${seedStderr || seedStdout}`);
    }

    const childRef: { current: ChildProcessWithoutNullStreams | null } = { current: null };
    let readyPid: number | null = null;
    let stdoutRemainder = '';
    const spawnProcess: SpawnProcess = (command: string, args: string[], options: SpawnOptions) => {
      const processChild = nodeSpawn(command, args, options) as ChildProcessWithoutNullStreams;
      childRef.current = processChild;
      processChild.stdout.setEncoding('utf8');
      processChild.stdout.on('data', (chunk: string) => {
        stdoutRemainder += chunk;
        const lines = stdoutRemainder.split(/\r?\n/);
        stdoutRemainder = lines.pop() ?? '';
        for (const line of lines) {
          if (!line.includes('ENGINE_READY')) continue;
          const pid = line.match(/"pid"\s*:\s*(\d+)/)?.[1];
          if (pid) readyPid = Number(pid);
        }
      });
      return processChild;
    };
    const manager = new EngineManager({
      repoRoot,
      spawnProcess,
      startupTimeoutMs: 30_000,
      shutdownTimeoutMs: 2_000,
    });
    let removeIpcHandlers: (() => void) | null = null;
    let shutdownWasMeasured = false;

    try {
      await expect(manager.start()).resolves.toMatchObject({ status: 'READY' });
      const mainFrame = {};
      const fakeWindow = {
        isDestroyed: () => false,
        webContents: { mainFrame, send: vi.fn() },
      } as never;
      const ipcEvent = { senderFrame: mainFrame };
      removeIpcHandlers = registerIpcBridge(manager, () => fakeWindow);
      const invokeApi = async (method: string, ...args: unknown[]): Promise<unknown> => {
        const handler = ipcHandlers.get(`api:${method}`);
        if (!handler) throw new Error(`IPC API method was not registered: ${method}`);
        return handler(ipcEvent, ...args);
      };

      const health = unwrap<Health>(await invokeApi('getSystemHealth'));
      expect(health.status).toBe('ok');
      const status = unwrap<SystemStatus>(await invokeApi('getSystemStatus'));
      expect(status.market_date_bounds?.start).toBeTruthy();
      expect(status.market_date_bounds?.end).toBeTruthy();
      expect(status.workspace_dir).toBe('<workspace>');
      const coverage = unwrap<components['schemas']['DataCoverageResponse']>(await invokeApi('getDataCoverage'));
      expect(coverage.calendar.trading_sessions).toBeGreaterThan(100);
      const latestRegime = unwrap<components['schemas']['RegimeEnvelopeResponse']>(await invokeApi('getLatestRegime'));
      expect(latestRegime.regime).toBeNull();

      const firstDate = status.market_date_bounds?.start;
      const lastDate = status.market_date_bounds?.end;
      if (!firstDate || !lastDate) throw new Error('Synthetic market date bounds were not published');
      const submitted = unwrap<components['schemas']['JobEnvelopeResponse']>(await invokeApi('startBacktest', {
        strategy_id: 'a_share_regime_v1', start: '2025-08-25', end: lastDate, groups: 5,
      }));
      let job: Job | null = null;
      const jobDeadline = Date.now() + 90_000;
      while (Date.now() < jobDeadline) {
        job = unwrap<Job>(await invokeApi('getJob', submitted.job.id));
        if (job.status === 'SUCCEEDED' || job.status === 'FAILED' || job.status === 'CANCELLED') break;
        await delay(150);
      }
      if (!job || job.status !== 'SUCCEEDED') {
        throw new Error(`Real backtest job did not succeed: ${job?.error_message ?? job?.status ?? 'no status'}`);
      }
      const runId = job.result && typeof job.result.run_id === 'string' ? job.result.run_id : null;
      if (!runId) throw new Error('Succeeded backtest returned no run_id');
      const detail = unwrap<BacktestDetail>(await invokeApi('getBacktestDetail', runId));
      expect(detail.run_id).toBe(runId);
      expect(detail.kpis).toBeTruthy();
      const navResponse = await invokeApi('getBacktestNav', runId, { benchmark: '000300.SH', downsample: 3 }) as {
        data?: BacktestNav;
        error?: { code?: string };
      };
      let navFailure: string | null = null;
      if (navResponse.error) {
        navFailure = `${navResponse.error.code ?? 'UNKNOWN'}: /nav returned an error from the real engine`;
      } else {
        const nav = navResponse.data;
        expect(nav?.total).toBeGreaterThan(0);
        expect(nav?.items[0]?.signal_date).toBeNull();
        expect(nav?.items[0]?.signal_regime).toBeNull();
      }
      const quantiles = unwrap<BacktestQuantiles>(await invokeApi('getBacktestQuantiles', runId, { universe: 'tradable', scope: 'ALL', horizon: 5 }));
      expect(quantiles.total).toBeGreaterThanOrEqual(0);
      const trades = unwrap<BacktestTrades>(await invokeApi('listBacktestTrades', runId, { limit: 10, offset: 0 }));
      expect(trades.total).toBeGreaterThanOrEqual(0);

      const artifactDir = resolve(workspace, 'backtest_artifacts', runId);
      const movedArtifact = `${artifactDir}.temporarily-missing`;
      await rename(artifactDir, movedArtifact);
      const missingArtifact = await invokeApi('getBacktestDetail', runId) as { error?: { code?: string } };
      expect(missingArtifact.error?.code).toBe('ARTIFACT_MISSING');

      const noRegime = unwrap<ScreeningRun>(await invokeApi('runScreening', {
        strategy_id: 'a_share_regime_v1', trade_date: firstDate,
      }));
      expect(noRegime.status).toBe('no_regime');
      const cashOnly = unwrap<ScreeningRun>(await invokeApi('runScreening', {
        strategy_id: 'a_share_regime_v1', trade_date: firstDate, manual_override: 'BEAR_RISK_OFF',
      }));
      expect(cashOnly.status).toBe('cash_only');
      const screened = unwrap<ScreeningRun>(await invokeApi('runScreening', {
        strategy_id: 'a_share_regime_v1', trade_date: lastDate, manual_override: 'BULL_SMALL',
      }));
      expect(screened.status).toBe('ok');
      expect(screened.snapshot_id).not.toBeNull();
      const screeningSnapshot = unwrap<ScreeningSnapshot>(await invokeApi('getScreeningSnapshot', screened.snapshot_id));
      expect(screeningSnapshot.candidates.length).toBeGreaterThan(0);
      expect(screeningSnapshot.candidates[0]?.name).toMatch(/^合成样本/);
      expect(Object.keys(screeningSnapshot.candidates[0]?.factor_breakdown ?? {}).length).toBeGreaterThan(0);

      const engineProcess = childRef.current;
      if (!engineProcess?.pid || !readyPid) throw new Error('Could not observe the engine and ENGINE_READY process IDs');
      removeIpcHandlers?.();
      removeIpcHandlers = null;
      const shutdownStarted = Date.now();
      await manager.shutdown();
      const shutdownMs = Date.now() - shutdownStarted;
      shutdownWasMeasured = true;
      expect(shutdownMs).toBeLessThanOrEqual(2_000);
      expect(engineProcess.exitCode).not.toBeNull();
      const processDeadline = Date.now() + 500;
      while (Date.now() < processDeadline && (pidIsRunning(engineProcess.pid) || pidIsRunning(readyPid))) await delay(25);
      expect(pidIsRunning(engineProcess.pid)).toBe(false);
      expect(pidIsRunning(readyPid)).toBe(false);
      if (navFailure) {
        throw new Error(`${navFailure}; clean shutdown took ${shutdownMs} ms; the initial valuation row has signal_date=null, but the engine response model requires a date`);
      }
    } finally {
      removeIpcHandlers?.();
      if (!shutdownWasMeasured && manager.getLifecycleState().status !== 'STOPPED') await manager.shutdown();
      if (previousWorkspace === undefined) delete process.env.QUANT_WORKSPACE_DIR;
      else process.env.QUANT_WORKSPACE_DIR = previousWorkspace;
      await rm(workspace, { recursive: true, force: true });
    }
  }, 120_000);
});
