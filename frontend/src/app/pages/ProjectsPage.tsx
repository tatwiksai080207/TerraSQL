import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { BookmarkCheck, FolderPlus, MapPin, Save, Share2, ShieldCheck, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { useProjectsQuery } from "@/hooks/useTerraData";
import { apiClient } from "@/services/apiClient";
import { useAuthStore } from "@/stores/useAuthStore";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { BasemapId, SceneMode } from "@/types/api";

export function ProjectsPage() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const user = useAuthStore((s) => s.user);
  const activeProjectId = useWorkspaceStore((s) => s.activeProjectId);
  const setActiveProjectId = useWorkspaceStore((s) => s.setActiveProjectId);
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const setActiveAoiId = useWorkspaceStore((s) => s.setActiveAoiId);
  const basemapId = useWorkspaceStore((s) => s.basemapId);
  const setBasemapId = useWorkspaceStore((s) => s.setBasemapId);
  const sceneMode = useWorkspaceStore((s) => s.sceneMode);
  const setSceneMode = useWorkspaceStore((s) => s.setSceneMode);
  const layerVisibility = useWorkspaceStore((s) => s.layerVisibility);
  const lastQueryResponse = useWorkspaceStore((s) => s.lastQueryResponse);
  const drawnGeometry = useWorkspaceStore((s) => s.drawnGeometry);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [shareUser, setShareUser] = useState("");
  const [sharePerm, setSharePerm] = useState<"viewer" | "editor">("viewer");
  const [queryTitle, setQueryTitle] = useState("");
  const [annTitle, setAnnTitle] = useState("");
  const [annNotes, setAnnNotes] = useState("");

  const { data: projectData, isLoading } = useProjectsQuery();
  const projects = projectData?.projects ?? [];

  const activityQuery = useQuery({
    queryKey: ["project-activity", activeProjectId],
    queryFn: () => apiClient.getProjectActivity(activeProjectId),
    enabled: Boolean(activeProjectId),
  });

  const projectDetailQ = useQuery({
    queryKey: ["project-detail", activeProjectId, user?.id ?? "public"],
    queryFn: () => apiClient.getProject(activeProjectId),
    enabled: Boolean(activeProjectId),
  });

  const savedQueriesQ = useQuery({
    queryKey: ["saved-queries", activeAoiId],
    queryFn: () => apiClient.listSavedQueries(activeAoiId),
    enabled: Boolean(activeAoiId),
  });

  const annotationsQ = useQuery({
    queryKey: ["annotations", activeAoiId],
    queryFn: () => apiClient.listAnnotations(activeAoiId),
    enabled: Boolean(activeAoiId),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      apiClient.createProject({ name: newName.trim(), description: newDesc.trim() }),
    onSuccess: (res) => {
      setNewName("");
      setNewDesc("");
      setActiveProjectId(res.project.id);
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      pushToast({ variant: "success", title: "Project Created", description: res.project.name });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Could Not Create Project", description: err.message });
    },
  });

  const shareMutation = useMutation({
    mutationFn: () =>
      apiClient.shareProject(activeProjectId, {
        identifier: shareUser.trim(),
        permission: sharePerm,
      }),
    onSuccess: () => {
      setShareUser("");
      queryClient.invalidateQueries({ queryKey: ["project-detail", activeProjectId] });
      pushToast({ variant: "success", title: "Project Shared", description: `Granted ${sharePerm} role` });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Sharing Failed", description: err.message });
    },
  });

  const deleteProjectMut = useMutation({
    mutationFn: (pid: string) => apiClient.deleteProject(pid),
    onSuccess: (_res, pid) => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["aois"] });
      if (activeProjectId === pid) {
        setActiveProjectId("proj_terrasql_demo");
      }
      pushToast({ variant: "info", title: "Project Deleted", description: pid });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Delete Project Failed", description: err.message });
    },
  });

  const saveWorkspaceMut = useMutation({
    mutationFn: () =>
      apiClient.updateProject(activeProjectId, {
        default_aoi_id: activeAoiId,
        workspace_state: {
          activeAoiId,
          basemapId,
          sceneMode,
          layerVisibility,
        },
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      pushToast({ variant: "success", title: "Workspace State Saved", description: activeProjectId });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Save Workspace Failed", description: err.message });
    },
  });

  const saveQueryMut = useMutation({
    mutationFn: () =>
      apiClient.createSavedQuery({
        aoi_id: activeAoiId,
        project_id: activeProjectId,
        title: queryTitle.trim(),
        prompt: lastQueryResponse?.query || "Spatial query",
        generated_sql: lastQueryResponse?.sql || "",
      }),
    onSuccess: () => {
      setQueryTitle("");
      queryClient.invalidateQueries({ queryKey: ["saved-queries"] });
      pushToast({ variant: "success", title: "Saved Query" });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Could Not Save Query", description: err.message });
    },
  });

  const deleteQueryMut = useMutation({
    mutationFn: apiClient.deleteSavedQuery,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["saved-queries"] }),
  });

  const saveAnnMut = useMutation({
    mutationFn: () => {
      if (!drawnGeometry) throw new Error("Draw a rectangle, circle, or polygon on the map first.");
      return apiClient.createAnnotation({
        aoi_id: activeAoiId,
        project_id: activeProjectId,
        title: annTitle.trim(),
        notes: annNotes.trim(),
        geometry: drawnGeometry as unknown as Record<string, unknown>,
      });
    },
    onSuccess: () => {
      setAnnTitle("");
      setAnnNotes("");
      queryClient.invalidateQueries({ queryKey: ["annotations"] });
      pushToast({ variant: "success", title: "Annotation Saved" });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Annotation Failed", description: err.message });
    },
  });

  const deleteAnnMut = useMutation({
    mutationFn: apiClient.deleteAnnotation,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["annotations"] }),
  });

  function restoreWorkspace(ws: Record<string, unknown> | undefined) {
    if (!ws) return;
    if (typeof ws.activeAoiId === "string") setActiveAoiId(ws.activeAoiId);
    if (typeof ws.basemapId === "string") setBasemapId(ws.basemapId as BasemapId);
    if (typeof ws.sceneMode === "string") setSceneMode(ws.sceneMode as SceneMode);
    pushToast({ variant: "info", title: "Workspace State Restored" });
    navigate("/");
  }

  return (
    <div className="h-full w-full overflow-y-auto p-6">
      <div className="mx-auto max-w-6xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4 dark:border-slate-800">
          <div>
            <h1 className="text-lg font-bold text-slate-900 dark:text-slate-100">
              Projects, Collaboration, Saved Queries & Annotations
            </h1>
            <p className="text-xs text-slate-500">
              Manage workspace ownership, persisted map snapshots, viewer/editor sharing, saved spatial queries, and project activity logs.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={!user || saveWorkspaceMut.isPending}
              onClick={() => saveWorkspaceMut.mutate()}
            >
              <Save className="h-3.5 w-3.5" />
              Save Workspace State
            </Button>
            <Badge variant={user ? "emerald" : "amber"}>
              <ShieldCheck className="h-3 w-3" />
              {user ? `Signed in as ${user.username}` : "Public Read Only Session"}
            </Badge>
          </div>
        </div>

        <div className="grid gap-6 lg:grid-cols-3">
          {/* Project List */}
          <div className="space-y-3 lg:col-span-2">
            <div className="text-xs font-semibold text-slate-700 dark:text-slate-300">
              Accessible Workspaces ({projects.length})
            </div>
            {isLoading ? (
              <div className="h-28 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800" />
            ) : (
              projects.map((p) => (
                <div
                  key={p.id}
                  className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold">{p.name}</span>
                      <Badge variant="sky">{p.permission}</Badge>
                      {p.is_public_demo && <Badge variant="emerald">Public Demo</Badge>}
                    </div>
                    <p className="mt-1 text-xs text-slate-500">{p.description}</p>
                    <div className="mt-2 font-mono text-[11px] text-slate-400">
                      ID: {p.id} · AOIs: {p.aoi_count}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    {p.workspace_state && Object.keys(p.workspace_state).length > 0 && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => restoreWorkspace(p.workspace_state)}
                      >
                        Restore State
                      </Button>
                    )}
                    <Button
                      size="sm"
                      variant={p.id === activeProjectId ? "default" : "outline"}
                      onClick={() => setActiveProjectId(p.id)}
                    >
                      {p.id === activeProjectId ? "Active" : "Select"}
                    </Button>
                    {!p.is_public_demo && p.permission === "owner" && (
                      <Button
                        size="sm"
                        variant="outline"
                        aria-label={`Delete project ${p.name}`}
                        className="text-rose-500"
                        disabled={deleteProjectMut.isPending}
                        onClick={() => deleteProjectMut.mutate(p.id)}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>

          {/* Create & Share Forms */}
          <div className="space-y-4">
            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="mb-3 flex items-center gap-2 text-xs font-semibold">
                <FolderPlus className="h-4 w-4 text-emerald-500" />
                Create Private Project
              </div>
              <div className="space-y-2">
                <input
                  type="text"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="Project title..."
                  className="w-full rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
                />
                <input
                  type="text"
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  placeholder="Description..."
                  className="w-full rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
                />
                <Button
                  size="sm"
                  className="w-full"
                  disabled={!user || !newName.trim() || createMutation.isPending}
                  onClick={() => createMutation.mutate()}
                >
                  {user ? "Create Project" : "Sign In to Create"}
                </Button>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="mb-3 flex items-center gap-2 text-xs font-semibold">
                <Share2 className="h-4 w-4 text-sky-500" />
                Share Active Project
              </div>
              <div className="space-y-2">
                <input
                  type="text"
                  value={shareUser}
                  onChange={(e) => setShareUser(e.target.value)}
                  placeholder="Collaborator username..."
                  className="w-full rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
                />
                <select
                  value={sharePerm}
                  onChange={(e) => setSharePerm(e.target.value as "viewer" | "editor")}
                  className="w-full rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
                >
                  <option value="viewer">Viewer (Read & Query)</option>
                  <option value="editor">Editor (Ingest, Detect, Edit)</option>
                </select>
                <Button
                  size="sm"
                  variant="outline"
                  className="w-full"
                  disabled={!user || !shareUser.trim() || shareMutation.isPending}
                  onClick={() => shareMutation.mutate()}
                >
                  Grant Access
                </Button>
              </div>
              {(projectDetailQ.data?.members ?? []).length > 0 && (
                <div className="mt-3 space-y-1 border-t border-slate-200 pt-2.5 text-[11px] dark:border-slate-800">
                  <div className="font-semibold text-slate-500">Project Members</div>
                  {(projectDetailQ.data?.members ?? []).map((m) => (
                    <div key={m.user_id} className="flex items-center justify-between gap-2">
                      <span className="truncate font-medium">
                        {m.username}
                        {m.email ? ` (${m.email})` : ""}
                      </span>
                      <Badge variant="default">{m.permission}</Badge>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Saved Queries & Spatial Annotations */}
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex items-center gap-2 text-xs font-semibold">
              <BookmarkCheck className="h-4 w-4 text-emerald-500" />
              Saved Queries ({activeAoiId})
            </div>
            <div className="mb-3 flex gap-2">
              <input
                type="text"
                value={queryTitle}
                onChange={(e) => setQueryTitle(e.target.value)}
                placeholder="Save latest spatial query as..."
                className="flex-1 rounded border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-950"
              />
              <Button
                size="sm"
                disabled={!user || !queryTitle.trim() || !lastQueryResponse || saveQueryMut.isPending}
                onClick={() => saveQueryMut.mutate()}
              >
                Save
              </Button>
            </div>
            <div className="space-y-1.5 text-xs">
              {(savedQueriesQ.data?.saved_queries ?? []).length === 0 ? (
                <div className="text-slate-500">No saved queries for {activeAoiId} yet.</div>
              ) : (
                (savedQueriesQ.data?.saved_queries ?? []).map((sq) => (
                  <div
                    key={sq.id}
                    className="flex items-start justify-between gap-2 rounded border border-slate-200 p-2 dark:border-slate-800"
                  >
                    <div>
                      <div className="font-semibold">{sq.title}</div>
                      <div className="text-[11px] text-slate-500">{sq.prompt}</div>
                    </div>
                    {user && (
                      <button
                        type="button"
                        onClick={() => deleteQueryMut.mutate(sq.id)}
                        className="text-slate-400 hover:text-rose-500 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex items-center gap-2 text-xs font-semibold">
              <MapPin className="h-4 w-4 text-sky-500" />
              Spatial Annotations ({activeAoiId})
            </div>
            <div className="mb-3 space-y-2">
              <input
                type="text"
                value={annTitle}
                onChange={(e) => setAnnTitle(e.target.value)}
                placeholder="Annotation label (uses map drawn geometry)..."
                className="w-full rounded border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-950"
              />
              <div className="flex gap-2">
                <input
                  type="text"
                  value={annNotes}
                  onChange={(e) => setAnnNotes(e.target.value)}
                  placeholder="Field notes..."
                  className="flex-1 rounded border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-950"
                />
                <Button
                  size="sm"
                  disabled={!user || !annTitle.trim() || !drawnGeometry || saveAnnMut.isPending}
                  onClick={() => saveAnnMut.mutate()}
                >
                  Save Drawn
                </Button>
              </div>
            </div>
            <div className="space-y-1.5 text-xs">
              {(annotationsQ.data?.annotations ?? []).length === 0 ? (
                <div className="text-slate-500">
                  Draw a shape on the Globe and save an annotation for {activeAoiId}.
                </div>
              ) : (
                (annotationsQ.data?.annotations ?? []).map((ann) => (
                  <div
                    key={ann.id}
                    className="flex items-start justify-between gap-2 rounded border border-slate-200 p-2 dark:border-slate-800"
                  >
                    <div>
                      <div className="font-semibold">{ann.title}</div>
                      {ann.notes && <div className="text-[11px] text-slate-500">{ann.notes}</div>}
                    </div>
                    {user && (
                      <button
                        type="button"
                        onClick={() => deleteAnnMut.mutate(ann.id)}
                        className="text-slate-400 hover:text-rose-500 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        </div>

        {/* Audit Activity Log */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-3 text-xs font-semibold">
            Recent Security & Workspace Activity ({activeProjectId})
          </div>
          {activityQuery.data?.activity.length ? (
            <div className="space-y-1.5 font-mono text-[11px]">
              {activityQuery.data.activity.slice(0, 10).map((ev) => (
                <div
                  key={ev.id}
                  className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 py-1 dark:border-slate-800"
                >
                  <span className="text-emerald-500">{ev.action}</span>
                  <span className="flex-1 truncate text-slate-600 dark:text-slate-300">
                    {ev.detail || ev.status}
                  </span>
                  <span className="text-slate-400">{ev.created_at ?? ""}</span>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-xs text-slate-500">
              No recorded workspace events yet for this project.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
