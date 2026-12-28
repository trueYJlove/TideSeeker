import { useCallback, useEffect, useRef, useState } from 'react';
import { Activity, BarChart3, BriefcaseBusiness, ChartNoAxesCombined, Compass, Database, Monitor, Moon, Sun } from 'lucide-react';
import logoUrl from './assets/logo.png';
import logoDarkUrl from './assets/logo-dark.png';
import { useTheme, type ThemePreference } from './lib/theme';
import { JobProgressBar } from './components/JobProgressBar';
import { TopStatusBar } from './components/TopStatusBar';
import { BacktestLabPage } from './pages/BacktestLab';
import { TodayDashboardPage } from './pages/TodayDashboard';
import { StockDetailPage } from './pages/StockDetail';
import { StrategyStudioPage } from './pages/StrategyStudio';
import { JournalDataCenterPage } from './pages/JournalDataCenter';
import { DEFAULT_HISTORY_VIEW, DEFAULT_SNAPSHOT_VIEW, type AccountFocusIntent, type JournalDraft, type JournalTab, type NavigationGuard, type Page, type StockContext } from './lib/navigation';

const SIDEBAR_STORAGE_KEY = 'tideseeker.sidebarCollapsed';

function readInitialSidebarCollapsed(): boolean {
  if (typeof window === 'undefined') return false;
  try {
    const stored = window.localStorage.getItem(SIDEBAR_STORAGE_KEY);
    if (stored === 'true') return true;
    if (stored === 'false') return false;
  } catch {
    // Ignore storage read failures in restricted environments.
  }
  return typeof window.matchMedia === 'function' ? !window.matchMedia('(min-width: 1280px)').matches : false;
}

