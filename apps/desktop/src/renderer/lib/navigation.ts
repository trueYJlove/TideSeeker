export type Page = 'backtest' | 'today' | 'stock' | 'strategies' | 'journal';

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
}

export type JournalTab = 'trades' | 'data';
