export type Page = 'backtest' | 'today' | 'stock' | 'strategies' | 'journal';

export type NavigationGuard = (proceed: () => void) => void;

export interface StockContext {
  tsCode: string;
  snapshotId?: number;
  strategyId?: string;
  tradeDate?: string;
  source?: 'today' | 'backtest' | 'journal' | 'manual';
  returnTo?: Page;
}

export interface JournalDraft {
  tsCode: string;
  snapshotId?: number;
  signalDate?: string;
  entryPrice?: number | null;
  entryShares?: number | null;
  accountId?: number | null;
}

export interface AccountFocusIntent {
  accountId?: number | null;
  action?: 'create' | 'calibrate';
  strategyId?: string;
}

export type JournalTab = 'trades' | 'data';

export type BacktestHistoryView = { filter: string; offset: number; archived: boolean };
export const DEFAULT_HISTORY_VIEW: BacktestHistoryView = { filter: '', offset: 0, archived: false };

export type SnapshotHistoryView = { strategyId: string; offset: number };
export const DEFAULT_SNAPSHOT_VIEW: SnapshotHistoryView = { strategyId: 'a_share_mf_focus_v3', offset: 0 };
