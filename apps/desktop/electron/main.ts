import { app, BrowserWindow, session } from 'electron';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { EngineManager, attachQuitHandlers } from './engine-manager';
import { registerIpcBridge } from './ipc-bridge';

const hasSingleInstance = app.requestSingleInstanceLock();

if (!hasSingleInstance) {
  app.quit();
} else {
  const appRoot = resolve(app.getAppPath());
  const repoRoot = process.env.TIDESEEKER_REPO_ROOT ?? resolve(appRoot, '../..');
  const engine = new EngineManager({ repoRoot });
  let mainWindow: BrowserWindow | null = null;
  let removeIpcHandlers: (() => void) | null = null;

  const rendererUrl = process.env.ELECTRON_RENDERER_URL;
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
      ? "default-src 'self'; script-src 'self'; connect-src 'none'"
      : `default-src 'self'; script-src 'self'${rendererOrigin ? ` ${rendererOrigin}` : ''}; style-src 'self'${rendererOrigin ? ` ${rendererOrigin}` : ''}; connect-src 'self'${developmentSources ? ` ${developmentSources}` : ''}`;

    session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
      const headers = { ...details.responseHeaders };
      for (const key of Object.keys(headers)) {
        if (key.toLowerCase() === 'content-security-policy') delete headers[key];
      }
      headers['Content-Security-Policy'] = [policy];
      callback({ responseHeaders: headers });
    });
  }

  function createWindow(): BrowserWindow {
    const window = new BrowserWindow({
      width: 1440,
      height: 920,
      minWidth: 1080,
      minHeight: 700,
      show: false,
      backgroundColor: '#F2F5F3',
      title: 'TideSeeker 寻潮者',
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
    window.webContents.on('will-navigate', (event, targetUrl) => {
      if (targetUrl !== initialUrl) event.preventDefault();
    });
    window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    window.once('ready-to-show', () => window.show());
    window.on('closed', () => {
      if (mainWindow === window) mainWindow = null;
    });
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
    removeIpcHandlers?.();
    removeIpcHandlers = registerIpcBridge(engine, () => mainWindow);
  }

  attachQuitHandlers(app, engine, (code) => {
    removeIpcHandlers?.();
    app.exit(code);
  });

  app.on('second-instance', () => openMainWindow());
  app.on('activate', () => openMainWindow());
  app.whenReady().then(async () => {
    applyContentSecurityPolicy();
    openMainWindow();
    await engine.start();
  }).catch(() => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.show();
  });
}
