import { existsSync, realpathSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, dirname, isAbsolute, relative, resolve, sep } from 'node:path';

export class PortableWorkspaceError extends Error {}

// A new child of an existing junction may actually be in the app directory.
function physicalPath(path: string): string {
  const missing: string[] = [];
  let current = resolve(path);
  while (!existsSync(current)) {
    if (current === dirname(current)) throw new PortableWorkspaceError();
    missing.unshift(basename(current));
    current = dirname(current);
  }
  return resolve(realpathSync.native(current), ...missing);
}

function contains(parent: string, child: string): boolean {
  const part = relative(parent, child);
  return !isAbsolute(part) && part !== '..' && !part.startsWith('..' + sep);
}

/** A restore creates a fresh child of the chosen parent, not in the app tree. */
export function guardRestoreParent(resources: string, parent: string): void {
  if (contains(physicalPath(dirname(resources)), physicalPath(parent))) {
    throw new PortableWorkspaceError();
  }
}

// Never upgrade a source workspace solely because its variable was inherited.
export function portableWorkspace(resources: string, env: NodeJS.ProcessEnv): string {
  const target = env.TIDESEEKER_BETA_USE_WORKSPACE === '1'
    ? env.QUANT_WORKSPACE_DIR
    : resolve(homedir(), '.a-share-quant-workbench-beta');
  if (!target || !isAbsolute(target)
    || (process.platform === 'win32' && !/^[a-z]:[\\/]/i.test(target))) {
    throw new PortableWorkspaceError();
  }
  const app = physicalPath(dirname(resources));
  const workspace = physicalPath(target);
  if (contains(app, workspace) || contains(workspace, app)) throw new PortableWorkspaceError();
  return workspace;
}

export function portableLaunch(resources: string) {
  const cwd = resolve(resources, 'services/quant-engine');
  const env = { ...process.env };
  for (const key of Object.keys(env)) {
    if (['QUANT_WORKSPACE_DIR', 'TIDESEEKER_ADAPTER_PYTHON'].includes(key.toUpperCase())) delete env[key];
  }
  env.QUANT_WORKSPACE_DIR = portableWorkspace(resources, process.env);
  env.TIDESEEKER_ADAPTER_PYTHON = resolve(resources, 'services/data-adapters/runtime/python.exe');
  return {
    command: resolve(cwd, 'runtime/python.exe'),
    args: ['-I', '-B', '-X', 'utf8', '-m', 'quant_engine.main'],
    cwd,
    env,
  };
}
