import { useLayoutEffect, useRef, type ReactNode } from 'react';

const previewNotice = {
  history: '正在切换回测 · 上一条记录只读预览',
  benchmark: '正在切换基准 · 暂时显示原基准',
  refresh: '正在刷新回测 · 只读预览',
  departing: null, // Archive and purge already announce the handoff in the history list.
};

type ReportWorkspaceProps = {
  identity: string | null;
  mode: keyof typeof previewNotice | null;
  children: ReactNode;
};

export function ReportWorkspace({ identity, mode, children }: ReportWorkspaceProps) {
  const notice = mode && previewNotice[mode];
  // Keep the benchmark picker usable for a quick reversal on the same run.
  const readOnly = mode !== null && mode !== 'benchmark';
  const panel = useRef<HTMLElement>(null);
  const previous = useRef<string | null>(null);

  // Cached selections can skip the pending state completely. Animate the committed
  // panel, never the values, and never restart on a same-report cache refresh.
  useLayoutEffect(() => {
    const from = previous.current;
    previous.current = identity;
    if (!from || !identity || from === identity || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    const animation = panel.current?.animate?.(
      [{ opacity: 0.84 }, { opacity: 1 }], { duration: 180, easing: 'ease-out' },
    );
    return () => animation?.cancel();
  }, [identity]);

  return (
    <div className="min-w-0">
      {/* A zero-height live notice stays visible when scrolled, outside the inert preview. */}
      {notice && (
        <div role="status" className="pointer-events-none sticky top-2 z-10 flex h-0 justify-end">
          <span className="self-start rounded-lg border border-line bg-panel px-3 py-1.5 text-xs font-medium text-tide-ink shadow-sm">
            {notice}
          </span>
        </div>
      )}
      <section ref={panel} aria-label="回测诊断与可视化工作区" aria-busy={mode !== null} inert={readOnly}
        className={`min-w-0 space-y-5 ${notice ? 'motion-safe:opacity-[0.84] motion-safe:transition-opacity motion-safe:duration-150' : ''}`}>
        {children}
      </section>
    </div>
  );
}
