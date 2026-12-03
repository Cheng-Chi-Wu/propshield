'use client';
import React, { Component, ErrorInfo, ReactNode } from 'react';

interface Props {
  children: ReactNode;
  fallbackTitle?: string;
}
interface State {
  hasError: boolean;
  errorMessage: string;
}

export class ErrorBoundary extends Component<Props, State> {
  public state: State = { hasError: false, errorMessage: '' };

  public static getDerivedStateFromError(error: Error): State {
    return { hasError: true, errorMessage: error.message || 'Unknown error' };
  }

  public componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('[PropShield ErrorBoundary]', error, errorInfo);
  }

  public render() {
    if (this.state.hasError) {
      return (
        <div className="flex flex-1 items-center justify-center bg-paper p-6 text-center">
          <div className="max-w-md border-l-4 border-high bg-panel p-5 text-left">
            <h3 className="text-sm font-semibold text-ink">{this.props.fallbackTitle || 'Render error'}</h3>
            <p className="mt-1 break-all text-[12px] text-muted">{this.state.errorMessage}</p>
            <button
              onClick={() => this.setState({ hasError: false, errorMessage: '' })}
              className="mt-3 rounded border border-rule px-3 py-1 text-[13px] text-ink hover:bg-paper"
            >
              Retry
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
