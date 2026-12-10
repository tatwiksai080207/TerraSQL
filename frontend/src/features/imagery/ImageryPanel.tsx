import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Calendar, Layers, Satellite, SplitSquareHorizontal, Upload, X } from "lucide-react";
import { ApiImage } from "@/components/common/ApiImage";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { useAoiStatusQuery } from "@/hooks/useTerraData";
import { apiClient } from "@/services/apiClient";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import { useAuthStore } from "@/stores/useAuthStore";

export function ImageryPanel() {
  const queryClient = useQueryClient();
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const token = useAuthStore((s) => s.token);
  const layerVisibility = useWorkspaceStore((s) => s.layerVisibility);
  const toggleLayerVisibility = useWorkspaceStore((s) => s.toggleLayerVisibility);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const [vectorLayerName, setVectorLayerName] = useState("");
  const [selectedSceneId, setSelectedSceneId] = useState<string>("");
  const [beforeId, setBeforeId] = useState<string>("");
  const [afterId, setAfterId] = useState<string>("");
  const [compositePreset, setCompositePreset] = useState<"natural_rgb" | "false_color_ir" | "swir_urban">("natural_rgb");
  const [swipeOpen, setSwipeOpen] = useState(false);
  const [swipePct, setSwipePct] = useState(50);
  const [spectralPreview, setSpectralPreview] = useState<{
    title: string;
    url: string;
    stats: Record<string, number>;
  } | null>(null);

  const { data: aoiStatus } = useAoiStatusQuery(activeAoiId);
  const scenesQuery = useQuery({
    queryKey: ["imagery-scenes", activeAoiId, token],
    queryFn: () => apiClient.listImageryScenes(activeAoiId),
    enabled: Boolean(activeAoiId),
  });

  const scenes = scenesQuery.data?.scenes ?? [];
  const activeScene =
    scenes.find((s) => s.id === selectedSceneId) ?? scenes.find((s) => s.is_active) ?? scenes[0];
  const beforeScene = scenes.find((s) => s.id === beforeId) ?? scenes.at(-1);
  const afterScene = scenes.find((s) => s.id === afterId) ?? scenes[0];

  const fetchSceneMut = useMutation({
    mutationFn: (col: "sentinel-2-l2a" | "naip") =>
      apiClient.fetchHistoricalScene(activeAoiId, { collection: col, max_cloud_cover: 35 }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["imagery-scenes", activeAoiId] });
      pushToast({
        variant: "success",
        title: "Historical Scene Attached",
        description: `${res.item_id} (${res.band_names.join(", ")})`,
      });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "STAC Fetch Failed", description: err.message });
    },
  });

  const indexMut = useMutation({
    mutationFn: (index: "NDVI" | "NDWI" | "NDBI") =>
      apiClient.computeSpectralIndex(activeScene!.id, index),
    onSuccess: (res) => {
      setSpectralPreview({
        title: `${res.index} (${res.formula})`,
        url: `${res.preview_url}?t=${Date.now()}`,
        stats: res.stats,
      });
    },
    onError: (err: Error) => {
      pushToast({ variant: "warning", title: "Spectral Index Guard", description: err.message });
    },
  });

  const changeMut = useMutation({
    mutationFn: () => {
      if (!beforeScene || !afterScene || beforeScene.id === afterScene.id) {
        throw new Error("Select two distinct scenes.");
      }
      return apiClient.runChangeDetection(activeAoiId, {
        before_imagery_id: beforeScene.id,
        after_imagery_id: afterScene.id,
        mode: beforeScene.supported_indices.includes("NDVI") && afterScene.supported_indices.includes("NDVI")
          ? "vegetation_change"
          : "rgb_radiometric",
      });
    },
    onSuccess: (res) => {
      setSpectralPreview({
        title: `${res.metric} Change`,
        url: `${res.preview_url}?t=${Date.now()}`,
        stats: {
          gain_pct: res.gain_pct,
          loss_pct: res.loss_pct,
          gain_sqm: res.gain_area_sqm,
          loss_sqm: res.loss_area_sqm,
        },
      });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Change Detection Failed", description: err.message });
    },
  });

  const uploadGeoTiffMut = useMutation({
    mutationFn: (file: File) => apiClient.uploadGeoTiff(activeAoiId, file),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["imagery-scenes", activeAoiId] });
      queryClient.invalidateQueries({ queryKey: ["aoi-status", activeAoiId] });
      pushToast({ variant: "success", title: "GeoTIFF Registered", description: res.imagery_id });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Upload Failed", description: err.message });
    },
  });

  const uploadVectorMut = useMutation({
    mutationFn: ({ name, file }: { name: string; file: File }) =>
      apiClient.uploadVectorLayer(activeAoiId, name, file),
    onSuccess: (res) => {
      setVectorLayerName("");
      queryClient.invalidateQueries({ queryKey: ["layers", activeAoiId] });
      pushToast({ variant: "success", title: "Vector Imported", description: `${res.feature_count} features` });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Vector Upload Failed", description: err.message });
    },
  });


  return (
    <div className="space-y-3 text-xs">
      {/* Active Tile Overlay & Band Inventory */}
      <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60">
        <div className="flex items-center justify-between">
          <span className="flex items-center gap-1.5 font-semibold">
            <Satellite className="h-3.5 w-3.5 text-emerald-500" />
            Imagery Archive ({scenes.length})
          </span>
          <Badge variant={aoiStatus?.imagery_id ? "emerald" : "amber"}>
            {aoiStatus?.status ?? "ready"}
          </Badge>
        </div>

        {aoiStatus?.imagery_id && (
          <label className="flex cursor-pointer items-center justify-between rounded border border-slate-200 bg-white px-2 py-1.5 dark:border-slate-800 dark:bg-slate-900">
            <span>Render GeoTIFF XYZ Overlay</span>
            <input
              type="checkbox"
              checked={layerVisibility.rasterTiles}
              onChange={() => toggleLayerVisibility("rasterTiles")}
              className="h-3.5 w-3.5 accent-emerald-600"
            />
          </label>
        )}

        {scenes.length > 0 && (
          <select
            value={activeScene?.id ?? ""}
            onChange={(e) => setSelectedSceneId(e.target.value)}
            className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-[10px] dark:border-slate-700 dark:bg-slate-900"
          >
            {scenes.map((sc) => (
              <option key={sc.id} value={sc.id}>
                {sc.acquired_at?.slice(0, 10) ?? "Current"} · {sc.collection} ({sc.band_names.length} bands)
              </option>
            ))}
          </select>
        )}

        {activeScene && (
          <div className="space-y-1.5 text-[10px] text-slate-500">
            <div>Bands: {activeScene.band_names.join(", ") || "RGB"}</div>
            <div className="text-slate-400">{activeScene.limitations}</div>

            {/* Guarded Spectral Indices */}
            <div className="flex gap-1.5 pt-1">
              {(["NDVI", "NDWI", "NDBI"] as const).map((idx) => {
                const supported = activeScene.supported_indices.includes(idx);
                return (
                  <Button
                    key={idx}
                    size="sm"
                    variant="outline"
                    disabled={!supported || indexMut.isPending}
                    title={
                      supported
                        ? `Compute scientific ${idx}`
                        : `Requires IR/SWIR bands (${activeScene.limitations})`
                    }
                    onClick={() => indexMut.mutate(idx)}
                    className="flex-1 text-[10px]"
                  >
                    {idx}
                  </Button>
                );
              })}
            </div>

            {/* False-Color / Natural Composite Renderer */}
            <div className="flex items-center gap-1.5 pt-1">
              <select
                aria-label="Band composite preset"
                value={compositePreset}
                onChange={(e) =>
                  setCompositePreset(
                    e.target.value as "natural_rgb" | "false_color_ir" | "swir_urban",
                  )
                }
                className="min-w-0 flex-1 rounded border border-slate-300 bg-white px-1.5 py-1 font-mono text-[10px] dark:border-slate-700 dark:bg-slate-900"
              >
                <option value="natural_rgb">Composite: Natural RGB</option>
                <option
                  value="false_color_ir"
                  disabled={!activeScene.supported_indices.includes("NDVI")}
                >
                  False Color IR (NIR-R-G){!activeScene.supported_indices.includes("NDVI") ? " [No NIR]" : ""}
                </option>
                <option
                  value="swir_urban"
                  disabled={!activeScene.supported_indices.includes("NDBI")}
                >
                  SWIR Urban (SWIR-NIR-R){!activeScene.supported_indices.includes("NDBI") ? " [No SWIR]" : ""}
                </option>
              </select>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="text-[10px]"
                onClick={() =>
                  setSpectralPreview({
                    title: `Composite (${compositePreset})`,
                    url: `/api/v2/imagery/${encodeURIComponent(activeScene.id)}/composite.png?preset=${compositePreset}&t=${Date.now()}`,
                    stats: {
                      bands: activeScene.band_names.length || 3,
                    },
                  })
                }
              >
                Preview
              </Button>
            </div>
          </div>
        )}

        {/* Fetch Historical Multispectral Sentinel-2 Scene */}
        <Button
          size="sm"
          variant="outline"
          className="w-full text-[11px]"
          disabled={fetchSceneMut.isPending}
          onClick={() => fetchSceneMut.mutate("sentinel-2-l2a")}
        >
          <Calendar className="h-3.5 w-3.5 text-sky-500" />
          {fetchSceneMut.isPending ? "Fetching STAC..." : "Pull Sentinel-2 Multispectral Scene"}
        </Button>
      </div>

      {/* Spectral Index / Change Preview Card */}
      {spectralPreview && (
        <div className="space-y-2 rounded-lg border border-emerald-500/40 bg-slate-900 p-2.5 text-slate-100">
          <div className="flex items-center justify-between text-[11px] font-semibold">
            <span>{spectralPreview.title}</span>
            <button type="button" onClick={() => setSpectralPreview(null)}>
              <X className="h-3.5 w-3.5 text-slate-400" />
            </button>
          </div>
          <ApiImage
            path={spectralPreview.url}
            alt={spectralPreview.title}
            className="w-full rounded border border-slate-800"
          />
          <div className="grid grid-cols-2 gap-1 font-mono text-[10px] text-slate-300">
            {Object.entries(spectralPreview.stats).map(([k, v]) => (
              <div key={k} className="flex justify-between">
                <span className="text-slate-400">{k}:</span>
                <span>{v}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Multi-date Before / After Comparison & Change Detection */}
      {scenes.length >= 2 && (
        <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60">
          <div className="flex items-center gap-1.5 font-semibold">
            <SplitSquareHorizontal className="h-3.5 w-3.5 text-sky-500" />
            Temporal Swipe & Change Detection
          </div>
          <select
            value={beforeScene?.id ?? ""}
            onChange={(e) => setBeforeId(e.target.value)}
            className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-[10px] dark:border-slate-700 dark:bg-slate-900"
          >
            {scenes.map((s) => (
              <option key={s.id} value={s.id}>
                Before: {s.acquired_at?.slice(0, 10) ?? s.item_id}
              </option>
            ))}
          </select>
          <select
            value={afterScene?.id ?? ""}
            onChange={(e) => setAfterId(e.target.value)}
            className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-[10px] dark:border-slate-700 dark:bg-slate-900"
          >
            {scenes.map((s) => (
              <option key={s.id} value={s.id}>
                After: {s.acquired_at?.slice(0, 10) ?? s.item_id}
              </option>
            ))}
          </select>
          <div className="flex gap-1.5">
            <Button size="sm" variant="outline" className="flex-1 text-[10px]" onClick={() => setSwipeOpen(true)}>
              Swipe View
            </Button>
            <Button
              size="sm"
              className="flex-1 text-[10px]"
              disabled={changeMut.isPending || beforeScene?.id === afterScene?.id}
              onClick={() => changeMut.mutate()}
            >
              Compute Delta
            </Button>
          </div>
        </div>
      )}

      {/* Upload Custom GeoTIFF / Vector Overlays */}
      <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60">
        <div className="flex items-center gap-1.5 font-semibold">
          <Layers className="h-3.5 w-3.5 text-indigo-400" />
          Upload Custom Raster & Vector
        </div>
        <label className="flex cursor-pointer items-center justify-center gap-1.5 rounded border border-dashed border-slate-400 py-1.5 text-[11px] hover:border-emerald-500">
          <Upload className="h-3.5 w-3.5 text-emerald-500" />
          <span>{uploadGeoTiffMut.isPending ? "Uploading..." : "Upload GeoTIFF (.tif)"}</span>
          <input
            type="file"
            accept=".tif,.tiff,.geotiff"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) uploadGeoTiffMut.mutate(f);
              e.target.value = "";
            }}
          />
        </label>
        <input
          type="text"
          value={vectorLayerName}
          onChange={(e) => setVectorLayerName(e.target.value)}
          placeholder="Vector layer title..."
          className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
        />
        <label className="flex cursor-pointer items-center justify-center gap-1.5 rounded border border-dashed border-slate-400 py-1.5 text-[11px] hover:border-sky-500">
          <Upload className="h-3.5 w-3.5 text-sky-500" />
          <span>{uploadVectorMut.isPending ? "Importing..." : "GeoJSON / KML / GPKG / SHP .zip"}</span>
          <input
            type="file"
            accept=".geojson,.json,.kml,.gpkg,.zip"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) {
                uploadVectorMut.mutate({
                  name: vectorLayerName.trim() || f.name.replace(/\.[^.]+$/, ""),
                  file: f,
                });
              }
              e.target.value = "";
            }}
          />
        </label>
      </div>

      {/* Interactive Before / After Swipe Comparison Overlay Modal */}
      {swipeOpen && scenes.length >= 2 && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-6 backdrop-blur-xs"
          onClick={() => setSwipeOpen(false)}
        >
          <div
            className="w-full max-w-2xl space-y-3 rounded-xl border border-slate-700 bg-slate-900 p-4 text-slate-100 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold">Before / After Raster Comparison</span>
              <button type="button" onClick={() => setSwipeOpen(false)}>
                <X className="h-4 w-4 text-slate-400" />
              </button>
            </div>
            <div className="relative h-96 w-full overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
              <ApiImage
                path={`/api/v2/imagery/${encodeURIComponent(afterScene!.id)}/composite.png?preset=natural_rgb`}
                alt="After scene"
                className="absolute inset-0 h-full w-full object-contain"
              />
              <ApiImage
                path={`/api/v2/imagery/${encodeURIComponent(beforeScene!.id)}/composite.png?preset=natural_rgb`}
                alt="Before scene"
                className="absolute inset-0 h-full w-full object-contain"
                style={{ clipPath: `inset(0 ${100 - swipePct}% 0 0)` }}
              />
              <div
                className="pointer-events-none absolute top-0 bottom-0 w-0.5 bg-emerald-400"
                style={{ left: `${swipePct}%` }}
              />
            </div>
            <input
              type="range"
              min={0}
              max={100}
              value={swipePct}
              onChange={(e) => setSwipePct(Number(e.target.value))}
              className="w-full accent-emerald-500"
            />
          </div>
        </div>
      )}
    </div>
  );
}
