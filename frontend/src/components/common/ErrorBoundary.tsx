import * as React from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/Button";

interface ErrorBoundaryProps {
  children: React.ReactNode;
  title?: string;
}

interface ErrorBoundaryState {
  hasError: boolean;
  errorMessage: string;
}

export class ErrorBoundary extends React.Component<
  ErrorBoundaryProps,
  ErrorBoundaryState
> {
  constructor(props: ErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false, errorMessage: "" };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      errorMessage: error.message || "Unexpected rendering failure",
    };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex h-full w-full flex-col items-center justify-center gap-3 rounded-lg border border-rose-500/30 bg-rose-500/5 p-6 text-center">
          <AlertTriangle className="h-7 w-7 text-rose-500" />
          <div className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            {this.props.title ?? "Workspace Panel Error"}
          </div>
          <p className="max-w-md font-mono text-xs text-slate-600 dark:text-slate-400">
            {this.state.errorMessage}
          </p>
          <Button
            size="sm"
            variant="outline"
            onClick={() => this.setState({ hasError: false, errorMessage: "" })}
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Recover Panel
          </Button>
        </div>
      );
    }

    return this.props.children;
  }
}
