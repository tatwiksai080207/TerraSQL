import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Layers, Play, Wrench } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { apiClient } from "@/services/apiClient";
import { useAuthStore } from "@/stores/useAuthStore";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { PipelineResponse } from "@/types/api";

const BASE_LAYERS = [
  "vlm_extracted_features",
  "osm_waterways",
  "osm_roads",
  "osm_buildings",
  "aoi_boundary",
];

export function SpatialAnalysisPanel() {
  const queryClient = useQueryClient();
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const setLastQueryResponse = useWorkspaceStore((s) => s.setLastQueryResponse);
  const setActiveBottomTab = useWorkspaceStore((s) => s.setActiveBottomTab);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const user = useAuthStore((s) => s.user);

  const [operation, setOperation] = useState("buffer");
  const [sourceLayer, setSourceLayer] = useState("osm_waterways");
  const [targetLayer, setTargetLayer] = useState("vlm_extracted_features");
  const [distanceM, setDistanceM] = useState(250);
  const [epsM, setEpsM] = useState(75);
  const [minPts, setMinPts] = useState(3);
  const [bandIndex, setBandIndex] = useState(1);
  const [zoneLayer, setZoneLayer] = useState("vlm_extracted_features");
  const [observerLon, setObserverLon] = useState(-95.205);
  const [observerLat, setObserverLat] = useState(29.727);
  const [targetLon, setTargetLon] = useState(-95.201);
  const [targetLat, setTargetLat] = useState(29.729);
  const [weightWater, setWeightWater] = useState(0.5);
  const [weightRoad, setWeightRoad] = useState(0.5);
  const [gridCellM, setGridCellM] = useState(150);
  const [saveAsName, setSaveAsName] = useState("");

  const catalogQuery = useQuery({
    queryKey: ["analysis-catalog"],
    queryFn: () => apiClient.getAnalysisCatalog(),
    staleTime: 60000,
  });

  const runMut = useMutation({
    mutationFn: () => {
      const params: Record<string, unknown> = {
        distance_meters: distanceM,
        eps_meters: epsM,
        min_points: minPts,
        max_distance_meters: distanceM,
        radius_meters: distanceM,
        band_index: bandIndex,
        zone_layer: zoneLayer,
        observer_lon: observerLon,
        observer_lat: observerLat,
        target_lon: targetLon,
        target_lat: targetLat,
        start_lon: observerLon,
        start_lat: observerLat,
        end_lon: targetLon,
        end_lat: targetLat,
        weight_water_proximity: weightWater,
        weight_road_proximity: weightRoad,
        grid_cell_meters: gridCellM,
      };
      return apiClient.runSpatialAnalysis({
        aoi_id: activeAoiId,
        operation,
        source_layer: sourceLayer,
        target_layer: targetLayer,
        params,
        save_as_layer: user && saveAsName.trim() ? saveAsName.trim() : undefined,
      });
    },
    onSuccess: (res) => {
      const rows = res.rows ?? [];
      const cols = rows.length > 0 ? Object.keys(rows[0]) : [];
      const synthesized: PipelineResponse = {
        query: `Spatial Tool: ${res.operation}`,
        aoi_id: res.aoi_id,
        plan: {
          raw_query: res.operation,
          aoi_id: res.aoi_id,
          known_osm_layers: [],
          unmapped_vlm_targets: [],
          spatial_operations: [res.operation],
          requires_vlm: false,
          zero_detection_targets: [],
          reasoning: "Direct PostGIS / GIS Tool Execution",
        },
        sql: res.sql ?? "",
        row_count: rows.length,
        columns: cols,
        rows,
        warnings: [],
        execution_time_ms: 0,
        total_latency_ms: 0,
        llm_latency_ms: 0,
        postgis_latency_ms: 0,
        geojson: res.geojson,
        association_rules: [],
      };
      setLastQueryResponse(synthesized);
      setActiveBottomTab("attributes");
      if (res.saved_layer_id) {
        queryClient.invalidateQueries({ queryKey: ["layers", activeAoiId] });
      }
      pushToast({
        variant: "success",
        title: `Analysis '${res.operation}' Completed`,
        description: `${res.geojson.features.length} output geometries${res.saved_layer_id ? " saved as persistent GIS layer" : ""}.`,
      });
    },
    onError: (err: Error) => {
      pushToast({
        variant: "error",
        title: "Spatial Tool Error",
        description: err.message,
      });
    },
  });

  const vectorOps = catalogQuery.data?.vector_operations ?? [];
  const advOps = catalogQuery.data?.advanced_operations ?? [];
  const selectedVecMeta = vectorOps.find((v) => v.id === operation);
  const needsTarget = selectedVecMeta?.requires_target === "yes";

  return (
    <div className="space-y-3 text-xs">
      <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60">
        <div className="mb-2 flex items-center gap-1.5 font-semibold text-slate-900 dark:text-slate-100">
          <Wrench className="h-3.5 w-3.5 text-emerald-500" />
          Metric GIS Geoprocessing
        </div>

        <div className="space-y-2.5">
          <div>
            <label className="mb-1 block text-[11px] text-slate-500">Operation</label>
            <select
              value={operation}
              onChange={(e) => setOperation(e.target.value)}
              className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
            >
              <optgroup label="Core PostGIS Vector Tools">
                {vectorOps.map((op) => (
                  <option key={op.id} value={op.id}>
                    {op.label}
                  </option>
                ))}
              </optgroup>
              <optgroup label="Advanced Network, Raster & Terrain">
                {advOps.map((op) => (
                  <option key={op.id} value={op.id}>
                    {op.label} ({op.prerequisite})
                  </option>
                ))}
              </optgroup>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-[11px] text-slate-500">Source Layer</label>
            <select
              value={sourceLayer}
              onChange={(e) => setSourceLayer(e.target.value)}
              className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
            >
              {BASE_LAYERS.map((lyr) => (
                <option key={lyr} value={lyr}>
                  {lyr}
                </option>
              ))}
            </select>
          </div>

          {needsTarget && (
            <div>
              <label className="mb-1 block text-[11px] text-slate-500">Target / Overlay Layer</label>
              <select
                value={targetLayer}
                onChange={(e) => setTargetLayer(e.target.value)}
                className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
              >
                {BASE_LAYERS.map((lyr) => (
                  <option key={lyr} value={lyr}>
                    {lyr}
                  </option>
                ))}
              </select>
            </div>
          )}

          {(operation === "buffer" || operation === "spatial_join" || operation === "service_area") && (
            <div>
              <label className="mb-1 block text-[11px] text-slate-500">Distance / Cutoff (meters)</label>
              <input
                type="number"
                min={1}
                max={15000}
                value={distanceM}
                onChange={(e) => setDistanceM(Number(e.target.value))}
                className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
          )}

          {(operation === "clustering" || operation === "density" || operation === "heatmap") && (
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="mb-1 block text-[11px] text-slate-500">
                  {operation === "clustering" ? "Eps (m)" : "Grid Cell (m)"}
                </label>
                <input
                  type="number"
                  min={5}
                  value={epsM}
                  onChange={(e) => setEpsM(Number(e.target.value))}
                  className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-500">Min Pts</label>
                <input
                  type="number"
                  min={2}
                  value={minPts}
                  onChange={(e) => setMinPts(Number(e.target.value))}
                  className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
                />
              </div>
            </div>
          )}

          {operation === "zonal_statistics" && (
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="mb-1 block text-[11px] text-slate-500">Band Index</label>
                <input
                  type="number"
                  min={1}
                  max={16}
                  value={bandIndex}
                  onChange={(e) => setBandIndex(Number(e.target.value))}
                  className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-500">Zone Polygons</label>
                <select
                  value={zoneLayer}
                  onChange={(e) => setZoneLayer(e.target.value)}
                  className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
                >
                  <option value="vlm_extracted_features">AI Features</option>
                  <option value="osm_buildings">OSM Buildings</option>
                </select>
              </div>
            </div>
          )}

          {(operation === "line_of_sight" || operation === "viewshed" || operation === "shortest_path") && (
            <div className="space-y-1.5">
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="mb-1 block text-[11px] text-slate-500">Start / Obs Lon</label>
                  <input
                    type="number"
                    step="0.0001"
                    value={observerLon}
                    onChange={(e) => setObserverLon(Number(e.target.value))}
                    className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-slate-500">Start / Obs Lat</label>
                  <input
                    type="number"
                    step="0.0001"
                    value={observerLat}
                    onChange={(e) => setObserverLat(Number(e.target.value))}
                    className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
                  />
                </div>
              </div>
              {operation !== "viewshed" ? (
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="mb-1 block text-[11px] text-slate-500">End / Target Lon</label>
                    <input
                      type="number"
                      step="0.0001"
                      value={targetLon}
                      onChange={(e) => setTargetLon(Number(e.target.value))}
                      className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] text-slate-500">End / Target Lat</label>
                    <input
                      type="number"
                      step="0.0001"
                      value={targetLat}
                      onChange={(e) => setTargetLat(Number(e.target.value))}
                      className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
                    />
                  </div>
                </div>
              ) : (
                <div>
                  <label className="mb-1 block text-[11px] text-slate-500">Viewshed Radius (m)</label>
                  <input
                    type="number"
                    min={50}
                    max={5000}
                    value={distanceM}
                    onChange={(e) => setDistanceM(Number(e.target.value))}
                    className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
                  />
                </div>
              )}
            </div>
          )}

          {operation === "multi_criteria_suitability" && (
            <div className="grid grid-cols-3 gap-1.5">
              <div>
                <label className="mb-1 block text-[10px] text-slate-500">W Water</label>
                <input
                  type="number"
                  step="0.1"
                  min={0}
                  max={1}
                  value={weightWater}
                  onChange={(e) => setWeightWater(Number(e.target.value))}
                  className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
                />
              </div>
              <div>
                <label className="mb-1 block text-[10px] text-slate-500">W Road</label>
                <input
                  type="number"
                  step="0.1"
                  min={0}
                  max={1}
                  value={weightRoad}
                  onChange={(e) => setWeightRoad(Number(e.target.value))}
                  className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
                />
              </div>
              <div>
                <label className="mb-1 block text-[10px] text-slate-500">Grid (m)</label>
                <input
                  type="number"
                  min={50}
                  max={1000}
                  value={gridCellM}
                  onChange={(e) => setGridCellM(Number(e.target.value))}
                  className="w-full rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
                />
              </div>
            </div>
          )}

          <div>
            <label className="mb-1 flex items-center gap-1 text-[11px] text-slate-500">
              <Layers className="h-3 w-3" />
              Save Output As Reusable Layer (Signed-in Users)
            </label>
            <input
              type="text"
              disabled={!user}
              value={saveAsName}
              onChange={(e) => setSaveAsName(e.target.value)}
              placeholder={user ? "Optional saved layer name..." : "Sign in to persist output layers"}
              className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900"
            />
          </div>

          <Button
            size="sm"
            className="w-full"
            disabled={runMut.isPending}
            onClick={() => runMut.mutate()}
          >
            <Play className="h-3.5 w-3.5" />
            {runMut.isPending ? "Computing..." : "Run Spatial Tool"}
          </Button>
        </div>
      </div>
    </div>
  );
}
