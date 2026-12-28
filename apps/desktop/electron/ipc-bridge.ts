import { ipcMain, type BrowserWindow, type IpcMainInvokeEvent } from 'electron';
import type { ApiMethods } from '../src/shared/ipc-contract';
import { workspacePicker } from './workspace-picker';
import { createApiProxy } from './api-proxy';
import { EngineManager } from './engine-manager';

const API_METHODS: ReadonlyArray<keyof ApiMethods> = [
  'listMarketVersions', 'cleanupMarketVersions', 'exportWorkspaceBackup', 'previewWorkspaceBackup', 'restoreWorkspaceBackup',
  'getSystemHealth', 'getSystemStatus', 'getJob', 'cancelJob', 'getDataCoverage',
  'startDataSync', 'getLatestRegime', 'runScreening', 'listScreeningSnapshots',
  'setStrategyArchive', 'setBacktestArchive', 'deleteStrategy', 'deleteBacktest', 'deleteDataSyncRun',
  'getScreeningSnapshot', 'listStrategies', 'startBacktest', 'listBacktests',
  'getBacktestDetail', 'getBacktestNav', 'getBacktestQuantiles', 'listBacktestTrades',
    'listDataSyncRuns', 'getDataSyncRun', 'listJournalTrades', 'getJournalPerformance', 'createJournalTrade', 'batchCreateJournalTrades',
    'updateJournalTrade', 'partialCloseJournalTrade', 'deleteJournalTrade',
    'listTradingAccounts', 'createTradingAccount', 'updateTradingAccount', 'deleteTradingAccount',
    'listAccountCashFlows', 'createAccountCashFlow', 'calibrateTradingAccount', 'deleteAccountCashFlow', 'claimUnassignedTrades',
    'updateScreeningCandidate',
    'listStockDirectory', 'getStockDailyRecords', 'getStockBars', 'getStockAttribution', 'getStrategyDetail', 'validateStrategy',
    'createStrategy', 'updateStrategy',
];

function assertTrustedSender(event: IpcMainInvokeEvent, window: BrowserWindow | null): void {
  if (!window || window.isDestroyed() || event.senderFrame !== window.webContents.mainFrame) {
    throw new Error('IPC_UNTRUSTED_SENDER');
  }
}

export function registerIpcBridge(
  engine: EngineManager,
  getWindow: () => BrowserWindow | null,
  windowHooks?: { setTheme?: (theme: 'light' | 'dark') => void; portableResources?: string },
): () => void {
  const api = createApiProxy(engine, undefined, workspacePicker(getWindow, windowHooks?.portableResources));
  const handlers: string[] = [];
  const register = (channel: string, handler: (event: IpcMainInvokeEvent, ...args: unknown[]) => unknown) => {
    ipcMain.handle(channel, (event, ...args) => {
      assertTrustedSender(event, getWindow());
      return handler(event, ...args);
    });
    handlers.push(channel);
  };

  register('engine:get-lifecycle-state', () => engine.getLifecycleState());
  register('engine:restart', () => engine.restart().catch(() => engine.getLifecycleState()));
  register('window:set-theme', (_event, theme: unknown) => {
    if (theme !== 'light' && theme !== 'dark') {
      throw new Error('INVALID_THEME');
    }
    windowHooks?.setTheme?.(theme);
    return { status: 'ok' };
  });
  for (const methodName of API_METHODS) {
    register(`api:${methodName}`, (_event, ...args) => {
      const method = api[methodName] as (...values: unknown[]) => Promise<unknown>;
      return method(...args);
    });
  }

  const unsubscribe = engine.onLifecycleChange((state) => {
    const window = getWindow();
    if (window && !window.isDestroyed()) window.webContents.send('engine:lifecycle-change', state);
  });

  return () => {
    unsubscribe();
    for (const channel of handlers) ipcMain.removeHandler(channel);
  };
}
