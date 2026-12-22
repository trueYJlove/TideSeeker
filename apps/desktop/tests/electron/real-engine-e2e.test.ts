// @vitest-environment node
import { spawn as nodeSpawn } from 'node:child_process';
import type { ChildProcessWithoutNullStreams, SpawnOptions } from 'node:child_process';
import { mkdir, mkdtemp, readdir, rename, rm, writeFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { components } from '../../src/shared/api-types';
import { EngineManager } from '../../electron/engine-manager';
import type { SpawnProcess } from '../../electron/engine-manager';

type IpcHandler = (event: unknown, ...args: unknown[]) => unknown;
const ipcHandlers = vi.hoisted(() => new Map<string, IpcHandler>());

const pickers = vi.hoisted(() => ({
  showOpenDialog: vi.fn(),
  showSaveDialog: vi.fn(),
}));
vi.mock('electron', () => ({
  dialog: pickers,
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
  const windows = process.platform === 'win32';
  const localPython = resolve(serviceDir, '.venv', windows ? 'Scripts' : 'bin', windows ? 'python.exe' : 'python');
  const envWorkspace = workspace;
  process.env.QUANT_WORKSPACE_DIR = envWorkspace;
  if (configuredPython) return { command: configuredPython, args: [pythonScript], cwd: serviceDir };
  if (existsSync(localPython)) return { command: localPython, args: [pythonScript], cwd: serviceDir };
  return {
    command: windows ? 'uv.exe' : 'uv',
    args: ['run', '--no-sync', '--quiet', '--directory', serviceDir, 'python', pythonScript],
    cwd: serviceDir,
  };
}

describe('real quant_engine.main desktop IPC E2E', () => {
  afterEach(() => ipcHandlers.clear());

  it.each(['shutdown', 'unexpected', 'deadline'] as const)(
    'stops an owned Python engine when its wrapper exits first (%s)',
    async (mode) => {
      const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../../../..');
      const tempRoot = resolve(tmpdir());
      const workspace = await mkdtemp(resolve(tempRoot, 'tideseeker-wrapper-'));
      const wrapperPath = resolve(workspace, 'launcher.cjs');
      // Deliberately disable the engine stdin watcher so closure proves the
      // independent ownership channel worked, even if the wrapper closed its pipes.
      const engine = [
        'from quant_engine import local_api',
        'local_api._watch_parent = lambda *_: None',
        'from quant_engine.main import main',
        'raise SystemExit(main())',
      ].join('; ');
      await writeFile(wrapperPath, [
        'const { spawn } = require("node:child_process");',
        'const [mode, command, engine] = process.argv.slice(2);',
        'const child = spawn(command, ["-c", engine], { stdio: ["pipe", "pipe", "pipe"], windowsHide: true });',
        'child.stdout.pipe(process.stdout, { end: false });',
        'child.stderr.pipe(process.stderr, { end: false });',
        'child.on("error", (error) => { console.error(error.code); process.exit(1); });',
        'child.on("exit", (code) => process.exit(code ?? 1));',
        'if (mode === "shutdown") process.stdin.on("end", () => process.exit(0));',
        'process.stdin.resume();',
      ].join('\n'), 'utf8');
      const observed: { wrapper: ChildProcessWithoutNullStreams | null; enginePid: number } = { wrapper: null, enginePid: 0 };
      const spawnProcess: SpawnProcess = (command, _args, options) => {
        const wrapper = nodeSpawn('node', [wrapperPath, mode, command, engine], {
          ...options, env: { ...options.env, QUANT_WORKSPACE_DIR: workspace },
        }) as ChildProcessWithoutNullStreams;
        observed.wrapper = wrapper;
        let buffer = '';
        wrapper.stdout.on('data', (data: Buffer) => {
          buffer = (buffer + data.toString()).slice(-4096);
          const ready = buffer.match(/"event": "ENGINE_READY"[^\r\n]*?"pid": (\d+)/);
          if (ready?.[1]) observed.enginePid = Number(ready[1]);
        });
        return wrapper;
      };
      const manager = new EngineManager({ repoRoot, spawnProcess, startupTimeoutMs: 15_000, shutdownTimeoutMs: 1_000 });
      try {
        const lifecycle = await manager.start();
        expect(lifecycle.status, lifecycle.message ?? undefined).toBe('READY');
        expect(observed.enginePid).toBeGreaterThan(0);
        expect(observed.enginePid).not.toBe(observed.wrapper?.pid);
        if (mode === 'unexpected') {
          observed.wrapper?.kill();
          await vi.waitFor(() => expect(manager.getLifecycleState().status).toBe('FAILED'));
        } else {
          await manager.shutdown(mode === 'deadline' ? 100 : undefined);
          expect(manager.getLifecycleState().status).toBe('STOPPED');
        }
        await vi.waitFor(() => expect(pidIsRunning(observed.enginePid)).toBe(false));
      } finally {
        await manager.shutdown();
        await rm(workspace, { recursive: true, force: true });
      }
    },
    30_000,
  );

  it('serves dashboard, backtest, screening and clean shutdown over the real engine process', async () => {
    const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../../../..');
    const workspace = await mkdtemp(resolve(tmpdir(), 'tideseeker-real-engine-'));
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
      const resources = resolve(workspace, '程序 A', 'resources');
      await mkdir(resources, { recursive: true });
      removeIpcHandlers = registerIpcBridge(manager, () => fakeWindow, { portableResources: resources });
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
      const history = unwrap<components['schemas']['DataSyncRunsResponse']>(await invokeApi('listDataSyncRuns'));
      const failedSync = history.items.find((row) => row.id === 'smoke-sync-failed');
      if (!failedSync) throw new Error('Synthetic sync history was not seeded');
      expect(failedSync.checkpoints.failed).toBe(1);
      expect(unwrap(await invokeApi('deleteDataSyncRun', failedSync.id, {
        expected_revision: failedSync.record_revision ?? 0,
      }))).toMatchObject({ deleted: true, id: failedSync.id });
      expect(unwrap<components['schemas']['DataSyncRunsResponse']>(
        await invokeApi('listDataSyncRuns'),
      ).items.some((row) => row.id === failedSync.id)).toBe(false);
      expect(unwrap<components['schemas']['DataCoverageResponse']>(await invokeApi('getDataCoverage'))).toEqual(coverage);
      const directory = unwrap<components['schemas']['StockDirectoryResponse']>(await invokeApi('listStockDirectory'));
      expect(directory.items.map((stock) => stock.ts_code)).toEqual(['000001.SZ', '000002.SZ', '600000.SH']);
      const records = unwrap<components['schemas']['StockDailyRecordsResponse']>(
        await invokeApi('getStockDailyRecords', '000001.SZ', { start: '2025-01-02', end: '2025-01-05' }),
      );
      expect(records.items.map((item) => item.status)).toEqual(['NON_TRADING', 'NON_TRADING', 'RECORDED', 'RECORDED']);
      expect(records.items[3]?.bar?.close).toBe(10);
      expect(records.items[0]?.bar).toBeNull();
      expect(directory.items[2]?.name).toBe('合成样本丙');
      const latestRegime = unwrap<components['schemas']['RegimeEnvelopeResponse']>(await invokeApi('getLatestRegime'));
      expect(latestRegime.regime).toBeNull();

      const firstDate = status.market_date_bounds?.start;
      const lastDate = status.market_date_bounds?.end;
      if (!firstDate || !lastDate) throw new Error('Synthetic market date bounds were not published');
      const submitted = unwrap<components['schemas']['JobEnvelopeResponse']>(await invokeApi('startBacktest', {
        strategy_id: 'a_share_mf_focus_v3', start: '2025-08-25', end: lastDate, groups: 5,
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

      // Exercise the event bridge, query serialization, Python engine and backing DB together.
      const moved = unwrap<components['schemas']['ArchiveResponse']>(await invokeApi(
        'setBacktestArchive', runId, { archived: true, expected_revision: 0 },
      ));
      expect(moved.archived_at).toBeTruthy();
      expect(unwrap<components['schemas']['BacktestsResponse']>(await invokeApi('listBacktests')).total).toBe(0);
      const trash = unwrap<components['schemas']['BacktestsResponse']>(await invokeApi('listBacktests', { archived: true }));
      expect(trash.items[0]?.run_id).toBe(runId);
      expect(unwrap<BacktestDetail>(await invokeApi('getBacktestDetail', runId)).kpis).toEqual(detail.kpis);
      const restoredBacktest = unwrap<components['schemas']['ArchiveResponse']>(await invokeApi(
        'setBacktestArchive', runId, { archived: false, expected_revision: moved.record_revision },
      ));
      expect(unwrap<components['schemas']['BacktestsResponse']>(await invokeApi('listBacktests')).total).toBe(1);

      const source = unwrap<components['schemas']['StrategyDetailResponse']>(
        await invokeApi('getStrategyDetail', 'a_share_mf_focus_v3'),
      );
      const customId = 'archive_probe';
      const custom = unwrap<components['schemas']['StrategyMutationResponse']>(await invokeApi('createStrategy', {
        id: customId, yaml_content: source.yaml_content.replace('a_share_mf_focus_v3', customId), is_active: false,
      }));
      const digest = { expected_content_hash: custom.metadata.content_hash };
      const archived = unwrap<components['schemas']['ArchiveResponse']>(await invokeApi(
        'setStrategyArchive', customId, { ...digest, archived: true, expected_revision: 0 },
      ));
      const strategies = async (archived: boolean) => unwrap<components['schemas']['StrategiesResponse']>(
        await invokeApi('listStrategies', { archived }),
      ).items.find((row) => row.id === customId);
      expect(await strategies(false)).toBeUndefined();
      expect((await strategies(true))?.archived_at).toBeTruthy();
      const restored = unwrap<components['schemas']['ArchiveResponse']>(await invokeApi('setStrategyArchive', customId, {
        ...digest, archived: false, expected_revision: archived.record_revision,
      }));
      expect((await strategies(false))?.is_active).toBe(false);
      const archivedAgain = unwrap<components['schemas']['ArchiveResponse']>(await invokeApi('setStrategyArchive', customId, {
        ...digest, archived: true, expected_revision: restored.record_revision,
      }));
      expect(unwrap(await invokeApi('deleteStrategy', customId, {
        ...digest, expected_revision: archivedAgain.record_revision,
      }))).toEqual({ deleted: true, id: customId });
      expect(await strategies(true)).toBeUndefined();

      const artifactDir = resolve(workspace, 'backtest_artifacts', runId);
      // Only the native dialogs and Electron transport are simulated here.
      // The desktop proxy, authenticated engine process and bundle IO are real.
      const transfer = await mkdtemp(resolve(tmpdir(), 'tideseeker-transfer-'));
      try {
        const filePath = resolve(transfer, '本地 工作区.tidebackup');
        pickers.showSaveDialog.mockResolvedValueOnce({ canceled: false, filePath });
        const exported = unwrap<components['schemas']['WorkspaceBackupPreview']>(
          await invokeApi('exportWorkspaceBackup', 'renderer-supplied-name-ignored'),
        );
        expect(existsSync(filePath)).toBe(true);
        expect(exported.backtests).toBe(1);
        expect(exported.file_name).toBe('本地 工作区.tidebackup');
        expect(JSON.stringify(exported)).not.toContain(transfer);
        expect(await invokeApi('restoreWorkspaceBackup', exported.preview_token)).toMatchObject({
          error: { code: 'INVALID_ARGUMENT' },
        });
        expect(pickers.showOpenDialog).not.toHaveBeenCalled();
        pickers.showOpenDialog.mockResolvedValueOnce({ canceled: false, filePaths: [filePath] });
        const preview = unwrap<components['schemas']['WorkspaceBackupPreview']>(
          await invokeApi('previewWorkspaceBackup'),
        );
        expect(preview).toEqual(exported);
        pickers.showOpenDialog.mockResolvedValueOnce({ canceled: true, filePaths: [] });
        expect(await invokeApi('previewWorkspaceBackup')).toEqual({ data: null });
        expect(await invokeApi('restoreWorkspaceBackup', preview.preview_token)).toMatchObject({
          error: { code: 'INVALID_ARGUMENT' },
        });
        pickers.showOpenDialog.mockResolvedValueOnce({ canceled: false, filePaths: [filePath] });
        expect(unwrap(await invokeApi('previewWorkspaceBackup'))).toEqual(preview);
        pickers.showOpenDialog.mockResolvedValueOnce({ canceled: true, filePaths: [] });
        expect(await invokeApi('restoreWorkspaceBackup', preview.preview_token)).toEqual({ data: null });
        pickers.showOpenDialog.mockResolvedValueOnce({ canceled: false, filePaths: [resources] });
        expect(await invokeApi('restoreWorkspaceBackup', preview.preview_token)).toMatchObject({
          error: { code: 'INVALID_ARGUMENT', message: '请选择安装目录以外的位置。' },
        });
        // Rejection happened in main: the engine was not asked to restore here.
        expect(await readdir(resources)).toEqual([]);
        pickers.showOpenDialog.mockResolvedValueOnce({ canceled: false, filePaths: [transfer] });
        const result = unwrap<components['schemas']['WorkspaceRestored']>(
          await invokeApi('restoreWorkspaceBackup', preview.preview_token),
        );
        expect(existsSync(resolve(transfer, result.folder_name, 'workspace.db'))).toBe(true);
        expect(existsSync(resolve(transfer, result.folder_name, 'backtest_artifacts', runId, 'trades.parquet'))).toBe(true);
        expect(await invokeApi('restoreWorkspaceBackup', preview.preview_token)).toMatchObject({
          error: { code: 'INVALID_ARGUMENT' },
        });
        expect(unwrap<components['schemas']['DataCoverageResponse']>(await invokeApi('getDataCoverage'))).toEqual(coverage);
        const versions = unwrap<components['schemas']['MarketVersions']>(await invokeApi('listMarketVersions'));
        expect(versions.versions.some((item) => item.protection === 'current')).toBe(true);
        expect(await invokeApi('cleanupMarketVersions', 'unapproved')).toMatchObject({
          error: { code: 'INVALID_ARGUMENT' },
        });
      } finally {
        await rm(transfer, { recursive: true, force: true });
      }
      const movedArtifact = `${artifactDir}.temporarily-missing`;
      await rename(artifactDir, movedArtifact);
      const missingArtifact = await invokeApi('getBacktestDetail', runId) as { error?: { code?: string } };
      expect(missingArtifact.error?.code).toBe('ARTIFACT_MISSING');
      await rename(movedArtifact, artifactDir);
      const backInTrash = unwrap<components['schemas']['ArchiveResponse']>(await invokeApi(
        'setBacktestArchive', runId, { archived: true, expected_revision: restoredBacktest.record_revision },
      ));
      expect(unwrap(await invokeApi('deleteBacktest', runId, {
        expected_revision: backInTrash.record_revision,
      }))).toEqual({ deleted: true, id: runId });
      expect(existsSync(artifactDir)).toBe(false);
      expect(unwrap<components['schemas']['BacktestsResponse']>(await invokeApi(
        'listBacktests', { archived: true },
      )).total).toBe(0);

      const noRegime = unwrap<ScreeningRun>(await invokeApi('runScreening', {
        strategy_id: 'a_share_mf_focus_v3', trade_date: firstDate,
      }));
      expect(noRegime.status).toBe('no_regime');
      const bearOverride = unwrap<ScreeningRun>(await invokeApi('runScreening', {
        strategy_id: 'a_share_mf_focus_v3', trade_date: firstDate, manual_override: 'BEAR_RISK_OFF',
      }));
      expect(bearOverride.status).toBe('ok');
      const screened = unwrap<ScreeningRun>(await invokeApi('runScreening', {
        strategy_id: 'a_share_mf_focus_v3', trade_date: lastDate, manual_override: 'BULL_SMALL',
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
