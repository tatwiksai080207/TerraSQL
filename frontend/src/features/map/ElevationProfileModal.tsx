import { Mountain, X } from "lucide-react";
import { EChartBox } from "@/features/analytics/EChartBox";
import { Badge } from "@/components/ui/Badge";

export interface ElevationSample {
  distanceM: number;
  elevationM: number;
  lon: number;
  lat: number;
}

interface ElevationProfileModalProps {
  samples: ElevationSample[];
  terrainBacked: boolean;
  onClose: () => void;
}

export function ElevationProfileModal({
  samples,
  terrainBacked,
  onClose,
}: ElevationProfileModalProps) {
  if (samples.length === 0) return null;

  const option = {
    tooltip: { trigger: "axis" as const },
    grid: { left: 48, right: 16, top: 24, bottom: 30 },
    xAxis: {
      type: "category" as const,
      data: samples.map((s) => `${Math.round(s.distanceM)} m`),
    },
    yAxis: {
      type: "value" as const,
      name: "Elev (m)",
    },
    series: [
      {
        name: "Elevation (m)",
        type: "line" as const,
        smooth: true,
        areaStyle: { opacity: 0.25 },
        lineStyle: { color: "#10b981", width: 2 },
        itemStyle: { color: "#10b981" },
        data: samples.map((s) => Number(s.elevationM.toFixed(2))),
      },
    ],
  };

  return (
    <div className="pointer-events-auto absolute right-3 bottom-10 z-20 w-96 overflow-hidden rounded-xl border border-slate-300 bg-white/95 shadow-2xl backdrop-blur-md dark:border-slate-700 dark:bg-slate-900/95">
      <div className="flex items-center justify-between border-b border-slate-200 px-3 py-2 dark:border-slate-800">
        <div className="flex items-center gap-1.5">
          <Mountain className="h-3.5 w-3.5 text-emerald-500" />
          <span className="text-xs font-semibold">Elevation Transect Profile</span>
          <Badge variant={terrainBacked ? "emerald" : "amber"}>
            {terrainBacked ? "Terrain DEM" : "Ellipsoid Baseline"}
          </Badge>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 cursor-pointer"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
      <div className="p-2">
        <EChartBox option={option} height={180} />
      </div>
    </div>
  );
}
