import { useAuthStore } from "@/stores/useAuthStore";
import type {
  AnnotationItem,
  AOISummary,
  AoiAnalyticsResponse,
  AoiStatusDetail,
  AuthResponse,
  BackgroundJob,
  BookmarkItem,
  ChatConversationSummary,
  ChatMessageItem,
  ChatTurnResponse,
  ExportFormat,
  FeatureReviewItem,
  GeoJSONFeatureCollection,
  GeocodeResult,
  LayerMetadata,
  PipelineResponse,
  ProjectSummary,
  SavedQueryItem,
  StacSceneItem,
  SystemConfig,
  SystemHealth,
  UserProfile,
} from "@/types/api";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "";

function readErrorMessage(body: string, fallback: string): string {
  try {
    const data = JSON.parse(body);
    if (typeof data?.detail === "string") return data.detail;
    if (Array.isArray(data?.detail)) {
      return data.detail.map((issue: { msg: string }) => issue.msg).join("; ");
    }
    if (typeof data?.error === "string") return data.error;
    return fallback;
  } catch {
    return body.trim().slice(0, 200) || fallback;
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function requestJson<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const token = useAuthStore.getState().token;
  const headers = new Headers(options.headers);
  if (
    !headers.has("Content-Type") &&
    options.body &&
    !(options.body instanceof FormData)
  ) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    const message = readErrorMessage(await res.text(), `HTTP ${res.status}`);
    if (res.status === 401 && token && useAuthStore.getState().token === token && !path.startsWith("/api/v2/auth/login")) {
      useAuthStore.getState().clearSession();
    }
    throw new ApiError(res.status, message);
  }

  return res.json() as Promise<T>;
}

