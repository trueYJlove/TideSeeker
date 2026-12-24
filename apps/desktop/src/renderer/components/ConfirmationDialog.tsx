import { useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { AlertTriangle, CircleHelp } from 'lucide-react';

interface Confirmation {
  title: string;
  description: string;
  subject?: ReactNode;
  confirmLabel: string;
  destructive?: boolean;
  onConfirm: () => void | Promise<void>;
}

// Freeze the target and its revision when opening the question. A refetch
// behind the dialog must never redirect a destructive action to another row.
export function useConfirmation() {
  const [pending, requestConfirmation] = useState<Confirmation | null>(null);
  return {
    requestConfirmation,
    confirmation: pending && <ConfirmationDialog {...pending} onClose={() => requestConfirmation(null)} />,
  };
}

function ConfirmationDialog({
  title, description, subject, confirmLabel, destructive, onConfirm, onClose,
}: Confirmation & { onClose: () => void }) {
  const id = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const [busy, setBusy] = useState(false);
  const Icon = destructive ? AlertTriangle : CircleHelp;

  useLayoutEffect(() => {
    const dialog = dialogRef.current!;
    const trigger = document.activeElement;
    dialog.showModal();
    cancelRef.current?.focus();
    return () => {
      dialog.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true });
    };
  }, []);

  async function commit() {
    if (busy) return;
    setBusy(true);
    try {
      await onConfirm();
    } finally {
      onClose();
    }
  }

  return (
    <dialog
      ref={dialogRef}
      role="alertdialog"
      aria-modal="true"
      aria-labelledby={id}
      aria-describedby={id + '-description'}
      aria-busy={busy}
      className="m-auto max-h-[90vh] w-[min(28rem,90vw)] overflow-y-auto rounded-xl border border-line bg-panel p-6 text-ink shadow-panel backdrop:bg-black/45"
      onCancel={(event) => { event.preventDefault(); if (!busy) onClose(); }}
      onKeyDown={(event) => {
        if (event.key !== 'Tab') return;
        // A long batch preview must be reachable and scrollable via keyboard.
        const first = dialogRef.current?.querySelector<HTMLElement>('[tabindex="0"]') ?? cancelRef.current;
        if (event.shiftKey && event.target === first) {
          event.preventDefault();
          confirmRef.current?.focus();
        } else if (!event.shiftKey && event.target === confirmRef.current) {
          event.preventDefault();
          first?.focus();
        }
      }}
    >
      <div className="flex items-center gap-3">
        <span className={'grid size-9 shrink-0 place-items-center rounded-xl ' + (destructive ? 'bg-status-danger-soft text-status-danger' : 'bg-tide-soft text-tide-ink')}>
          <Icon size={19} aria-hidden="true" />
        </span>
        <h2 className="text-base font-semibold" id={id}>{title}</h2>
      </div>
      <div className="mt-4 text-sm leading-6 text-secondary [overflow-wrap:anywhere]" id={id + '-description'}>
        {subject && <div className="mb-3 rounded-lg border border-line bg-surface px-3 py-2 text-xs leading-5 text-ink">{subject}</div>}
        <p>{description}</p>
      </div>
      <div className="mt-5 flex justify-end gap-2">
        <button ref={cancelRef} className="button-secondary" type="button" onClick={onClose} disabled={busy}>取消</button>
        <button ref={confirmRef} className={destructive ? 'button-primary button-danger' : 'button-primary'}
          type="button" onClick={() => void commit()} disabled={busy}>
          {busy ? '正在处理…' : confirmLabel}
        </button>
      </div>
    </dialog>
  );
}
