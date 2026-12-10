import { useEffect } from 'react';
import { ArrowDownToLine, X } from 'lucide-react';
import { SyncForm } from './SyncForm';

interface SyncDialogProps {
  open: boolean;
  onClose: () => void;
  dateBounds: { start: string; end: string } | null;
  tushareConfigured: boolean | undefined;
  ready: boolean;
  syncBlocked: boolean;
}

export function SyncDialog({
  open,
  onClose,
  dateBounds,
  tushareConfigured,
  ready,
  syncBlocked,
}: SyncDialogProps) {
  useEffect(() => {
    if (!open) return undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-black/45 p-6 backdrop-blur-[2px]"
      role="presentation"
      onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}
    >
      <section className="w-full max-w-xl rounded-2xl border border-line bg-panel p-6 shadow-panel" role="dialog" aria-modal="true" aria-labelledby="sync-title">
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-tide-soft text-tide-ink">
              <ArrowDownToLine size={18} strokeWidth={1.5} aria-hidden="true" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-ink" id="sync-title">增量同步</h2>
              <p className="mt-1 text-sm text-muted">任务在本机后台执行，可在窗口顶部查看进度。</p>
            </div>
          </div>
          <button className="icon-button" type="button" onClick={onClose} aria-label="关闭同步窗口">
            <X size={16} strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>
        <div className="mt-6">
          <SyncForm
            dateBounds={dateBounds}
            tushareConfigured={tushareConfigured}
            ready={ready}
            syncBlocked={syncBlocked}
            onCancel={onClose}
          />
        </div>
      </section>
    </div>
  );
}
