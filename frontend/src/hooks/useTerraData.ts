import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/services/apiClient";
import { useAuthStore } from "@/stores/useAuthStore";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

export function useHealthQuery() {
  return useQuery({
    queryKey: ["system-health"],
    queryFn: () => apiClient.getHealth(),
    refetchInterval: 15000,
    retry: 1,
  });
}

export function useSystemConfigQuery() {
  return useQuery({
    queryKey: ["system-config"],
    queryFn: () => apiClient.getSystemConfig(),
    staleTime: 60000,
    retry: 1,
  });
}

export function useAoisQuery() {
  const token = useAuthStore((s) => s.token);
  return useQuery({
    queryKey: ["aois", token ?? "public"],
    queryFn: () => apiClient.listAois(),
    staleTime: 10000,
  });
}

export function useProjectsQuery() {
  const token = useAuthStore((s) => s.token);
  return useQuery({
    queryKey: ["projects", token ?? "public"],
    queryFn: () => apiClient.listProjects(),
    staleTime: 10000,
  });
}

export function useLayersQuery(aoiId: string) {
  const token = useAuthStore((s) => s.token);
  return useQuery({
    queryKey: ["layers", aoiId, token ?? "public"],
    queryFn: () => apiClient.listLayers(aoiId),
    enabled: Boolean(aoiId),
    staleTime: 10000,
  });
}

export function useBookmarksQuery(aoiId?: string) {
  const token = useAuthStore((s) => s.token);
  return useQuery({
    queryKey: ["bookmarks", aoiId ?? "all", token ?? "public"],
    queryFn: () => apiClient.listBookmarks(aoiId),
    staleTime: 10000,
  });
}

export function useAoiStatusQuery(aoiId: string) {
  const token = useAuthStore((s) => s.token);
  return useQuery({
    queryKey: ["aoi-status", aoiId, token ?? "public"],
    queryFn: () => apiClient.getAoiStatus(aoiId),
    enabled: Boolean(aoiId),
    staleTime: 8000,
  });
}

export function useJobsQuery(aoiId?: string) {
  const token = useAuthStore((s) => s.token);
  return useQuery({
    queryKey: ["jobs", aoiId ?? "all", token ?? "public"],
    queryFn: () => apiClient.listJobs(aoiId),
    refetchInterval: 3500,
  });
}

export function useSpatialQueryMutation() {
  const queryClient = useQueryClient();
  const token = useAuthStore((state) => state.token);
  const setLastQueryResponse = useWorkspaceStore((s) => s.setLastQueryResponse);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  return useMutation({
    mutationFn: (payload: {
      query: string;
      aoi_id: string;
      cleaning_mode?: "python_morph" | "grass";
    }) => apiClient.executeSpatialQuery(payload),
    onSuccess: (data) => {
      if (data.aoi_id !== useWorkspaceStore.getState().activeAoiId || token !== useAuthStore.getState().token) return;
      setLastQueryResponse(data);
      queryClient.invalidateQueries({ queryKey: ["aois"] });
      if (data.guard_error) {
        pushToast({
          variant: "warning",
          title: "Query Blocked by SQLGuard",
          description: data.guard_error,
        });
      } else if (data.execution_error) {
        pushToast({
          variant: "error",
          title: "Spatial Query Error",
          description: data.execution_error,
        });
      } else {
        pushToast({
          variant: "success",
          title: "Spatial Query Executed",
          description: `${data.row_count} record(s) returned in ${data.total_latency_ms.toFixed(0)} ms`,
        });
      }
    },
    onError: (err: Error) => {
      pushToast({
        variant: "error",
        title: "Query Failed",
        description: err.message,
      });
    },
  });
}
