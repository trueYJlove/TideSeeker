import { useCallback, useRef, useState } from 'react';
import { Activity, BarChart3, BriefcaseBusiness, ChartNoAxesCombined, ChevronRight, CircleUserRound, Compass, Database, Waves } from 'lucide-react';
import { JobProgressBar } from './components/JobProgressBar';
import { TopStatusBar } from './components/TopStatusBar';
import { BacktestLabPage } from './pages/BacktestLab';
import { TodayDashboardPage } from './pages/TodayDashboard';
import { StockDetailPage } from './pages/StockDetail';
import { StrategyStudioPage } from './pages/StrategyStudio';
import { JournalDataCenterPage } from './pages/JournalDataCenter';
import type { JournalDraft, JournalTab, Page, StockContext } from './lib/navigation';

const enabledNavigation: Array<{ id: Page; label: string; icon: typeof BarChart3 }> = [
  { id: 'backtest', label: '风格回测实验室', icon: ChartNoAxesCombined },
  { id: 'today', label: '今日决策看板', icon: Compass },
  { id: 'stock', label: '个股归因详情', icon: Activity },
  { id: 'strategies', label: '策略工坊', icon: BriefcaseBusiness },
  { id: 'journal', label: '交易复盘与数据中心', icon: Database },
];

export function App() {
  const [activePage, setActivePage] = useState<Page>('backtest');
  const [stockContext, setStockContext] = useState<StockContext | null>(null);
  const [journalDraft, setJournalDraft] = useState<JournalDraft | null>(null);
  const [journalTab, setJournalTab] = useState<JournalTab>('trades');
  const [selectedSnapshotId, setSelectedSnapshotId] = useState<number | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [backtestPreset, setBacktestPreset] = useState<{ strategyId: string } | null>(null);
  const navigationGuardRef = useRef<((target: Page) => boolean) | null>(null);
  const registerNavigationGuard = useCallback((guard: ((target: Page) => boolean) | null) => {
    navigationGuardRef.current = guard;
  }, []);

  const mayNavigate = (target: Page) => navigationGuardRef.current?.(target) ?? true;
  const navigate = (target: Page) => {
    if (target === activePage) return;
    if (!mayNavigate(target)) return;
    setActivePage(target);
  };
  const openStock = (context: StockContext) => {
    if (!mayNavigate('stock')) return;
    setStockContext(context);
    setActivePage('stock');
  };
  const openJournalDraft = (draft: JournalDraft) => {
    if (!mayNavigate('journal')) return;
    setJournalTab('trades');
    setJournalDraft(draft);
    setActivePage('journal');
  };
  const openDataCenter = () => {
    if (!mayNavigate('journal')) return;
    setJournalTab('data');
    setActivePage('journal');
  };
  const openBacktestWithStrategy = (strategyId: string) => {
    if (!mayNavigate('backtest')) return;
    setBacktestPreset({ strategyId });
    setActivePage('backtest');
  };
  const consumeBacktestPreset = useCallback(() => setBacktestPreset(null), []);

  return (
    <div className="flex h-screen min-w-[1080px] overflow-hidden bg-canvas text-ink">
      <aside className="flex w-[248px] shrink-0 flex-col border-r border-line bg-white px-4 py-6">
        <div className="flex items-center gap-3 px-2">
          <span className="flex size-9 items-center justify-center rounded-xl bg-ink text-white" aria-hidden="true">
            <Waves size={18} strokeWidth={1.5} />
          </span>
          <div>
            <div className="text-base font-semibold leading-none text-ink">TideSeeker</div>
            <div className="mt-1 text-xs text-muted">寻潮者 · 盘后研究工作台</div>
          </div>
        </div>

        <div className="mt-6 mb-2 px-3 text-xs font-medium text-muted">研究工作台</div>
        <nav className="space-y-1" aria-label="主导航">
          {enabledNavigation.map((item) => {
            const Icon = item.icon;
            const selected = activePage === item.id;
            return (
              <button
                className={`nav-item ${selected ? 'nav-item-active' : ''}`}
                type="button"
                key={item.id}
                aria-current={selected ? 'page' : undefined}
                onClick={() => navigate(item.id)}
              >
                <Icon size={16} strokeWidth={1.5} aria-hidden="true" />
                <span className="flex-1 text-left">{item.label}</span>
                {selected && <ChevronRight size={14} strokeWidth={1.5} aria-hidden="true" />}
              </button>
            );
          })}
        </nav>

        <div className="mt-auto rounded-xl border border-line bg-surface p-4">
          <div className="flex items-center gap-2 text-xs font-medium text-ink">
            <CircleUserRound size={16} strokeWidth={1.5} className="text-muted" aria-hidden="true" />
            本机盘后研究
          </div>
          <p className="mt-1.5 text-xs leading-5 text-muted">数据与作业由本地量化引擎管理。</p>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <TopStatusBar onOpenDataCenter={openDataCenter} />
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
          <JobProgressBar />
          <main className="flex-1 px-8 py-6" id="main-content">
            {activePage === 'backtest' && (
              <BacktestLabPage
                selectedRunId={selectedRunId}
                onSelectedRunIdChange={setSelectedRunId}
                onOpenStock={openStock}
                backtestPreset={backtestPreset}
                onConsumeBacktestPreset={consumeBacktestPreset}
              />
            )}
            {activePage === 'today' && (
              <TodayDashboardPage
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
          <footer className="flex items-center justify-between border-t border-line bg-white/60 px-8 py-3 text-xs text-muted">
            <span>TideSeeker 本地桌面端</span>
            <span>仅用于盘后研究与人工决策</span>
          </footer>
        </div>
      </div>
    </div>
  );
}
