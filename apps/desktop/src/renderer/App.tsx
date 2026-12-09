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
      <aside className="flex w-[248px] shrink-0 flex-col border-r border-line bg-white px-4 py-5">
        <div className="flex items-center gap-3 px-2">
          <span className="flex size-10 items-center justify-center rounded-2xl bg-ink text-white shadow-sm" aria-hidden="true">
            <Waves size={21} strokeWidth={1.8} />
          </span>
          <div>
            <div className="font-semibold tracking-tight text-ink">TideSeeker</div>
            <div className="mt-0.5 text-[11px] tracking-wide text-muted">寻潮者 · 本地研究工作台</div>
          </div>
        </div>

        <div className="mt-10 px-3 text-[10px] font-bold uppercase tracking-[0.18em] text-slate-400">研究工作台</div>
        <nav className="mt-3 space-y-1" aria-label="主导航">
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
                <Icon size={18} aria-hidden="true" />
                <span className="flex-1 text-left">{item.label}</span>
                {selected && <ChevronRight size={15} aria-hidden="true" />}
              </button>
            );
          })}

        </nav>

        <div className="mt-auto rounded-2xl border border-line bg-slate-50 p-4">
          <div className="flex items-center gap-2 text-xs font-semibold text-ink">
            <CircleUserRound size={16} className="text-tide" aria-hidden="true" />
            本机盘后研究
          </div>
          <p className="mt-2 text-[11px] leading-5 text-muted">数据与作业由本地量化引擎管理。</p>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <TopStatusBar onOpenDataCenter={openDataCenter} />
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
          <JobProgressBar />
          <main className="flex-1 px-9 py-9" id="main-content">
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
          <footer className="flex items-center justify-between border-t border-line/80 bg-white/50 px-9 py-3 text-[11px] text-slate-400">
            <span>TideSeeker 本地桌面端</span>
            <span>仅用于盘后研究与人工决策</span>
          </footer>
        </div>
      </div>
    </div>
  );
}
