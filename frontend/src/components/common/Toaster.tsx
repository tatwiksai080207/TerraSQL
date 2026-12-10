import { useEffect, useRef } from "react";
import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import { cn } from "@/utils/cn";

export function Toaster() {
  const toasts = useWorkspaceStore((s) => s.toasts);
  const dismissToast = useWorkspaceStore((s) => s.dismissToast);
  const scheduledRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    for (const t of toasts) {
      if (scheduledRef.current.has(t.id)) continue;
      scheduledRef.current.add(t.id);
      window.setTimeout(() => {
        scheduledRef.current.delete(t.id);
        dismissToast(t.id);
      }, 5000);
    }
  }, [toasts, dismissToast]);

  if (toasts.length === 0) return null;

  return (
    <div
      aria-live="polite"
      className="pointer-events-none fixed right-4 bottom-4 z-50 flex max-w-sm flex-col gap-2"
    >
      {toasts.map((toast) => (
        <div
          key={toast.id}
          className={cn(
            "pointer-events-auto flex items-start gap-2.5 rounded-lg border p-3 shadow-lg backdrop-blur-md",
            "bg-white/95 text-slate-900 border-slate-200 dark:bg-slate-900/95 dark:text-slate-100 dark:border-slate-700",
          )}
        >
          {toast.variant === "success" && (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" />
          )}
          {toast.variant === "error" && (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-500" />
          )}
          {toast.variant === "warning" && (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" />
          )}
          {toast.variant === "info" && (
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-sky-500" />
          )}
          <div className="min-w-0 flex-1">
            <div className="text-xs font-semibold">{toast.title}</div>
            {toast.description && (
              <div className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-400">
                {toast.description}
              </div>
            )}
          </div>
          <button
            type="button"
            aria-label="Dismiss notification"
            onClick={() => dismissToast(toast.id)}
            className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
