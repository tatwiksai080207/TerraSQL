import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Database,
  Download,
  MessageSquarePlus,
  Play,
  Send,
  ShieldAlert,
  Sparkles,
  Terminal,
} from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { useSpatialQueryMutation } from "@/hooks/useTerraData";
import { apiClient } from "@/services/apiClient";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import { useAuthStore } from "@/stores/useAuthStore";
import type { ChatTurnResponse, PipelineResponse } from "@/types/api";
import { cn } from "@/utils/cn";

const SUGGESTED_PROMPTS = [
  "Find all storage tanks within 500 meters of waterways",
  "Count total storage tanks extracted in this AOI",
  "List layers in this AOI",
  "Compute area breakdown by class",
];

interface LocalChatTurn {
  role: "user" | "assistant";
  content: string;
  factualBasis?: string;
  sql?: string | null;
  followUps?: string[];
  downloadUrl?: string | null;
  pendingConfirmation?: {
    tool_name: string;
    tool_args: Record<string, unknown>;
  } | null;
}

export function RightAssistantRail() {
  const queryClient = useQueryClient();
  const rightRailOpen = useWorkspaceStore((s) => s.rightRailOpen);
  const setRightRailOpen = useWorkspaceStore((s) => s.setRightRailOpen);
  const rightRailWidth = useWorkspaceStore((s) => s.rightRailWidth);
  const setRightRailWidth = useWorkspaceStore((s) => s.setRightRailWidth);
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const activeProjectId = useWorkspaceStore((s) => s.activeProjectId);
  const layerVisibility = useWorkspaceStore((s) => s.layerVisibility);
  const selectedFeatureIds = useWorkspaceStore((s) => s.selectedFeatureIds);
  const lastQueryResponse = useWorkspaceStore((s) => s.lastQueryResponse);
  const setLastQueryResponse = useWorkspaceStore((s) => s.setLastQueryResponse);
  const setActiveBottomTab = useWorkspaceStore((s) => s.setActiveBottomTab);
  const triggerFlyTo = useWorkspaceStore((s) => s.triggerFlyTo);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const [mode, setMode] = useState<"chat" | "sql">("chat");
  const [conversationId, setConversationId] = useState<string | undefined>(undefined);
  const [chatInput, setChatInput] = useState("");
  const [chatTurns, setChatTurns] = useState<LocalChatTurn[]>([]);
  const [streamingStatus, setStreamingStatus] = useState<string | null>(null);
  const [streamingBuffer, setStreamingBuffer] = useState<string>("");
  const [isStreaming, setIsStreaming] = useState(false);

  // Direct SQL runner state (preserved compatibility + instant mode)
  const [prompt, setPrompt] = useState(SUGGESTED_PROMPTS[0]);
  const [cleaningMode, setCleaningMode] = useState<"python_morph" | "grass">("python_morph");
  const queryMutation = useSpatialQueryMutation();

  const convsQuery = useQuery({
    queryKey: ["conversations", activeAoiId],
    queryFn: () => apiClient.listConversations(activeAoiId),
    enabled: Boolean(activeAoiId),
    staleTime: 10000,
  });

  const visibleLayerKeys = Object.entries(layerVisibility)
    .filter(([, v]) => Boolean(v))
    .map(([k]) => k);

  async function submitChatMessage(
    messageText: string,
    confirmedTool?: { tool_name: string; tool_args: Record<string, unknown> },
  ) {
    if (!messageText.trim() || isStreaming) return;
    setIsStreaming(true);
    setStreamingStatus("Routing geospatial request...");
    setStreamingBuffer("");

    if (!confirmedTool) {
      setChatTurns((prev) => [...prev, { role: "user", content: messageText.trim() }]);
      setChatInput("");
    }

    const token = useAuthStore.getState().token;
    try {
      const finalRes = await apiClient.streamChatTurn(
        {
          message: messageText.trim(),
          aoi_id: activeAoiId,
          project_id: activeProjectId,
          conversation_id: conversationId,
          visible_layers: visibleLayerKeys,
          selected_feature_ids: selectedFeatureIds,
          confirmed_tool: confirmedTool,
        },
        {
          onStatus: (st) => setStreamingStatus(st),
          onToken: (tok) => setStreamingBuffer((prev) => prev + tok),
        },
      );

      if (finalRes) {
        if (activeAoiId === useWorkspaceStore.getState().activeAoiId && token === useAuthStore.getState().token) {
          applyChatTurnResult(finalRes);
        }
      }
    } catch (err) {
      pushToast({
        variant: "error",
        title: "Terra AI Error",
        description: err instanceof Error ? err.message : "Failed sending chat message",
      });
    } finally {
      setIsStreaming(false);
      setStreamingStatus(null);
      setStreamingBuffer("");
    }
  }

  function applyChatTurnResult(res: ChatTurnResponse) {
    setConversationId(res.conversation_id);
    queryClient.invalidateQueries({ queryKey: ["conversations", activeAoiId] });

    const tr = res.tool_result;
    // Populate Bottom Drawer & GeoJSON map overlay whenever features or tabular rows return
    const hasGeo = Boolean(tr.geojson && tr.geojson.features && tr.geojson.features.length > 0);
    const rawRows = (tr.data?.rows as Record<string, unknown>[] | undefined) ?? [];
    if (hasGeo || rawRows.length > 0 || tr.data?.scalar_result !== undefined) {
      const geojsonFc = tr.geojson && tr.geojson.features ? tr.geojson : { type: "FeatureCollection" as const, features: [] };
      const rows = rawRows.length > 0 ? rawRows : geojsonFc.features.map((f) => f.properties);
      const cols =
        (tr.data?.columns as string[]) ??
        (rows.length > 0 ? Object.keys(rows[0]) : []);
      const synthesized: PipelineResponse = {
        query: res.assistant_message,
        aoi_id: activeAoiId,
        plan: {
          raw_query: res.assistant_message,
          aoi_id: activeAoiId,
          known_osm_layers: [],
          unmapped_vlm_targets: [],
          spatial_operations: [],
          requires_vlm: false,
          zero_detection_targets: [],
          reasoning: tr.tool_name,
        },
        sql: tr.sql ?? "",
        row_count: Math.max(geojsonFc.features.length, rows.length),
        columns: cols,
        rows,
        scalar_result: tr.data?.scalar_result,
        warnings: tr.warnings ?? [],
        execution_time_ms: Number(tr.data?.total_latency_ms ?? 0),
        total_latency_ms: Number(tr.data?.total_latency_ms ?? 0),
        llm_latency_ms: Number(tr.data?.llm_latency_ms ?? 0),
        postgis_latency_ms: Number(tr.data?.postgis_latency_ms ?? 0),
        geojson: geojsonFc,
        association_rules: (tr.data?.association_rules as PipelineResponse["association_rules"]) ?? [],
      };
      setLastQueryResponse(synthesized);
    }

    if (
      tr.map_action &&
      tr.map_action.type === "fly_to" &&
      typeof tr.map_action.lon === "number" &&
      typeof tr.map_action.lat === "number"
    ) {
      triggerFlyTo({
        lon: tr.map_action.lon,
        lat: tr.map_action.lat,
        height: tr.map_action.height ?? 2600,
      });
    }

    const pendingConfirmation =
      tr.status === "confirmation_required" && tr.data?.pending_args
        ? {
            tool_name: tr.tool_name,
            tool_args: tr.data.pending_args as Record<string, unknown>,
          }
        : null;

    setChatTurns((prev) => [
      ...prev,
      {
        role: "assistant",
        content: res.assistant_message,
        factualBasis: tr.factual_basis,
        sql: tr.sql,
        followUps: res.follow_up_questions,
        downloadUrl:
          typeof tr.data?.download_url === "string" ? tr.data.download_url : null,
        pendingConfirmation,
      },
    ]);
  }

  async function handleChatExportDownload(downloadUrl: string) {
    try {
      const token = useAuthStore.getState().token;
      const base = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "";
      const fullUrl = downloadUrl.startsWith("http") ? downloadUrl : `${base}${downloadUrl}`;
      const res = await fetch(fullUrl, {
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      });
      if (!res.ok) throw new Error(await res.text() || `Export failed (${res.status})`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${activeAoiId}_layers.gpkg`;
      a.click();
      URL.revokeObjectURL(url);
      pushToast({ variant: "success", title: "Export Downloaded" });
    } catch (err) {
      pushToast({
        variant: "error",
        title: "Download Failed",
        description: err instanceof Error ? err.message : "Could not download file",
      });
    }
  }

  async function loadSavedConversation(cid: string) {
    try {
      const detail = await apiClient.getConversation(cid);
      setConversationId(cid);
      setChatTurns(
        detail.messages.map((m) => ({
          role: m.role as "user" | "assistant",
          content: m.content,
          factualBasis: m.result_meta?.factual_basis as string | undefined,
          sql: (m.result_meta?.sql as string | undefined) ?? null,
          followUps: (m.result_meta?.follow_ups as string[] | undefined) ?? [],
        })),
      );
    } catch (err) {
      pushToast({
        variant: "error",
        title: "Load Failed",
        description: err instanceof Error ? err.message : "Could not load thread",
      });
    }
  }

  function handleRunQuery(e: React.FormEvent) {
    e.preventDefault();
    if (!prompt.trim()) return;
    queryMutation.mutate({
      query: prompt.trim(),
      aoi_id: activeAoiId,
      cleaning_mode: cleaningMode,
    });
  }

  function startResize(e: React.MouseEvent<HTMLDivElement>) {
    e.preventDefault();
    const startX = e.clientX;
    const startWidth = rightRailWidth;
    const onMove = (ev: MouseEvent) => {
      setRightRailWidth(startWidth + (startX - ev.clientX));
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  if (!rightRailOpen) {
    return (
      <div className="flex h-full w-10 shrink-0 flex-col items-center border-l border-slate-200 bg-white py-2 dark:border-slate-800 dark:bg-slate-950">
        <button
          type="button"
          aria-label="Open Terra AI assistant rail"
          onClick={() => setRightRailOpen(true)}
          className="flex h-8 w-8 items-center justify-center rounded-md text-emerald-500 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
        >
          <ChevronLeft className="h-4 w-4" />
        </button>
      </div>
    );
  }

  return (
    <aside
      style={{ width: `${rightRailWidth}px` }}
      className="relative flex h-full max-w-full shrink-0 border-l border-slate-200 bg-white max-lg:fixed max-lg:top-12 max-lg:right-0 max-lg:bottom-0 max-lg:z-40 max-lg:shadow-2xl dark:border-slate-800 dark:bg-slate-950"
    >
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize Terra AI panel"
        onMouseDown={startResize}
        className="w-1 cursor-col-resize bg-transparent transition-colors hover:bg-emerald-500/50"
      />

      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {/* Header + Mode Switch */}
        <div className="flex h-9 shrink-0 items-center justify-between border-b border-slate-200 px-3 dark:border-slate-800">
          <div className="flex items-center gap-1.5">
            <Sparkles className="h-3.5 w-3.5 text-emerald-500" />
            <span className="text-xs font-semibold text-slate-900 dark:text-slate-100">
              Terra AI Spatial Console
            </span>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setMode("chat")}
              className={cn(
                "rounded px-1.5 py-0.5 text-[10px] font-medium cursor-pointer",
                mode === "chat"
                  ? "bg-emerald-500/15 text-emerald-500"
                  : "text-slate-400 hover:text-slate-200",
              )}
            >
              Chat
            </button>
            <button
              type="button"
              onClick={() => setMode("sql")}
              className={cn(
                "rounded px-1.5 py-0.5 text-[10px] font-medium cursor-pointer",
                mode === "sql"
                  ? "bg-emerald-500/15 text-emerald-500"
                  : "text-slate-400 hover:text-slate-200",
              )}
            >
              Quick SQL
            </button>
            <button
              type="button"
              aria-label="Collapse Terra AI panel"
              onClick={() => setRightRailOpen(false)}
              className="ml-1 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 cursor-pointer"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>

        {mode === "chat" ? (
          <>
            {/* Thread Switcher */}
            <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-200 px-3 py-1.5 dark:border-slate-800">
              <select
                aria-label="Select conversation history"
                value={conversationId ?? ""}
                onChange={(e) => {
                  const v = e.target.value;
                  if (v) void loadSavedConversation(v);
                }}
                className="h-6 min-w-0 flex-1 truncate rounded border border-slate-300 bg-slate-50 px-1.5 text-[11px] dark:border-slate-700 dark:bg-slate-900"
              >
                <option value="">Active New Thread</option>
                {(convsQuery.data?.conversations ?? []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.title}
                  </option>
                ))}
              </select>
              <button
                type="button"
                title="Start new conversation"
                onClick={() => {
                  setConversationId(undefined);
                  setChatTurns([]);
                }}
                className="inline-flex h-6 shrink-0 items-center gap-1 rounded border border-slate-300 px-2 text-[10px] hover:border-emerald-500 dark:border-slate-700 cursor-pointer"
              >
                <MessageSquarePlus className="h-3 w-3" />
                New
              </button>
            </div>

            {/* Messages Timeline */}
            <div className="flex-1 space-y-3 overflow-y-auto p-3 text-xs">
              {chatTurns.length === 0 && !isStreaming && (
                <div className="space-y-2 rounded-lg border border-dashed border-slate-300 p-3 dark:border-slate-800">
                  <div className="font-semibold text-slate-700 dark:text-slate-200">
                    Context Ready: {activeAoiId}
                  </div>
                  <p className="text-[11px] text-slate-500">
                    Ask multi-turn geospatial questions, request nearest neighbor analytics, create buffers, inspect imagery, or run SQL queries.
                  </p>
                  <div className="flex flex-wrap gap-1 pt-1">
                    {SUGGESTED_PROMPTS.map((q) => (
                      <button
                        key={q}
                        type="button"
                        onClick={() => void submitChatMessage(q)}
                        className="rounded border border-slate-200 bg-slate-50 px-2 py-1 text-left text-[10px] text-slate-600 hover:border-emerald-500 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 cursor-pointer"
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {chatTurns.map((turn, idx) => (
                <div
                  key={idx}
                  className={cn(
                    "space-y-2 rounded-lg p-2.5",
                    turn.role === "user"
                      ? "ml-6 bg-emerald-600/15 text-slate-900 dark:text-slate-100"
                      : "mr-3 border border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-900",
                  )}
                >
                  <div className="flex items-center justify-between text-[10px] font-semibold uppercase text-slate-400">
                    <span>{turn.role === "user" ? "You" : "Terra AI"}</span>
                    {turn.factualBasis && (
                      <Badge variant={turn.factualBasis === "postgis_computed" ? "emerald" : "sky"}>
                        {turn.factualBasis}
                      </Badge>
                    )}
                  </div>

                  <div className="leading-relaxed">{turn.content}</div>

                  {turn.sql && (
                    <pre className="max-h-28 overflow-x-auto rounded bg-slate-950 p-2 font-mono text-[10px] text-emerald-300">
                      {turn.sql}
                    </pre>
                  )}

                  {turn.downloadUrl && (
                    <div>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => void handleChatExportDownload(turn.downloadUrl!)}
                      >
                        <Download className="h-3.5 w-3.5 text-emerald-500" />
                        Download Export (.gpkg)
                      </Button>
                    </div>
                  )}

                  {turn.pendingConfirmation && (
                    <div className="space-y-1.5 rounded border border-amber-500/40 bg-amber-500/10 p-2">
                      <div className="flex items-center gap-1 text-[11px] font-semibold text-amber-400">
                        <ShieldAlert className="h-3.5 w-3.5" />
                        Confirmation Required
                      </div>
                      <Button
                        size="sm"
                        disabled={isStreaming}
                        onClick={() => {
                          const pending = turn.pendingConfirmation!;
                          setChatTurns((prev) =>
                            prev.map((t, j) => (j === idx ? { ...t, pendingConfirmation: null } : t)),
                          );
                          void submitChatMessage(
                            `Confirmed ${pending.tool_name}`,
                            pending,
                          );
                        }}
                      >
                        <CheckCircle2 className="h-3 w-3" />
                        Confirm & Dispatch GPU Task
                      </Button>
                    </div>
                  )}

                  {turn.followUps && turn.followUps.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-1">
                      {turn.followUps.map((f) => (
                        <button
                          key={f}
                          type="button"
                          onClick={() => void submitChatMessage(f)}
                          className="rounded border border-slate-300 px-1.5 py-0.5 text-[10px] text-emerald-500 hover:bg-emerald-500/10 dark:border-slate-700 cursor-pointer"
                        >
                          {f}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ))}

              {isStreaming && (
                <div className="mr-3 rounded-lg border border-emerald-500/40 bg-slate-900/90 p-2.5 text-xs">
                  <div className="text-[10px] font-mono text-emerald-400">
                    {streamingStatus ?? "Generating response..."}
                  </div>
                  {streamingBuffer && <div className="mt-1">{streamingBuffer}</div>}
                </div>
              )}
            </div>

            {/* Chat Input Form */}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void submitChatMessage(chatInput);
              }}
              className="shrink-0 space-y-2 border-t border-slate-200 p-3 dark:border-slate-800"
            >
              <div className="flex gap-1.5">
                <input
                  type="text"
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  placeholder={`Ask Terra AI about ${activeAoiId}...`}
                  className="flex-1 rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900"
                />
                <Button type="submit" size="sm" disabled={isStreaming || !chatInput.trim()}>
                  <Send className="h-3.5 w-3.5" />
                </Button>
              </div>
              {/* Quick shortcut matching legacy test trigger seamlessly */}
              <button
                type="button"
                onClick={() => setMode("sql")}
                className="text-[10px] text-slate-400 hover:text-emerald-500 cursor-pointer"
              >
                Switch to Direct PostGIS SQL Console
              </button>
            </form>
          </>
        ) : (
          <>
            {/* Quick Direct Spatial SQL Form */}
            <form
              onSubmit={handleRunQuery}
              className="shrink-0 space-y-2.5 border-b border-slate-200 p-3 dark:border-slate-800"
            >
              <div>
                <label
                  htmlFor="terra-query-input"
                  className="mb-1 flex items-center justify-between text-[11px] font-medium text-slate-500 dark:text-slate-400"
                >
                  <span>Natural Language Spatial Prompt</span>
                  <span className="font-mono text-[10px] text-emerald-500">
                    {activeAoiId}
                  </span>
                </label>
                <textarea
                  id="terra-query-input"
                  rows={3}
                  value={prompt}
                  onChange={(e) => setPrompt(e.target.value)}
                  placeholder="Ask about spatial proximity, feature counts, areas, or attributes..."
                  className="w-full resize-none rounded-md border border-slate-300 bg-slate-50 p-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                />
              </div>

              <div className="flex items-center justify-between gap-2">
                <select
                  aria-label="Topology cleaning engine"
                  value={cleaningMode}
                  onChange={(e) =>
                    setCleaningMode(e.target.value as "python_morph" | "grass")
                  }
                  className="h-7 rounded-md border border-slate-300 bg-slate-50 px-2 text-[11px] text-slate-800 focus:border-emerald-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                >
                  <option value="python_morph">Cleaner: Python Morph</option>
                  <option value="grass">Cleaner: GRASS GIS 8</option>
                </select>

                <Button
                  type="submit"
                  size="sm"
                  disabled={queryMutation.isPending}
                  className="min-w-28"
                >
                  <Play className="h-3.5 w-3.5" />
                  {queryMutation.isPending ? "Running..." : "Run Spatial SQL"}
                </Button>
              </div>
            </form>

            <div className="flex-1 space-y-3 overflow-y-auto p-3 text-xs">
              {!lastQueryResponse ? (
                <div className="rounded-lg border border-dashed border-slate-300 p-4 text-center text-slate-500 dark:border-slate-800">
                  Submit a spatial prompt to execute LLM planning, SQLGuard verification, PostGIS querying, and spatial association rule mining.
                </div>
              ) : (
                <>
                  {lastQueryResponse.scalar_result !== null &&
                    lastQueryResponse.scalar_result !== undefined && (
                      <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3">
                        <div className="text-[10px] font-semibold text-emerald-600 uppercase dark:text-emerald-300">
                          Computed Scalar Result
                        </div>
                        <div className="mt-1 font-mono text-2xl font-bold text-slate-900 dark:text-white">
                          {String(lastQueryResponse.scalar_result)}
                        </div>
                      </div>
                    )}

                  <div className="flex flex-wrap gap-1.5">
                    <Badge variant="emerald">
                      <Database className="h-3 w-3" />
                      {lastQueryResponse.row_count} rows
                    </Badge>
                    <Badge variant="sky">
                      LLM {lastQueryResponse.llm_latency_ms.toFixed(0)} ms
                    </Badge>
                    <Badge variant="default">
                      PostGIS {lastQueryResponse.postgis_latency_ms.toFixed(1)} ms
                    </Badge>
                  </div>

                  <div className="space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="flex items-center gap-1 text-[11px] font-semibold text-slate-700 dark:text-slate-300">
                        <Terminal className="h-3 w-3 text-emerald-500" />
                        Validated PostGIS SQL
                      </span>
                      <button
                        type="button"
                        onClick={() => setActiveBottomTab("attributes")}
                        className="text-[11px] text-emerald-500 hover:underline cursor-pointer"
                      >
                        Inspect Table
                      </button>
                    </div>
                    <pre className="max-h-40 overflow-x-auto rounded-md border border-slate-200 bg-slate-950 p-2 font-mono text-[10px] leading-relaxed text-emerald-300 dark:border-slate-800">
                      {lastQueryResponse.sql || "-- No SQL generated --"}
                    </pre>
                  </div>
                </>
              )}
            </div>
          </>
        )}
      </div>
    </aside>
  );
}
