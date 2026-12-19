import { app, BrowserWindow, dialog, Menu, nativeTheme, session } from 'electron';
import { existsSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { EngineManager, attachQuitHandlers } from './engine-manager';
import { registerIpcBridge } from './ipc-bridge';

import { productionRendererPolicy } from './renderer-policy';

const hasSingleInstance = app.requestSingleInstanceLock();

if (!hasSingleInstance) {
  app.quit();
} else {
  if (process.platform === 'win32') app.setAppUserModelId('com.tideseeker.desktop');
  const TITLEBAR_HEIGHT = 40;
  const WINDOW_THEME_COLORS = {
    light: { background: '#f2f5f7', symbol: '#0d1b24' },
    dark: { background: '#0b1117', symbol: '#eaf2f8' },
  } as const;
  const appRoot = resolve(app.getAppPath());
  const portableWindows = app.isPackaged && process.platform === 'win32';
  const repoRoot = portableWindows
    ? process.resourcesPath
    : process.env.TIDESEEKER_REPO_ROOT ?? (app.isPackaged ? process.resourcesPath : resolve(appRoot, '../..'));
  const engine = new EngineManager({ repoRoot, portableWindows });
  let mainWindow: BrowserWindow | null = null;

  const rendererUrl = app.isPackaged ? undefined : process.env.ELECTRON_RENDERER_URL;
  const rendererOrigin = rendererUrl ? new URL(rendererUrl).origin : null;
  if (rendererUrl) {
    const devUrl = new URL(rendererUrl);
    if (devUrl.protocol !== 'http:' || !['127.0.0.1', 'localhost', '[::1]'].includes(devUrl.hostname)) {
      throw new Error('ELECTRON_RENDERER_URL must point to a local HTTP origin.');
    }
  }
  const productionHtml = resolve(appRoot, 'out/renderer/index.html');

  function applyContentSecurityPolicy(): void {
    const developmentSources = rendererOrigin
      ? `${rendererOrigin} ${rendererOrigin.replace(/^http/, 'ws')}`
      : '';
    const policy = app.isPackaged
      ? `${productionRendererPolicy}; frame-ancestors 'none'`
      : `default-src 'self'; script-src 'self' 'unsafe-inline'${rendererOrigin ? ` ${rendererOrigin}` : ''}; style-src 'self' 'unsafe-inline'${rendererOrigin ? ` ${rendererOrigin}` : ''}; img-src 'self' data: blob:; connect-src 'self'${developmentSources ? ` ${developmentSources}` : ''}; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`;

    session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
      const headers = { ...details.responseHeaders };
      for (const key of Object.keys(headers)) {
        if (key.toLowerCase() === 'content-security-policy') delete headers[key];
      }
      headers['Content-Security-Policy'] = [policy];
      callback({ responseHeaders: headers });
    });
  }

  const preferredIcon = resolve(
    appRoot,
    process.platform === 'win32' ? 'build/icon.ico' : 'build/icon.png',
  );
  const fallbackIcon = resolve(appRoot, 'build/icon.png');
  const windowIcon = existsSync(preferredIcon)
    ? preferredIcon
    : existsSync(fallbackIcon)
      ? fallbackIcon
      : undefined;

  function applyWindowTheme(window: BrowserWindow | null, theme: 'light' | 'dark'): void {
    if (!window || window.isDestroyed()) return;
    const colors = WINDOW_THEME_COLORS[theme];
    window.setBackgroundColor(colors.background);
    if (process.platform === 'win32' && typeof window.setTitleBarOverlay === 'function') {
      window.setTitleBarOverlay({
        color: '#00000000',
        symbolColor: colors.symbol,
        height: TITLEBAR_HEIGHT,
      });
    }
  }

  function createWindow(): BrowserWindow {
    const initialTheme = nativeTheme.shouldUseDarkColors ? 'dark' : 'light';
    const window = new BrowserWindow({
      width: 1440,
      height: 920,
      minWidth: 1080,
      minHeight: 700,
      show: false,
      backgroundColor: WINDOW_THEME_COLORS[initialTheme].background,
      title: 'TideSeeker 寻潮者',
      autoHideMenuBar: true,
      titleBarStyle: process.platform === 'darwin'
        ? 'hiddenInset'
        : process.platform === 'win32'
          ? 'hidden'
          : 'default',
      ...(process.platform === 'win32'
        ? {
            titleBarOverlay: {
              color: '#00000000',
              symbolColor: WINDOW_THEME_COLORS[initialTheme].symbol,
              height: TITLEBAR_HEIGHT,
            },
          }
        : {}),
      ...(windowIcon ? { icon: windowIcon } : {}),
      webPreferences: {
        preload: resolve(dirname(fileURLToPath(import.meta.url)), '../preload/preload.cjs'),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        webSecurity: true,
      },
    });

    const initialUrl = !app.isPackaged && rendererUrl
      ? rendererUrl
      : pathToFileURL(productionHtml).href;
    const normalizedInitialUrl = new URL(initialUrl).href;
    const isAllowedNavigation = (targetUrl: string): boolean => {
      try {
        const target = new URL(targetUrl);
        if (!app.isPackaged && rendererOrigin) {
          return (target.protocol === 'http:' || target.protocol === 'https:')
            && target.origin === rendererOrigin;
        }
        return target.href === normalizedInitialUrl;
      } catch {
        return false;
      }
    };
    const blockUntrustedNavigation = (event: { preventDefault(): void }, targetUrl: string) => {
      if (!isAllowedNavigation(targetUrl)) event.preventDefault();
    };
    window.webContents.on('will-navigate', blockUntrustedNavigation);
    window.webContents.on('will-redirect', blockUntrustedNavigation);
    window.webContents.on('will-attach-webview', (event) => event.preventDefault());
    window.webContents.on('will-prevent-unload', (event) => {
      const choice = dialog.showMessageBoxSync(window, {
        type: 'question',
        buttons: ['留在当前页', '放弃并关闭'],
        defaultId: 0,
        cancelId: 0,
        title: '未保存的草稿',
        message: '当前有尚未保存的策略修改，确定要关闭窗口吗？',
      });
      if (choice === 1) event.preventDefault();
    });
    window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    window.once('ready-to-show', () => window.show());
    window.on('closed', () => {
      if (mainWindow === window) mainWindow = null;
    });
    if (process.platform !== 'darwin') window.setMenuBarVisibility(false);
    if (!app.isPackaged && rendererUrl) void window.loadURL(rendererUrl);
    else void window.loadFile(productionHtml);
    return window;
  }

  function openMainWindow(): void {
    if (mainWindow && !mainWindow.isDestroyed()) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
      return;
    }
    mainWindow = createWindow();
  }

  attachQuitHandlers(app, engine, (code) => {
    app.exit(code);
  });

  app.on('second-instance', () => openMainWindow());
  app.on('activate', () => openMainWindow());
  app.whenReady().then(async () => {
    if (process.platform !== 'darwin') Menu.setApplicationMenu(null);
    session.defaultSession.setPermissionRequestHandler((_webContents, _permission, callback) => callback(false));
    applyContentSecurityPolicy();
    registerIpcBridge(engine, () => mainWindow, {
      setTheme: (theme) => applyWindowTheme(mainWindow, theme),
      ...(portableWindows ? { portableResources: process.resourcesPath } : {}),
    });
    openMainWindow();
    await engine.start();
  }).catch((error: unknown) => {
    console.error('[TideSeeker] Desktop startup failed.', error);
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.show();
  });
}
