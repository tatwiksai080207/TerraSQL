import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Globe, Loader2, Search, Upload, X } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { apiClient } from "@/services/apiClient";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { GeocodeResult, StacSceneItem } from "@/types/api";

interface GlobalAoiModalProps {
  open: boolean;
  onClose: () => void;
}

export function GlobalAoiModal({ open, onClose }: GlobalAoiModalProps) {
  const queryClient = useQueryClient();
  const activeProjectId = useWorkspaceStore((s) => s.activeProjectId);
  const setActiveAoiId = useWorkspaceStore((s) => s.setActiveAoiId);
  const triggerFlyTo = useWorkspaceStore((s) => s.triggerFlyTo);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const [placeQuery, setPlaceQuery] = useState("");
  const [geoResults, setGeoResults] = useState<GeocodeResult[]>([]);
  const [aoiId, setAoiId] = useState("");
  const [aoiName, setAoiName] = useState("");
  const [bboxText, setBboxText] = useState("-95.11, 29.71, -95.09, 29.73");
  const [imagerySource, setImagerySource] = useState<
    "stac_auto" | "stac_naip" | "stac_sentinel2" | "osm_only"
  >("stac_auto");
  const [startDate, setStartDate] = useState("2024-01-01");
  const [endDate, setEndDate] = useState("2026-12-31");
  const [maxCloud, setMaxCloud] = useState(30);
  const [stacScenes, setStacScenes] = useState<StacSceneItem[]>([]);
  const [selectedScene, setSelectedScene] = useState<StacSceneItem | null>(null);

  const geocodeMut = useMutation({
    mutationFn: (q: string) => apiClient.geocodePlace(q),
    onSuccess: (res) => {
      setGeoResults(res.results);
      if (res.results[0]) {
        const hit = res.results[0];
        triggerFlyTo({ lon: hit.lon, lat: hit.lat, height: 6000 });
      }
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Geocoder Error", description: err.message });
    },
  });

  const stacSearchMut = useMutation({
    mutationFn: (bbox: number[]) =>
      apiClient.searchStac({
        bbox,
        start_date: startDate,
        end_date: endDate,
        max_cloud_cover: maxCloud,
      }),
    onSuccess: (res) => setStacScenes(res.scenes),
    onError: (err: Error) => {
      pushToast({ variant: "warning", title: "STAC Search", description: err.message });
    },
  });

  const createAoiMut = useMutation({
    mutationFn: apiClient.createGlobalAoi,
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["aois"] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      setActiveAoiId(res.aoi_id);
      pushToast({
        variant: "info",
        title: "AOI Ingestion Queued",
        description: `${res.aoi_id} (${res.area_sqkm} km², EPSG:${res.utm_epsg}) job ${res.job.id} started.`,
      });
      onClose();
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "AOI Creation Failed", description: err.message });
    },
  });

  if (!open) return null;

  function parseBbox(): number[] | null {
    const parts = bboxText.split(",").map((s) => Number(s.trim()));
    if (parts.length !== 4 || parts.some((n) => !Number.isFinite(n))) return null;
    return parts;
  }

  function handleCloseAndReset() {
    setGeoResults([]);
    setStacScenes([]);
    setSelectedScene(null);
    onClose();
  }

  function applyGeocodeHit(hit: GeocodeResult) {
    let bb: number[];
    if (hit.bbox && hit.bbox.length === 4) {
      const [w, s, e, n] = hit.bbox.map(Number);
      if (Math.abs(e - w) <= 0.08 && Math.abs(n - s) <= 0.08 && e > w && n > s) {
        bb = [Number(w.toFixed(5)), Number(s.toFixed(5)), Number(e.toFixed(5)), Number(n.toFixed(5))];
      } else {
        bb = [
          Number((hit.lon - 0.008).toFixed(5)),
          Number((hit.lat - 0.007).toFixed(5)),
          Number((hit.lon + 0.008).toFixed(5)),
          Number((hit.lat + 0.007).toFixed(5)),
        ];
      }
    } else {
      bb = [
        Number((hit.lon - 0.008).toFixed(5)),
        Number((hit.lat - 0.007).toFixed(5)),
        Number((hit.lon + 0.008).toFixed(5)),
        Number((hit.lat + 0.007).toFixed(5)),
      ];
    }
    setBboxText(bb.join(", "));
    const cleanSlug = hit.display_name
      .split(",")[0]
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_|_$/g, "")
      .slice(0, 32);
    if (!aoiId) setAoiId(cleanSlug || "custom_aoi");
    if (!aoiName) setAoiName(hit.display_name.split(",").slice(0, 2).join(", "));
    triggerFlyTo({ lon: hit.lon, lat: hit.lat, height: 3500 });
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const bbox = parseBbox();
    if (!bbox) {
      pushToast({
        variant: "warning",
        title: "Invalid Bounding Box",
        description: "Enter 4 comma-separated WGS84 values: minLon, minLat, maxLon, maxLat",
      });
      return;
    }
    createAoiMut.mutate({
      aoi_id: aoiId.trim().toLowerCase().replace(/[^a-z0-9_-]/g, "_"),
      name: aoiName.trim(),
      project_id: activeProjectId,
      bbox,
      imagery_source: imagerySource,
      stac_collection: selectedScene?.collection,
      stac_item_id: selectedScene?.item_id,
      max_cloud_cover: maxCloud,
      ingest_osm: true,
    });
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Global AOI Creation and Ingestion"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-xs"
      onClick={handleCloseAndReset}
    >
      <div
        className="flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-slate-300 bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Globe className="h-4 w-4 text-emerald-500" />
            <span>Global AOI Registration & STAC/OSM Ingestion</span>
          </div>
          <button type="button" onClick={handleCloseAndReset} className="text-slate-400 hover:text-slate-200">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4 text-xs">
          {/* Step 1: Global Place or Lat/Lon Search */}
          <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="font-semibold">1. Search Global Location or Enter Lat, Lon</div>
            <div className="flex gap-2">
              <input
                type="text"
                value={placeQuery}
                onChange={(e) => setPlaceQuery(e.target.value)}
                placeholder="e.g. 'Port of Rotterdam' or '13.0285, 77.5150'"
                className="flex-1 rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
              />
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={geocodeMut.isPending || placeQuery.trim().length < 2}
                onClick={() => geocodeMut.mutate(placeQuery.trim())}
              >
                <Search className="h-3.5 w-3.5" />
                {geocodeMut.isPending ? "Searching..." : "Locate"}
              </Button>
            </div>
            {geoResults.length > 0 && (
              <div className="max-h-28 space-y-1 overflow-y-auto pt-1">
                {geoResults.map((hit, idx) => (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => applyGeocodeHit(hit)}
                    className="flex w-full items-center justify-between rounded border border-slate-200 bg-white px-2 py-1 text-left hover:border-emerald-500 dark:border-slate-800 dark:bg-slate-900 cursor-pointer"
                  >
                    <span className="truncate font-medium">{hit.display_name}</span>
                    <Badge variant="sky">{hit.place_type}</Badge>
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Step 2: AOI Metadata & BBox */}
          <form onSubmit={handleSubmit} className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block font-medium text-slate-600 dark:text-slate-300">
                  AOI Slug ID
                </label>
                <input
                  required
                  value={aoiId}
                  onChange={(e) => setAoiId(e.target.value)}
                  placeholder="rotterdam_port"
                  className="w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 font-mono dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600 dark:text-slate-300">
                  Study Area Title
                </label>
                <input
                  required
                  value={aoiName}
                  onChange={(e) => setAoiName(e.target.value)}
                  placeholder="Port of Rotterdam Oil Terminals"
                  className="w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block font-medium text-slate-600 dark:text-slate-300">
                WGS84 Bounding Box [minLon, minLat, maxLon, maxLat]
              </label>
              <div className="flex gap-2">
                <input
                  required
                  value={bboxText}
                  onChange={(e) => setBboxText(e.target.value)}
                  className="flex-1 rounded border border-slate-300 bg-slate-50 px-2.5 py-1.5 font-mono dark:border-slate-700 dark:bg-slate-950"
                />
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={stacSearchMut.isPending}
                  onClick={() => {
                    const bb = parseBbox();
                    if (bb) stacSearchMut.mutate(bb);
                  }}
                >
                  {stacSearchMut.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    "Search STAC"
                  )}
                </Button>
              </div>
            </div>

            {/* STAC Filters & Results */}
            <div className="grid gap-2 sm:grid-cols-4">
              <div>
                <label className="mb-1 block text-[11px] text-slate-500">Imagery Source</label>
                <select
                  value={imagerySource}
                  onChange={(e) =>
                    setImagerySource(
                      e.target.value as "stac_auto" | "stac_naip" | "stac_sentinel2" | "osm_only",
                    )
                  }
                  className="w-full rounded border border-slate-300 bg-slate-50 px-2 py-1.5 dark:border-slate-700 dark:bg-slate-950"
                >
                  <option value="stac_auto">STAC Auto (NAIP/S2)</option>
                  <option value="stac_naip">NAIP Sub-meter (US)</option>
                  <option value="stac_sentinel2">Sentinel-2 L2A (Global)</option>
                  <option value="osm_only">OSM Vectors Only</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-500">From Date</label>
                <input
                  type="date"
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                  className="w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-500">To Date</label>
                <input
                  type="date"
                  value={endDate}
                  onChange={(e) => setEndDate(e.target.value)}
                  className="w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-500">Max Cloud %</label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={maxCloud}
                  onChange={(e) => setMaxCloud(Number(e.target.value))}
                  className="w-full rounded border border-slate-300 bg-slate-50 px-2 py-1 dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
            </div>

            {stacScenes.length > 0 && (
              <div className="max-h-32 space-y-1 overflow-y-auto rounded border border-slate-200 p-2 dark:border-slate-800">
                <div className="text-[11px] font-medium text-slate-500">
                  Available Planetary Computer STAC Scenes ({stacScenes.length})
                </div>
                {stacScenes.map((sc) => (
                  <button
                    key={sc.item_id}
                    type="button"
                    onClick={() => setSelectedScene(sc)}
                    className={`flex w-full items-center justify-between rounded px-2 py-1 text-left cursor-pointer ${
                      selectedScene?.item_id === sc.item_id
                        ? "bg-emerald-500/15 text-emerald-400"
                        : "hover:bg-slate-100 dark:hover:bg-slate-800"
                    }`}
                  >
                    <span className="truncate font-mono text-[10px]">
                      {sc.collection} · {sc.item_id}
                    </span>
                    <span className="font-mono text-[10px] text-slate-400">
                      {sc.acquired_at?.slice(0, 10) ?? "N/A"} ·{" "}
                      {sc.cloud_cover !== null ? `${sc.cloud_cover}% cloud` : `${sc.gsd_meters}m`}
                    </span>
                  </button>
                ))}
              </div>
            )}

            <div className="flex items-center justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" disabled={createAoiMut.isPending}>
                <Upload className="h-3.5 w-3.5" />
                {createAoiMut.isPending ? "Dispatching..." : "Create & Ingest AOI"}
              </Button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
