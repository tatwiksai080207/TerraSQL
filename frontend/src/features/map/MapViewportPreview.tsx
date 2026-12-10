import { Compass, Layers, MapPin } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { useAoisQuery } from "@/hooks/useTerraData";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

function extractRings(geometry: { type: string; coordinates: unknown } | null): number[][][] {
  if (!geometry || !geometry.coordinates) return [];
  if (geometry.type === "Polygon") {
    return (geometry.coordinates as number[][][]).slice(0, 1);
  }
  if (geometry.type === "MultiPolygon") {
    const mp = geometry.coordinates as number[][][][];
    return mp.map((poly) => poly[0]).filter(Boolean);
  }
  return [];
}

export function MapViewportPreview() {
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const sceneMode = useWorkspaceStore((s) => s.sceneMode);
  const lastQueryResponse = useWorkspaceStore((s) => s.lastQueryResponse);
  const layerVisibility = useWorkspaceStore((s) => s.layerVisibility);

  const { data: aois = [] } = useAoisQuery();
  const activeAoi = aois.find((a) => a.aoi_id === activeAoiId) ?? aois[0];

  const aoiRings = extractRings(activeAoi?.bounds_geojson ?? null);
  const queryFeatures =
    layerVisibility.queryResults && lastQueryResponse?.aoi_id === activeAoiId
      ? lastQueryResponse.geojson.features
      : [];

  // Compute bounding extent across AOI polygon to project nicely into SVG coordinates
  const allPts = aoiRings.flat();
  let minLon = -95.2;
  let maxLon = -95.0;
  let minLat = 29.6;
  let maxLat = 29.8;
  if (allPts.length > 0) {
    minLon = Math.min(...allPts.map((p) => p[0]));
    maxLon = Math.max(...allPts.map((p) => p[0]));
    minLat = Math.min(...allPts.map((p) => p[1]));
    maxLat = Math.max(...allPts.map((p) => p[1]));
  }
  const padLon = Math.max((maxLon - minLon) * 0.12, 0.0005);
  const padLat = Math.max((maxLat - minLat) * 0.12, 0.0005);
  const x0 = minLon - padLon;
  const x1 = maxLon + padLon;
  const y0 = minLat - padLat;
  const y1 = maxLat + padLat;

  const projectPoint = ([lon, lat]: number[]) => {
    const x = ((lon - x0) / (x1 - x0)) * 800;
    const y = 500 - ((lat - y0) / (y1 - y0)) * 500;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  };

  return (
    <div className="relative flex h-full w-full flex-col overflow-hidden bg-slate-950 text-slate-100">
      {/* Subtle Blueprint Grid */}
      <div
        className="pointer-events-none absolute inset-0 opacity-20"
        style={{
          backgroundImage:
            "linear-gradient(to right, rgba(56,189,248,0.18) 1px, transparent 1px), linear-gradient(to bottom, rgba(56,189,248,0.18) 1px, transparent 1px)",
          backgroundSize: "48px 48px",
        }}
      />

      {/* Top Left HUD */}
      <div className="relative z-10 flex items-center justify-between p-3">
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/85 px-3 py-1.5 backdrop-blur-md">
          <MapPin className="h-3.5 w-3.5 text-emerald-400" />
          <span className="text-xs font-semibold">
            {activeAoi?.name ?? activeAoiId}
          </span>
          <Badge variant="sky">{sceneMode} Mode</Badge>
          {activeAoi && (
            <span className="font-mono text-[11px] text-slate-400">
              EPSG:{activeAoi.utm_epsg} · {activeAoi.gsd_meters.toFixed(2)} m/px
            </span>
          )}
        </div>

        <div className="hidden items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/85 px-2.5 py-1.5 font-mono text-[11px] text-slate-300 backdrop-blur-md sm:flex">
          <Compass className="h-3.5 w-3.5 text-emerald-400" />
          <span>WGS84 Geographic Extent</span>
        </div>
      </div>

      {/* Live GeoJSON SVG Viewport */}
      <div className="relative flex flex-1 items-center justify-center p-4">
        <svg
          viewBox="0 0 800 500"
          className="h-full max-h-[520px] w-full max-w-[820px] rounded-xl border border-slate-800/80 bg-slate-900/40 shadow-inner"
        >
          {layerVisibility.aoiBoundary &&
            aoiRings.map((ring, idx) => (
              <polygon
                key={`aoi-${idx}`}
                points={ring.map(projectPoint).join(" ")}
                fill="rgba(16, 185, 129, 0.06)"
                stroke="#f59e0b"
                strokeWidth="2"
                strokeDasharray="6 4"
              />
            ))}

          {queryFeatures.map((feat, fIdx) => {
            const rings = extractRings(feat.geometry);
            return rings.map((ring, rIdx) => (
              <polygon
                key={`q-${fIdx}-${rIdx}`}
                points={ring.map(projectPoint).join(" ")}
                fill="rgba(16, 185, 129, 0.35)"
                stroke="#34d399"
                strokeWidth="1.5"
              />
            ));
          })}
        </svg>

        {queryFeatures.length === 0 && (
          <div className="pointer-events-none absolute bottom-8 rounded-md border border-slate-800 bg-slate-900/90 px-3 py-1.5 text-[11px] text-slate-400 backdrop-blur-xs">
            <Layers className="mr-1.5 inline h-3.5 w-3.5 text-emerald-400" />
            Phase 2 GeoJSON Spatial Viewport · CesiumJS 3D Earth engine mounts in Phase 3
          </div>
        )}
      </div>

      {/* Coordinate Footer Strip */}
      <div className="relative z-10 flex h-7 shrink-0 items-center justify-between border-t border-slate-800 bg-slate-950/90 px-3 font-mono text-[10px] text-slate-400">
        <span>
          BBox: [{minLon.toFixed(4)}, {minLat.toFixed(4)}] to [{maxLon.toFixed(4)},{" "}
          {maxLat.toFixed(4)}]
        </span>
        <span>
          Active Features Rendered: {queryFeatures.length} · Cached VLM:{" "}
          {activeAoi?.counts.vlm_features ?? 0}
        </span>
      </div>
    </div>
  );
}
