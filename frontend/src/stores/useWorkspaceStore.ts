import { create } from "zustand";
import { persist } from "zustand/middleware";
import type {
  BasemapId,
  BottomDrawerTab,
  GeoJSONGeometry,
  LeftSidebarTab,
  MapToolMode,
  PickedFeatureInfo,
  PipelineResponse,
  SceneMode,
  ToastNotification,
} from "@/types/api";

export interface LayerVisibilityState {
  aoiBoundary: boolean;
  osmWaterways: boolean;
  osmRoads: boolean;
  osmBuildings: boolean;
  vlmFeatures: boolean;
  queryResults: boolean;
  rasterTiles: boolean;
}

interface WorkspaceState {
  theme: "dark" | "light";
  activeProjectId: string;
  activeAoiId: string;
  sceneMode: SceneMode;
  basemapId: BasemapId;
  terrainEnabled: boolean;
  verticalExaggeration: number;
  buildingExtrusion3D: boolean;
  photorealisticTilesEnabled: boolean;
  cesiumIonTokenOverride: string;
  mapToolMode: MapToolMode;
  pickedFeature: PickedFeatureInfo | null;
  drawnGeometry: GeoJSONGeometry | null;
  flyToTarget: {
    lon: number;
    lat: number;
    height?: number;
    headingDeg?: number;
    pitchDeg?: number;
    ts: number;
  } | null;
  layerOpacities: Record<string, number>;
  layerColors: Record<string, string>;
  leftSidebarOpen: boolean;
  leftSidebarWidth: number;
  activeLeftTab: LeftSidebarTab;
  rightRailOpen: boolean;
  rightRailWidth: number;
  bottomDrawerOpen: boolean;
  bottomDrawerHeight: number;
  activeBottomTab: BottomDrawerTab;
  commandPaletteOpen: boolean;
  layerVisibility: LayerVisibilityState;
  lastQueryResponse: PipelineResponse | null;
  lastMapSnapshot: string | null;
  selectedFeatureIds: string[];
  toasts: ToastNotification[];

  setTheme: (theme: "dark" | "light") => void;
  toggleTheme: () => void;
  setActiveProjectId: (id: string) => void;
  setActiveAoiId: (id: string) => void;
  setSceneMode: (mode: SceneMode) => void;
  setBasemapId: (id: BasemapId) => void;
  setTerrainEnabled: (enabled: boolean) => void;
  setVerticalExaggeration: (val: number) => void;
  setBuildingExtrusion3D: (enabled: boolean) => void;
  setPhotorealisticTilesEnabled: (enabled: boolean) => void;
  setCesiumIonTokenOverride: (token: string) => void;
  setMapToolMode: (mode: MapToolMode) => void;
  setPickedFeature: (feat: PickedFeatureInfo | null) => void;
  setDrawnGeometry: (geom: GeoJSONGeometry | null) => void;
  triggerFlyTo: (target: {
    lon: number;
    lat: number;
    height?: number;
    headingDeg?: number;
    pitchDeg?: number;
  }) => void;
  setLayerOpacity: (key: string, opacity: number) => void;
  setLayerColor: (key: string, color: string) => void;
  setLeftSidebarOpen: (open: boolean) => void;
  setLeftSidebarWidth: (width: number) => void;
  setActiveLeftTab: (tab: LeftSidebarTab) => void;
  setRightRailOpen: (open: boolean) => void;
  setRightRailWidth: (width: number) => void;
  setBottomDrawerOpen: (open: boolean) => void;
  setBottomDrawerHeight: (height: number) => void;
  setActiveBottomTab: (tab: BottomDrawerTab) => void;
  setCommandPaletteOpen: (open: boolean) => void;
  toggleLayerVisibility: (key: keyof LayerVisibilityState) => void;
  setLastQueryResponse: (resp: PipelineResponse | null) => void;
  setLastMapSnapshot: (dataUrl: string | null) => void;
  setSelectedFeatureIds: (ids: string[]) => void;
  pushToast: (toast: Omit<ToastNotification, "id">) => void;
  dismissToast: (id: string) => void;
}

