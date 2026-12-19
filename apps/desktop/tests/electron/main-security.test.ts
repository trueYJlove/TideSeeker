import { beforeEach, describe, expect, it, vi } from 'vitest';

type EventHandler = (...args: unknown[]) => void;

const mocks = vi.hoisted(() => {
  const webContentsHandlers = new Map<string, EventHandler>();
  const appHandlers = new Map<string, EventHandler>();
  let windowOpenHandler: ((details: unknown) => unknown) | null = null;
  let permissionHandler: ((wc: unknown, perm: string, cb: (allowed: boolean) => void) => void) | null = null;
  let lastWindowOptions: Record<string, unknown> | null = null;

  const browserWindow = {
    isDestroyed: () => false,
    isMinimized: () => false,
    restore: vi.fn(),
    show: vi.fn(),
    focus: vi.fn(),
    setMenuBarVisibility: vi.fn(),
    setTitleBarOverlay: vi.fn(),
    setBackgroundColor: vi.fn(),
    loadFile: vi.fn(async () => undefined),
    loadURL: vi.fn(async () => undefined),
    once: vi.fn(),
    on: vi.fn(),
    webContents: {
      on: vi.fn((event: string, handler: EventHandler) => {
        webContentsHandlers.set(event, handler);
      }),
      setWindowOpenHandler: vi.fn((handler: (details: unknown) => unknown) => {
        windowOpenHandler = handler;
      }),
    },
  };

  return {
    webContentsHandlers,
    appHandlers,
    getWindowOpenHandler: () => windowOpenHandler,
    getPermissionHandler: () => permissionHandler,
    getLastWindowOptions: () => lastWindowOptions,
    browserWindow,
    reset: () => {
      webContentsHandlers.clear();
      appHandlers.clear();
      windowOpenHandler = null;
      permissionHandler = null;
      lastWindowOptions = null;
    },
    setLastWindowOptions: (options: Record<string, unknown>) => {
      lastWindowOptions = options;
    },
    setPermissionHandler: (handler: (wc: unknown, perm: string, cb: (allowed: boolean) => void) => void) => {
      permissionHandler = handler;
    },
  };
});

const electronMock = vi.hoisted(() => ({
  app: {
    requestSingleInstanceLock: vi.fn(() => true),
    setAppUserModelId: vi.fn(),
    getAppPath: vi.fn(() => 'C:\\app'),
    isPackaged: true,
    quit: vi.fn(),
    exit: vi.fn(),
    on: vi.fn((event: string, handler: EventHandler) => {
      mocks.appHandlers.set(event, handler);
    }),
    whenReady: vi.fn(() => Promise.resolve()),
  },
  BrowserWindow: vi.fn(function BrowserWindowMock(options: Record<string, unknown>) {
    mocks.setLastWindowOptions(options);
    return mocks.browserWindow;
  }),
  dialog: {
    showMessageBoxSync: vi.fn(() => 0),
  },
  Menu: {
    setApplicationMenu: vi.fn(),
  },
  nativeTheme: {
    shouldUseDarkColors: false,
  },
  session: {
    defaultSession: {
      setPermissionRequestHandler: vi.fn((handler: (wc: unknown, perm: string, cb: (allowed: boolean) => void) => void) => {
        mocks.setPermissionHandler(handler);
      }),
      webRequest: {
        onHeadersReceived: vi.fn(),
      },
    },
  },
}));

vi.mock('electron', () => electronMock);
vi.mock('../../electron/engine-manager', () => ({
  EngineManager: class MockEngineManager {
    public start = vi.fn(async () => ({ status: 'READY', message: null }));
  },
  attachQuitHandlers: vi.fn(),
}));
vi.mock('../../electron/ipc-bridge', () => ({
  registerIpcBridge: vi.fn(() => () => undefined),
}));

describe('Electron main window security baseline', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.resetModules();
    mocks.reset();
  });

  it('enforces sandbox flags, single-instance lock, denied permissions, navigation blocks, and unload guard', async () => {
    await import('../../electron/main');
    await new Promise((resolve) => setImmediate(resolve));

    expect(electronMock.app.requestSingleInstanceLock).toHaveBeenCalledOnce();
    expect(electronMock.session.defaultSession.setPermissionRequestHandler).toHaveBeenCalledOnce();

    const permissionCallback = vi.fn();
    mocks.getPermissionHandler()?.(null, 'media', permissionCallback);
    expect(permissionCallback).toHaveBeenCalledWith(false);

    const options = mocks.getLastWindowOptions();
    expect(options?.webPreferences).toMatchObject({
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    });

    const webviewEvent = { preventDefault: vi.fn() };
    mocks.webContentsHandlers.get('will-attach-webview')?.(webviewEvent);
    expect(webviewEvent.preventDefault).toHaveBeenCalledOnce();

    expect(mocks.getWindowOpenHandler()?.({ url: 'https://example.com' })).toEqual({ action: 'deny' });

    const navEvent = { preventDefault: vi.fn() };
    mocks.webContentsHandlers.get('will-navigate')?.(navEvent, 'https://example.com');
    expect(navEvent.preventDefault).toHaveBeenCalledOnce();

    const redirectEvent = { preventDefault: vi.fn() };
    mocks.webContentsHandlers.get('will-redirect')?.(redirectEvent, 'https://example.com');
    expect(redirectEvent.preventDefault).toHaveBeenCalledOnce();

    const stayEvent = { preventDefault: vi.fn() };
    electronMock.dialog.showMessageBoxSync.mockReturnValueOnce(0);
    mocks.webContentsHandlers.get('will-prevent-unload')?.(stayEvent);
    expect(stayEvent.preventDefault).not.toHaveBeenCalled();

    const leaveEvent = { preventDefault: vi.fn() };
    electronMock.dialog.showMessageBoxSync.mockReturnValueOnce(1);
    mocks.webContentsHandlers.get('will-prevent-unload')?.(leaveEvent);
    expect(leaveEvent.preventDefault).toHaveBeenCalledOnce();
  });
});
