export type SceneMode = "3D" | "2.5D" | "2D";

export type LeftSidebarTab =
  | "explorer"
  | "layers"
  | "detection"
  | "analysis"
  | "imagery"
  | "exports";

export type BottomDrawerTab = "attributes" | "sql" | "analytics" | "activity";

export interface GeoJSONGeometry {
  type: string;
  coordinates: unknown;
}

export interface GeoJSONFeature {
  type: "Feature";
  id?: string | number;
  geometry: GeoJSONGeometry;
  properties: Record<string, unknown>;
}

export interface GeoJSONFeatureCollection {
  type: "FeatureCollection";
  features: GeoJSONFeature[];
}

export interface AOISummary {
  aoi_id: string;
  name: string;
  utm_epsg: number;
  gsd_meters: number;
  status: string;
  project_id?: string | null;
  bounds_geojson: GeoJSONGeometry | null;
  counts: {
    waterways: number;
    roads: number;
    buildings: number;
    vlm_features: number;
  };
}

export interface QueryPlan {
  raw_query: string;
  aoi_id: string;
  known_osm_layers: string[];
  unmapped_vlm_targets: string[];
  spatial_operations: string[];
  requires_vlm: boolean;
  cache_hit?: boolean | null;
  zero_detection_targets: string[];
  reasoning: string;
}

export interface SpatialAssociationRule {
  antecedent: string;
  consequent: string;
  predicate: string;
  antecedent_count: number;
  consequent_count: number;
  matched_count: number;
  universe_count: number;
  support_pct: number;
  confidence_pct: number;
  lift: number;
  interpretation: string;
}

export interface PipelineResponse {
  query: string;
  aoi_id: string;
  plan: QueryPlan;
  sql: string;
  row_count: number;
  columns: string[];
  rows: Record<string, unknown>[];
  scalar_result?: unknown;
  warnings: string[];
  guard_error?: string | null;
  execution_error?: string | null;
  execution_time_ms: number;
  total_latency_ms: number;
  llm_latency_ms: number;
  postgis_latency_ms: number;
  explain_analyze?: Record<string, unknown> | null;
  geojson: GeoJSONFeatureCollection;
  association_rules: SpatialAssociationRule[];
}

export interface UserProfile {
  id: string;
  email: string;
  username: string;
  full_name: string;
  role: string;
  settings?: Record<string, unknown>;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: UserProfile;
  default_project_id?: string;
}