const THEME_OPTIONS: Array<{ value: ThemePreference; label: string; icon: typeof Monitor }> = [
  { value: 'system', label: '跟随系统', icon: Monitor },
  { value: 'light', label: '浅色', icon: Sun },
  { value: 'dark', label: '深色', icon: Moon },
];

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
  const [accountFocus, setAccountFocus] = useState<AccountFocusIntent | null>(null);
  const [journalTab, setJournalTab] = useState<JournalTab>('trades');
  const [snapshotView, setSnapshotView] = useState(DEFAULT_SNAPSHOT_VIEW);
  const [selectedSnapshotId, setSelectedSnapshotId] = useState<number | null>(null);
  const [historyView, setHistoryView] = useState(DEFAULT_HISTORY_VIEW);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [backtestPreset, setBacktestPreset] = useState<{ strategyId: string; startDate?: string; endDate?: string; initialCash?: number } | null>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(readInitialSidebarCollapsed);
  const navigationGuardRef = useRef<NavigationGuard | null>(null);
  const mainScrollRef = useRef<HTMLDivElement | null>(null);

  const toggleSidebar = () => {
    setSidebarCollapsed((current) => {
      const next = !current;
      try {
        window.localStorage.setItem(SIDEBAR_STORAGE_KEY, String(next));
      } catch {
        // Ignore storage write failures.
      }
      return next;
    });
  };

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
  const openAccounts = (intent?: AccountFocusIntent) => navigate('journal', () => {
    setJournalTab('trades');
    setAccountFocus(intent ?? {});
  });
  const consumeAccountFocus = useCallback(() => setAccountFocus(null), []);
  const openDataCenter = () => navigate('journal', () => setJournalTab('data'));
  const openBacktestWithStrategy = (strategyId: string) => navigate('backtest', () => setBacktestPreset({ strategyId }));
  const openBacktestWithPreset = (preset: { strategyId: string; startDate?: string; endDate?: string; initialCash?: number }) => navigate('backtest', () => setBacktestPreset(preset));
  const consumeBacktestPreset = useCallback(() => setBacktestPreset(null), []);

  const { preference, resolved, setPreference } = useTheme();
  const isMacInset = typeof window !== 'undefined' && window.tideseeker?.window?.platform === 'darwin';

  return (
    <div className="flex h-screen overflow-hidden bg-canvas text-ink">
      <aside
        data-collapsed={sidebarCollapsed ? 'true' : 'false'}
        className={`sidebar flex shrink-0 flex-col border-r border-line bg-rail pb-3 ${isMacInset ? 'pt-10' : 'pt-0'}`}
      >
        <div className={`titlebar-drag flex w-full items-center ${isMacInset ? 'mb-4' : 'mb-3 h-11'}`}>
          <button
            type="button"
            onClick={toggleSidebar}
            aria-expanded={!sidebarCollapsed}
            aria-label={sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'}
            title={sidebarCollapsed ? '点击展开侧边栏 · TideSeeker 寻潮者' : '点击收起侧边栏 · TideSeeker 寻潮者'}
            className="sidebar-brand flex w-full items-center rounded-lg py-1 transition-colors hover:bg-surface-raised/80"
          >
            <img
              src={resolved === 'dark' ? logoDarkUrl : logoUrl}
              alt=""
              aria-hidden="true"
              className="size-7 shrink-0 object-contain"
            />
            <div className="sidebar-label text-left" aria-hidden="true">
              <div className="text-base font-semibold tracking-tight text-ink">TideSeeker</div>
              <div className="text-xs leading-tight text-muted">寻潮者量化工作台</div>
            </div>
          </button>
        </div>

        <nav className="flex flex-col gap-1" aria-label="主导航">
          {enabledNavigation.map((item) => {
            const Icon = item.icon;
            const selected = activePage === item.id;
            return (
              <div className="group relative flex items-center" key={item.id}>
                <button
                  className={`peer nav-item ${selected ? 'nav-item-active' : ''}`}
                  type="button"
                  aria-label={item.label}
                  title={item.label}
                  aria-current={selected ? 'page' : undefined}
                  onClick={() => navigate(item.id)}
                >
                  <Icon size={18} strokeWidth={1.65} className="shrink-0" aria-hidden="true" />
                  <span className="sidebar-label" aria-hidden="true">{item.label}</span>
                </button>
                {sidebarCollapsed && (
                  <span
                    className="pointer-events-none absolute left-[48px] z-30 whitespace-nowrap rounded-lg border border-line bg-panel px-2.5 py-1 text-xs font-medium text-ink opacity-0 shadow-panel transition-opacity duration-150 group-hover:opacity-100"
                    aria-hidden="true"
                  >
                    {item.label}
                  </span>
                )}
              </div>
            );
          })}
        </nav>

        <div className="sidebar-footer mt-auto flex flex-col border-t border-line pt-3">
          <div className="segmented sidebar-themes" role="group" aria-label="界面主题">
            {THEME_OPTIONS.map((option) => {
              const Icon = option.icon;
              const active = preference === option.value;
              return (
                <button
                  key={option.value}
                  type="button"
                  className={`segmented-btn ${active ? 'segmented-btn-active' : ''}`}
                  aria-label={option.label}
                  title={option.label}
                  aria-pressed={active}
                  onClick={() => setPreference(option.value)}
                >
                  <Icon size={14} strokeWidth={1.6} aria-hidden="true" />
                  <span className="sidebar-label" aria-hidden="true">{option.value === 'system' ? '自动' : option.label}</span>
                </button>
              );
            })}
          </div>
          <p className="sidebar-label px-1 text-xs text-muted" aria-hidden={sidebarCollapsed}>本机盘后研究 · 本地引擎</p>
        </div>
      </aside>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        <TopStatusBar onOpenDataCenter={openDataCenter} />
        <div ref={mainScrollRef} className="app-main-scroll flex min-h-0 flex-1 flex-col overflow-y-auto">
          <JobProgressBar />
          <main className="mx-auto w-full max-w-[153rem] flex-1 px-4 py-4 lg:px-6 lg:py-5" id="main-content">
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
                onOpenJournal={() => navigate('journal', () => setJournalTab('trades'))}
                onOpenAccounts={openAccounts}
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
                accountFocus={accountFocus}
                onConsumeAccountFocus={consumeAccountFocus}
                onOpenStock={openStock}
                onCompareBacktest={openBacktestWithPreset}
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