export const useWorkspaceStore = create<WorkspaceState>()(
  persist(
    (set) => ({
      theme: "dark",
      activeProjectId: "proj_terrasql_demo",
      activeAoiId: "houston_tanks",
      sceneMode: "3D",
      basemapId: "esri_satellite",
      terrainEnabled: false,
      verticalExaggeration: 1.0,
      buildingExtrusion3D: false,
      photorealisticTilesEnabled: false,
      cesiumIonTokenOverride: "",
      mapToolMode: "pan",
      pickedFeature: null,
      drawnGeometry: null,
      flyToTarget: null,
      layerOpacities: {
        aoiBoundary: 0.9,
        osmWaterways: 0.85,
        osmRoads: 0.8,
        osmBuildings: 0.75,
        vlmFeatures: 0.85,
        queryResults: 0.95,
      },
      layerColors: {
        aoiBoundary: "#f59e0b",
        osmWaterways: "#0ea5e9",
        osmRoads: "#94a3b8",
        osmBuildings: "#6366f1",
        vlmFeatures: "#10b981",
        queryResults: "#f43f5e",
      },
      leftSidebarOpen: true,
      leftSidebarWidth: 300,
      activeLeftTab: "explorer",
      rightRailOpen: true,
      rightRailWidth: 360,
      bottomDrawerOpen: false,
      bottomDrawerHeight: 260,
      activeBottomTab: "attributes",
      commandPaletteOpen: false,
      layerVisibility: {
        aoiBoundary: true,
        osmWaterways: true,
        osmRoads: false,
        osmBuildings: false,
        vlmFeatures: true,
        queryResults: true,
        rasterTiles: false,
      },
      lastQueryResponse: null,
      lastMapSnapshot: null,
      selectedFeatureIds: [],
      toasts: [],

      setTheme: (theme) => set({ theme }),
      toggleTheme: () =>
        set((state) => ({ theme: state.theme === "dark" ? "light" : "dark" })),
      setActiveProjectId: (activeProjectId) => set({ activeProjectId }),
      setActiveAoiId: (activeAoiId) => set((state) => state.activeAoiId === activeAoiId ? state : {
        activeAoiId,
        pickedFeature: null,
        lastQueryResponse: null,
        selectedFeatureIds: [],
      }),
      setSceneMode: (sceneMode) => set({ sceneMode }),
      setBasemapId: (basemapId) => set({ basemapId }),
      setTerrainEnabled: (terrainEnabled) => set({ terrainEnabled }),
      setVerticalExaggeration: (verticalExaggeration) =>
        set({ verticalExaggeration: Math.max(1.0, Math.min(5.0, verticalExaggeration)) }),
      setBuildingExtrusion3D: (buildingExtrusion3D) => set({ buildingExtrusion3D }),
      setPhotorealisticTilesEnabled: (photorealisticTilesEnabled) =>
        set({ photorealisticTilesEnabled }),
      setCesiumIonTokenOverride: (cesiumIonTokenOverride) =>
        set({ cesiumIonTokenOverride }),
      setMapToolMode: (mapToolMode) => set({ mapToolMode }),
      setPickedFeature: (pickedFeature) => set({ pickedFeature }),
      setDrawnGeometry: (drawnGeometry) => set({ drawnGeometry }),
      triggerFlyTo: (target) => set({ flyToTarget: { ...target, ts: Date.now() } }),
      setLayerOpacity: (key, opacity) =>
        set((state) => ({
          layerOpacities: { ...state.layerOpacities, [key]: opacity },
        })),
      setLayerColor: (key, color) =>
        set((state) => ({
          layerColors: { ...state.layerColors, [key]: color },
        })),
      setLeftSidebarOpen: (leftSidebarOpen) => set({ leftSidebarOpen }),
      setLeftSidebarWidth: (leftSidebarWidth) =>
        set({ leftSidebarWidth: Math.max(240, Math.min(480, leftSidebarWidth)) }),
      setActiveLeftTab: (activeLeftTab) =>
        set({ activeLeftTab, leftSidebarOpen: true }),
      setRightRailOpen: (rightRailOpen) => set({ rightRailOpen }),
      setRightRailWidth: (rightRailWidth) =>
        set({ rightRailWidth: Math.max(300, Math.min(520, rightRailWidth)) }),
      setBottomDrawerOpen: (bottomDrawerOpen) => set({ bottomDrawerOpen }),
      setBottomDrawerHeight: (bottomDrawerHeight) =>
        set({ bottomDrawerHeight: Math.max(180, Math.min(480, bottomDrawerHeight)) }),
      setActiveBottomTab: (activeBottomTab) =>
        set({ activeBottomTab, bottomDrawerOpen: true }),
      setCommandPaletteOpen: (commandPaletteOpen) => set({ commandPaletteOpen }),
      toggleLayerVisibility: (key) =>
        set((state) => ({
          layerVisibility: {
            ...state.layerVisibility,
            [key]: !state.layerVisibility[key],
          },
        })),
      setLastQueryResponse: (lastQueryResponse) => set({ lastQueryResponse }),
      setLastMapSnapshot: (lastMapSnapshot) => set({ lastMapSnapshot }),
      setSelectedFeatureIds: (selectedFeatureIds) => set({ selectedFeatureIds }),
      pushToast: (toast) =>
        set((state) => ({
          toasts: [
            ...state.toasts.slice(-4),
            {
              ...toast,
              id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            },
          ],
        })),
      dismissToast: (id) =>
        set((state) => ({
          toasts: state.toasts.filter((t) => t.id !== id),
        })),
    }),
    {
      name: "terrasql-workspace-prefs",
      partialize: (state) => ({
        theme: state.theme,
        activeProjectId: state.activeProjectId,
        activeAoiId: state.activeAoiId,
        sceneMode: state.sceneMode,
        basemapId: state.basemapId,
        terrainEnabled: state.terrainEnabled,
        verticalExaggeration: state.verticalExaggeration,
        buildingExtrusion3D: state.buildingExtrusion3D,
        cesiumIonTokenOverride: state.cesiumIonTokenOverride,
        leftSidebarOpen: state.leftSidebarOpen,
        leftSidebarWidth: state.leftSidebarWidth,
        rightRailOpen: state.rightRailOpen,
        rightRailWidth: state.rightRailWidth,
        bottomDrawerHeight: state.bottomDrawerHeight,
        layerVisibility: state.layerVisibility,
        layerOpacities: state.layerOpacities,
        layerColors: state.layerColors,
      }),
    },
  ),
);
