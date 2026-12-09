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
      className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/35 p-5 backdrop-blur-[2px]"
      role="presentation"
      onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}
    >
      <section className="w-full max-w-xl rounded-3xl border border-white/70 bg-white p-7 shadow-2xl" role="dialog" aria-modal="true" aria-labelledby="sync-title">
        <div className="flex items-start justify-between gap-5">
          <div>
            <div className="mb-3 flex size-11 items-center justify-center rounded-2xl bg-tide-soft text-tide">
              <ArrowDownToLine size={20} aria-hidden="true" />
            </div>
            <h2 className="text-xl font-semibold tracking-tight text-ink" id="sync-title">增量同步</h2>
            <p className="mt-1 text-sm text-muted">任务在本机后台执行，可在窗口顶部查看进度。</p>
          </div>
          <button className="icon-button" type="button" onClick={onClose} aria-label="关闭同步窗口">
            <X size={18} aria-hidden="true" />
          </button>
        </div>
        <div className="mt-7">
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
