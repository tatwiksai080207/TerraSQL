import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  BarChart3,
  Download,
  FolderKanban,
  Globe2,
  MapPin,
  Moon,
  Search,
  Settings,
  Sun,
} from "lucide-react";
import { useAoisQuery } from "@/hooks/useTerraData";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

interface CommandItem {
  id: string;
  label: string;
  category: string;
  action: () => void;
  icon: "aoi" | "route" | "mode" | "theme";
}

export function CommandPalette() {
  const open = useWorkspaceStore((s) => s.commandPaletteOpen);
  const setOpen = useWorkspaceStore((s) => s.setCommandPaletteOpen);
  const setActiveAoiId = useWorkspaceStore((s) => s.setActiveAoiId);
  const setSceneMode = useWorkspaceStore((s) => s.setSceneMode);
  const toggleTheme = useWorkspaceStore((s) => s.toggleTheme);
  const theme = useWorkspaceStore((s) => s.theme);
  const navigate = useNavigate();
  const { data: aois = [] } = useAoisQuery();
  const [search, setSearch] = useState("");

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen(!open);
      } else if (e.key === "Escape" && open) {
        setOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, setOpen]);

  const commands = useMemo<CommandItem[]>(() => {
    const items: CommandItem[] = [
      {
        id: "nav-workspace",
        label: "Open 3D GIS Workspace",
        category: "Navigation",
        icon: "route",
        action: () => navigate("/"),
      },
      {
        id: "nav-analytics",
        label: "Open Spatial Analytics Dashboard",
        category: "Navigation",
        icon: "route",
        action: () => navigate("/analytics"),
      },
      {
        id: "nav-projects",
        label: "Manage Projects & Sharing",
        category: "Navigation",
        icon: "route",
        action: () => navigate("/projects"),
      },
      {
        id: "nav-exports",
        label: "Exports & Scientific Reports",
        category: "Navigation",
        icon: "route",
        action: () => navigate("/exports"),
      },
      {
        id: "nav-settings",
        label: "System Configuration & Providers",
        category: "Navigation",
        icon: "route",
        action: () => navigate("/settings"),
      },
      {
        id: "mode-3d",
        label: "Switch Globe to 3D Scene Mode",
        category: "Viewport",
        icon: "mode",
        action: () => {
          setSceneMode("3D");
          navigate("/");
        },
      },
      {
        id: "mode-2d",
        label: "Switch Map to 2D Top-Down Mode",
        category: "Viewport",
        icon: "mode",
        action: () => {
          setSceneMode("2D");
          navigate("/");
        },
      },
      {
        id: "toggle-theme",
        label: `Switch to ${theme === "dark" ? "Light" : "Dark"} Workspace Theme`,
        category: "Preferences",
        icon: "theme",
        action: () => toggleTheme(),
      },
    ];

    for (const aoi of aois) {
      items.push({
        id: `aoi-${aoi.aoi_id}`,
        label: `Switch AOI to ${aoi.name} (${aoi.aoi_id})`,
        category: "Study Areas",
        icon: "aoi",
        action: () => {
          setActiveAoiId(aoi.aoi_id);
          navigate("/");
        },
      });
    }
    return items;
  }, [aois, navigate, setActiveAoiId, setSceneMode, theme, toggleTheme]);

  const filtered = commands.filter(
    (c) =>
      c.label.toLowerCase().includes(search.toLowerCase()) ||
      c.category.toLowerCase().includes(search.toLowerCase()),
  );

  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="TerraSQL Command Palette"
      className="fixed inset-0 z-50 flex items-start justify-center bg-slate-950/60 pt-20 backdrop-blur-xs"
      onClick={() => setOpen(false)}
    >
      <div
        className="w-full max-w-lg overflow-hidden rounded-xl border border-slate-300 bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2 border-b border-slate-200 px-3 py-2.5 dark:border-slate-800">
          <Search className="h-4 w-4 text-slate-400" />
          <input
            autoFocus
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Jump to AOI, workspace view, map mode, or settings..."
            className="w-full bg-transparent text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none dark:text-slate-100"
          />
          <kbd className="rounded border border-slate-300 px-1.5 py-0.5 text-[10px] font-mono text-slate-500 dark:border-slate-700">
            ESC
          </kbd>
        </div>

        <div className="max-h-80 overflow-y-auto p-1.5">
          {filtered.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">
              No matching workspace commands found.
            </div>
          ) : (
            filtered.map((cmd) => (
              <button
                key={cmd.id}
                type="button"
                onClick={() => {
                  cmd.action();
                  setOpen(false);
                  setSearch("");
                }}
                className="flex w-full items-center justify-between rounded-md px-3 py-2 text-left text-xs text-slate-800 hover:bg-emerald-500/10 hover:text-emerald-600 dark:text-slate-200 dark:hover:text-emerald-300"
              >
                <span className="flex items-center gap-2.5">
                  {cmd.icon === "aoi" && <MapPin className="h-3.5 w-3.5 text-emerald-500" />}
                  {cmd.icon === "mode" && <Globe2 className="h-3.5 w-3.5 text-sky-500" />}
                  {cmd.icon === "theme" &&
                    (theme === "dark" ? (
                      <Sun className="h-3.5 w-3.5 text-amber-400" />
                    ) : (
                      <Moon className="h-3.5 w-3.5 text-slate-600" />
                    ))}
                  {cmd.icon === "route" && (
                    <>
                      {cmd.id.includes("analytics") && <BarChart3 className="h-3.5 w-3.5 text-sky-500" />}
                      {cmd.id.includes("projects") && <FolderKanban className="h-3.5 w-3.5 text-sky-500" />}
                      {cmd.id.includes("exports") && <Download className="h-3.5 w-3.5 text-sky-500" />}
                      {cmd.id.includes("settings") && <Settings className="h-3.5 w-3.5 text-sky-500" />}
                      {cmd.id.includes("workspace") && <Globe2 className="h-3.5 w-3.5 text-emerald-500" />}
                    </>
                  )}
                  <span className="font-medium">{cmd.label}</span>
                </span>
                <span className="text-[10px] text-slate-400">{cmd.category}</span>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
