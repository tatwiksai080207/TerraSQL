import { render, screen, fireEvent } from "@testing-library/react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { RightAssistantRail } from "@/components/layout/RightAssistantRail";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

vi.mock("@/services/apiClient", () => ({
  apiClient: {
    getHealth: vi.fn().mockResolvedValue({
      status: "healthy",
      version: "2.0.0",
      database: { admin_connected: true, readonly_connected: true, postgis_version: "3.4" },
      redis: { connected: true },
      gpu_lock: { locked: false, holder: null },
      gpu: { cuda_available: true, device_name: "NVIDIA GeForce RTX 3050", total_vram_mb: 4096 },
      grass_gis: { available: true, executable: "grass85.bat" },
      worker_mode: "embedded",
    }),
    listAois: vi.fn().mockResolvedValue([
      {
        aoi_id: "houston_tanks",
        name: "Houston Ship Channel Industrial Storage Tanks",
        utm_epsg: 32615,
        gsd_meters: 0.6,
        status: "ready",
        bounds_geojson: null,
        counts: { waterways: 11, roads: 94, buildings: 194, vlm_features: 83 },
      },
    ]),
    listProjects: vi.fn().mockResolvedValue({
      projects: [
        {
          id: "proj_terrasql_demo",
          name: "TerraSQL Public GeoAI Workspace",
          description: "Demo",
          owner_id: null,
          is_public_demo: true,
          default_aoi_id: "houston_tanks",
          workspace_state: {},
          permission: "viewer",
          aoi_count: 2,
          created_at: null,
          updated_at: null,
        },
      ],
    }),
    listConversations: vi.fn().mockResolvedValue({ conversations: [] }),
    executeSpatialQuery: vi.fn().mockResolvedValue({
      query: "Count tanks",
      aoi_id: "houston_tanks",
      plan: {
        raw_query: "Count tanks",
        aoi_id: "houston_tanks",
        known_osm_layers: [],
        unmapped_vlm_targets: ["storage tank"],
        spatial_operations: [],
        requires_vlm: false,
        zero_detection_targets: [],
        reasoning: "test",
      },
      sql: "SELECT COUNT(*) AS cnt FROM vlm_extracted_features WHERE aoi_id = 'houston_tanks'",
      row_count: 1,
      columns: ["cnt"],
      rows: [{ cnt: 83 }],
      scalar_result: 83,
      warnings: [],
      execution_time_ms: 42.5,
      total_latency_ms: 42.5,
      llm_latency_ms: 30,
      postgis_latency_ms: 12.5,
      geojson: { type: "FeatureCollection", features: [] },
      association_rules: [],
    }),
  },
}));

describe("TerraSQL 2.0 React Foundation", () => {
  beforeEach(() => {
    useWorkspaceStore.setState({
      theme: "dark",
      activeAoiId: "houston_tanks",
      lastQueryResponse: null,
    });
  });

  it("renders TopBar, toggles dark/light theme, and opens CommandPalette on Ctrl+K", async () => {
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AppShell>
            <RightAssistantRail />
          </AppShell>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(screen.getByText("TerraSQL")).toBeInTheDocument();
    expect(screen.getByText("Terra AI Spatial Console")).toBeInTheDocument();

    const themeBtn = screen.getByLabelText(/Switch to light mode/i);
    fireEvent.click(themeBtn);
    expect(useWorkspaceStore.getState().theme).toBe("light");

    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(await screen.findByRole("dialog", { name: /TerraSQL Command Palette/i })).toBeInTheDocument();
  });

  it("submits spatial query and displays computed scalar result", async () => {
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AppShell>
            <RightAssistantRail />
          </AppShell>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: /Quick SQL/i }));
    const runBtn = await screen.findByRole("button", { name: /Run Spatial SQL/i });
    fireEvent.click(runBtn);

    expect(await screen.findByText("83")).toBeInTheDocument();
    expect(screen.getByText(/SELECT COUNT/i)).toBeInTheDocument();
  });
});
