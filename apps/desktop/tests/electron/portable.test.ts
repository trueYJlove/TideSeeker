// @vitest-environment node
import { mkdirSync, mkdtempSync, realpathSync, rmSync, symlinkSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { resolve } from 'node:path';
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest';
import { guardRestoreParent, portableLaunch, portableWorkspace, PortableWorkspaceError } from '../../electron/portable';

const root = realpathSync.native(mkdtempSync(resolve(tmpdir(), 'ts-beta-')));
const resources = resolve(root, '程序 A', 'resources');
mkdirSync(resources, { recursive: true });
afterEach(() => { vi.unstubAllEnvs(); });
afterAll(() => rmSync(root, { recursive: true, force: true }));

describe('Windows portable runtime', () => {
  it('selects both packaged interpreters and an isolated workspace without PATH fallback', () => {
    vi.stubEnv('QUANT_WORKSPACE_DIR', resolve(root, 'production'));
    vi.stubEnv('TIDESEEKER_ENGINE_PYTHON', 'developer.exe');
    vi.stubEnv('TIDESEEKER_ADAPTER_PYTHON', 'developer.exe');
    vi.stubEnv('TIDESEEKER_BETA_USE_WORKSPACE', undefined);
    const launch = portableLaunch(resources);
    expect(launch.command).toBe(resolve(resources, 'services/quant-engine/runtime/python.exe'));
    expect(launch.args).toEqual(['-I', '-B', '-X', 'utf8', '-m', 'quant_engine.main']);
    expect(launch.env.TIDESEEKER_ADAPTER_PYTHON).toBe(resolve(resources, 'services/data-adapters/runtime/python.exe'));
    expect(launch.env.QUANT_WORKSPACE_DIR).toBe(resolve(realpathSync.native(homedir()), '.a-share-quant-workbench-beta'));
  });

  it('rejects restore destination parents in the program directory', () => {
    for (const parent of [resolve(resources, '..'), resources, resolve(resources, 'nested')]) {
      expect(() => guardRestoreParent(resources, parent)).toThrow(PortableWorkspaceError);
    }
    for (const parent of [root, resolve(root, '备份工作区')]) {
      expect(() => guardRestoreParent(resources, parent)).not.toThrow();
    }
  });

  it('accepts only explicit external copies, including when the workspace does not exist yet', () => {
    const select = (target: string) => portableWorkspace(resources,
      { TIDESEEKER_BETA_USE_WORKSPACE: '1', QUANT_WORKSPACE_DIR: target });
    const copy = resolve(root, '工作区副本');
    expect(select(copy)).toBe(copy);
    for (const path of ['', 'relative', root, resources, resolve(resources, '..', 'nested')]) {
      expect(() => select(path)).toThrow(PortableWorkspaceError);
    }
    const link = resolve(root, 'alias');
    symlinkSync(resources, link, 'junction');
    expect(() => select(resolve(link, 'new'))).toThrow(PortableWorkspaceError);
  });
});
