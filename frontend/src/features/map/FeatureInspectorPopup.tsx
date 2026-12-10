import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, Sparkles, Trash2, X } from "lucide-react";
import { ApiImage } from "@/components/common/ApiImage";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { apiClient } from "@/services/apiClient";
import { useAuthStore } from "@/stores/useAuthStore";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

export function FeatureInspectorPopup() {
  const queryClient = useQueryClient();
  const pickedFeature = useWorkspaceStore((s) => s.pickedFeature);
  const setPickedFeature = useWorkspaceStore((s) => s.setPickedFeature);
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const user = useAuthStore((s) => s.user);

  const props = pickedFeature?.properties ?? {};
  const isVlmLayer = pickedFeature?.layer === "vlm_extracted_features";
  const featureNumId = isVlmLayer && typeof props.id === "number" ? props.id : Number(props.id);
  const canEditVlm = Boolean(user && isVlmLayer && Number.isInteger(featureNumId) && featureNumId > 0);

  const [editLabel, setEditLabel] = useState(
    typeof props.class_label === "string" ? props.class_label : "",
  );

  useEffect(() => {
    setEditLabel(typeof props.class_label === "string" ? props.class_label : "");
  }, [pickedFeature?.id, props.class_label]);

  const updateMut = useMutation({
    mutationFn: (payload: { class_label?: string; review_status?: "pending" | "approved" | "rejected" }) =>
      apiClient.updateFeature(featureNumId, payload),
    onSuccess: (_res, vars) => {
      if (pickedFeature) {
        setPickedFeature({
          ...pickedFeature,
          properties: {
            ...pickedFeature.properties,
            ...(vars.class_label ? { class_label: vars.class_label } : {}),
            ...(vars.review_status ? { review_status: vars.review_status } : {}),
          },
        });
      }
      queryClient.invalidateQueries({ queryKey: ["features-review", activeAoiId] });
      queryClient.invalidateQueries({ queryKey: ["layers", activeAoiId] });
      queryClient.invalidateQueries({ queryKey: ["analytics", activeAoiId] });
      pushToast({ variant: "success", title: "Feature Updated" });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Feature Update Failed", description: err.message });
    },
  });

  const deleteMut = useMutation({
    mutationFn: () => apiClient.deleteFeature(featureNumId),
    onSuccess: () => {
      setPickedFeature(null);
      queryClient.invalidateQueries({ queryKey: ["features-review", activeAoiId] });
      queryClient.invalidateQueries({ queryKey: ["layers", activeAoiId] });
      queryClient.invalidateQueries({ queryKey: ["aois"] });
      queryClient.invalidateQueries({ queryKey: ["analytics", activeAoiId] });
      pushToast({ variant: "info", title: "Feature Deleted" });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Feature Delete Failed", description: err.message });
    },
  });

  if (!pickedFeature) return null;

  const cropPath = typeof props.crop_path === "string" ? props.crop_path : null;
  const cropFile = cropPath ? cropPath.split(/[\\/]/).pop() : null;
  const cropUrl = cropFile
    ? `/api/v2/crops/${encodeURIComponent(activeAoiId)}/${encodeURIComponent(cropFile)}`
    : null;

  const isEstimatedHeight = props.is_height_measured === false;

  const ignoredKeys = new Set(["layer", "crop_path", "bbox_xyxy", "geojson"]);
  const entries = Object.entries(props).filter(([k]) => !ignoredKeys.has(k));

  return (
    <div className="pointer-events-auto absolute bottom-10 left-3 z-20 w-80 overflow-hidden rounded-xl border border-slate-300 bg-white/95 shadow-2xl backdrop-blur-md dark:border-slate-700 dark:bg-slate-900/95">
      <div className="flex items-center justify-between border-b border-slate-200 px-3 py-2 dark:border-slate-800">
        <div className="flex items-center gap-1.5">
          <Sparkles className="h-3.5 w-3.5 text-emerald-500" />
          <span className="text-xs font-semibold text-slate-900 dark:text-slate-100">
            Feature Inspector
          </span>
          <Badge variant="sky">{pickedFeature.layer}</Badge>
        </div>
        <button
          type="button"
          aria-label="Close feature inspector"
          onClick={() => setPickedFeature(null)}
          className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 cursor-pointer"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="max-h-80 space-y-2.5 overflow-y-auto p-3 text-xs">
        {cropUrl && (
          <div className="overflow-hidden rounded-lg border border-slate-200 bg-slate-950 dark:border-slate-800">
            <ApiImage
              path={cropUrl}
              alt="Detection crop thumbnail"
              className="h-32 w-full object-contain"
              onError={(e) => {
                (e.currentTarget as HTMLImageElement).style.display = "none";
              }}
            />
          </div>
        )}

        {isEstimatedHeight && (
          <div className="flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-[11px] text-amber-700 dark:text-amber-300">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>
              3D extrusion height is estimated from footprint area; measured LiDAR elevation is unavailable.
            </span>
          </div>
        )}

        {isVlmLayer && Number.isInteger(featureNumId) && featureNumId > 0 && (
          <div className="space-y-1.5 rounded-lg border border-slate-200 bg-slate-50 p-2 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="flex gap-1">
              <input
                type="text"
                aria-label="Feature class label"
                value={editLabel}
                onChange={(e) => setEditLabel(e.target.value)}
                disabled={!canEditVlm}
                className="min-w-0 flex-1 rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] dark:border-slate-700 dark:bg-slate-900"
              />
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={!canEditVlm || !editLabel.trim() || updateMut.isPending}
                onClick={() => updateMut.mutate({ class_label: editLabel.trim() })}
              >
                Rename
              </Button>
            </div>
            <div className="flex items-center gap-1">
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="flex-1 text-[10px]"
                disabled={!canEditVlm || updateMut.isPending}
                onClick={() => updateMut.mutate({ review_status: "approved" })}
              >
                <Check className="h-3 w-3 text-emerald-500" />
                Approve
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="flex-1 text-[10px]"
                disabled={!canEditVlm || updateMut.isPending}
                onClick={() => updateMut.mutate({ review_status: "rejected" })}
              >
                <X className="h-3 w-3 text-amber-500" />
                Reject
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="text-[10px] text-rose-500"
                disabled={!canEditVlm || deleteMut.isPending}
                onClick={() => deleteMut.mutate()}
              >
                <Trash2 className="h-3 w-3" />
              </Button>
            </div>
            {!user && (
              <div className="text-[10px] text-slate-400">
                Sign in with editor permission to curate or delete features.
              </div>
            )}
          </div>
        )}

        <div className="grid grid-cols-2 gap-x-2 gap-y-1 font-mono text-[11px]">
          {entries.map(([k, v]) => (
            <div key={k} className="contents">
              <span className="truncate text-slate-500">{k}</span>
              <span className="truncate text-right text-slate-900 dark:text-slate-100">
                {typeof v === "number"
                  ? Number.isInteger(v)
                    ? v
                    : v.toFixed(3)
                  : v == null
                    ? "—"
                    : String(v)}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
