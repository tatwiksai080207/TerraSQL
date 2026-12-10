import { useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Copy,
  Crosshair,
  Download,
  FolderOpen,
  Layers,
  Plus,
  Satellite,
  ScanSearch,
  Trash2,
  Wrench,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { DetectionPanel } from "@/features/detection/DetectionPanel";
import { ImageryPanel } from "@/features/imagery/ImageryPanel";
import { GlobalAoiModal } from "@/features/map/GlobalAoiModal";
import { SpatialAnalysisPanel } from "@/features/spatial-analysis/SpatialAnalysisPanel";
import {
  useAoisQuery,
  useLayersQuery,
} from "@/hooks/useTerraData";
import { apiClient } from "@/services/apiClient";
import { useAuthStore } from "@/stores/useAuthStore";
import {
  type LayerVisibilityState,
  useWorkspaceStore,
} from "@/stores/useWorkspaceStore";
import type { LeftSidebarTab } from "@/types/api";
import { cn } from "@/utils/cn";

const ACTIVITY_TABS: Array<{
  id: LeftSidebarTab;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { id: "explorer", label: "AOIs", icon: FolderOpen },
  { id: "layers", label: "Layers", icon: Layers },
  { id: "detection", label: "Detect", icon: ScanSearch },
  { id: "analysis", label: "Tools", icon: Wrench },
  { id: "imagery", label: "Imagery", icon: Satellite },
  { id: "exports", label: "Exports", icon: Download },
];

const LAYER_LABELS: Array<{
  key: keyof LayerVisibilityState;
  label: string;
  color: string;
}> = [
  { key: "aoiBoundary", label: "AOI Boundary", color: "bg-amber-400" },
  { key: "osmWaterways", label: "OSM Waterways", color: "bg-sky-500" },
  { key: "osmRoads", label: "OSM Roads", color: "bg-slate-400" },
  { key: "osmBuildings", label: "OSM Buildings", color: "bg-indigo-400" },
  { key: "vlmFeatures", label: "AI Extracted Features", color: "bg-emerald-500" },
  { key: "queryResults", label: "Active Query Result", color: "bg-rose-500" },
];

export function LeftSidebar() {
  const [globalAoiOpen, setGlobalAoiOpen] = useState(false);
  const navigate = useNavigate();
  const leftSidebarOpen = useWorkspaceStore((s) => s.leftSidebarOpen);
  const setLeftSidebarOpen = useWorkspaceStore((s) => s.setLeftSidebarOpen);
  const leftSidebarWidth = useWorkspaceStore((s) => s.leftSidebarWidth);
  const setLeftSidebarWidth = useWorkspaceStore((s) => s.setLeftSidebarWidth);
  const activeLeftTab = useWorkspaceStore((s) => s.activeLeftTab);
  const setActiveLeftTab = useWorkspaceStore((s) => s.setActiveLeftTab);
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const setActiveAoiId = useWorkspaceStore((s) => s.setActiveAoiId);
  const layerVisibility = useWorkspaceStore((s) => s.layerVisibility);
  const toggleLayerVisibility = useWorkspaceStore((s) => s.toggleLayerVisibility);
  const layerOpacities = useWorkspaceStore((s) => s.layerOpacities);
  const setLayerOpacity = useWorkspaceStore((s) => s.setLayerOpacity);
  const layerColors = useWorkspaceStore((s) => s.layerColors);
  const setLayerColor = useWorkspaceStore((s) => s.setLayerColor);
  const triggerFlyTo = useWorkspaceStore((s) => s.triggerFlyTo);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const user = useAuthStore((s) => s.user);

  const queryClient = useQueryClient();
  const { data: aois = [], isLoading } = useAoisQuery();
  const { data: layersData } = useLayersQuery(activeAoiId);
  const activeAoi = aois.find((a) => a.aoi_id === activeAoiId) ?? aois[0];

  const deleteAoiMut = useMutation({
    mutationFn: apiClient.deleteAoi,
    onSuccess: (_res, deletedId) => {
      queryClient.invalidateQueries({ queryKey: ["aois"] });
      if (activeAoiId === deletedId) {
        setActiveAoiId("houston_tanks");
      }
      pushToast({ variant: "info", title: "AOI Deleted", description: deletedId });
    },
    onError: (err: Error) =>
      pushToast({ variant: "error", title: "Delete AOI Failed", description: err.message }),
  });

  const updateCustomLayerMut = useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload: { visible?: boolean; opacity?: number };
    }) => apiClient.updateLayer(id, payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["layers"] }),
    onError: (err: Error) =>
      pushToast({ variant: "error", title: "Layer Update Failed", description: err.message }),
  });

  const duplicateLayerMut = useMutation({
    mutationFn: apiClient.duplicateLayer,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["layers"] });
      pushToast({ variant: "success", title: "Layer Duplicated" });
    },
    onError: (err: Error) =>
      pushToast({ variant: "error", title: "Duplicate Layer Failed", description: err.message }),
  });

  const deleteLayerMut = useMutation({
    mutationFn: apiClient.deleteLayer,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["layers"] });
      pushToast({ variant: "info", title: "Layer Deleted" });
    },
    onError: (err: Error) =>
      pushToast({ variant: "error", title: "Delete Layer Failed", description: err.message }),
  });

  async function handleAuthenticatedGpkgDownload() {
    try {
      const token = useAuthStore.getState().token;
      const headers: Record<string, string> = {};
      if (token) headers.Authorization = `Bearer ${token}`;
      const res = await fetch(apiClient.getGeoPackageDownloadUrl(activeAoiId), { headers });
      if (!res.ok) {
        throw new Error(await res.text() || `Download failed (${res.status})`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${activeAoiId}_layers.gpkg`;
      a.click();
      URL.revokeObjectURL(url);
      pushToast({ variant: "success", title: "Downloaded GeoPackage" });
    } catch (err) {
      pushToast({
        variant: "error",
        title: "GeoPackage Export Failed",
        description: err instanceof Error ? err.message : "Download failed",
      });
    }
  }

  function startResize(e: React.MouseEvent<HTMLDivElement>) {
    e.preventDefault();
    const startX = e.clientX;
    const startWidth = leftSidebarWidth;
    const onMove = (ev: MouseEvent) => {
      setLeftSidebarWidth(startWidth + (ev.clientX - startX));
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  return (
    <aside className="relative flex h-full shrink-0 border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-950">
      {/* Narrow Activity Icon Rail */}
      <div className="flex w-12 flex-col items-center justify-between border-r border-slate-200 py-2 dark:border-slate-800">
        <div className="flex flex-col gap-1.5">
          {ACTIVITY_TABS.map((tab) => {
            const Icon = tab.icon;
            const active = leftSidebarOpen && activeLeftTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                title={tab.label}
                aria-label={tab.label}
                onClick={() => setActiveLeftTab(tab.id)}
                className={cn(
                  "flex h-9 w-9 flex-col items-center justify-center rounded-md text-[9px] font-medium transition-colors cursor-pointer",
                  active
                    ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
                    : "text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100",
                )}
              >
                <Icon className="h-4 w-4" />
              </button>
            );
          })}
        </div>

        <button
          type="button"
          aria-label={leftSidebarOpen ? "Collapse left sidebar" : "Expand left sidebar"}
          onClick={() => setLeftSidebarOpen(!leftSidebarOpen)}
          className="flex h-8 w-8 items-center justify-center rounded-md text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
        >
          {leftSidebarOpen ? (
            <ChevronLeft className="h-4 w-4" />
          ) : (
            <ChevronRight className="h-4 w-4" />
          )}
        </button>
      </div>

      {/* Expandable Drawer */}
      {leftSidebarOpen && (
        <div
          style={{ width: `${leftSidebarWidth - 48}px` }}
          className="flex h-full max-w-[calc(100vw-3rem)] flex-col overflow-hidden bg-white max-md:fixed max-md:top-12 max-md:bottom-0 max-md:left-12 max-md:z-40 max-md:shadow-2xl dark:bg-slate-900/95 md:dark:bg-slate-900/60"
        >
          <div className="flex h-9 shrink-0 items-center justify-between border-b border-slate-200 px-3 dark:border-slate-800">
            <span className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase dark:text-slate-400">
              {ACTIVITY_TABS.find((t) => t.id === activeLeftTab)?.label}
            </span>
            {activeAoi && (
              <Badge variant="sky" className="font-mono text-[10px]">
                EPSG:{activeAoi.utm_epsg}
              </Badge>
            )}
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto p-3 text-xs">
            {activeLeftTab === "explorer" && (
              <>
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                    Registered Study Areas
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => setGlobalAoiOpen(true)}
                  >
                    <Plus className="h-3 w-3" />
                    New AOI
                  </Button>
                </div>
                {isLoading ? (
                  <div className="space-y-2">
                    <div className="h-16 animate-pulse rounded-lg bg-slate-200 dark:bg-slate-800" />
                    <div className="h-16 animate-pulse rounded-lg bg-slate-200 dark:bg-slate-800" />
                  </div>
                ) : aois.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-slate-300 p-4 text-center text-slate-500 dark:border-slate-700">
                    No AOIs visible for the active session.
                  </div>
                ) : (
                  <div className="space-y-2">
                    {aois.map((aoi) => {
                      const selected = aoi.aoi_id === activeAoiId;
                      const isProtectedDemo =
                        aoi.aoi_id === "houston_tanks" || aoi.aoi_id === "bengaluru_peenya";
                      return (
                        <div
                          key={aoi.aoi_id}
                          className={cn(
                            "rounded-lg border p-2.5 transition-colors",
                            selected
                              ? "border-emerald-500/70 bg-emerald-500/10"
                              : "border-slate-200 bg-slate-50 hover:border-slate-300 dark:border-slate-800 dark:bg-slate-950/60 dark:hover:border-slate-700",
                          )}
                        >
                          <div className="flex items-center justify-between gap-1">
                            <button
                              type="button"
                              onClick={() => setActiveAoiId(aoi.aoi_id)}
                              className="flex min-w-0 flex-1 items-center justify-between gap-1 text-left cursor-pointer"
                            >
                              <span className="truncate font-semibold text-slate-900 dark:text-slate-100">
                                {aoi.name}
                              </span>
                              <Crosshair
                                className={cn(
                                  "h-3.5 w-3.5 shrink-0",
                                  selected ? "text-emerald-500" : "text-slate-400",
                                )}
                              />
                            </button>
                            {user && !isProtectedDemo && (
                              <button
                                type="button"
                                aria-label={`Delete AOI ${aoi.aoi_id}`}
                                title="Delete custom AOI"
                                disabled={deleteAoiMut.isPending}
                                onClick={() => deleteAoiMut.mutate(aoi.aoi_id)}
                                className="rounded p-1 text-slate-400 hover:bg-rose-500/15 hover:text-rose-500 cursor-pointer"
                              >
                                <Trash2 className="h-3 w-3" />
                              </button>
                            )}
                          </div>
                          <button
                            type="button"
                            onClick={() => setActiveAoiId(aoi.aoi_id)}
                            className="w-full text-left cursor-pointer"
                          >
                            <div className="mt-1 flex items-center gap-2 font-mono text-[10px] text-slate-500">
                              <span>{aoi.aoi_id}</span>
                              <span>·</span>
                              <span>{aoi.gsd_meters.toFixed(2)} m/px</span>
                            </div>
                            <div className="mt-2 grid grid-cols-4 gap-1 text-center font-mono text-[10px]">
                              <div className="rounded bg-white/80 py-0.5 dark:bg-slate-900">
                                <div className="font-semibold text-emerald-500">
                                  {aoi.counts.vlm_features}
                                </div>
                                <div className="text-[9px] text-slate-400">VLM</div>
                              </div>
                              <div className="rounded bg-white/80 py-0.5 dark:bg-slate-900">
                                <div className="font-semibold text-sky-500">
                                  {aoi.counts.waterways}
                                </div>
                                <div className="text-[9px] text-slate-400">H2O</div>
                              </div>
                              <div className="rounded bg-white/80 py-0.5 dark:bg-slate-900">
                                <div className="font-semibold text-slate-600 dark:text-slate-300">
                                  {aoi.counts.roads}
                                </div>
                                <div className="text-[9px] text-slate-400">Roads</div>
                              </div>
                              <div className="rounded bg-white/80 py-0.5 dark:bg-slate-900">
                                <div className="font-semibold text-indigo-400">
                                  {aoi.counts.buildings}
                                </div>
                                <div className="text-[9px] text-slate-400">Bldg</div>
                              </div>
                            </div>
                          </button>
                        </div>
                      );
                    })}
                  </div>
                )}
              </>
            )}

            {activeLeftTab === "layers" && (
              <div className="space-y-3">
                <div className="flex items-center justify-between text-[11px] font-medium text-slate-500 dark:text-slate-400">
                  <span>Core Map Layers</span>
                  <button
                    type="button"
                    onClick={() => {
                      const geom = activeAoi?.bounds_geojson;
                      if (geom && geom.type === "Polygon") {
                        const ring = (geom.coordinates as number[][][])[0] ?? [];
                        if (ring.length > 0) {
                          const avgLon = ring.reduce((s, p) => s + p[0], 0) / ring.length;
                          const avgLat = ring.reduce((s, p) => s + p[1], 0) / ring.length;
                          triggerFlyTo({ lon: avgLon, lat: avgLat, height: 3000 });
                        }
                      }
                    }}
                    className="text-[10px] text-emerald-500 hover:underline cursor-pointer"
                  >
                    Zoom to AOI
                  </button>
                </div>

                {LAYER_LABELS.map((item) => {
                  const enabled = layerVisibility[item.key];
                  const opacity = layerOpacities[item.key] ?? 0.85;
                  const color = layerColors[item.key] ?? "#10b981";
                  return (
                    <div
                      key={item.key}
                      className="space-y-2 rounded-md border border-slate-200 bg-slate-50 p-2.5 dark:border-slate-800 dark:bg-slate-950/60"
                    >
                      <div className="flex items-center justify-between">
                        <label className="flex cursor-pointer items-center gap-2">
                          <input
                            type="checkbox"
                            checked={enabled}
                            onChange={() => toggleLayerVisibility(item.key)}
                            className="h-3.5 w-3.5 accent-emerald-600"
                          />
                          <span className="text-xs font-medium text-slate-800 dark:text-slate-200">
                            {item.label}
                          </span>
                        </label>
                        <input
                          type="color"
                          aria-label={`${item.label} color`}
                          value={color}
                          onChange={(e) => setLayerColor(item.key, e.target.value)}
                          className="h-5 w-6 cursor-pointer rounded border-0 bg-transparent p-0"
                        />
                      </div>

                      {enabled && (
                        <div className="flex items-center gap-2 text-[10px] text-slate-500">
                          <span>Opacity</span>
                          <input
                            type="range"
                            min="0.1"
                            max="1"
                            step="0.05"
                            value={opacity}
                            onChange={(e) =>
                              setLayerOpacity(item.key, Number(e.target.value))
                            }
                            className="h-1 flex-1 accent-emerald-500"
                          />
                          <span className="w-8 text-right font-mono">
                            {Math.round(opacity * 100)}%
                          </span>
                        </div>
                      )}
                    </div>
                  );
                })}

                {/* Custom / Analytical GIS Layers */}
                {(layersData?.custom_layers ?? []).length > 0 && (
                  <div className="space-y-2 pt-2">
                    <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                      Analytical & Uploaded Layers
                    </div>
                    {layersData!.custom_layers.map((cl) => (
                      <div
                        key={cl.id}
                        className="flex items-center justify-between rounded-md border border-slate-200 bg-slate-50 px-2.5 py-2 dark:border-slate-800 dark:bg-slate-950/60"
                      >
                        <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                          <input
                            type="checkbox"
                            checked={cl.visible}
                            onChange={() =>
                              updateCustomLayerMut.mutate({
                                id: cl.id,
                                payload: { visible: !cl.visible },
                              })
                            }
                            className="h-3.5 w-3.5 accent-emerald-600"
                          />
                          <span className="truncate text-xs font-medium">
                            {cl.name} ({cl.feature_count})
                          </span>
                        </label>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            title="Duplicate layer"
                            onClick={() => duplicateLayerMut.mutate(cl.id)}
                            className="p-1 text-slate-400 hover:text-emerald-500 cursor-pointer"
                          >
                            <Copy className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            title="Delete layer"
                            onClick={() => deleteLayerMut.mutate(cl.id)}
                            className="p-1 text-slate-400 hover:text-rose-500 cursor-pointer"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {activeLeftTab === "imagery" && <ImageryPanel />}

            {activeLeftTab === "detection" && <DetectionPanel />}

            {activeLeftTab === "analysis" && <SpatialAnalysisPanel />}

            {activeLeftTab === "exports" && (
              <div className="space-y-3">
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60">
                  <div className="font-semibold text-slate-900 dark:text-slate-100">
                    QGIS OGC GeoPackage
                  </div>
                  <p className="mt-1 text-[11px] text-slate-500">
                    Export AOI boundary, OSM waterways, roads, buildings, and VLM extracted features as one multi-layer GeoPackage.
                  </p>
                  <Button
                    type="button"
                    size="sm"
                    className="mt-2.5 w-full"
                    onClick={() => void handleAuthenticatedGpkgDownload()}
                  >
                    <Download className="h-3.5 w-3.5" />
                    Download {activeAoiId}.gpkg
                  </Button>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  className="w-full"
                  onClick={() => navigate("/exports")}
                >
                  Open Full Export & Report Center
                </Button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Resize Handle */}
      {leftSidebarOpen && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize left sidebar"
          onMouseDown={startResize}
          className="w-1 cursor-col-resize bg-transparent transition-colors hover:bg-emerald-500/50"
        />
      )}
      <GlobalAoiModal open={globalAoiOpen} onClose={() => setGlobalAoiOpen(false)} />
    </aside>
  );
}
