import { useCallback, useEffect, useRef, useState } from 'react';
import { Activity, BarChart3, BriefcaseBusiness, ChartNoAxesCombined, CircleUserRound, Compass, Database } from 'lucide-react';
import logoUrl from './assets/logo.png';
import logoDarkUrl from './assets/logo-dark.png';
import { useTheme } from './lib/theme';
import { JobProgressBar } from './components/JobProgressBar';
import { TopStatusBar } from './components/TopStatusBar';
import { BacktestLabPage } from './pages/BacktestLab';
import { TodayDashboardPage } from './pages/TodayDashboard';
import { StockDetailPage } from './pages/StockDetail';
import { StrategyStudioPage } from './pages/StrategyStudio';
import { JournalDataCenterPage } from './pages/JournalDataCenter';
import { DEFAULT_HISTORY_VIEW, DEFAULT_SNAPSHOT_VIEW, type JournalDraft, type JournalTab, type NavigationGuard, type Page, type StockContext } from './lib/navigation';

const enabledNavigation: Array<{ id: Page; label: string; shortLabel: string; icon: typeof BarChart3 }> = [
  { id: 'backtest', label: '风格回测实验室', shortLabel: '回测实验室', icon: ChartNoAxesCombined },
  { id: 'today', label: '今日决策看板', shortLabel: '今日决策', icon: Compass },
  { id: 'stock', label: '个股归因详情', shortLabel: '个股归因', icon: Activity },
  { id: 'strategies', label: '策略工坊', shortLabel: '策略工坊', icon: BriefcaseBusiness },
  { id: 'journal', label: '交易复盘与数据中心', shortLabel: '复盘与数据', icon: Database },
];

