import { execFile as nodeExecFile, spawn as nodeSpawn } from 'node:child_process';
import type { ChildProcessWithoutNullStreams, SpawnOptions } from 'node:child_process';
import { EventEmitter } from 'node:events';
import { promisify } from 'node:util';
import { createInterface } from 'node:readline';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';

const execFile = promisify(nodeExecFile);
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

export type KillTree = (pid: number) => Promise<void>;

export interface EngineManagerOptions {
  repoRoot: string;
  spawnProcess?: SpawnProcess;
  killTree?: KillTree;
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
  private readyPid: number | null = null;
  private lifecycle: EngineLifecycleState = { status: 'STOPPED', message: null };
  private startupTimer: NodeJS.Timeout | null = null;
  private startPromise: Promise<EngineLifecycleState> | null = null;
  private resolveStart: ((state: EngineLifecycleState) => void) | null = null;
  private restartPromise: Promise<EngineLifecycleState> | null = null;
  private stoppingPromise: Promise<void> | null = null;
  private readonly spawnProcess: SpawnProcess;
  private readonly killTree: KillTree;
  private readonly startupTimeoutMs: number;
  private readonly shutdownTimeoutMs: number;
  private readonly platform: NodeJS.Platform;
  private stderrTail = '';

  public constructor(private readonly options: EngineManagerOptions) {
    super();
    this.spawnProcess = options.spawnProcess ?? ((command, args, spawnOptions) => (
      nodeSpawn(command, args, spawnOptions) as ChildProcessWithoutNullStreams
    ));
    this.killTree = options.killTree ?? ((pid) => this.killProcessTree(pid));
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
      const { command, args, cwd } = this.resolveLaunchCommand();
      const child = this.spawnProcess(command, args, {
        cwd,
        env: process.env,
        stdio: ['pipe', 'pipe', 'pipe'],
        windowsHide: true,
        shell: false,
      });
      this.child = child;
      this.attachChild(child);
      this.startupTimer = setTimeout(() => {
        if (this.child !== child || this.lifecycle.status !== 'STARTING') return;
        this.connection = null;
        this.readyPid = null;
        this.setLifecycle({
          status: 'FAILED',
          message: '引擎启动超时。请检查本机 Python 环境与工作区日志后重试。',
        });
        this.finishStart();
        void this.killChildTree(child);
      }, this.startupTimeoutMs);
    } catch {
      this.setLifecycle({
        status: 'FAILED',
        message: '引擎无法启动。请检查本机 Python 环境与工作区日志后重试。',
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
    const enginePid = this.readyPid;
    this.connection = null;
    this.clearStartupTimer();
    if (!child) {
      this.readyPid = null;
      this.setLifecycle({ status: 'STOPPED', message: null });
      this.finishStart();
      return Promise.resolve();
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
        this.readyPid = null;
        this.setLifecycle({ status: 'STOPPED', message: null });
        this.finishStart();
        resolveStop();
      };
      const onExit = () => finish();
      const timer = setTimeout(() => {
        void this.killChildTree(child, enginePid).finally(finish);
      }, timeoutMs);
      child.once('exit', onExit);
      try {
        child.stdin.end();
      } catch {
        void this.killChildTree(child, enginePid).finally(finish);
      }
    }).finally(() => {
      this.stoppingPromise = null;
    });
    return this.stoppingPromise;
  }

  private attachChild(child: ChildProcessWithoutNullStreams): void {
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
    stdout.on('line', (line) => {
      if (handshakeAccepted) return;
      const ready = this.parseReadyLine(line);
      if (!ready) return;
      if (ready.host !== LOOPBACK_HOST || ready.port < 1 || ready.port > 65535) {
        this.failHandshake(child);
        return;
      }
      handshakeAccepted = true;
      closeHandshakeReader();
      this.connection = {
        host: ready.host,
        port: ready.port,
        sessionToken: ready.session_token,
      };
      this.readyPid = ready.pid;
      this.clearStartupTimer();
      this.setLifecycle({ status: 'READY', message: null });
      this.finishStart();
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
      this.readyPid = null;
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
      this.readyPid = null;
      this.clearStartupTimer();
      this.setLifecycle(wasStopping
        ? { status: 'STOPPED', message: null }
        : { status: 'FAILED', message: '引擎进程已退出。请检查本机工作区日志后重试。' });
      this.finishStart();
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
    this.connection = null;
    this.readyPid = null;
    this.clearStartupTimer();
    this.setLifecycle({ status: 'FAILED', message: '引擎返回了无效的就绪信息。请查看工作区日志。' });
    this.finishStart();
    void this.killChildTree(child);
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

  private async killChildTree(
    child: ChildProcessWithoutNullStreams,
    readyPid = this.readyPid,
  ): Promise<void> {
    const pids = new Set<number>();
    if (typeof child.pid === 'number' && child.pid > 0) pids.add(child.pid);
    if (readyPid && readyPid > 0) pids.add(readyPid);
    await Promise.allSettled([...pids].map((pid) => this.killTree(pid)));
    try {
      child.kill('SIGKILL');
    } catch {
      // The child may have exited between timeout and the force-kill attempt.
    }
  }

  private async killProcessTree(pid: number): Promise<void> {
    if (this.platform === 'win32') {
      try {
        await execFile('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true });
      } catch {
        // Ignore already-exited processes; continue killing the other PID.
      }
      return;
    }
    try {
      process.kill(pid, 'SIGKILL');
    } catch {
      // Ignore an exited process.
    }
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
