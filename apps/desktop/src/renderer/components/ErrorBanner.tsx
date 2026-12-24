import { AlertCircle, X } from 'lucide-react';
import type { ApiError } from '../../shared/ipc-contract';

interface ErrorBannerProps {
  error: ApiError | null;
  onDismiss?: () => void;
}

export function ErrorBanner({ error, onDismiss }: ErrorBannerProps) {
  if (!error) return null;
  const timedOut = error.code === 'ENGINE_TIMEOUT';
  return (
    <div
      className={`flex items-start gap-3 rounded-xl border px-4 py-3 text-ink ${timedOut ? 'border-warning/30 bg-warning-soft' : 'border-status-danger/30 bg-status-danger-soft'}`}
      role="alert"
    >
      <AlertCircle className={`mt-0.5 shrink-0 ${timedOut ? 'text-warning-ink' : 'text-status-danger'}`} size={16} strokeWidth={1.5} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <div className={`text-xs font-semibold ${timedOut ? 'text-warning-ink' : 'text-status-danger'}`}>
          {timedOut ? '请求超时 · 可稍后重试' : error.code === 'ENGINE_UNAVAILABLE' ? '本地引擎不可用' : error.code}
        </div>
        <p className="mt-0.5 text-sm leading-5 text-ink">{error.message}</p>
        {timedOut && <p className="mt-1 text-xs leading-5 text-secondary">稍后可重新读取；若作业已提交，状态轮询会继续。</p>}
        {error.code === 'ENGINE_UNAVAILABLE' && <p className="mt-1 text-xs leading-5 text-secondary">请检查顶部引擎状态，待引擎就绪后再试。</p>}
      </div>
      {onDismiss && (
        <button className={`icon-button ${timedOut ? 'text-warning-ink' : 'text-status-danger'}`} type="button" onClick={onDismiss} aria-label="关闭错误提示">
          <X size={16} strokeWidth={1.5} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}