export function App() {
  const [activePage, setActivePage] = useState<Page>('backtest');
  const [stockContext, setStockContext] = useState<StockContext | null>(null);
  const [journalDraft, setJournalDraft] = useState<JournalDraft | null>(null);
  const [journalTab, setJournalTab] = useState<JournalTab>('trades');
  const [snapshotView, setSnapshotView] = useState(DEFAULT_SNAPSHOT_VIEW);
  const [selectedSnapshotId, setSelectedSnapshotId] = useState<number | null>(null);
  const [historyView, setHistoryView] = useState(DEFAULT_HISTORY_VIEW);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [backtestPreset, setBacktestPreset] = useState<{ strategyId: string } | null>(null);
  const navigationGuardRef = useRef<NavigationGuard | null>(null);
  const mainScrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (mainScrollRef.current) mainScrollRef.current.scrollTop = 0;
  }, [activePage]);
  const registerNavigationGuard = useCallback((guard: NavigationGuard | null) => {
    navigationGuardRef.current = guard;
  }, []);

  const navigate = (target: Page, prepare?: () => void) => {
    if (target === activePage && !prepare) return;
    const proceed = () => {
      prepare?.();
      setActivePage(target);
    };
    if (navigationGuardRef.current) navigationGuardRef.current(proceed);
    else proceed();
  };
  const openStock = (context: StockContext) => navigate('stock', () => setStockContext(context));
  const openJournalDraft = (draft: JournalDraft) => navigate('journal', () => {
    setJournalTab('trades');
    setJournalDraft(draft);
  });
  const openDataCenter = () => navigate('journal', () => setJournalTab('data'));
  const openBacktestWithStrategy = (strategyId: string) => navigate('backtest', () => setBacktestPreset({ strategyId }));
  const consumeBacktestPreset = useCallback(() => setBacktestPreset(null), []);

  const { resolved } = useTheme();
  const activeNav = enabledNavigation.find((item) => item.id === activePage);
  const isMacInset = typeof window !== 'undefined' && window.tideseeker?.window?.platform === 'darwin';

  return (
    <div className="flex h-screen overflow-hidden bg-canvas text-ink">
      <aside className={`flex w-[56px] shrink-0 flex-col items-center border-r border-line bg-rail pb-3 ${isMacInset ? 'pt-10' : 'pt-0'}`}>
        <div
          className={`titlebar-drag flex w-full items-center justify-center ${isMacInset ? 'mb-3' : 'mb-2 h-10'}`}
          title="TideSeeker 寻潮者 · 盘后量化研究工作台"
        >
          <img
            src={resolved === 'dark' ? logoDarkUrl : logoUrl}
            alt="TideSeeker"
            className="size-7 shrink-0 object-contain"
          />
        </div>

        <nav className="flex flex-col items-center gap-1.5" aria-label="主导航">
          {enabledNavigation.map((item) => {
            const Icon = item.icon;
            const selected = activePage === item.id;
            return (
              <div className="group relative flex items-center" key={item.id}>
                <button
                  className={`peer rail-btn ${selected ? 'rail-btn-active' : ''}`}
                  type="button"
                  aria-label={item.label}
                  title={item.label}
                  aria-current={selected ? 'page' : undefined}
                  onClick={() => navigate(item.id)}
                >
                  <Icon size={18} strokeWidth={1.6} aria-hidden="true" />
                </button>
                <span
                  className="pointer-events-none absolute left-[46px] z-30 whitespace-nowrap rounded-lg border border-line bg-panel px-2.5 py-1 text-xs font-medium text-ink opacity-0 shadow-panel transition-opacity duration-150 group-hover:opacity-100 peer-focus-visible:opacity-100"
                  aria-hidden="true"
                >
                  {item.label}
                </span>
              </div>
            );
          })}
        </nav>

        <div className="mt-auto flex flex-col items-center gap-2 pt-3">
          <div className="group relative flex items-center">
            <span
              className="flex size-8 items-center justify-center rounded-lg text-muted"
              title="本机盘后研究 · 数据与作业由本地量化引擎管理"
              aria-hidden="true"
            >
              <CircleUserRound size={17} strokeWidth={1.5} />
            </span>
            <span
              className="pointer-events-none absolute left-[46px] z-30 whitespace-nowrap rounded-lg border border-line bg-panel px-2.5 py-1 text-xs text-secondary opacity-0 shadow-panel transition-opacity duration-150 group-hover:opacity-100"
              aria-hidden="true"
            >
              本机盘后研究 · 本地量化引擎
            </span>
          </div>
        </div>
      </aside>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        <TopStatusBar activePageLabel={activeNav?.shortLabel} onOpenDataCenter={openDataCenter} />
        <div ref={mainScrollRef} className="app-main-scroll flex min-h-0 flex-1 flex-col overflow-y-auto">
          <JobProgressBar />
          <main className="mx-auto w-full max-w-[153rem] flex-1 px-6 py-5" id="main-content">
            {activePage === 'backtest' && (
              <BacktestLabPage
                historyView={historyView}
                onHistoryViewChange={setHistoryView}
                selectedRunId={selectedRunId}
                onSelectedRunIdChange={setSelectedRunId}
                onOpenStock={openStock}
                backtestPreset={backtestPreset}
                onConsumeBacktestPreset={consumeBacktestPreset}
              />
            )}
            {activePage === 'today' && (
              <TodayDashboardPage
                historyView={snapshotView}
                onHistoryViewChange={setSnapshotView}
                selectedSnapshotId={selectedSnapshotId}
                onSelectedSnapshotIdChange={setSelectedSnapshotId}
                onOpenStock={openStock}
                onCreateJournalDraft={openJournalDraft}
              />
            )}
            {activePage === 'stock' && (
              <StockDetailPage
                context={stockContext}
                onContextChange={setStockContext}
                onReturn={() => navigate(stockContext?.returnTo ?? 'today')}
                onCreateJournalDraft={openJournalDraft}
                onOpenStock={openStock}
              />
            )}
            {activePage === 'strategies' && (
              <StrategyStudioPage
                onRegisterNavigationGuard={registerNavigationGuard}
                onGoToBacktest={openBacktestWithStrategy}
              />
            )}
            {activePage === 'journal' && (
              <JournalDataCenterPage
                activeTab={journalTab}
                onTabChange={setJournalTab}
                draft={journalDraft}
                onConsumeDraft={() => setJournalDraft(null)}
                onOpenStock={openStock}
              />
            )}
          </main>
          <footer className="flex items-center justify-between border-t border-line bg-panel/60 px-6 py-2.5 text-xs text-muted">
            <span>TideSeeker 本地桌面端</span>
            <span>仅用于盘后研究与人工决策</span>
          </footer>
        </div>
      </div>
    </div>
  );
}
