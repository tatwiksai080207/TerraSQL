import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  Cpu,
  MapPin,
  RefreshCw,
  ScanSearch,
  Scissors,
  Trash2,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { ApiImage } from "@/components/common/ApiImage";
import { Button } from "@/components/ui/Button";
import { useHealthQuery } from "@/hooks/useTerraData";
import { apiClient } from "@/services/apiClient";
import { useAuthStore } from "@/stores/useAuthStore";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { BackgroundJob } from "@/types/api";

const PRESET_CLASSES = [
  "storage tank",
  "warehouse",
  "industrial building",
  "solar panel",
  "shipping container",
];

export function DetectionPanel() {
  const queryClient = useQueryClient();
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const drawnGeometry = useWorkspaceStore((s) => s.drawnGeometry);
  const setDrawnGeometry = useWorkspaceStore((s) => s.setDrawnGeometry);
  const triggerFlyTo = useWorkspaceStore((s) => s.triggerFlyTo);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const user = useAuthStore((s) => s.user);
  const token = useAuthStore((s) => s.token);
  const { data: health } = useHealthQuery();

  const [selectedLabels, setSelectedLabels] = useState<string[]>(["storage tank"]);
  const [customCategory, setCustomCategory] = useState("");
  const [cleaningMode, setCleaningMode] = useState<"python_morph" | "grass">("python_morph");
  const [boxThreshold, setBoxThreshold] = useState(0.12);
  const [minScore, setMinScore] = useState(0.22);
  const [nmsIou, setNmsIou] = useState(0.35);
  const [forceRefresh, setForceRefresh] = useState(false);
  const [activeJob, setActiveJob] = useState<BackgroundJob | null>(null);
  const [manualLabel, setManualLabel] = useState("storage tank");

  const featuresQuery = useQuery({
    queryKey: ["features-review", activeAoiId, token],
    queryFn: () => apiClient.listFeatures(activeAoiId, { limit: 100 }),
    enabled: Boolean(activeAoiId),
  });

  const activeJobId = activeJob?.aoi_id === activeAoiId ? activeJob.id : undefined;
  const jobQuery = useQuery({
    queryKey: ["detection-job", activeJobId, token],
    queryFn: () => apiClient.getJob(activeJobId!),
    enabled: Boolean(activeJobId && token && activeJob &&
      !["completed", "failed", "cancelled"].includes(activeJob.status)),
    refetchInterval: 1500,
  });

  useEffect(() => {
    const updated = jobQuery.data?.job;
    if (!updated) return;
    setActiveJob(updated);
    if (updated.status === "completed") {
      queryClient.invalidateQueries({ queryKey: ["features-review", activeAoiId] });
      queryClient.invalidateQueries({ queryKey: ["layers", activeAoiId] });
      queryClient.invalidateQueries({ queryKey: ["aois"] });
      pushToast({ variant: "success", title: "AI Detection Finished" });
    } else if (updated.status === "failed") {
      pushToast({
        variant: "error",
        title: "Detection Job Failed",
        description: updated.error_message ?? "Unknown error",
      });
    }
  }, [jobQuery.data, activeAoiId, queryClient, pushToast]);

  const runDetectionMut = useMutation({
    mutationFn: () => {
      const customParts = customCategory
        .split(",")
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean);
      const targets = Array.from(new Set([...selectedLabels, ...customParts]));
      return apiClient.runDetection({
        aoi_id: activeAoiId,
        target_labels: targets.length > 0 ? targets : ["storage tank"],
        cleaning_mode: cleaningMode,
        box_threshold: boxThreshold,
        min_score: minScore,
        global_nms_iou: nmsIou,
        force_refresh: forceRefresh,
      });
    },
    onSuccess: (res) => {
      setActiveJob(res.job);
      pushToast({
        variant: "info",
        title: "Detection Job Queued",
        description: `Job ${res.job.id} queued on ${res.job.queue_name.toUpperCase()} worker`,
      });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Could Not Queue Detection", description: err.message });
    },
  });

  const cancelJobMut = useMutation({
    mutationFn: (jobId: string) => apiClient.cancelJob(jobId),
    onSuccess: (res) => setActiveJob(res.job),
  });

  const retryJobMut = useMutation({
    mutationFn: (jobId: string) => apiClient.retryJob(jobId),
    onSuccess: (res) => {
      setActiveJob(res.job);
      pushToast({ variant: "info", title: "Job Retried", description: res.job.id });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Retry Failed", description: err.message });
    },
  });

  const addManualMut = useMutation({
    mutationFn: () => {
      if (!drawnGeometry) throw new Error("Draw a polygon on the map first.");
      return apiClient.addManualFeature(activeAoiId, {
        class_label: manualLabel.trim() || "storage tank",
        geometry: drawnGeometry as unknown as Record<string, unknown>,
        confidence: 1.0,
        review_status: "approved",
      });
    },
    onSuccess: (res) => {
      setDrawnGeometry(null);
      queryClient.invalidateQueries({ queryKey: ["features-review", activeAoiId] });
      queryClient.invalidateQueries({ queryKey: ["layers", activeAoiId] });
      queryClient.invalidateQueries({ queryKey: ["aois"] });
      pushToast({
        variant: "success",
        title: "Manual Feature Added",
        description: `Saved #${res.feature_id}`,
      });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Add Feature Failed", description: err.message });
    },
  });

  const reviewMut = useMutation({
    mutationFn: ({ id, status }: { id: number; status: "approved" | "rejected" }) =>
      apiClient.updateFeature(id, { review_status: status }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["features-review", activeAoiId] });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Review Failed", description: err.message });
    },
  });

  const deleteMut = useMutation({
    mutationFn: apiClient.deleteFeature,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["features-review", activeAoiId] });
      queryClient.invalidateQueries({ queryKey: ["layers", activeAoiId] });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Delete Failed", description: err.message });
    },
  });

  const dedupMut = useMutation({
    mutationFn: () => apiClient.deduplicateFeatures(activeAoiId),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["features-review", activeAoiId] });
      pushToast({
        variant: "info",
        title: "Deduplication Complete",
        description: `Removed ${res.removed_count} duplicate overlapping polygon(s).`,
      });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Deduplicate Failed", description: err.message });
    },
  });

  const cacheInvMut = useMutation({
    mutationFn: () => apiClient.invalidateDetectionCache(activeAoiId),
    onSuccess: (res) => {
      pushToast({
        variant: "info",
        title: "Cache Invalidated",
        description: `Cleared ${res.removed_entries} cache record(s).`,
      });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Cache Clear Failed", description: err.message });
    },
  });

  function toggleLabel(lbl: string) {
    setSelectedLabels((prev) =>
      prev.includes(lbl) ? prev.filter((x) => x !== lbl) : [...prev, lbl],
    );
  }

  const features = featuresQuery.data?.features ?? [];

  return (
    <div className="space-y-3 text-xs">
      {/* GPU Lock & VRAM Card */}
      <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 dark:border-slate-800 dark:bg-slate-950/60">
        <div className="flex items-center justify-between">
          <span className="flex items-center gap-1.5 font-semibold">
            <Cpu className="h-3.5 w-3.5 text-emerald-500" />
            Sequential FP16 Vision
          </span>
          <Badge variant={health?.gpu_lock.locked ? "amber" : "emerald"}>
            {health?.gpu_lock.locked ? "GPU Locked" : "Ready"}
          </Badge>
        </div>
        <div className="mt-1 font-mono text-[10px] text-slate-500">
          {health?.gpu.cuda_available
            ? `${health.gpu.device_name} · ${health.gpu.total_vram_mb} MB`
            : "CPU Mode (slower throughput)"}
        </div>
      </div>

      {/* Multi-class Target Selector */}
      <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-2.5 dark:border-slate-800 dark:bg-slate-950/60">
        <div className="font-semibold">Target Object Classes</div>
        <div className="flex flex-wrap gap-1">
          {PRESET_CLASSES.map((cls) => {
            const on = selectedLabels.includes(cls);
            return (
              <button
                key={cls}
                type="button"
                onClick={() => toggleLabel(cls)}
                className={`rounded border px-1.5 py-0.5 text-[10px] cursor-pointer ${
                  on
                    ? "border-emerald-500 bg-emerald-500/15 text-emerald-500"
                    : "border-slate-300 text-slate-500 dark:border-slate-700"
                }`}
              >
                {cls}
              </button>
            );
          })}
        </div>
        <input
          type="text"
          value={customCategory}
          onChange={(e) => setCustomCategory(e.target.value)}
          placeholder="Custom classes (comma separated)..."
          className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
        />

        {/* Thresholds */}
        <div className="space-y-1.5 pt-1 font-mono text-[10px]">
          <div className="flex items-center justify-between">
            <span>Box Thresh: {boxThreshold.toFixed(2)}</span>
            <input
              type="range"
              min="0.05"
              max="0.60"
              step="0.01"
              value={boxThreshold}
              onChange={(e) => setBoxThreshold(Number(e.target.value))}
              className="w-28 accent-emerald-500"
            />
          </div>
          <div className="flex items-center justify-between">
            <span>Min Score: {minScore.toFixed(2)}</span>
            <input
              type="range"
              min="0.10"
              max="0.80"
              step="0.02"
              value={minScore}
              onChange={(e) => setMinScore(Number(e.target.value))}
              className="w-28 accent-emerald-500"
            />
          </div>
          <div className="flex items-center justify-between">
            <span>NMS IoU: {nmsIou.toFixed(2)}</span>
            <input
              type="range"
              min="0.15"
              max="0.75"
              step="0.05"
              value={nmsIou}
              onChange={(e) => setNmsIou(Number(e.target.value))}
              className="w-28 accent-emerald-500"
            />
          </div>
        </div>

        <select
          value={cleaningMode}
          onChange={(e) => setCleaningMode(e.target.value as "python_morph" | "grass")}
          className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
        >
          <option value="python_morph">Topology: Python Morphological</option>
          <option value="grass">Topology: Headless GRASS GIS 8</option>
        </select>

        <label className="flex cursor-pointer items-center gap-2 text-[11px] text-slate-600 dark:text-slate-300">
          <input
            type="checkbox"
            checked={forceRefresh}
            onChange={(e) => setForceRefresh(e.target.checked)}
            className="h-3.5 w-3.5 accent-emerald-600"
          />
          <span>Bypass cache (force re-inference)</span>
        </label>

        <Button
          size="sm"
          className="w-full"
          disabled={!user || runDetectionMut.isPending}
          title={user ? undefined : "Sign in with editor access to run detection"}
          onClick={() => runDetectionMut.mutate()}
        >
          <ScanSearch className="h-3.5 w-3.5" />
          {runDetectionMut.isPending ? "Queuing..." : "Run Async Detection"}
        </Button>
      </div>

      {/* Live SSE Job Progress Bar */}
      {activeJob && activeJobId && (
        <div className="space-y-1.5 rounded-lg border border-sky-500/40 bg-sky-500/10 p-2.5">
          <div className="flex items-center justify-between font-mono text-[10px]">
            <span className="font-semibold text-sky-400">{activeJob.id}</span>
            <span>
              {activeJob.status.toUpperCase()} ({Math.round(activeJob.progress_pct)}%)
            </span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded bg-slate-800">
            <div
              className="h-full bg-emerald-500 transition-all"
              style={{ width: `${activeJob.progress_pct}%` }}
            />
          </div>
          <div className="flex items-center justify-between text-[10px] text-slate-400">
            <span className="truncate">{activeJob.stage}</span>
            <div className="flex items-center gap-2">
              {(activeJob.status === "queued" || activeJob.status === "running") && (
                <button
                  type="button"
                  onClick={() => cancelJobMut.mutate(activeJob.id)}
                  className="text-rose-400 hover:underline cursor-pointer"
                >
                  Cancel
                </button>
              )}
              {(activeJob.status === "failed" || activeJob.status === "cancelled") && (
                <button
                  type="button"
                  onClick={() => retryJobMut.mutate(activeJob.id)}
                  className="text-emerald-400 hover:underline cursor-pointer"
                >
                  Retry
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Save Drawn Map Polygon directly as Manual Feature */}
      {drawnGeometry && user && (
        <div className="space-y-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-2.5">
          <div className="text-[11px] font-semibold text-emerald-500">
            Save Drawn Geometry as Detection
          </div>
          <div className="flex gap-1.5">
            <input
              type="text"
              value={manualLabel}
              onChange={(e) => setManualLabel(e.target.value)}
              placeholder="Class label..."
              className="min-w-0 flex-1 rounded border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
            />
            <Button
              type="button"
              size="sm"
              disabled={addManualMut.isPending}
              onClick={() => addManualMut.mutate()}
            >
              Add Feature
            </Button>
          </div>
        </div>
      )}

      {/* Maintenance & Curation Actions */}
      <div className="flex gap-1.5">
        <Button
          size="sm"
          variant="outline"
          className="flex-1 text-[10px]"
          disabled={!user || dedupMut.isPending}
          onClick={() => dedupMut.mutate()}
          title={user ? "Merge/remove overlapping duplicates" : "Sign in to edit features"}
        >
          <Scissors className="h-3 w-3" />
          Deduplicate
        </Button>
        <Button
          size="sm"
          variant="outline"
          className="flex-1 text-[10px]"
          disabled={!user || cacheInvMut.isPending}
          onClick={() => cacheInvMut.mutate()}
          title={user ? "Clear AOI extraction cache logs" : "Sign in to clear cache"}
        >
          <RefreshCw className="h-3 w-3" />
          Clear Cache
        </Button>
      </div>

      {/* Feature Review List */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
          <span>Detected Objects ({featuresQuery.data?.total ?? 0})</span>
        </div>
        {features.slice(0, 25).map((f) => {
          const cropName = f.crop_path ? f.crop_path.split(/[\\/]/).pop() : null;
          return (
            <div
              key={f.id}
              className="space-y-1.5 rounded-md border border-slate-200 bg-white p-2 dark:border-slate-800 dark:bg-slate-900/90"
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold">
                  #{f.id} {f.class_label}
                </span>
                <Badge
                  variant={
                    f.review_status === "approved"
                      ? "emerald"
                      : f.review_status === "rejected"
                        ? "rose"
                        : "default"
                  }
                >
                  {f.review_status}
                </Badge>
              </div>
              {cropName && (
                <ApiImage
                  path={`/api/v2/crops/${encodeURIComponent(activeAoiId)}/${encodeURIComponent(cropName)}`}
                  alt={`Crop ${f.id}`}
                  className="h-20 w-full rounded object-cover bg-slate-950"
                  onError={(e) => {
                    (e.currentTarget as HTMLImageElement).style.display = "none";
                  }}
                />
              )}
              <div className="flex justify-between font-mono text-[10px] text-slate-500">
                <span>Score: {(f.confidence * 100).toFixed(0)}%</span>
                <span>Area: {f.area_sqm.toFixed(0)} m²</span>
              </div>
              <div className="flex items-center justify-between gap-1 pt-0.5">
                {f.center && (
                  <button
                    type="button"
                    onClick={() =>
                      triggerFlyTo({ lon: f.center![0], lat: f.center![1], height: 320 })
                    }
                    className="inline-flex items-center gap-1 rounded border border-slate-300 px-1.5 py-0.5 text-[10px] hover:border-sky-500 dark:border-slate-700 cursor-pointer"
                  >
                    <MapPin className="h-2.5 w-2.5 text-sky-400" /> Fly
                  </button>
                )}
                {user && (
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      title="Approve detection"
                      onClick={() => reviewMut.mutate({ id: f.id, status: "approved" })}
                      className="rounded p-1 text-emerald-500 hover:bg-emerald-500/15 cursor-pointer"
                    >
                      <Check className="h-3 w-3" />
                    </button>
                    <button
                      type="button"
                      title="Reject detection"
                      onClick={() => reviewMut.mutate({ id: f.id, status: "rejected" })}
                      className="rounded p-1 text-amber-500 hover:bg-amber-500/15 cursor-pointer"
                    >
                      <X className="h-3 w-3" />
                    </button>
                    <button
                      type="button"
                      title="Delete feature"
                      onClick={() => deleteMut.mutate(f.id)}
                      className="rounded p-1 text-rose-500 hover:bg-rose-500/15 cursor-pointer"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
