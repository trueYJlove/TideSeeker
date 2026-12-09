import { describe, expect, it, vi } from 'vitest';

const electronState = vi.hoisted(() => ({
  handlers: new Map<string, unknown>(),
  exposed: null as unknown,
}));

vi.mock('electron', () => ({
  ipcMain: {
    handle: vi.fn((channel: string, handler: unknown) => electronState.handlers.set(channel, handler)),
    removeHandler: vi.fn((channel: string) => electronState.handlers.delete(channel)),
  },
  contextBridge: {
    exposeInMainWorld: vi.fn((_name: string, bridge: unknown) => { electronState.exposed = bridge; }),
  },
  ipcRenderer: {
    invoke: vi.fn(),
    on: vi.fn(),
    removeListener: vi.fn(),
  },
}));

import type { DesktopBridge } from '../../src/shared/ipc-contract';
import { createApiProxy } from '../../electron/api-proxy';
import { registerIpcBridge } from '../../electron/ipc-bridge';
import type { EngineManager } from '../../electron/engine-manager';

describe('IPC API method contract', () => {
  it('keeps contract, proxy, main bridge and preload method keys aligned', async () => {
    electronState.handlers.clear();
    electronState.exposed = null;
    const engine = {
      getConnection: () => null,
      getLifecycleState: () => ({ status: 'READY', message: null }),
      restart: async () => ({ status: 'READY', message: null }),
      onLifecycleChange: () => () => undefined,
    } as unknown as EngineManager;
    const dispose = registerIpcBridge(engine, () => null);
    await import('../../electron/preload');

    const proxyKeys = Object.keys(createApiProxy(engine)).sort();
    const bridgeKeys = [...electronState.handlers.keys()]
      .filter((channel) => channel.startsWith('api:'))
      .map((channel) => channel.slice('api:'.length))
      .sort();
    const exposed = electronState.exposed as DesktopBridge | null;
    expect(exposed).not.toBeNull();
    const preloadKeys = Object.keys(exposed!.api).sort();

    expect(proxyKeys).toHaveLength(30);
    expect(bridgeKeys).toEqual(proxyKeys);
    expect(preloadKeys).toEqual(proxyKeys);
    dispose();
  });
});
