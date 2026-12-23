import { spawn as nodeSpawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { createConnection } from 'node:net';
import type { Socket } from 'node:net';
import type { ChildProcessWithoutNullStreams, SpawnOptions } from 'node:child_process';
import { EventEmitter } from 'node:events';
import { createInterface } from 'node:readline';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { portableLaunch, PortableWorkspaceError } from './portable';

const STARTUP_TIMEOUT_MS = 15_000;
const SHUTDOWN_TIMEOUT_MS = 2_000;
const LOOPBACK_HOST = '127.0.0.1';

export type EngineStatus = 'STARTING' | 'READY' | 'FAILED' | 'STOPPING' | 'STOPPED';

export interface EngineLifecycleState {
  status: EngineStatus;
  message: string | null;
}

interface EngineReadyMessage {
  event: 'ENGINE_READY';
  host: string;
  port: number;
  session_token: string;
  pid: number;
}

export type SpawnProcess = (
  command: string,
  args: string[],
  options: SpawnOptions,
) => ChildProcessWithoutNullStreams;

export type KillProcessTree = (pid: number) => void;

function defaultKillProcessTree(pid: number): void {
  const killer = nodeSpawn('taskkill', ['/PID', String(pid), '/T', '/F'], {
    stdio: 'ignore',
    windowsHide: true,
    shell: false,
  });
  killer.once('error', () => undefined);
  killer.unref();
}

export interface EngineManagerOptions {
  repoRoot: string;
  portableWindows?: boolean;
  spawnProcess?: SpawnProcess;
  killProcessTree?: KillProcessTree;
  startupTimeoutMs?: number;
  shutdownTimeoutMs?: number;
  platform?: NodeJS.Platform;
}

export interface EngineConnection {
  readonly host: string;
  readonly port: number;
  readonly sessionToken: string;
}

export class EngineManager extends EventEmitter {
  private child: ChildProcessWithoutNullStreams | null = null;
  private connection: EngineConnection | null = null;
  private engineControl: { pid: number; socket: Socket; authenticated: boolean } | null = null;
  private cleanupPromise: Promise<void> | null = null;
  private lifecycle: EngineLifecycleState = { status: 'STOPPED', message: null };
  private startupTimer: NodeJS.Timeout | null = null;
  private startPromise: Promise<EngineLifecycleState> | null = null;
  private resolveStart: ((state: EngineLifecycleState) => void) | null = null;
  private restartPromise: Promise<EngineLifecycleState> | null = null;
  private stoppingPromise: Promise<void> | null = null;
  private readonly spawnProcess: SpawnProcess;
  private readonly killProcessTree: KillProcessTree;
  private readonly startupTimeoutMs: number;
  private readonly shutdownTimeoutMs: number;
  private readonly platform: NodeJS.Platform;
  private stderrTail = '';

  public constructor(private readonly options: EngineManagerOptions) {
    super();
    this.spawnProcess = options.spawnProcess ?? ((command, args, spawnOptions) => (
      nodeSpawn(command, args, spawnOptions) as ChildProcessWithoutNullStreams
    ));
    this.killProcessTree = options.killProcessTree ?? defaultKillProcessTree;
    this.startupTimeoutMs = options.startupTimeoutMs ?? STARTUP_TIMEOUT_MS;
    this.shutdownTimeoutMs = options.shutdownTimeoutMs ?? SHUTDOWN_TIMEOUT_MS;
    this.platform = options.platform ?? process.platform;
  }

  public getLifecycleState(): EngineLifecycleState {
    return { ...this.lifecycle };
  }

  public onLifecycleChange(listener: (state: EngineLifecycleState) => void): () => void {
    this.on('lifecycle-change', listener);
    return () => this.off('lifecycle-change', listener);
  }

  public async start(): Promise<EngineLifecycleState> {
    if (this.cleanupPromise) await this.cleanupPromise;
    if (this.lifecycle.status === 'READY') return this.getLifecycleState();
    if (this.startPromise) return this.startPromise;
    if (this.lifecycle.status === 'STOPPING') {
      return { status: 'FAILED', message: '引擎正在关闭，请稍后重试。' };
    }

    this.setLifecycle({ status: 'STARTING', message: null });
    const pendingStart = new Promise<EngineLifecycleState>((resolveStart) => {
      this.resolveStart = resolveStart;
    });
    this.startPromise = pendingStart;

    try {
      const { command, args, cwd, env } = this.options.portableWindows
        ? portableLaunch(this.options.repoRoot)
        : { ...this.resolveLaunchCommand(), env: process.env };
      const owner = randomBytes(32).toString('hex');
      const child = this.spawnProcess(command, args, {
        cwd,
        env: { ...env, TIDESEEKER_ENGINE_OWNER: owner },
        stdio: ['pipe', 'pipe', 'pipe'],
        windowsHide: true,
        shell: false,
      });
      this.child = child;
      this.attachChild(child, owner);
      this.startupTimer = setTimeout(() => {
        if (this.child !== child || this.lifecycle.status !== 'STARTING') return;
        this.child = null;
        this.connection = null;
        this.setLifecycle({
          status: 'FAILED',
          message: '引擎启动超时。请检查本机 Python 环境与工作区日志后重试。',
        });
        this.finishStart();
        void this.stopOwnedEngine(child);
      }, this.startupTimeoutMs);
    } catch (error) {
      this.setLifecycle({
        status: 'FAILED',
        message: error instanceof PortableWorkspaceError
          ? 'Beta 工作区必须是应用目录之外的独立本地绝对路径。请指定备份副本。'
          : '引擎无法启动。请检查本机 Python 环境与工作区日志后重试。',
      });
      this.finishStart();
    }

    return pendingStart;
  }

  public getConnection(): EngineConnection | null {
    if (this.lifecycle.status !== 'READY' || !this.connection) return null;
    return { ...this.connection };
  }

  public restart(): Promise<EngineLifecycleState> {
    if (this.restartPromise) {
      return Promise.reject(new Error('ENGINE_RESTART_IN_PROGRESS'));
    }
    const restart = (async () => {
      await this.shutdown();
      return this.start();
    })();
    this.restartPromise = restart.finally(() => {
      this.restartPromise = null;
    });
    return this.restartPromise;
  }

  public shutdown(timeoutMs = this.shutdownTimeoutMs): Promise<void> {
    if (this.stoppingPromise) return this.stoppingPromise;
    const child = this.child;
    this.connection = null;
    this.clearStartupTimer();
    if (!child) {
      return (this.cleanupPromise ?? Promise.resolve()).then(() => {
        this.setLifecycle({ status: 'STOPPED', message: null });
        this.finishStart();
      });
    }

    this.setLifecycle({ status: 'STOPPING', message: null });
    this.stoppingPromise = new Promise<void>((resolveStop) => {
      let complete = false;
      const finish = () => {
        if (complete) return;
        complete = true;
        clearTimeout(timer);
        child.off('exit', onExit);
        if (this.child === child) this.child = null;
        this.connection = null;
        this.setLifecycle({ status: 'STOPPED', message: null });
        this.finishStart();
        resolveStop();
      };
      const onExit = () => {
        void this.stopOwnedEngine(child, false).finally(finish);
      };
      const timer = setTimeout(() => {
        void this.stopOwnedEngine(child).finally(finish);
      }, timeoutMs);
      child.once('exit', onExit);
      try {
        child.stdin.end();
      } catch {
        void this.stopOwnedEngine(child).finally(finish);
      }
    }).finally(() => {
      this.stoppingPromise = null;
    });
    return this.stoppingPromise;
  }

  private attachChild(child: ChildProcessWithoutNullStreams, owner: string): void {
    let handshakeAccepted = false;
    let stdoutReaderClosed = false;
    const stdout = createInterface({ input: child.stdout, crlfDelay: Infinity });
    const closeHandshakeReader = () => {
      if (stdoutReaderClosed) return;
      stdoutReaderClosed = true;
      stdout.close();
      child.stdout.resume();
    };
    this.stderrTail = '';
    let pendingReady: EngineReadyMessage | null = null;
    const finishHandshake = () => {
      if (handshakeAccepted || this.child !== child || this.lifecycle.status !== 'STARTING' || !pendingReady) return;
      const ready = pendingReady;
      if (this.engineControl && !this.engineControl.authenticated) return;
      handshakeAccepted = true;
      closeHandshakeReader();
      this.connection = { host: ready.host, port: ready.port, sessionToken: ready.session_token };
      this.clearStartupTimer();
      this.setLifecycle({ status: 'READY', message: null });
      this.finishStart();
    };
    stdout.on('line', (line) => {
      if (handshakeAccepted) return;
      if (this.acceptControl(line, child, owner, finishHandshake)) return;
      const ready = this.parseReadyLine(line);
      if (!ready) return;
      if (ready.host !== LOOPBACK_HOST || ready.port < 1 || ready.port > 65535
        || (this.engineControl?.pid ?? child.pid) !== ready.pid) {
        this.failHandshake(child);
        return;
      }
      pendingReady = ready;
      finishHandshake();
    });

    // Keep stderr drained while retaining a bounded tail for local diagnostics.
    child.stderr.on('data', (chunk: Buffer | string) => {
      this.stderrTail = `${this.stderrTail}${chunk.toString()}`.slice(-1_024);
    });
    child.once('error', (error: NodeJS.ErrnoException) => {
      if (this.child !== child) return;
      closeHandshakeReader();
      this.child = null;
      const errorCode = typeof error.code === 'string' ? error.code : 'UNKNOWN';
      console.error('[TideSeeker] Engine process error', {
        code: errorCode,
        stderrTail: this.stderrTail,
      });
      this.connection = null;
      void this.stopOwnedEngine(child);
      this.clearStartupTimer();
      this.setLifecycle({
        status: 'FAILED',
        message: `引擎进程发生错误（${errorCode}）。请检查本机工作区日志后重试。`,
      });
      this.finishStart();
    });
    child.once('exit', (code, signal) => {
      closeHandshakeReader();
      if (this.child !== child) return;
      const wasStopping = this.lifecycle.status === 'STOPPING';
      if (!wasStopping) {
        console.error('[TideSeeker] Engine process exited unexpectedly', {
          code,
          signal,
          stderrTail: this.stderrTail,
        });
      }
      this.child = null;
      this.connection = null;
      this.clearStartupTimer();
      if (!wasStopping) {
        void this.stopOwnedEngine(child, false);
        this.setLifecycle({ status: 'FAILED', message: '引擎进程已退出。请检查本机工作区日志后重试。' });
        this.finishStart();
      }
    });
  }

  private parseReadyLine(line: string): EngineReadyMessage | null {
    const start = line.indexOf('{');
    if (start < 0) return null;
    try {
      const parsed: unknown = JSON.parse(line.slice(start));
      if (!parsed || typeof parsed !== 'object') return null;
      const value = parsed as Partial<EngineReadyMessage>;
      if (
        value.event !== 'ENGINE_READY'
        || typeof value.host !== 'string'
        || typeof value.port !== 'number'
        || typeof value.session_token !== 'string'
        || value.session_token.length === 0
        || typeof value.pid !== 'number'
        || !Number.isInteger(value.pid)
      ) return null;
      return value as EngineReadyMessage;
    } catch {
      return null;
    }
  }

  private failHandshake(child: ChildProcessWithoutNullStreams): void {
    if (this.child !== child) return;
    this.child = null;
    this.connection = null;
    this.clearStartupTimer();
    this.setLifecycle({ status: 'FAILED', message: '引擎返回了无效的就绪信息。请查看工作区日志。' });
    this.finishStart();
    void this.stopOwnedEngine(child);
  }

  private resolveLaunchCommand(): { command: string; args: string[]; cwd: string } {
    const serviceDir = resolve(this.options.repoRoot, 'services/quant-engine');
    const configuredPython = process.env.TIDESEEKER_ENGINE_PYTHON;
    const windows = this.platform === 'win32';
    const localPython = resolve(
      serviceDir,
      '.venv',
      windows ? 'Scripts' : 'bin',
      windows ? 'python.exe' : 'python',
    );
    if (configuredPython) return { command: configuredPython, args: ['-m', 'quant_engine.main'], cwd: serviceDir };
    if (existsSync(localPython)) return { command: localPython, args: ['-m', 'quant_engine.main'], cwd: serviceDir };
    return {
      command: windows ? 'uv.exe' : 'uv',
      args: ['run', '--no-sync', '--quiet', '--directory', serviceDir, 'python', '-m', 'quant_engine.main'],
      cwd: serviceDir,
    };
  }

  private acceptControl(
    line: string, child: ChildProcessWithoutNullStreams, owner: string, authenticated: () => void,
  ): boolean {
    if (!line.startsWith('{"event": "ENGINE_CONTROL",')) return false;
    try {
      const { pid, port } = JSON.parse(line) as { pid: number; port: number };
      if (this.child !== child || this.engineControl || !Number.isInteger(pid) || pid <= 0
        || !Number.isInteger(port) || port < 1 || port > 65535) {
        this.failHandshake(child);
        return true;
      }
      const socket = createConnection({ host: LOOPBACK_HOST, port });
      const control = { pid, socket, authenticated: false };
      this.engineControl = control;
      socket.setEncoding('utf8');
      socket.once('connect', () => socket.write(owner + '\n'));
      let response = '';
      socket.on('data', (chunk: string) => {
        response += chunk;
        if (response === 'owned\n') {
          control.authenticated = true;
          authenticated();
        } else if (!'owned\n'.startsWith(response)) {
          socket.destroy();
          this.failHandshake(child);
        }
      });
      socket.on('error', (error: NodeJS.ErrnoException) => {
        console.error('[TideSeeker] Engine ownership channel failed', { code: error.code });
        if (!control.authenticated) this.failHandshake(child);
      });
      socket.once('close', () => {
        if (!control.authenticated) this.failHandshake(child);
      });
    } catch {
      this.failHandshake(child);
    }
    return true;
  }

  private forceTerminatePid(pid: number | undefined): void {
    if (this.platform !== 'win32' || typeof pid !== 'number' || !Number.isInteger(pid) || pid <= 0) return;
    try { this.killProcessTree(pid); } catch { /* Best-effort tree cleanup. */ }
  }

  private stopOwnedEngine(child: ChildProcessWithoutNullStreams, forceChild = true): Promise<void> {
    if (this.cleanupPromise) return this.cleanupPromise;
    const control = this.engineControl;
    this.engineControl = null;
    if (forceChild && child.exitCode == null && child.signalCode == null) {
      this.forceTerminatePid(child.pid);
      try { child.kill('SIGKILL'); } catch { /* The owned handle may already have exited. */ }
    }
    if (control?.authenticated && forceChild && control.pid !== child.pid) {
      this.forceTerminatePid(control.pid);
    }
    if (!control || control.socket.closed) return Promise.resolve();
    const { socket } = control;
    this.cleanupPromise = new Promise<void>((done) => {
      const finish = () => {
        clearTimeout(timer);
        done();
      };
      const timer = setTimeout(() => {
        socket.off('close', finish);
        socket.destroy();
        if (control.authenticated) this.forceTerminatePid(control.pid);
        console.error('[TideSeeker] Engine ownership channel did not close before the cleanup deadline', {
          authenticated: control.authenticated,
        });
        done();
      }, Math.min(250, this.shutdownTimeoutMs));
      socket.once('close', finish);
      socket.end();
    }).finally(() => { this.cleanupPromise = null; });
    return this.cleanupPromise;
  }

  private setLifecycle(state: EngineLifecycleState): void {
    this.lifecycle = state;
    this.emit('lifecycle-change', this.getLifecycleState());
  }

  private finishStart(): void {
    this.clearStartupTimer();
    const resolveStart = this.resolveStart;
    this.resolveStart = null;
    this.startPromise = null;
    resolveStart?.(this.getLifecycleState());
  }

  private clearStartupTimer(): void {
    if (this.startupTimer) clearTimeout(this.startupTimer);
    this.startupTimer = null;
  }
}

export interface QuitApp {
  on(event: 'before-quit', listener: (event: { preventDefault(): void }) => void): void;
  on(event: 'window-all-closed', listener: () => void): void;
  quit(): void;
}

export interface QuitSignalSource {
  once(event: 'SIGINT' | 'SIGTERM', listener: () => void): unknown;
}

export function attachQuitHandlers(
  app: QuitApp,
  engine: EngineManager,
  exit: (code: number) => void,
  signals: QuitSignalSource = process,
): void {
  let isQuitting = false;
  const beginQuit = () => {
    if (isQuitting) return;
    isQuitting = true;
    void engine.shutdown(SHUTDOWN_TIMEOUT_MS).finally(() => exit(0));
  };
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', (event) => {
    event.preventDefault();
    beginQuit();
  });
  signals.once('SIGINT', beginQuit);
  signals.once('SIGTERM', beginQuit);
}
