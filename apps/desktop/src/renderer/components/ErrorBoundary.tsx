import { Component, type ErrorInfo, type ReactNode } from 'react';

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends Component<{ children: ReactNode }, ErrorBoundaryState> {
  public override state: ErrorBoundaryState = { hasError: false, message: '' };

  public static getDerivedStateFromError(error: unknown): ErrorBoundaryState {
    return {
      hasError: true,
      message: error instanceof Error ? error.message : '界面渲染发生意外错误',
    };
  }

  public override componentDidCatch(error: unknown, info: ErrorInfo): void {
    console.error('[TideSeeker] Renderer error boundary caught:', error, info.componentStack);
  }

  public override render(): ReactNode {
    if (!this.state.hasError) return this.props.children;
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas px-6 text-ink" role="alert">
        <div className="panel-surface max-w-md p-6 text-center">
          <h1 className="text-base font-semibold">界面出现意外异常</h1>
          <p className="mt-2 break-words text-xs text-muted">{this.state.message || '请尝试重新加载工作台界面。'}</p>
          <button
            className="button-primary mt-4"
            type="button"
            onClick={() => window.location.reload()}
          >
            重新加载界面
          </button>
        </div>
      </div>
    );
  }
}
