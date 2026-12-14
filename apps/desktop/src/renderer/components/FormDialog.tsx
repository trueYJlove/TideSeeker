import { useLayoutEffect, useRef, type ReactNode } from 'react';

type FormDialogProps = {
  titleId: string;
  children: ReactNode;
  wide?: boolean;
  busy?: boolean;
  onDismiss: () => void;
  dismissOnBackdrop?: boolean;
};

// Use the browser's modal top layer: background controls are inert even when
// a form is rendered inside a scrolled page or over the candidate drawer.
export function FormDialog({
  titleId, children, onDismiss, wide, busy, dismissOnBackdrop,
}: FormDialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    const trigger = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true });
    };
  }, []);

  return (
    <dialog ref={ref} aria-modal="true" aria-labelledby={titleId} aria-busy={busy}
      className={`m-auto max-h-[92vh] w-[calc(100%-3rem)] overflow-y-auto rounded-2xl border border-line bg-panel p-6 text-ink shadow-panel backdrop:bg-black/45 backdrop:backdrop-blur-[2px] ${wide ? 'max-w-2xl' : 'max-w-xl'}`}
      onCancel={(event) => { event.preventDefault(); if (!busy) onDismiss(); }}
      onKeyDown={(event) => {
        if (event.key !== 'Tab') return;
        // Chromium can briefly move focus to the browser chrome at a boundary.
        const controls = event.currentTarget.querySelectorAll<HTMLElement>(
          'button:enabled, input:enabled:not([type="hidden"]), textarea:enabled, select:enabled, a[href]',
        );
        const first = controls[0];
        const last = controls[controls.length - 1];
        if (event.shiftKey && event.target === first) {
          event.preventDefault();
          last?.focus();
        } else if (!event.shiftKey && event.target === last) {
          event.preventDefault();
          first?.focus();
        }
      }}
      onClick={(event) => {
        if (!dismissOnBackdrop || busy || event.target !== event.currentTarget) return;
        const rect = event.currentTarget.getBoundingClientRect();
        if (event.clientX < rect.left || event.clientX > rect.right
          || event.clientY < rect.top || event.clientY > rect.bottom) onDismiss();
      }}>
      {children}
    </dialog>
  );
}
