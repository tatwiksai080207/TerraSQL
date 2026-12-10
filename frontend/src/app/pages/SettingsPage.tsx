import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Cpu, Database, Globe2, HardDrive, ListChecks, RefreshCw, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { useHealthQuery, useJobsQuery, useSystemConfigQuery } from "@/hooks/useTerraData";
import { apiClient } from "@/services/apiClient";
import { useAuthStore } from "@/stores/useAuthStore";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

export function SettingsPage() {
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  const { data: health } = useHealthQuery();
  const { data: cfg } = useSystemConfigQuery();
  const { data: jobsData } = useJobsQuery();
  const jobs = jobsData?.jobs ?? [];

  const cesiumIonTokenOverride = useWorkspaceStore((s) => s.cesiumIonTokenOverride);
  const setCesiumIonTokenOverride = useWorkspaceStore((s) => s.setCesiumIonTokenOverride);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const [ionInput, setIonInput] = useState(cesiumIonTokenOverride);
  const buildTimeIonConfigured = Boolean(import.meta.env.VITE_CESIUM_ION_TOKEN);
  const effectiveIonActive = Boolean(cesiumIonTokenOverride.trim() || buildTimeIonConfigured || cfg?.cesium_ion_configured);

  useEffect(() => {
    setIonInput(cesiumIonTokenOverride);
  }, [cesiumIonTokenOverride]);

  const cancelMut = useMutation({
    mutationFn: apiClient.cancelJob,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      pushToast({ variant: "info", title: "Cancellation Requested" });
    },
    onError: (err: Error) =>
      pushToast({ variant: "error", title: "Cancel Failed", description: err.message }),
  });

  const retryMut = useMutation({
    mutationFn: apiClient.retryJob,
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      pushToast({ variant: "info", title: "Job Retried", description: res.job.id });
    },
    onError: (err: Error) =>
      pushToast({ variant: "error", title: "Retry Failed", description: err.message }),
  });

  const statusBadge = (ok?: boolean) =>
    ok ? (
      <Badge variant="emerald">
        <CheckCircle2 className="h-3 w-3" /> Connected
      </Badge>
    ) : (
      <Badge variant="rose">
        <XCircle className="h-3 w-3" /> Unavailable
      </Badge>
    );

  return (
    <div className="h-full w-full overflow-y-auto p-6">
      <div className="mx-auto max-w-4xl space-y-6">
        <div className="border-b border-slate-200 pb-4 dark:border-slate-800">
          <h1 className="text-lg font-bold text-slate-900 dark:text-slate-100">
            System Diagnostics & Provider Configuration
          </h1>
          <p className="text-xs text-slate-500">
            Inspect database roles, Redis queue, GPU allocation, GRASS GIS engine, Cesium Ion 3D terrain configuration, and active background jobs.
          </p>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex items-center justify-between text-xs font-semibold">
              <span className="flex items-center gap-1.5">
                <Database className="h-4 w-4 text-emerald-500" />
                PostgreSQL + PostGIS
              </span>
              {statusBadge(health?.database.admin_connected && health?.database.readonly_connected)}
            </div>
            <div className="space-y-1 font-mono text-[11px] text-slate-500">
              <div>Admin Role: {health?.database.admin_connected ? "OK" : "Down"}</div>
              <div>ReadOnly Role: {health?.database.readonly_connected ? "OK" : "Down"}</div>
              <div>Redis Broker/Lock: {health?.redis.connected ? "Connected" : "Offline"}</div>
              <div>Worker Mode: {cfg?.worker_mode ?? "embedded"}</div>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex items-center justify-between text-xs font-semibold">
              <span className="flex items-center gap-1.5">
                <Cpu className="h-4 w-4 text-sky-500" />
                GPU & Topology Engines
              </span>
              {statusBadge(health?.gpu.cuda_available)}
            </div>
            <div className="space-y-1 font-mono text-[11px] text-slate-500">
              <div>Device: {health?.gpu.device_name ?? "CPU Fallback"}</div>
              <div>Total VRAM: {health?.gpu.total_vram_mb ?? 0} MB</div>
              <div>GRASS GIS 8: {health?.grass_gis.available ? "Detected" : "Not Found"}</div>
              <div className="truncate">
                Path: {health?.grass_gis.executable ?? "None (python_morph_fallback active)"}
              </div>
            </div>
          </div>
        </div>

        {/* Cesium Ion 3D Terrain & Photorealistic 3D Tiles Configuration */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-3 flex items-center justify-between text-xs font-semibold">
            <span className="flex items-center gap-1.5">
              <Globe2 className="h-4 w-4 text-emerald-500" />
              Cesium Ion 3D World Terrain & Photorealistic 3D Tiles
            </span>
            <Badge variant={effectiveIonActive ? "emerald" : "amber"}>
              {effectiveIonActive ? "Ion Token Active" : "Ellipsoid Baseline Only"}
            </Badge>
          </div>
          <p className="mb-3 text-xs text-slate-500">
            Create a free community token at{" "}
            <span className="font-mono text-emerald-500">ion.cesium.com</span>{" "}
            under Access Tokens, restrict origins if needed, and either place{" "}
            <code className="font-mono">VITE_CESIUM_ION_TOKEN=...</code> in{" "}
            <code className="font-mono">.env</code> or paste your client token below for immediate runtime testing.
          </p>
          <div className="flex flex-wrap gap-2">
            <input
              type="password"
              aria-label="Cesium Ion client token"
              value={ionInput}
              onChange={(e) => setIonInput(e.target.value)}
              placeholder="Paste Cesium Ion access token (eyJ...) for live DEM & 3D Tiles..."
              className="min-w-64 flex-1 rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1.5 font-mono text-xs dark:border-slate-700 dark:bg-slate-950"
            />
            <Button
              type="button"
              size="sm"
              onClick={() => {
                setCesiumIonTokenOverride(ionInput.trim());
                pushToast({
                  variant: ionInput.trim() ? "success" : "info",
                  title: ionInput.trim() ? "Cesium Ion Token Saved" : "Cleared Runtime Token",
                });
              }}
            >
              Save Token
            </Button>
            {cesiumIonTokenOverride && (
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  setIonInput("");
                  setCesiumIonTokenOverride("");
                  pushToast({ variant: "info", title: "Runtime Ion Override Cleared" });
                }}
              >
                Clear
              </Button>
            )}
          </div>
        </div>

        {cfg && (
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex items-center gap-1.5 text-xs font-semibold">
              <HardDrive className="h-4 w-4 text-amber-500" />
              Active Flagship Models & Processing Quotas
            </div>
            <div className="grid gap-2 font-mono text-[11px] text-slate-600 sm:grid-cols-2 dark:text-slate-300">
              <div>Detector: {cfg.vision_models.detector}</div>
              <div>Segmenter: {cfg.vision_models.segmenter}</div>
              <div>Verifier: {cfg.vision_models.verifier}</div>
              <div>Sequential VRAM: {String(cfg.vision_models.sequential_vram_offload)}</div>
              <div>Max Upload: {cfg.max_upload_mb} MB</div>
              <div>Max AOI Area: {cfg.max_aoi_area_sqkm} km²</div>
              <div>Max SQL Rows: {cfg.max_query_rows}</div>
              <div>LLM Configured: {cfg.llm_configured ? cfg.llm_provider : "Heuristic fallback"}</div>
            </div>
          </div>
        )}

        {/* Background Jobs Queue Monitor */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-3 flex items-center justify-between text-xs font-semibold">
            <span className="flex items-center gap-1.5">
              <ListChecks className="h-4 w-4 text-sky-500" />
              Background Job Queue ({jobs.length})
            </span>
            <button
              type="button"
              onClick={() => queryClient.invalidateQueries({ queryKey: ["jobs"] })}
              className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-500 hover:underline cursor-pointer"
            >
              <RefreshCw className="h-3 w-3" /> Refresh
            </button>
          </div>
          {jobs.length === 0 ? (
            <div className="text-xs text-slate-500">No background jobs recorded yet.</div>
          ) : (
            <div className="space-y-2">
              {jobs.slice(0, 15).map((j) => (
                <div
                  key={j.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs dark:border-slate-800 dark:bg-slate-950/60"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 font-mono text-[11px]">
                      <span className="font-semibold text-slate-900 dark:text-slate-100">
                        {j.job_type}
                      </span>
                      <Badge
                        variant={
                          j.status === "completed"
                            ? "emerald"
                            : j.status === "failed" || j.status === "cancelled"
                              ? "rose"
                              : "sky"
                        }
                      >
                        {j.status} ({Math.round(j.progress_pct)}%)
                      </Badge>
                      {j.aoi_id && <span className="text-slate-400">{j.aoi_id}</span>}
                    </div>
                    <div className="truncate font-mono text-[10px] text-slate-500">
                      {j.id} · {j.stage}
                      {j.error_message ? ` · ${j.error_message}` : ""}
                    </div>
                  </div>
                  {user && (
                    <div className="flex items-center gap-1.5">
                      {(j.status === "queued" || j.status === "running") && (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={cancelMut.isPending}
                          onClick={() => cancelMut.mutate(j.id)}
                        >
                          Cancel
                        </Button>
                      )}
                      {(j.status === "failed" || j.status === "cancelled") && (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={retryMut.isPending}
                          onClick={() => retryMut.mutate(j.id)}
                        >
                          Retry
                        </Button>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
