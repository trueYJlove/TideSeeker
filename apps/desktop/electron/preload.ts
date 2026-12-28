import { contextBridge, ipcRenderer } from 'electron';
import type { ApiMethods, DesktopBridge, EngineLifecycleState } from '../src/shared/ipc-contract';

function invokeApi<Name extends keyof ApiMethods>(
  name: Name,
  ...args: Parameters<ApiMethods[Name]>
): ReturnType<ApiMethods[Name]> {
  return ipcRenderer.invoke(`api:${name}`, ...args) as ReturnType<ApiMethods[Name]>;
}

const bridge: DesktopBridge = {
  api: {
    exportWorkspaceBackup: () => invokeApi('exportWorkspaceBackup'),
    previewWorkspaceBackup: () => invokeApi('previewWorkspaceBackup'),
    restoreWorkspaceBackup: (token) => invokeApi('restoreWorkspaceBackup', token),
    listMarketVersions: () => invokeApi('listMarketVersions'),
    cleanupMarketVersions: (token) => invokeApi('cleanupMarketVersions', token),
    getSystemHealth: () => invokeApi('getSystemHealth'),
    getSystemStatus: () => invokeApi('getSystemStatus'),
    getJob: (jobId) => invokeApi('getJob', jobId),
    cancelJob: (jobId) => invokeApi('cancelJob', jobId),
    getDataCoverage: () => invokeApi('getDataCoverage'),
    startDataSync: (body) => invokeApi('startDataSync', body),
    getLatestRegime: () => invokeApi('getLatestRegime'),
    runScreening: (body) => invokeApi('runScreening', body),
    listScreeningSnapshots: (query) => invokeApi('listScreeningSnapshots', query),
    getScreeningSnapshot: (snapshotId, query) => invokeApi('getScreeningSnapshot', snapshotId, query),
    listStrategies: (query) => invokeApi('listStrategies', query),
    deleteBacktest: (id, query) => invokeApi('deleteBacktest', id, query),
    deleteStrategy: (id, query) => invokeApi('deleteStrategy', id, query),
    deleteDataSyncRun: (id, query) => invokeApi('deleteDataSyncRun', id, query),
    setStrategyArchive: (id, body) => invokeApi('setStrategyArchive', id, body),
    setBacktestArchive: (id, body) => invokeApi('setBacktestArchive', id, body),
    startBacktest: (body) => invokeApi('startBacktest', body),
    listBacktests: (query) => invokeApi('listBacktests', query),
    getBacktestDetail: (runId) => invokeApi('getBacktestDetail', runId),
    getBacktestNav: (runId, query) => invokeApi('getBacktestNav', runId, query),
    getBacktestQuantiles: (runId, query) => invokeApi('getBacktestQuantiles', runId, query),
    listBacktestTrades: (runId, query) => invokeApi('listBacktestTrades', runId, query),
    listDataSyncRuns: (query) => invokeApi('listDataSyncRuns', query),
    getDataSyncRun: (runId, query) => invokeApi('getDataSyncRun', runId, query),
    listJournalTrades: (query) => invokeApi('listJournalTrades', query),
    getJournalPerformance: (query) => invokeApi('getJournalPerformance', query),
    createJournalTrade: (body) => invokeApi('createJournalTrade', body),
    batchCreateJournalTrades: (body) => invokeApi('batchCreateJournalTrades', body),
    updateJournalTrade: (tradeId, body) => invokeApi('updateJournalTrade', tradeId, body),
    partialCloseJournalTrade: (tradeId, body) => invokeApi('partialCloseJournalTrade', tradeId, body),
    deleteJournalTrade: (tradeId) => invokeApi('deleteJournalTrade', tradeId),
    listTradingAccounts: () => invokeApi('listTradingAccounts'),
    createTradingAccount: (body) => invokeApi('createTradingAccount', body),
    updateTradingAccount: (accountId, body) => invokeApi('updateTradingAccount', accountId, body),
    deleteTradingAccount: (accountId) => invokeApi('deleteTradingAccount', accountId),
    listAccountCashFlows: (accountId) => invokeApi('listAccountCashFlows', accountId),
    createAccountCashFlow: (accountId, body) => invokeApi('createAccountCashFlow', accountId, body),
    calibrateTradingAccount: (accountId, body) => invokeApi('calibrateTradingAccount', accountId, body),
    deleteAccountCashFlow: (accountId, flowId) => invokeApi('deleteAccountCashFlow', accountId, flowId),
    claimUnassignedTrades: (accountId, body) => invokeApi('claimUnassignedTrades', accountId, body),
    updateScreeningCandidate: (snapshotId, tsCode, body) => invokeApi('updateScreeningCandidate', snapshotId, tsCode, body),
    listStockDirectory: () => invokeApi('listStockDirectory'),
    getStockDailyRecords: (tsCode, query) => invokeApi('getStockDailyRecords', tsCode, query),
    getStockBars: (tsCode, query) => invokeApi('getStockBars', tsCode, query),
    getStockAttribution: (tsCode, query) => invokeApi('getStockAttribution', tsCode, query),
    getStrategyDetail: (strategyId) => invokeApi('getStrategyDetail', strategyId),
    validateStrategy: (body) => invokeApi('validateStrategy', body),
    createStrategy: (body) => invokeApi('createStrategy', body),
    updateStrategy: (strategyId, body) => invokeApi('updateStrategy', strategyId, body),
  },
  engine: {
    getLifecycleState: () => ipcRenderer.invoke('engine:get-lifecycle-state') as Promise<EngineLifecycleState>,
    restart: () => ipcRenderer.invoke('engine:restart') as Promise<EngineLifecycleState>,
    onLifecycleChange: (callback) => {
      const listener = (_event: Electron.IpcRendererEvent, state: EngineLifecycleState) => callback(state);
      ipcRenderer.on('engine:lifecycle-change', listener);
      return () => ipcRenderer.removeListener('engine:lifecycle-change', listener);
    },
  },
  window: {
    platform: process.platform,
    setTheme: (theme) => ipcRenderer.invoke('window:set-theme', theme) as Promise<{ status: string }>,
  },
};

contextBridge.exposeInMainWorld('tideseeker', bridge);