export const apiClient = {
  fetchImage: async (path: string, signal: AbortSignal) => {
    const token = useAuthStore.getState().token;
    const response = await fetch(`${API_BASE}${path}`, {
      signal,
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    });
    if (!response.ok) throw new ApiError(response.status, "Image unavailable.");
    return response.blob();
  },
  getHealth: () => requestJson<SystemHealth>("/api/v2/health"),
  getSystemConfig: () => requestJson<SystemConfig>("/api/v2/system/config"),

  listAois: () => requestJson<AOISummary[]>("/api/aois"),
  createAoi: (payload: {
    aoi_id: string;
    name: string;
    bbox: number[];
    utm_epsg?: number;
    project_id?: string;
  }) =>
    requestJson<{ status: string; message: string; utm_epsg: number; area_sqkm: number }>(
      "/api/aois/create",
      { method: "POST", body: JSON.stringify(payload) },
    ),

  deleteAoi: (aoiId: string) =>
    requestJson<{ status: string; aoi_id: string }>(
      `/api/v2/aois/${encodeURIComponent(aoiId)}`,
      { method: "DELETE" },
    ),

  executeSpatialQuery: (payload: {
    query: string;
    aoi_id: string;
    cleaning_mode?: "python_morph" | "grass";
  }) =>
    requestJson<PipelineResponse>("/api/query", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getGeoPackageDownloadUrl: (aoiId: string) =>
    `${API_BASE}/api/export/gpkg/${encodeURIComponent(aoiId)}`,

  register: (payload: {
    email: string;
    username: string;
    password: string;
    full_name?: string;
  }) =>
    requestJson<AuthResponse>("/api/v2/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  login: (payload: { identifier: string; password: string }) =>
    requestJson<AuthResponse>("/api/v2/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getMe: () => requestJson<{ user: UserProfile }>("/api/v2/auth/me"),

  listProjects: () =>
    requestJson<{ projects: ProjectSummary[] }>("/api/v2/projects"),

  getProject: (projectId: string) =>
    requestJson<{
      project: ProjectSummary;
      aois: Array<{
        aoi_id: string;
        name: string;
        source_type: string;
        gsd_meters: number;
        utm_epsg: number;
        status: string;
      }>;
      members: Array<{
        user_id: string;
        username: string;
        email: string;
        full_name: string;
        permission: string;
      }>;
    }>(`/api/v2/projects/${encodeURIComponent(projectId)}`),

  deleteProject: (projectId: string) =>
    requestJson<{ status: string; project_id: string }>(
      `/api/v2/projects/${encodeURIComponent(projectId)}`,
      { method: "DELETE" },
    ),

  createProject: (payload: {
    name: string;
    description?: string;
    default_aoi_id?: string;
  }) =>
    requestJson<{ project: ProjectSummary }>("/api/v2/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateProject: (
    projectId: string,
    payload: {
      name?: string;
      description?: string;
      default_aoi_id?: string;
      workspace_state?: Record<string, unknown>;
    },
  ) =>
    requestJson<{ project: ProjectSummary }>(
      `/api/v2/projects/${encodeURIComponent(projectId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    ),

  shareProject: (
    projectId: string,
    payload: { identifier: string; permission: "viewer" | "editor" },
  ) =>
    requestJson<{ status: string }>(`/api/v2/projects/${encodeURIComponent(projectId)}/members`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getProjectActivity: (projectId: string) =>
    requestJson<{
      project_id: string;
      activity: Array<{
        id: number;
        user_id: string | null;
        aoi_id: string | null;
        action: string;
        status: string;
        detail: string;
        created_at: string | null;
      }>;
    }>(`/api/v2/projects/${encodeURIComponent(projectId)}/activity`),

  listLayers: (aoiId: string) =>
    requestJson<{
      aoi_id: string;
      builtin_layers: LayerMetadata[];
      custom_layers: LayerMetadata[];
    }>(`/api/v2/layers/${encodeURIComponent(aoiId)}`),

  getLayerFeatures: (
    aoiId: string,
    layer: string,
    params?: { bbox?: string; limit?: number; offset?: number; class_label?: string },
  ) => {
    const qs = new URLSearchParams({ layer });
    if (params?.bbox) qs.set("bbox", params.bbox);
    if (params?.limit) qs.set("limit", String(params.limit));
    if (params?.offset) qs.set("offset", String(params.offset));
    if (params?.class_label) qs.set("class_label", params.class_label);
    return requestJson<GeoJSONFeatureCollection & { layer: string; aoi_id: string; count: number }>(
      `/api/v2/layers/${encodeURIComponent(aoiId)}/features?${qs.toString()}`,
    );
  },

  updateLayer: (
    layerId: string,
    payload: {
      name?: string;
      visible?: boolean;
      opacity?: number;
      z_index?: number;
      style_json?: Record<string, unknown>;
    },
  ) =>
    requestJson<{ status: string; layer_id: string }>(
      `/api/v2/layers/${encodeURIComponent(layerId)}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    ),

  duplicateLayer: (layerId: string) =>
    requestJson<{ status: string; new_layer_id: string }>(
      `/api/v2/layers/${encodeURIComponent(layerId)}/duplicate`,
      { method: "POST" },
    ),

  deleteLayer: (layerId: string) =>
    requestJson<{ status: string; layer_id: string }>(
      `/api/v2/layers/${encodeURIComponent(layerId)}`,
      { method: "DELETE" },
    ),

  listBookmarks: (aoiId?: string) =>
    requestJson<{ bookmarks: BookmarkItem[] }>(
      `/api/v2/bookmarks${aoiId ? `?aoi_id=${encodeURIComponent(aoiId)}` : ""}`,
    ),

  createBookmark: (payload: {
    name: string;
    aoi_id?: string;
    project_id?: string;
    lon: number;
    lat: number;
    height_m: number;
    heading_deg?: number;
    pitch_deg?: number;
    roll_deg?: number;
  }) =>
    requestJson<{ bookmark: BookmarkItem }>("/api/v2/bookmarks", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteBookmark: (bookmarkId: string) =>
    requestJson<{ status: string; id: string }>(
      `/api/v2/bookmarks/${encodeURIComponent(bookmarkId)}`,
      { method: "DELETE" },
    ),

  geocodePlace: (q: string) =>
    requestJson<{ query: string; results: GeocodeResult[] }>(
      `/api/v2/geocode?q=${encodeURIComponent(q)}`,
    ),

  searchStac: (payload: {
    bbox: number[];
    collections?: string[];
    start_date?: string;
    end_date?: string;
    max_cloud_cover?: number;
  }) =>
    requestJson<{ bbox_4326: number[]; area_sqkm: number; scenes: StacSceneItem[] }>(
      "/api/v2/aois/stac/search",
      { method: "POST", body: JSON.stringify(payload) },
    ),

  createGlobalAoi: (payload: {
    aoi_id: string;
    name: string;
    project_id?: string;
    bbox?: number[];
    geometry?: Record<string, unknown>;
    imagery_source: "stac_auto" | "stac_naip" | "stac_sentinel2" | "osm_only" | "uploaded_geotiff";
    stac_collection?: string;
    stac_item_id?: string;
    max_cloud_cover?: number;
    ingest_osm?: boolean;
  }) =>
    requestJson<{
      aoi_id: string;
      status: string;
      utm_epsg: number;
      area_sqkm: number;
      job: BackgroundJob;
    }>("/api/v2/aois", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getAoiStatus: (aoiId: string) =>
    requestJson<AoiStatusDetail>(`/api/v2/aois/${encodeURIComponent(aoiId)}/status`),

  uploadGeoTiff: (aoiId: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return requestJson<{ aoi_id: string; imagery_id: string; status: string }>(
      `/api/v2/aois/${encodeURIComponent(aoiId)}/upload/geotiff`,
      { method: "POST", body: fd },
    );
  },

  uploadVectorLayer: (aoiId: string, layerName: string, file: File) => {
    const fd = new FormData();
    fd.append("layer_name", layerName);
    fd.append("file", file);
    return requestJson<{
      aoi_id: string;
      layer_id: string;
      name: string;
      feature_count: number;
    }>(`/api/v2/aois/${encodeURIComponent(aoiId)}/upload/vector`, {
      method: "POST",
      body: fd,
    });
  },

  listJobs: (aoiId?: string) =>
    requestJson<{ jobs: BackgroundJob[] }>(
      `/api/v2/jobs${aoiId ? `?aoi_id=${encodeURIComponent(aoiId)}` : ""}`,
    ),

  getJob: (jobId: string) =>
    requestJson<{ job: BackgroundJob }>(`/api/v2/jobs/${encodeURIComponent(jobId)}`),

  cancelJob: (jobId: string) =>
    requestJson<{ job: BackgroundJob }>(`/api/v2/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
    }),

  retryJob: (jobId: string) =>
    requestJson<{ job: BackgroundJob }>(`/api/v2/jobs/${encodeURIComponent(jobId)}/retry`, {
      method: "POST",
    }),

  getRasterTileUrlTemplate: (imageryId: string) =>
    `${API_BASE}/api/v2/tiles/${encodeURIComponent(imageryId)}/{z}/{x}/{y}.png`,

  runDetection: (payload: {
    aoi_id: string;
    target_labels: string[];
    cleaning_mode?: "python_morph" | "grass";
    box_threshold?: number;
    text_threshold?: number;
    min_score?: number;
    global_nms_iou?: number;
    force_refresh?: boolean;
  }) =>
    requestJson<{ job: BackgroundJob }>("/api/v2/detection/run", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listFeatures: (aoiId: string, params?: { class_label?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.class_label) qs.set("class_label", params.class_label);
    if (params?.limit) qs.set("limit", String(params.limit));
    return requestJson<{ aoi_id: string; total: number; features: FeatureReviewItem[] }>(
      `/api/v2/features/${encodeURIComponent(aoiId)}?${qs.toString()}`,
    );
  },

  updateFeature: (
    featureId: number,
    payload: { class_label?: string; review_status?: "pending" | "approved" | "rejected" },
  ) =>
    requestJson<{ status: string; feature_id: number }>(
      `/api/v2/features/${featureId}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    ),

  deleteFeature: (featureId: number) =>
    requestJson<{ status: string; feature_id: number }>(
      `/api/v2/features/${featureId}`,
      { method: "DELETE" },
    ),

  addManualFeature: (
    aoiId: string,
    payload: {
      class_label: string;
      geometry: Record<string, unknown>;
      confidence?: number;
      review_status?: "pending" | "approved" | "rejected";
    },
  ) =>
    requestJson<{ status: string; feature_id: number }>(
      `/api/v2/features/${encodeURIComponent(aoiId)}`,
      { method: "POST", body: JSON.stringify(payload) },
    ),

  deduplicateFeatures: (aoiId: string) =>
    requestJson<{ status: string; removed_count: number }>(
      `/api/v2/features/${encodeURIComponent(aoiId)}/deduplicate`,
      { method: "POST" },
    ),

  invalidateDetectionCache: (aoiId: string) =>
    requestJson<{ status: string; removed_entries: number }>(
      `/api/v2/detection/cache/${encodeURIComponent(aoiId)}`,
      { method: "DELETE" },
    ),

  listConversations: (aoiId?: string) =>
    requestJson<{ conversations: ChatConversationSummary[] }>(
      `/api/v2/conversations${aoiId ? `?aoi_id=${encodeURIComponent(aoiId)}` : ""}`,
    ),

  getConversation: (conversationId: string) =>
    requestJson<{
      conversation: ChatConversationSummary;
      messages: ChatMessageItem[];
    }>(`/api/v2/conversations/${encodeURIComponent(conversationId)}`),

  sendChatTurn: (payload: {
    message: string;
    aoi_id: string;
    project_id?: string;
    conversation_id?: string;
    visible_layers?: string[];
    selected_feature_ids?: string[];
    confirmed_tool?: { tool_name: string; tool_args: Record<string, unknown> };
  }) =>
    requestJson<ChatTurnResponse>("/api/v2/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  streamChatTurn: async (
    payload: {
      message: string;
      aoi_id: string;
      project_id?: string;
      conversation_id?: string;
      visible_layers?: string[];
      selected_feature_ids?: string[];
      confirmed_tool?: { tool_name: string; tool_args: Record<string, unknown> };
    },
    callbacks: {
      onStatus?: (stage: string) => void;
      onToken?: (tok: string) => void;
      onResult?: (res: ChatTurnResponse) => void;
    },
  ): Promise<ChatTurnResponse | null> => {
    const token = useAuthStore.getState().token;
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (token) headers.Authorization = `Bearer ${token}`;

    const resp = await fetch(`${API_BASE}/api/v2/chat/stream`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
    if (!resp.ok) {
      throw new ApiError(resp.status, readErrorMessage(await resp.text(), `Chat stream HTTP ${resp.status}`));
    }
    if (!resp.body) throw new Error("The chat response was empty.");

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let finalRes: ChatTurnResponse | null = null;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop() ?? "";
      for (const chunk of parts) {
        const line = chunk.trim();
        if (!line.startsWith("data:")) continue;
        const ev = JSON.parse(line.slice(5).trim());
        if (ev.type === "error") throw new Error(String(ev.message ?? "Chat failed."));
        if (ev.type === "status") callbacks.onStatus?.(String(ev.stage ?? ""));
        else if (ev.type === "token") callbacks.onToken?.(String(ev.token ?? ""));
        else if (ev.type === "result") {
          finalRes = ev.payload as ChatTurnResponse;
          callbacks.onResult?.(finalRes);
        }
      }
    }
    if (!finalRes) throw new Error("The chat stream ended before returning a result.");
    return finalRes;
  },

  getAnalysisCatalog: () =>
    requestJson<{
      vector_operations: Array<{ id: string; label: string; requires_target: string }>;
      advanced_operations: Array<{ id: string; label: string; prerequisite: string }>;
    }>("/api/v2/analysis/catalog"),

  runSpatialAnalysis: (payload: {
    aoi_id: string;
    operation: string;
    source_layer: string;
    target_layer?: string;
    params?: Record<string, unknown>;
    save_as_layer?: string;
  }) =>
    requestJson<{
      operation: string;
      aoi_id: string;
      utm_epsg: number;
      row_count?: number;
      rows: Record<string, unknown>[];
      geojson: GeoJSONFeatureCollection;
      sql?: string;
      saved_layer_id?: string | null;
    }>("/api/v2/analysis/run", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listImageryScenes: (aoiId: string) =>
    requestJson<{
      aoi_id: string;
      scenes: Array<{
        id: string;
        provider: string;
        collection: string;
        item_id: string;
        acquired_at: string | null;
        cloud_cover: number | null;
        gsd_meters: number;
        band_names: string[];
        supported_indices: string[];
        crs_epsg: number;
        is_active: boolean;
        limitations: string;
      }>;
    }>(`/api/v2/imagery/${encodeURIComponent(aoiId)}`),

  fetchHistoricalScene: (
    aoiId: string,
    payload: { collection: "sentinel-2-l2a" | "naip"; max_cloud_cover?: number },
  ) =>
    requestJson<{ imagery_id: string; item_id: string; band_names: string[] }>(
      `/api/v2/imagery/${encodeURIComponent(aoiId)}/fetch-scene`,
      { method: "POST", body: JSON.stringify(payload) },
    ),

  computeSpectralIndex: (imageryId: string, index: "NDVI" | "NDWI" | "NDBI") =>
    requestJson<{
      imagery_id: string;
      index: string;
      formula: string;
      preview_url: string;
      stats: Record<string, number>;
    }>(`/api/v2/imagery/${encodeURIComponent(imageryId)}/spectral-index`, {
      method: "POST",
      body: JSON.stringify({ index }),
    }),

  runChangeDetection: (
    aoiId: string,
    payload: {
      before_imagery_id: string;
      after_imagery_id: string;
      mode: "vegetation_change" | "water_change" | "built_change" | "rgb_radiometric";
    },
  ) =>
    requestJson<{
      aoi_id: string;
      mode: string;
      metric: string;
      gain_pct: number;
      loss_pct: number;
      gain_area_sqm: number;
      loss_area_sqm: number;
      mean_delta: number;
      preview_url: string;
      before_acquired_at: string | null;
      after_acquired_at: string | null;
    }>(`/api/v2/imagery/${encodeURIComponent(aoiId)}/change-detection`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getAnalytics: (aoiId: string) =>
    requestJson<AoiAnalyticsResponse>(`/api/v2/analytics/${encodeURIComponent(aoiId)}`),

  getExportUrl: (
    aoiId: string,
    format: ExportFormat,
    layer = "vlm_extracted_features",
    featureIds?: string[],
  ) => {
    const qs = new URLSearchParams({ format, layer });
    if (featureIds && featureIds.length > 0) {
      qs.set("feature_ids", featureIds.join(","));
    }
    return `${API_BASE}/api/v2/exports/${encodeURIComponent(aoiId)}?${qs.toString()}`;
  },

  generateReport: async (payload: {
    aoi_id: string;
    format: "pdf" | "html";
    project_title: string;
    map_screenshot_data_url?: string | null;
  }): Promise<Blob> => {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    const currentToken = useAuthStore.getState().token;
    if (currentToken) {
      headers.Authorization = `Bearer ${currentToken}`;
    }
    const res = await fetch(`${API_BASE}/api/v2/reports/generate`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      throw new Error(`Report generation failed (${res.status})`);
    }
    return res.blob();
  },

  listSavedQueries: (aoiId?: string) =>
    requestJson<{ saved_queries: SavedQueryItem[] }>(
      `/api/v2/saved-queries${aoiId ? `?aoi_id=${encodeURIComponent(aoiId)}` : ""}`,
    ),

  createSavedQuery: (payload: {
    aoi_id: string;
    project_id?: string;
    title: string;
    prompt: string;
    generated_sql?: string;
  }) =>
    requestJson<{ saved_query: SavedQueryItem }>("/api/v2/saved-queries", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteSavedQuery: (queryId: string) =>
    requestJson<{ status: string; id: string }>(
      `/api/v2/saved-queries/${encodeURIComponent(queryId)}`,
      { method: "DELETE" },
    ),

  listAnnotations: (aoiId: string) =>
    requestJson<{ annotations: AnnotationItem[] }>(
      `/api/v2/annotations?aoi_id=${encodeURIComponent(aoiId)}`,
    ),

  createAnnotation: (payload: {
    aoi_id: string;
    project_id?: string;
    title: string;
    notes?: string;
    geometry: Record<string, unknown>;
  }) =>
    requestJson<{ annotation: AnnotationItem }>("/api/v2/annotations", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteAnnotation: (annId: string) =>
    requestJson<{ status: string; id: string }>(
      `/api/v2/annotations/${encodeURIComponent(annId)}`,
      { method: "DELETE" },
    ),
};
