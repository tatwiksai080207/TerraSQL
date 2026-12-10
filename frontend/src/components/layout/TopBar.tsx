import { useState } from "react";
import { NavLink } from "react-router-dom";
import {
  BarChart3,
  Cpu,
  Download,
  FolderKanban,
  Globe2,
  LogOut,
  Menu,
  Moon,
  Search,
  Settings,
  Sun,
  User,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { AuthModal } from "@/features/projects/AuthModal";
import { useAoisQuery, useHealthQuery, useProjectsQuery } from "@/hooks/useTerraData";
import { useAuthStore } from "@/stores/useAuthStore";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { SceneMode } from "@/types/api";
import { cn } from "@/utils/cn";

export function TopBar() {
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const theme = useWorkspaceStore((s) => s.theme);
  const toggleTheme = useWorkspaceStore((s) => s.toggleTheme);
  const activeProjectId = useWorkspaceStore((s) => s.activeProjectId);
  const setActiveProjectId = useWorkspaceStore((s) => s.setActiveProjectId);
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const setActiveAoiId = useWorkspaceStore((s) => s.setActiveAoiId);
  const sceneMode = useWorkspaceStore((s) => s.sceneMode);
  const setSceneMode = useWorkspaceStore((s) => s.setSceneMode);
  const setCommandPaletteOpen = useWorkspaceStore((s) => s.setCommandPaletteOpen);

  const user = useAuthStore((s) => s.user);
  const clearSession = useAuthStore((s) => s.clearSession);

  const { data: health } = useHealthQuery();
  const { data: aois = [] } = useAoisQuery();
  const { data: projectData } = useProjectsQuery();
  const projects = projectData?.projects ?? [];

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    cn(
      "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors",
      isActive
        ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
        : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white",
    );

  return (
    <>
      <header className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-slate-200 bg-white px-3 dark:border-slate-800 dark:bg-slate-950">
        {/* Left: Brand & Project / AOI selectors */}
        <div className="flex min-w-0 items-center gap-2">
          <NavLink to="/" className="flex shrink-0 items-center gap-2 pr-1">
            <div className="flex h-7 w-7 items-center justify-center rounded-md bg-emerald-600 text-white shadow-xs">
              <Globe2 className="h-4 w-4" />
            </div>
            <div className="hidden leading-tight sm:block">
              <div className="flex items-center gap-1.5 text-xs font-bold tracking-tight text-slate-900 dark:text-slate-100">
                <span>TerraSQL</span>
                <span className="rounded bg-emerald-500/15 px-1 py-0.2 font-mono text-[10px] font-semibold text-emerald-600 dark:text-emerald-300">
                  2.0
                </span>
              </div>
              <div className="text-[10px] text-slate-500 dark:text-slate-400">
                GeoAI Intelligence
              </div>
            </div>
          </NavLink>

          <div className="hidden h-5 w-px bg-slate-200 sm:block dark:bg-slate-800" />

          {/* Project Selector */}
          <select
            aria-label="Active workspace project"
            value={activeProjectId}
            onChange={(e) => setActiveProjectId(e.target.value)}
            className="hidden h-7 max-w-44 truncate rounded-md border border-slate-300 bg-slate-50 px-2 text-xs font-medium text-slate-800 focus:border-emerald-500 focus:outline-none 2xl:block dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            {projects.length === 0 ? (
              <option value="proj_terrasql_demo">Public Research Workspace</option>
            ) : (
              projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))
            )}
          </select>

          {/* Active AOI Selector */}
          <select
            aria-label="Active area of interest"
            value={activeAoiId}
            onChange={(e) => setActiveAoiId(e.target.value)}
            className="h-7 max-w-40 truncate rounded-md border border-slate-300 bg-slate-50 px-2 font-mono text-xs text-slate-800 focus:border-emerald-500 focus:outline-none sm:max-w-48 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            {aois.length === 0 ? (
              <option value={activeAoiId}>{activeAoiId}</option>
            ) : (
              aois.map((a) => (
                <option key={a.aoi_id} value={a.aoi_id}>
                  {a.aoi_id} · EPSG:{a.utm_epsg}
                </option>
              ))
            )}
          </select>

          {/* Command Palette / Place Search */}
          <button
            type="button"
            title="Search workspace or jump to AOI (Ctrl+K)"
            onClick={() => setCommandPaletteOpen(true)}
            className="hidden h-7 shrink-0 items-center gap-2 whitespace-nowrap rounded-md border border-slate-300 bg-slate-50 px-2.5 text-xs text-slate-500 hover:border-emerald-500/60 hover:text-slate-800 2xl:flex dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400 dark:hover:text-slate-200 cursor-pointer"
          >
            <Search className="h-3.5 w-3.5 shrink-0" />
            <span>Search workspace or jump to AOI...</span>
            <kbd className="rounded border border-slate-300 px-1 py-0.2 font-mono text-[10px] dark:border-slate-700">
              Ctrl K
            </kbd>
          </button>
          <button
            type="button"
            aria-label="Open workspace command search"
            title="Search workspace (Ctrl+K)"
            onClick={() => setCommandPaletteOpen(true)}
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-slate-300 bg-slate-50 text-slate-500 hover:border-emerald-500/60 hover:text-slate-800 2xl:hidden dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400 cursor-pointer"
          >
            <Search className="h-3.5 w-3.5" />
          </button>
        </div>

        {/* Center/Right: Routes & Map Modes */}
        <div className="flex shrink-0 items-center gap-1.5">
          <nav aria-label="Primary sections" className="hidden items-center gap-0.5 lg:flex">
            <NavLink to="/" end className={navLinkClass}>
              <Globe2 className="h-3.5 w-3.5 shrink-0" />
              <span>Map</span>
            </NavLink>
            <NavLink to="/analytics" className={navLinkClass}>
              <BarChart3 className="h-3.5 w-3.5 shrink-0" />
              <span>Analytics</span>
            </NavLink>
            <NavLink to="/projects" className={navLinkClass}>
              <FolderKanban className="h-3.5 w-3.5 shrink-0" />
              <span>Projects</span>
            </NavLink>
            <NavLink to="/exports" className={navLinkClass}>
              <Download className="h-3.5 w-3.5 shrink-0" />
              <span>Exports</span>
            </NavLink>
            <NavLink to="/settings" className={navLinkClass}>
              <Settings className="h-3.5 w-3.5 shrink-0" />
              <span>Settings</span>
            </NavLink>
          </nav>

          {/* Mobile/Tablet Navigation Menu Trigger */}
          <button
            type="button"
            aria-label="Toggle mobile navigation"
            onClick={() => setMobileMenuOpen((v) => !v)}
            className="flex h-7 w-7 items-center justify-center rounded-md border border-slate-300 bg-slate-50 text-slate-600 lg:hidden dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 cursor-pointer"
          >
            {mobileMenuOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
          </button>

          {/* 3D / 2.5D / 2D Scene Mode Switcher */}
          <div
            role="group"
            aria-label="Map scene dimensions"
            className="hidden shrink-0 items-center rounded-md border border-slate-300 bg-slate-100 p-0.5 sm:flex dark:border-slate-700 dark:bg-slate-900"
          >
            {(["3D", "2.5D", "2D"] as SceneMode[]).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setSceneMode(mode)}
                className={cn(
                  "rounded px-2 py-0.5 font-mono text-[11px] font-medium transition-colors cursor-pointer",
                  sceneMode === mode
                    ? "bg-emerald-600 text-white"
                    : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200",
                )}
              >
                {mode}
              </button>
            ))}
          </div>

          {/* Live System / GPU Status Pill */}
          <Badge
            variant={health?.status === "healthy" ? "emerald" : "amber"}
            title={
              health?.gpu.cuda_available
                ? `${health.gpu.device_name} · ${health.gpu.total_vram_mb} MB VRAM`
                : "API status"
            }
            className="hidden whitespace-nowrap 2xl:inline-flex"
          >
            <Cpu className="h-3 w-3 shrink-0" />
            <span>
              {health?.gpu.cuda_available
                ? `${(health.gpu.device_name || "CUDA GPU").replace("NVIDIA GeForce ", "").replace(" Laptop GPU", "")} · ${health.gpu_lock.locked ? "Busy" : "Ready"}`
                : health?.status === "healthy"
                  ? "API Online"
                  : "Connecting"}
            </span>
          </Badge>

          {/* Theme Switcher */}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
            onClick={toggleTheme}
          >
            {theme === "dark" ? (
              <Sun className="h-4 w-4 text-amber-400" />
            ) : (
              <Moon className="h-4 w-4 text-slate-700" />
            )}
          </Button>

          {/* Auth / User Control */}
          {user ? (
            <div className="flex items-center gap-1.5 rounded-md border border-slate-300 bg-slate-50 px-2 py-1 dark:border-slate-700 dark:bg-slate-900">
              <User className="h-3.5 w-3.5 text-emerald-500" />
              <span className="max-w-24 truncate text-xs font-medium text-slate-800 dark:text-slate-200">
                {user.username}
              </span>
              <button
                type="button"
                aria-label="Sign out"
                onClick={clearSession}
                className="text-slate-400 hover:text-rose-500 cursor-pointer"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setAuthModalOpen(true)}
            >
              <User className="h-3.5 w-3.5" />
              <span>Sign In</span>
            </Button>
          )}
        </div>
      </header>

      {mobileMenuOpen && (
        <div className="z-50 flex flex-col gap-1 border-b border-slate-200 bg-white px-3 py-2 lg:hidden dark:border-slate-800 dark:bg-slate-950">
          <div className="flex flex-wrap gap-1">
            {[
              { to: "/", label: "Map" },
              { to: "/analytics", label: "Analytics" },
              { to: "/projects", label: "Projects" },
              { to: "/exports", label: "Exports" },
              { to: "/settings", label: "Settings" },
            ].map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === "/"}
                onClick={() => setMobileMenuOpen(false)}
                className={navLinkClass}
              >
                {item.label}
              </NavLink>
            ))}
          </div>
          <div className="flex items-center gap-1 pt-1 sm:hidden">
            {(["3D", "2.5D", "2D"] as SceneMode[]).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => {
                  setSceneMode(mode);
                  setMobileMenuOpen(false);
                }}
                className={cn(
                  "rounded px-2 py-0.5 font-mono text-[11px] font-medium",
                  sceneMode === mode
                    ? "bg-emerald-600 text-white"
                    : "border border-slate-300 text-slate-600 dark:border-slate-700 dark:text-slate-300",
                )}
              >
                {mode}
              </button>
            ))}
          </div>
        </div>
      )}

      <AuthModal open={authModalOpen} onClose={() => setAuthModalOpen(false)} />
    </>
  );
}