export interface ProjectSummary {
  id: string;
  name: string;
  description: string;
  owner_id: string | null;
  is_public_demo: boolean;
  default_aoi_id: string | null;
  workspace_state: Record<string, unknown>;
  permission: "owner" | "editor" | "viewer" | string;
  aoi_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface SystemHealth {
  status: string;
  version: string;
  database: {
    admin_connected: boolean;
    readonly_connected: boolean;
    postgis_version: string;
  };
  redis: { connected: boolean };
  gpu_lock: { locked: boolean; holder: string | null };
  gpu: {
    cuda_available: boolean;
    device_name?: string;
    total_vram_mb?: number;
    allocated_vram_mb?: number;
    reserved_vram_mb?: number;
  };
  grass_gis: {
    available: boolean;
    executable: string | null;
  };
  worker_mode: string;
}

export interface SystemConfig {
  app_name: string;
  worker_mode: string;
  max_upload_mb: number;
  max_aoi_area_sqkm: number;
  max_query_rows: number;
  grass_available: boolean;
  cesium_ion_configured: boolean;
  geocoder_configured: boolean;
  llm_provider: string;
  llm_configured: boolean;
  allow_public_demo_reads: boolean;
  vision_models: {
    detector: string;
    segmenter: string;
    verifier: string;
    sequential_vram_offload: boolean;
  };
}

export interface ToastNotification {
  id: string;
  title: string;
  description?: string;
  variant: "info" | "success" | "warning" | "error";
}

export type BasemapId = "esri_satellite" | "osm_street" | "carto_dark";

export type MapToolMode =
  | "pan"
  | "measure_distance"
  | "measure_area"
  | "elevation_profile"
  | "draw_rectangle"
  | "draw_polygon"
  | "draw_circle";

export interface LayerMetadata {
  id: string;
  name: string;
  layer_type: string;
  group_name: string;
  feature_count: number;
  visible: boolean;
  opacity: number;
  z_index: number;
  style_json: Record<string, unknown>;
  attribution: string;
  editable?: boolean;
  is_custom?: boolean;
  classes?: Array<{ class_label: string; cleaning_mode: string; count: number }>;
}

export interface BookmarkItem {
  id: string;
  project_id?: string | null;
  aoi_id?: string | null;
  name: string;
  lon: number;
  lat: number;
  height_m: number;
  heading_deg: number;
  pitch_deg: number;
  roll_deg: number;
  created_at?: string | null;
}

export interface PickedFeatureInfo {
  id: string;
  layer: string;
  properties: Record<string, unknown>;
}

export interface GeocodeResult {
  display_name: string;
  lat: number;
  lon: number;
  bbox: [number, number, number, number];
  place_type: string;
  provider: string;
}

export interface StacSceneItem {
  item_id: string;
  collection: string;
  acquired_at: string | null;
  cloud_cover: number | null;
  gsd_meters: number;
  band_names: string[];
  bbox: number[];
  preview_url: string | null;
}

export interface BackgroundJob {
  id: string;
  project_id: string | null;
  aoi_id: string | null;
  user_id: string | null;
  job_type: string;
  queue_name: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled" | string;
  stage: string;
  progress_pct: number;
  params: Record<string, unknown>;
  result: Record<string, unknown>;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string | null;
}

export interface AoiStatusDetail {
  aoi_id: string;
  name: string;
  status: string;
  ingestion_error: string | null;
  utm_epsg: number;
  gsd_meters: number;
  source_type: string;
  imagery_id: string | null;
  active_imagery: {
    id: string;
    provider: string;
    collection: string;
    item_id: string;
    acquired_at: string | null;
    cloud_cover: number | null;
    band_names: string[];
  } | null;
}

export interface FeatureReviewItem {
  id: number;
  class_label: string;
  extraction_mode: string;
  cleaning_mode: string;
  confidence: number;
  remoteclip_prob: number | null;
  gdino_score: number | null;
  sam_iou: number | null;
  crop_path: string | null;
  review_status: "pending" | "approved" | "rejected" | string;
  edited_by: string | null;
  area_sqm: number;
  vertex_count: number;
  center: [number, number] | null;
}

export interface ChatConversationSummary {
  id: string;
  project_id: string | null;
  aoi_id: string | null;
  title: string;
  created_at: string | null;
  updated_at: string | null;
}

export interface ChatToolResult {
  tool_name: string;
  status: "ok" | "confirmation_required" | "error" | string;
  factual_basis: string;
  summary: string;
  data: Record<string, unknown>;
  geojson?: GeoJSONFeatureCollection | null;
  sql?: string | null;
  map_action?: { type: string; lon?: number; lat?: number; height?: number } | null;
  warnings: string[];
}

export interface ChatTurnResponse {
  conversation_id: string;
  assistant_message: string;
  tool_result: ChatToolResult;
  follow_up_questions: string[];
}

export interface ChatMessageItem {
  id: string;
  role: "user" | "assistant" | string;
  content: string;
  tool_calls: Array<{ tool_name?: string; status?: string; factual_basis?: string }>;
  result_meta: Record<string, unknown>;
  created_at: string | null;
}

export interface AoiAnalyticsResponse {
  aoi: {
    aoi_id: string;
    name: string;
    utm_epsg: number;
    area_sqkm: number;
    density_per_sqkm: number;
    total_vlm_features: number;
  };
  by_category: Array<{
    class_label: string;
    cleaning_mode: string;
    feature_count: number;
    total_area_sqm: number;
    mean_area_sqm: number;
    min_area_sqm: number;
    max_area_sqm: number;
    mean_confidence: number;
  }>;
  confidence_histogram: Array<{ bucket: string; count: number }>;
  waterway_distance_histogram: Array<{ bucket: string; count: number }>;
  scatter_features: Array<{
    id: number;
    class_label: string;
    area_sqm: number;
    confidence: number;
    lon: number | null;
    lat: number | null;
  }>;
  association_rules: SpatialAssociationRule[];
  cache_telemetry: Array<{
    class_label: string;
    cleaning_mode: string;
    engine_used: string;
    feature_count: number;
    inference_sec: number;
    cleaning_sec: number;
  }>;
  job_counts: Record<string, number>;
  gpu_telemetry: Record<string, unknown>;
  aoi_comparisons: Array<{
    aoi_id: string;
    name: string;
    area_sqkm: number;
    vlm_count: number;
    density_per_sqkm: number;
    avg_confidence: number;
    osm_buildings: number;
  }>;
}

export interface SavedQueryItem {
  id: string;
  project_id: string | null;
  aoi_id: string | null;
  title: string;
  prompt: string;
  generated_sql: string;
  created_at: string | null;
}

export interface AnnotationItem {
  id: string;
  title: string;
  notes: string;
  geometry: GeoJSONGeometry | null;
  created_at: string | null;
}

export type ExportFormat =
  | "geojson"
  | "gpkg"
  | "shapefile"
  | "kml"
  | "csv"
  | "xlsx"
  | "geotiff";

