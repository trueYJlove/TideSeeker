import { AlertCircle, X } from 'lucide-react';
import type { ApiError } from '../../shared/ipc-contract';

interface ErrorBannerProps {
  error: ApiError | null;
  onDismiss?: () => void;
}

export function ErrorBanner({ error, onDismiss }: ErrorBannerProps) {
  if (!error) return null;
  return (
    <div className="flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-rose-900" role="alert">
      <AlertCircle className="mt-0.5 shrink-0" size={18} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <div className="text-xs font-semibold tracking-wide">{error.code}</div>
        <p className="mt-0.5 text-sm leading-5">{error.message}</p>
      </div>
      {onDismiss && (
        <button className="icon-button text-rose-700" type="button" onClick={onDismiss} aria-label="关闭错误提示">
          <X size={16} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}
