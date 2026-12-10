import { Suspense, lazy, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppShell } from "@/components/layout/AppShell";
import { useAuthStore } from "@/stores/useAuthStore";

const WorkspacePage = lazy(() =>
  import("@/app/pages/WorkspacePage").then((m) => ({ default: m.WorkspacePage })),
);
const AnalyticsPage = lazy(() =>
  import("@/app/pages/AnalyticsPage").then((m) => ({ default: m.AnalyticsPage })),
);
const ProjectsPage = lazy(() =>
  import("@/app/pages/ProjectsPage").then((m) => ({ default: m.ProjectsPage })),
);
const ExportsPage = lazy(() =>
  import("@/app/pages/ExportsPage").then((m) => ({ default: m.ExportsPage })),
);
const SettingsPage = lazy(() =>
  import("@/app/pages/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);

function RouteLoadingFallback() {
  return (
    <div className="flex h-full w-full items-center justify-center bg-slate-950/60 p-6">
      <div className="w-72 space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-5">
        <div className="h-3 w-32 animate-pulse rounded bg-emerald-500/30" />
        <div className="h-2 w-full animate-pulse rounded bg-slate-800" />
        <div className="h-2 w-3/4 animate-pulse rounded bg-slate-800" />
      </div>
    </div>
  );
}

export function App() {
  const session = useAuthStore((state) => state.token);
  return <SessionApp key={session ?? "guest"} />;
}

function SessionApp() {
  const [queryClient] = useState(() => new QueryClient({
    defaultOptions: { queries: { refetchOnWindowFocus: false, retry: 1 } },
  }));

  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AppShell>
          <Suspense fallback={<RouteLoadingFallback />}>
            <Routes>
              <Route path="/" element={<WorkspacePage />} />
              <Route path="/analytics" element={<AnalyticsPage />} />
              <Route path="/projects" element={<ProjectsPage />} />
              <Route path="/exports" element={<ExportsPage />} />
              <Route path="/settings" element={<SettingsPage />} />
            </Routes>
          </Suspense>
        </AppShell>
      </BrowserRouter>
    </QueryClientProvider>
  );
}

export default App;
