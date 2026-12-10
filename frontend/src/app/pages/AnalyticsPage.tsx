import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import type { EChartsOption } from "echarts";
import { Activity, Cpu, Database, MapPin } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { EChartBox } from "@/features/analytics/EChartBox";
import { useAoisQuery } from "@/hooks/useTerraData";
import { apiClient } from "@/services/apiClient";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

export function AnalyticsPage() {
  const navigate = useNavigate();
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const setActiveAoiId = useWorkspaceStore((s) => s.setActiveAoiId);
  const selectedFeatureIds = useWorkspaceStore((s) => s.selectedFeatureIds);
  const setSelectedFeatureIds = useWorkspaceStore((s) => s.setSelectedFeatureIds);
  const triggerFlyTo = useWorkspaceStore((s) => s.triggerFlyTo);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const { data: aois = [] } = useAoisQuery();
  const analyticsQuery = useQuery({
    queryKey: ["analytics", activeAoiId],
    queryFn: () => apiClient.getAnalytics(activeAoiId),
    enabled: Boolean(activeAoiId),
  });

  const data = analyticsQuery.data;

  const categoryOption = {
    tooltip: { trigger: "axis" as const },
    legend: { top: 0, textStyle: { fontSize: 11 } },
    grid: { left: 48, right: 48, top: 36, bottom: 32 },
    xAxis: {
      type: "category" as const,
      data: (data?.by_category ?? []).map((c) => `${c.class_label} (${c.cleaning_mode})`),
      axisLabel: { fontSize: 10 },
    },
    yAxis: [
      { type: "value" as const, name: "Count" },
      { type: "value" as const, name: "Area (m²)" },
    ],
    series: [
      {
        name: "Feature Count",
        type: "bar" as const,
        data: (data?.by_category ?? []).map((c) => c.feature_count),
        itemStyle: { color: "#10b981" },
      },
      {
        name: "Mean Area (m²)",
        type: "bar" as const,
        yAxisIndex: 1,
        data: (data?.by_category ?? []).map((c) => c.mean_area_sqm),
        itemStyle: { color: "#38bdf8" },
      },
    ],
  };

  const confHistOption = {
    tooltip: { trigger: "axis" as const },
    grid: { left: 42, right: 16, top: 24, bottom: 28 },
    xAxis: {
      type: "category" as const,
      data: (data?.confidence_histogram ?? []).map((b) => b.bucket),
    },
    yAxis: { type: "value" as const },
    series: [
      {
        name: "Features",
        type: "bar" as const,
        data: (data?.confidence_histogram ?? []).map((b) => b.count),
        itemStyle: { color: "#a855f7" },
      },
    ],
  };

  const distHistOption = {
    tooltip: { trigger: "axis" as const },
    grid: { left: 42, right: 16, top: 24, bottom: 28 },
    xAxis: {
      type: "category" as const,
      data: (data?.waterway_distance_histogram ?? []).map((b) => b.bucket),
    },
    yAxis: { type: "value" as const },
    series: [
      {
        name: "Features",
        type: "bar" as const,
        data: (data?.waterway_distance_histogram ?? []).map((b) => b.count),
        itemStyle: { color: "#0ea5e9" },
      },
    ],
  };

  const scatterOption: EChartsOption = {
    tooltip: {
      trigger: "item",
      formatter: (p) => {
        const single = Array.isArray(p) ? p[0] : p;
        const v = (single?.value as unknown[]) ?? [];
        return `ID #${v[2]} (${v[3]})<br/>Area: ${v[0]} m²<br/>Confidence: ${v[1]}`;
      },
    },
    grid: { left: 54, right: 20, top: 24, bottom: 32 },
    xAxis: { type: "value", name: "Area (m²)", nameLocation: "middle", nameGap: 20 },
    yAxis: { type: "value", name: "Confidence", min: 0, max: 1 },
    series: [
      {
        name: "Feature",
        type: "scatter",
        symbolSize: 8,
        data: (data?.scatter_features ?? []).map((f) => [
          f.area_sqm,
          f.confidence,
          f.id,
          f.class_label,
          f.lon ?? 0,
          f.lat ?? 0,
        ]),
        itemStyle: { color: "#10b981" },
      },
    ],
  };

  const rulesOption = {
    tooltip: { trigger: "axis" as const },
    legend: { top: 0, textStyle: { fontSize: 11 } },
    grid: { left: 48, right: 20, top: 36, bottom: 48 },
    xAxis: {
      type: "category" as const,
      data: (data?.association_rules ?? []).map((r) => `${r.consequent} (${r.predicate})`),
      axisLabel: { fontSize: 10, rotate: 12 },
    },
    yAxis: { type: "value" as const, max: 100 },
    series: [
      {
        name: "Confidence (%)",
        type: "bar" as const,
        data: (data?.association_rules ?? []).map((r) => r.confidence_pct),
        itemStyle: { color: "#10b981" },
      },
      {
        name: "Support (%)",
        type: "bar" as const,
        data: (data?.association_rules ?? []).map((r) => r.support_pct),
        itemStyle: { color: "#f59e0b" },
      },
    ],
  };

  function handleScatterClick(params: unknown) {
    const p = params as { value?: unknown[] };
    if (!p?.value) return;
    const fid = String(p.value[2] ?? "");
    const lon = Number(p.value[4]);
    const lat = Number(p.value[5]);
    if (!fid) return;
    setSelectedFeatureIds([fid]);
    if (Number.isFinite(lon) && Number.isFinite(lat)) {
      triggerFlyTo({ lon, lat, height: 450 });
    }
    pushToast({
      variant: "info",
      title: `Selected Feature #${fid}`,
      description: "Highlighted on map workspace.",
    });
  }

  return (
    <div className="h-full w-full overflow-y-auto p-6">
      <div className="mx-auto max-w-6xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4 dark:border-slate-800">
          <div>
            <h1 className="text-lg font-bold text-slate-900 dark:text-slate-100">
              Spatial Analytics, Inference Latency & Telemetry
            </h1>
            <p className="text-xs text-slate-500">
              Verified PostGIS distributions computed live for the selected AOI. Click scatter points to select and highlight features on the globe.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <select
              value={activeAoiId}
              onChange={(e) => setActiveAoiId(e.target.value)}
              className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
            >
              {aois.map((a) => (
                <option key={a.aoi_id} value={a.aoi_id}>
                  {a.name} ({a.aoi_id})
                </option>
              ))}
            </select>
            {selectedFeatureIds.length > 0 && (
              <Button size="sm" onClick={() => navigate("/")}>
                <MapPin className="h-3.5 w-3.5" />
                View {selectedFeatureIds.length} Selected on Map
              </Button>
            )}
          </div>
        </div>

        {/* Summary KPIs */}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="text-[11px] uppercase tracking-wider text-slate-500">AI Objects</div>
            <div className="mt-1 text-2xl font-bold text-emerald-500">
              {data?.aoi.total_vlm_features ?? "..."}
            </div>
            <div className="mt-1 text-[11px] text-slate-500">
              Density: {data?.aoi.density_per_sqkm ?? 0} / km²
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="text-[11px] uppercase tracking-wider text-slate-500">AOI Footprint</div>
            <div className="mt-1 text-2xl font-bold">
              {data?.aoi.area_sqkm ?? 0} km²
            </div>
            <div className="mt-1 font-mono text-[11px] text-slate-500">
              UTM EPSG:{data?.aoi.utm_epsg ?? "..."}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center gap-1.5 text-[11px] uppercase tracking-wider text-slate-500">
              <Cpu className="h-3.5 w-3.5 text-sky-500" />
              GPU Lock Telemetry
            </div>
            <div className="mt-1 text-sm font-semibold">
              {data?.gpu_telemetry?.locked ? "Active GPU Job Running" : "GPU Idle & Ready"}
            </div>
            <div className="mt-1 font-mono text-[11px] text-slate-500">
              {String(
                (data?.gpu_telemetry?.gpu as { device_name?: string } | undefined)?.device_name ??
                  (data?.gpu_telemetry?.redis_connected ? "Redis Lock" : "File Lock"),
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center gap-1.5 text-[11px] uppercase tracking-wider text-slate-500">
              <Activity className="h-3.5 w-3.5 text-amber-500" />
              Background Jobs
            </div>
            <div className="mt-1 text-sm font-semibold">
              Completed: {data?.job_counts?.completed ?? 0} · Failed: {data?.job_counts?.failed ?? 0}
            </div>
            <div className="mt-1 text-[11px] text-slate-500">
              Cache entries: {data?.cache_telemetry.length ?? 0}
            </div>
          </div>
        </div>

        {/* Main Charts Grid */}
        <div className="grid gap-5 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-2 text-xs font-semibold">Feature Counts & Mean Area by Category</div>
            <EChartBox option={categoryOption} height={260} />
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-2 flex items-center justify-between text-xs font-semibold">
              <span>Area vs Confidence Scatter (Click point to highlight on Globe)</span>
              <Badge variant="emerald">Chart ↔ Map Sync</Badge>
            </div>
            <EChartBox option={scatterOption} height={260} onPointClick={handleScatterClick} />
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-2 text-xs font-semibold">Confidence Score Histogram</div>
            <EChartBox option={confHistOption} height={230} />
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-2 text-xs font-semibold">Nearest Waterway Distance Distribution</div>
            <EChartBox option={distHistOption} height={230} />
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900 lg:col-span-2">
            <div className="mb-2 text-xs font-semibold">Spatial Association Mining Rules</div>
            {(data?.association_rules ?? []).length > 0 ? (
              <EChartBox option={rulesOption} height={240} />
            ) : (
              <div className="flex h-[200px] items-center justify-center text-xs text-slate-500">
                No extracted co-location rules available yet for {activeAoiId}.
              </div>
            )}
          </div>
        </div>

        {/* AOI Comparison Matrix + Inference Cache Latency */}
        <div className="grid gap-5 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex items-center gap-2 text-xs font-semibold">
              <Database className="h-4 w-4 text-emerald-500" />
              Accessible AOI Comparison
            </div>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left font-mono text-[11px]">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                    <th className="py-1.5 pr-3">AOI</th>
                    <th className="py-1.5 pr-3">km²</th>
                    <th className="py-1.5 pr-3">AI Obj</th>
                    <th className="py-1.5 pr-3">Density</th>
                    <th className="py-1.5">Avg Conf</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.aoi_comparisons ?? []).map((c) => (
                    <tr
                      key={c.aoi_id}
                      onClick={() => setActiveAoiId(c.aoi_id)}
                      className="cursor-pointer border-b border-slate-100 hover:bg-emerald-500/5 dark:border-slate-800/60"
                    >
                      <td className="py-1.5 pr-3 font-semibold text-emerald-500">{c.aoi_id}</td>
                      <td className="py-1.5 pr-3">{c.area_sqkm.toFixed(2)}</td>
                      <td className="py-1.5 pr-3">{c.vlm_count}</td>
                      <td className="py-1.5 pr-3">{c.density_per_sqkm}</td>
                      <td className="py-1.5">{c.avg_confidence.toFixed(3)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 text-xs font-semibold">Cache & Pipeline Inference Telemetry</div>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left font-mono text-[11px]">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                    <th className="py-1.5 pr-3">Class</th>
                    <th className="py-1.5 pr-3">Engine</th>
                    <th className="py-1.5 pr-3">Count</th>
                    <th className="py-1.5 pr-3">Infer (s)</th>
                    <th className="py-1.5">Clean (s)</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.cache_telemetry ?? []).map((c, idx) => (
                    <tr
                      key={`${c.class_label}-${idx}`}
                      className="border-b border-slate-100 dark:border-slate-800/60"
                    >
                      <td className="py-1.5 pr-3">{c.class_label}</td>
                      <td className="py-1.5 pr-3">{c.engine_used}</td>
                      <td className="py-1.5 pr-3">{c.feature_count}</td>
                      <td className="py-1.5 pr-3">{c.inference_sec.toFixed(2)}</td>
                      <td className="py-1.5">{c.cleaning_sec.toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
