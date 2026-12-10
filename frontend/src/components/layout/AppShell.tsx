import { useEffect } from "react";
import { CommandPalette } from "@/components/common/CommandPalette";
import { ErrorBoundary } from "@/components/common/ErrorBoundary";
import { Toaster } from "@/components/common/Toaster";
import { TopBar } from "@/components/layout/TopBar";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

interface AppShellProps {
  children: React.ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const theme = useWorkspaceStore((s) => s.theme);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "dark") {
      root.classList.add("dark");
    } else {
      root.classList.remove("dark");
    }
  }, [theme]);

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <TopBar />
      <main className="relative flex min-h-0 flex-1 overflow-hidden">
        <ErrorBoundary title="TerraSQL Workspace Error">{children}</ErrorBoundary>
      </main>
      <CommandPalette />
      <Toaster />
    </div>
  );
}
