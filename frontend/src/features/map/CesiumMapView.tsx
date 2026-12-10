import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Bookmark,
  Box,
  Building2,
  Circle,
  Compass,
  Expand,
  Hexagon,
  Layers,
  MapPin,
  Maximize2,
  Mountain,
  MousePointer2,
  PencilRuler,
  Plus,
  Ruler,
  Square,
  Trash2,
  X,
} from "lucide-react";
import {
  Cartesian2,
  Cartesian3,
  Cartographic,
  Cesium3DTileset,
  Color,
  EllipsoidTerrainProvider,
  GeoJsonDataSource,
  HeightReference,
  ImageryLayer,
  Ion,
  JulianDate,
  Math as CesiumMath,
  PolygonHierarchy,
  Rectangle,
  Resource,
  SceneMode as CesiumSceneMode,
  ScreenSpaceEventHandler,
  ScreenSpaceEventType,
  UrlTemplateImageryProvider,
  Viewer,
  createGooglePhotorealistic3DTileset,
  createWorldTerrainAsync,
  sampleTerrainMostDetailed,
} from "cesium";
import "cesium/Build/Cesium/Widgets/widgets.css";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { BASEMAP_OPTIONS } from "@/features/map/basemaps";
import {
  ElevationProfileModal,
  type ElevationSample,
} from "@/features/map/ElevationProfileModal";
import { FeatureInspectorPopup } from "@/features/map/FeatureInspectorPopup";
import {
  circleToGeoJSON,
  computePolygonAreaSqm,
  computePolygonPerimeterMeters,
  computePolylineDistanceMeters,
  formatArea,
  formatDistance,
  polygonToGeoJSON,
  rectangleToGeoJSON,
  type LonLatPoint,
} from "@/features/map/geometryTools";
import { MapViewportPreview } from "@/features/map/MapViewportPreview";
import {
  useAoiStatusQuery,
  useAoisQuery,
  useBookmarksQuery,
  useLayersQuery,
  useSystemConfigQuery,
} from "@/hooks/useTerraData";
import { apiClient } from "@/services/apiClient";
import { useAuthStore } from "@/stores/useAuthStore";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { BasemapId, GeoJSONFeatureCollection, MapToolMode } from "@/types/api";
import { cn } from "@/utils/cn";

function extractBboxFromGeometry(geom: { type: string; coordinates: unknown } | null): [number, number, number, number] | null {
  if (!geom || !geom.coordinates) return null;
  let coords: number[][] = [];
  if (geom.type === "Polygon") {
    coords = ((geom.coordinates as number[][][])[0] ?? []);
  } else if (geom.type === "MultiPolygon") {
    coords = (((geom.coordinates as number[][][][])[0] ?? [])[0] ?? []);
  }
  if (coords.length === 0) return null;
  const lons = coords.map((c) => c[0]);
  const lats = coords.map((c) => c[1]);
  return [Math.min(...lons), Math.min(...lats), Math.max(...lons), Math.max(...lats)];
}

export function CesiumMapView() {
  const token = useAuthStore((s) => s.token);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const viewerContainerRef = useRef<HTMLDivElement | null>(null);
  const viewerRef = useRef<Viewer | null>(null);
  const dataSourcesRef = useRef<Map<string, GeoJsonDataSource>>(new Map());
  const rasterOverlayRef = useRef<ImageryLayer | null>(null);
  const photorealisticRef = useRef<Cesium3DTileset | null>(null);
  const drawPtsRef = useRef<LonLatPoint[]>([]);

  const [webglFallback, setWebglFallback] = useState<string | null>(null);
  const [cursorCoords, setCursorCoords] = useState<{
    lon: number;
    lat: number;
    elevM: number;
    camAltM: number;
    headingDeg: number;
    scaleLabel: string;
  }>({
    lon: -95.1,
    lat: 29.72,
    elevM: 0,
    camAltM: 3500,
    headingDeg: 0,
    scaleLabel: "500 m",
  });
  const [measurePoints, setMeasurePoints] = useState<LonLatPoint[]>([]);
  const [elevationSamples, setElevationSamples] = useState<ElevationSample[]>([]);
  const [elevationDemBacked, setElevationDemBacked] = useState(false);
  const [bookmarksOpen, setBookmarksOpen] = useState(false);
  const [newBookmarkName, setNewBookmarkName] = useState("");
  const [drawnAoiId, setDrawnAoiId] = useState("");
  const [drawnAoiName, setDrawnAoiName] = useState("");

  const queryClient = useQueryClient();
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const setActiveAoiId = useWorkspaceStore((s) => s.setActiveAoiId);
  const activeProjectId = useWorkspaceStore((s) => s.activeProjectId);
  const sceneMode = useWorkspaceStore((s) => s.sceneMode);
  const basemapId = useWorkspaceStore((s) => s.basemapId);
  const setBasemapId = useWorkspaceStore((s) => s.setBasemapId);
  const terrainEnabled = useWorkspaceStore((s) => s.terrainEnabled);
  const setTerrainEnabled = useWorkspaceStore((s) => s.setTerrainEnabled);
  const verticalExaggeration = useWorkspaceStore((s) => s.verticalExaggeration);
  const setVerticalExaggeration = useWorkspaceStore((s) => s.setVerticalExaggeration);
  const buildingExtrusion3D = useWorkspaceStore((s) => s.buildingExtrusion3D);
  const setBuildingExtrusion3D = useWorkspaceStore((s) => s.setBuildingExtrusion3D);
  const photorealisticTilesEnabled = useWorkspaceStore((s) => s.photorealisticTilesEnabled);
  const setPhotorealisticTilesEnabled = useWorkspaceStore((s) => s.setPhotorealisticTilesEnabled);
  const cesiumIonTokenOverride = useWorkspaceStore((s) => s.cesiumIonTokenOverride);
  const mapToolMode = useWorkspaceStore((s) => s.mapToolMode);
  const setMapToolMode = useWorkspaceStore((s) => s.setMapToolMode);
  const setPickedFeature = useWorkspaceStore((s) => s.setPickedFeature);
  const drawnGeometry = useWorkspaceStore((s) => s.drawnGeometry);
  const setDrawnGeometry = useWorkspaceStore((s) => s.setDrawnGeometry);
  const flyToTarget = useWorkspaceStore((s) => s.flyToTarget);
  const triggerFlyTo = useWorkspaceStore((s) => s.triggerFlyTo);
  const layerVisibility = useWorkspaceStore((s) => s.layerVisibility);
  const layerOpacities = useWorkspaceStore((s) => s.layerOpacities);
  const layerColors = useWorkspaceStore((s) => s.layerColors);
  const lastQueryResponse = useWorkspaceStore((s) => s.lastQueryResponse);
  const setLastMapSnapshot = useWorkspaceStore((s) => s.setLastMapSnapshot);
  const selectedFeatureIds = useWorkspaceStore((s) => s.selectedFeatureIds);
  const pushToast = useWorkspaceStore((s) => s.pushToast);

  const { data: aois = [] } = useAoisQuery();
  const { data: sysConfig } = useSystemConfigQuery();
  const { data: bookmarksData } = useBookmarksQuery(activeAoiId);
  const { data: layersData } = useLayersQuery(activeAoiId);
  const { data: aoiStatus } = useAoiStatusQuery(activeAoiId);
  const activeAoi = aois.find((a) => a.aoi_id === activeAoiId) ?? aois[0];
  const bookmarks = bookmarksData?.bookmarks ?? [];
  const ionToken = import.meta.env.VITE_CESIUM_ION_TOKEN as string | undefined;
  const effectiveIonToken = (cesiumIonTokenOverride.trim() || ionToken || "").trim();

  const createBookmarkMut = useMutation({
    mutationFn: apiClient.createBookmark,
    onSuccess: () => {
      setNewBookmarkName("");
      queryClient.invalidateQueries({ queryKey: ["bookmarks"] });
      pushToast({ variant: "success", title: "Bookmark Saved" });
    },
    onError: (err: Error) => {
      pushToast({ variant: "error", title: "Bookmark Failed", description: err.message });
    },
  });

  const deleteBookmarkMut = useMutation({
    mutationFn: apiClient.deleteBookmark,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["bookmarks"] });
    },
  });

  const registerDrawnAoiMut = useMutation({
    mutationFn: apiClient.createGlobalAoi,
    onSuccess: (res, vars) => {
      setDrawnGeometry(null);
      setDrawnAoiId("");
      setDrawnAoiName("");
      setMapToolMode("pan");
      drawPtsRef.current = [];
      setMeasurePoints([]);
      queryClient.invalidateQueries({ queryKey: ["aois"] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      setActiveAoiId(vars.aoi_id);
      pushToast({
        variant: "info",
        title: "Drawn AOI Ingestion Queued",
        description: `${vars.aoi_id} · EPSG:${res.utm_epsg} (${res.area_sqkm.toFixed(2)} km²) · job ${res.job.id}`,
      });
    },
    onError: (err: Error) => {
      pushToast({
        variant: "error",
        title: "AOI Registration Failed",
        description: err.message,
      });
    },
  });

  // 1. Initialize Cesium Viewer cleanly once
  useEffect(() => {
    const targetEl = viewerContainerRef.current;
    if (!targetEl || viewerRef.current) return;

    if (effectiveIonToken) {
      Ion.defaultAccessToken = effectiveIonToken;
    }

    try {
      const viewer = new Viewer(targetEl, {
        animation: false,
        timeline: false,
        baseLayerPicker: false,
        geocoder: false,
        homeButton: false,
        sceneModePicker: false,
        navigationHelpButton: false,
        fullscreenButton: false,
        infoBox: false,
        selectionIndicator: false,
        baseLayer: false,
        terrainProvider: new EllipsoidTerrainProvider(),
        contextOptions: {
          webgl: {
            preserveDrawingBuffer: true,
          },
        },
      });

      const initialProvider = BASEMAP_OPTIONS[basemapId].createProvider();
      viewer.imageryLayers.addImageryProvider(initialProvider);
      viewer.scene.globe.enableLighting = false;
      viewer.scene.verticalExaggeration = verticalExaggeration;

      viewerRef.current = viewer;
      (window as unknown as { __terrasqlCaptureMap?: () => string | null }).__terrasqlCaptureMap =
        () => {
          if (viewer.isDestroyed()) return null;
          viewer.render();
          return viewer.scene.canvas.toDataURL("image/png");
        };

      // Cursor tracking, camera altitude, heading & interactive click tools
      const updateCameraHud = () => {
        if (viewer.isDestroyed()) return;
        const camCarto = viewer.camera.positionCartographic;
        const altM =
          camCarto && Number.isFinite(camCarto.height) ? Math.max(0, camCarto.height) : 1000;
        const headingRad = viewer.camera.heading;
        const headingDeg =
          typeof headingRad === "number" && Number.isFinite(headingRad)
            ? CesiumMath.toDegrees(headingRad)
            : 0;
        const approxSpanM = Math.max(20, Math.round(altM * 0.18));
        const scaleLabel =
          approxSpanM >= 1000
            ? `${(approxSpanM / 1000).toFixed(1)} km`
            : `${approxSpanM} m`;
        const lon =
          camCarto && Number.isFinite(camCarto.longitude)
            ? CesiumMath.toDegrees(camCarto.longitude)
            : undefined;
        const lat =
          camCarto && Number.isFinite(camCarto.latitude)
            ? CesiumMath.toDegrees(camCarto.latitude)
            : undefined;

        setCursorCoords((prev) => ({
          ...prev,
          lon: lon ?? prev.lon,
          lat: lat ?? prev.lat,
          camAltM: altM,
          headingDeg,
          scaleLabel,
        }));
      };

      const removeMoveEnd = viewer.camera.moveEnd.addEventListener(updateCameraHud);

      const handler = new ScreenSpaceEventHandler(viewer.scene.canvas);
      handler.setInputAction((movement: { endPosition: Cartesian2 }) => {
        const camCarto = viewer.camera.positionCartographic;
        const altM =
          camCarto && Number.isFinite(camCarto.height) ? Math.max(0, camCarto.height) : 1000;
        const headingRad = viewer.camera.heading;
        const headingDeg =
          typeof headingRad === "number" && Number.isFinite(headingRad)
            ? CesiumMath.toDegrees(headingRad)
            : 0;
        const approxSpanM = Math.max(20, Math.round(altM * 0.18));
        const scaleLabel =
          approxSpanM >= 1000
            ? `${(approxSpanM / 1000).toFixed(1)} km`
            : `${approxSpanM} m`;

        const pickedEllipsoid = viewer.camera.pickEllipsoid(
          movement.endPosition,
          viewer.scene.globe.ellipsoid,
        );
        const carto = pickedEllipsoid ? Cartographic.fromCartesian(pickedEllipsoid) : undefined;
        if (carto && Number.isFinite(carto.longitude) && Number.isFinite(carto.latitude)) {
          const elev = viewer.scene.globe.getHeight(carto);
          setCursorCoords({
            lon: CesiumMath.toDegrees(carto.longitude),
            lat: CesiumMath.toDegrees(carto.latitude),
            elevM: typeof elev === "number" && Number.isFinite(elev) ? elev : 0,
            camAltM: altM,
            headingDeg,
            scaleLabel,
          });
        } else {
          setCursorCoords((prev) => ({
            ...prev,
            camAltM: altM,
            headingDeg,
            scaleLabel,
          }));
        }
      }, ScreenSpaceEventType.MOUSE_MOVE);

      return () => {
        try {
          if (!viewer.isDestroyed()) {
            viewer.render();
            setLastMapSnapshot(viewer.scene.canvas.toDataURL("image/png"));
          }
        } catch {
          // Canvas capture unavailable on teardown
        }
        delete (window as unknown as { __terrasqlCaptureMap?: () => string | null })
          .__terrasqlCaptureMap;
        removeMoveEnd();
        handler.destroy();
        dataSourcesRef.current.clear();
        if (!viewer.isDestroyed()) {
          viewer.destroy();
        }
        viewerRef.current = null;
      };
    } catch (err) {
      setWebglFallback(
        err instanceof Error ? err.message : "WebGL context unavailable in this browser.",
      );
    }
  }, []);

  // 2. Wire interactive LEFT_CLICK & RIGHT_CLICK tools cleanly per mapToolMode
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;

    const handler = new ScreenSpaceEventHandler(viewer.scene.canvas);

    handler.setInputAction((click: { position: Cartesian2 }) => {
      const mode = useWorkspaceStore.getState().mapToolMode;

      if (mode === "pan") {
        const picked = viewer.scene.pick(click.position);
        const ent = picked?.id;
        if (ent && ent.properties) {
          const bag = ent.properties.getValue(JulianDate.now()) as Record<string, unknown>;
          setPickedFeature({
            id: String(ent.id ?? ""),
            layer: String(bag?.layer ?? "feature"),
            properties: bag ?? {},
          });
        } else {
          setPickedFeature(null);
        }
        return;
      }

      const cartesian = viewer.camera.pickEllipsoid(
        click.position,
        viewer.scene.globe.ellipsoid,
      );
      if (!cartesian) return;
      const carto = Cartographic.fromCartesian(cartesian);
      const pt: LonLatPoint = {
        lon: CesiumMath.toDegrees(carto.longitude),
        lat: CesiumMath.toDegrees(carto.latitude),
        heightM: viewer.scene.globe.getHeight(carto) ?? 0,
      };

      const nextPts = [...drawPtsRef.current, pt];
      drawPtsRef.current = nextPts;
      setMeasurePoints(nextPts);

      // Immediate 2-click completion for Rectangle, Circle, or Elevation Profile
      if (mode === "draw_rectangle" && nextPts.length === 2) {
        const geom = rectangleToGeoJSON(nextPts[0], nextPts[1]);
        setDrawnGeometry(geom);
      } else if (mode === "draw_circle" && nextPts.length === 2) {
        const geom = circleToGeoJSON(nextPts[0], nextPts[1]);
        setDrawnGeometry(geom);
      } else if (mode === "elevation_profile" && nextPts.length === 2) {
        void runElevationSampling(viewer, nextPts[0], nextPts[1]);
      }
    }, ScreenSpaceEventType.LEFT_CLICK);

    handler.setInputAction(() => {
      const mode = useWorkspaceStore.getState().mapToolMode;
      if (mode === "draw_polygon" && drawPtsRef.current.length >= 3) {
        setDrawnGeometry(polygonToGeoJSON(drawPtsRef.current));
      }
    }, ScreenSpaceEventType.RIGHT_CLICK);

    return () => {
      handler.destroy();
    };
  }, [mapToolMode, setDrawnGeometry, setPickedFeature]);

  // 3. Render active drawing / measurement scratch entities in Cesium
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;

    viewer.entities.removeAll();
    if (measurePoints.length === 0) return;

    const positions = measurePoints.map((p) => Cartesian3.fromDegrees(p.lon, p.lat));
    for (const p of measurePoints) {
      viewer.entities.add({
        position: Cartesian3.fromDegrees(p.lon, p.lat),
        point: {
          pixelSize: 8,
          color: Color.fromCssColorString("#10b981"),
          outlineColor: Color.WHITE,
          outlineWidth: 2,
          heightReference: HeightReference.CLAMP_TO_GROUND,
        },
      });
    }

    if (positions.length >= 2) {
      viewer.entities.add({
        polyline: {
          positions,
          width: 3,
          material: Color.fromCssColorString("#38bdf8"),
          clampToGround: true,
        },
      });
    }

    if (
      (mapToolMode === "measure_area" || mapToolMode === "draw_polygon") &&
      positions.length >= 3
    ) {
      viewer.entities.add({
        polygon: {
          hierarchy: new PolygonHierarchy(positions),
          material: Color.fromCssColorString("#10b981").withAlpha(0.25),
          outline: true,
          outlineColor: Color.fromCssColorString("#10b981"),
        },
      });
    }
  }, [measurePoints, mapToolMode]);

  // 4. Switch Basemap & Optional Local GeoTIFF Raster Tile Overlay cleanly
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    viewer.imageryLayers.removeAll(true);
    rasterOverlayRef.current = null;
    const provider = BASEMAP_OPTIONS[basemapId].createProvider();
    viewer.imageryLayers.addImageryProvider(provider);

    if (layerVisibility.rasterTiles && aoiStatus?.imagery_id) {
      const bbox = activeAoi?.bounds_geojson
        ? extractBboxFromGeometry(activeAoi.bounds_geojson)
        : null;
      const tileProvider = new UrlTemplateImageryProvider({
        url: new Resource({
          url: apiClient.getRasterTileUrlTemplate(aoiStatus.imagery_id),
          headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        }),
        minimumLevel: 12,
        maximumLevel: 20,
        rectangle: bbox ? Rectangle.fromDegrees(bbox[0], bbox[1], bbox[2], bbox[3]) : undefined,
      });
      rasterOverlayRef.current = viewer.imageryLayers.addImageryProvider(tileProvider);
    }
  }, [basemapId, layerVisibility.rasterTiles, aoiStatus?.imagery_id, activeAoi?.bounds_geojson, token]);

  // 5. Switch 2D / 2.5D / 3D SceneMode preserving active AOI / camera extent & Vertical Exaggeration
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    const targetMode =
      sceneMode === "2D"
        ? CesiumSceneMode.SCENE2D
        : sceneMode === "2.5D"
          ? CesiumSceneMode.COLUMBUS_VIEW
          : CesiumSceneMode.SCENE3D;
    if (viewer.scene.mode === targetMode) return;

    const cam = viewer.camera.positionCartographic;
    const bbox = activeAoi?.bounds_geojson ? extractBboxFromGeometry(activeAoi.bounds_geojson) : null;
    const hasLocalCam = cam && Number.isFinite(cam.height) && cam.height > 80 && cam.height < 500000;
    const savedLon = hasLocalCam
      ? CesiumMath.toDegrees(cam.longitude)
      : bbox
        ? (bbox[0] + bbox[2]) / 2
        : cursorCoords.lon;
    const savedLat = hasLocalCam
      ? CesiumMath.toDegrees(cam.latitude)
      : bbox
        ? (bbox[1] + bbox[3]) / 2
        : cursorCoords.lat;
    const savedAlt = hasLocalCam ? cam.height : 3200;

    const removeMorph = viewer.scene.morphComplete.addEventListener(() => {
      removeMorph();
      if (viewer.isDestroyed()) return;
      if (bbox) {
        viewer.camera.setView({ destination: Rectangle.fromDegrees(bbox[0], bbox[1], bbox[2], bbox[3]) });
      } else {
        viewer.camera.setView({ destination: Cartesian3.fromDegrees(savedLon, savedLat, savedAlt) });
      }
    });

    if (sceneMode === "2D") viewer.scene.morphTo2D(0.35);
    else if (sceneMode === "2.5D") viewer.scene.morphToColumbusView(0.35);
    else viewer.scene.morphTo3D(0.35);
  }, [sceneMode]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    viewer.scene.verticalExaggeration = verticalExaggeration;
  }, [verticalExaggeration]);

  // 6. Toggle Terrain Provider (Cesium World Terrain if Ion token configured; Ellipsoid fallback otherwise)
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    let cancelled = false;

    async function applyTerrain() {
      if (!viewer || viewer.isDestroyed()) return;
      if (effectiveIonToken) {
        Ion.defaultAccessToken = effectiveIonToken;
      }
      if (terrainEnabled && effectiveIonToken) {
        try {
          const tp = await createWorldTerrainAsync();
          if (!cancelled && !viewer.isDestroyed()) {
            viewer.terrainProvider = tp;
          }
          return;
        } catch (err) {
          if (!cancelled) {
            pushToast({
              variant: "warning",
              title: "World Terrain Unavailable",
              description:
                err instanceof Error
                  ? `${err.message} (keeping Ellipsoid baseline)`
                  : "Cesium Ion terrain rejected; keeping Ellipsoid baseline.",
            });
          }
        }
      } else if (terrainEnabled && !effectiveIonToken) {
        pushToast({
          variant: "warning",
          title: "Cesium Ion Token Required for 3D DEM",
          description:
            "Configure VITE_CESIUM_ION_TOKEN in .env or Settings to load Cesium World Terrain; showing honest Ellipsoid baseline.",
        });
      }
      if (!cancelled && !viewer.isDestroyed()) {
        viewer.terrainProvider = new EllipsoidTerrainProvider();
      }
    }
    void applyTerrain();
    return () => {
      cancelled = true;
    };
  }, [terrainEnabled, effectiveIonToken, pushToast]);

  // 6b. Toggle Photorealistic 3D Tiles via Cesium Ion asset 2275207 (only with real token)
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    let cancelled = false;

    async function syncPhotorealisticTiles() {
      if (!viewer || viewer.isDestroyed()) return;
      if (photorealisticRef.current) {
        viewer.scene.primitives.remove(photorealisticRef.current);
        photorealisticRef.current = null;
      }
      if (!photorealisticTilesEnabled) return;

      if (!effectiveIonToken) {
        setPhotorealisticTilesEnabled(false);
        pushToast({
          variant: "warning",
          title: "Cesium Ion Token Required",
          description:
            "Photorealistic 3D Tiles require an active Cesium Ion token. Add one in Settings to enable Google Photorealistic 3D Tiles.",
        });
        return;
      }

      try {
        Ion.defaultAccessToken = effectiveIonToken;
        const tileset = await createGooglePhotorealistic3DTileset();
        if (cancelled || viewer.isDestroyed()) {
          if (!tileset.isDestroyed()) tileset.destroy();
          return;
        }
        viewer.scene.primitives.add(tileset);
        photorealisticRef.current = tileset;
      } catch (err) {
        if (!cancelled) {
          setPhotorealisticTilesEnabled(false);
          pushToast({
            variant: "error",
            title: "3D Tileset Load Failed",
            description:
              err instanceof Error
                ? err.message
                : "Could not stream Photorealistic 3D Tiles from Cesium Ion.",
          });
        }
      }
    }

    void syncPhotorealisticTiles();
    return () => {
      cancelled = true;
      if (photorealisticRef.current && viewer && !viewer.isDestroyed()) {
        viewer.scene.primitives.remove(photorealisticRef.current);
        photorealisticRef.current = null;
      }
    };
  }, [photorealisticTilesEnabled, effectiveIonToken, pushToast, setPhotorealisticTilesEnabled]);

  // 7. Fly smoothly when active AOI changes
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || !activeAoi?.bounds_geojson) return;
    const bbox = extractBboxFromGeometry(activeAoi.bounds_geojson);
    if (!bbox) return;
    viewer.camera.flyTo({
      destination: Rectangle.fromDegrees(bbox[0], bbox[1], bbox[2], bbox[3]),
      duration: 1.1,
    });
  }, [activeAoi?.aoi_id]);

  // 8. Execute external FlyTo commands (e.g. bookmarks / AI assistant / Zoom-to-AOI)
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || !flyToTarget) return;
    viewer.camera.flyTo({
      destination: Cartesian3.fromDegrees(
        flyToTarget.lon,
        flyToTarget.lat,
        flyToTarget.height ?? 2500,
      ),
      orientation: {
        heading: CesiumMath.toRadians(flyToTarget.headingDeg ?? 0),
        pitch: CesiumMath.toRadians(flyToTarget.pitchDeg ?? -55),
        roll: 0,
      },
      duration: 1.0,
    });
  }, [flyToTarget]);

  // 9. Sync Geospatial GeoJSON Layers (AOI bounds, OSM layers, VLM polygons, custom layers, query results)
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || !activeAoiId) return;
    let cancelled = false;

    async function syncLayer(
      key: string,
      visible: boolean,
      fetchFn: () => Promise<GeoJSONFeatureCollection>,
      defaultColorHex: string,
      opacity: number,
      extrudeBuildings = false,
    ) {
      if (!viewer || viewer.isDestroyed()) return;
      const existing = dataSourcesRef.current.get(key);
      if (!visible) {
        if (existing) {
          viewer.dataSources.remove(existing, true);
          dataSourcesRef.current.delete(key);
        }
        return;
      }

      try {
        const fc = await fetchFn();
        if (cancelled || viewer.isDestroyed()) return;
        if (existing) {
          viewer.dataSources.remove(existing, true);
          dataSourcesRef.current.delete(key);
        }
        if (!fc || !fc.features || fc.features.length === 0) return;

        const baseColor = Color.fromCssColorString(defaultColorHex);
        const ds = await GeoJsonDataSource.load(fc, {
          stroke: baseColor,
          fill: baseColor.withAlpha(key === "aoiBoundary" ? 0.08 : opacity * 0.45),
          strokeWidth: key === "osmWaterways" || key === "queryResults" ? 2.5 : 1.6,
          clampToGround: !extrudeBuildings,
        });

        if (extrudeBuildings) {
          for (const ent of ds.entities.values) {
            if (ent.polygon) {
              const props = ent.properties?.getValue(JulianDate.now()) as Record<string, unknown> | undefined;
              const estH = Number(props?.estimated_height_m ?? 8);
              ent.polygon.extrudedHeight = estH as unknown as never;
              ent.polygon.height = 0 as unknown as never;
            }
          }
        }

        if (!cancelled && !viewer.isDestroyed()) {
          await viewer.dataSources.add(ds);
          dataSourcesRef.current.set(key, ds);
        }
      } catch {
        // Layer missing or access restricted cleanly ignored
      }
    }

    void syncLayer(
      "aoiBoundary",
      layerVisibility.aoiBoundary,
      () => apiClient.getLayerFeatures(activeAoiId, "aoi_boundary", { limit: 10 }),
      layerColors.aoiBoundary ?? "#f59e0b",
      layerOpacities.aoiBoundary ?? 0.9,
    );
    void syncLayer(
      "osmWaterways",
      layerVisibility.osmWaterways,
      () => apiClient.getLayerFeatures(activeAoiId, "osm_waterways", { limit: 500 }),
      layerColors.osmWaterways ?? "#0ea5e9",
      layerOpacities.osmWaterways ?? 0.85,
    );
    void syncLayer(
      "osmRoads",
      layerVisibility.osmRoads,
      () => apiClient.getLayerFeatures(activeAoiId, "osm_roads", { limit: 800 }),
      layerColors.osmRoads ?? "#94a3b8",
      layerOpacities.osmRoads ?? 0.8,
    );
    void syncLayer(
      "osmBuildings",
      layerVisibility.osmBuildings,
      () => apiClient.getLayerFeatures(activeAoiId, "osm_buildings", { limit: 800 }),
      layerColors.osmBuildings ?? "#6366f1",
      layerOpacities.osmBuildings ?? 0.75,
      buildingExtrusion3D,
    );
    void syncLayer(
      "vlmFeatures",
      layerVisibility.vlmFeatures,
      () => apiClient.getLayerFeatures(activeAoiId, "vlm_extracted_features", { limit: 1000 }),
      layerColors.vlmFeatures ?? "#10b981",
      layerOpacities.vlmFeatures ?? 0.85,
    );

    if (lastQueryResponse?.aoi_id === activeAoiId && lastQueryResponse.geojson.features.length > 0) {
      void syncLayer(
        "queryResults",
        layerVisibility.queryResults,
        async () => lastQueryResponse.geojson,
        layerColors.queryResults ?? "#f43f5e",
        layerOpacities.queryResults ?? 0.95,
      );
    } else {
      const oldQuery = dataSourcesRef.current.get("queryResults");
      if (oldQuery && !viewer.isDestroyed()) {
        viewer.dataSources.remove(oldQuery, true);
        dataSourcesRef.current.delete("queryResults");
      }
    }

    const activeCustomIds = new Set((layersData?.custom_layers ?? []).map((cl) => cl.id));
    for (const [dsKey, dsObj] of Array.from(dataSourcesRef.current.entries())) {
      if (dsKey.startsWith("lyr_") && !activeCustomIds.has(dsKey)) {
        if (!viewer.isDestroyed()) viewer.dataSources.remove(dsObj, true);
        dataSourcesRef.current.delete(dsKey);
      }
    }

    // Also render any visible persisted custom spatial analysis layers
    for (const cl of layersData?.custom_layers ?? []) {
      void syncLayer(
        cl.id,
        cl.visible,
        () => apiClient.getLayerFeatures(activeAoiId, cl.id, { limit: 800 }),
        String(cl.style_json?.fill ?? "#a855f7"),
        cl.opacity ?? 0.8,
      );
    }

    return () => {
      cancelled = true;
    };
  }, [
    activeAoiId,
    layerVisibility,
    layerOpacities,
    layerColors,
    buildingExtrusion3D,
    lastQueryResponse,
    layersData?.custom_layers,
  ]);

  // Highlight selected features on the Cesium VLM layer (chart <-> map cross-filtering)
  useEffect(() => {
    const vlmDs = dataSourcesRef.current.get("vlmFeatures");
    if (!vlmDs) return;
    const baseColor = Color.fromCssColorString(layerColors.vlmFeatures ?? "#10b981");
    const opacity = layerOpacities.vlmFeatures ?? 0.85;
    const selectedSet = new Set(selectedFeatureIds);

    for (const ent of vlmDs.entities.values) {
      if (!ent.polygon) continue;
      const props = ent.properties?.getValue(JulianDate.now()) as Record<string, unknown> | undefined;
      const fid = String(props?.id ?? ent.id ?? "");
      const isSelected = selectedSet.has(fid);
      ent.polygon.material = (
        isSelected
          ? Color.fromCssColorString("#facc15").withAlpha(0.75)
          : baseColor.withAlpha(opacity * 0.45)
      ) as unknown as never;
      ent.polygon.outlineColor = (
        isSelected ? Color.fromCssColorString("#fef08a") : baseColor
      ) as unknown as never;
    }
  }, [selectedFeatureIds, layerColors.vlmFeatures, layerOpacities.vlmFeatures]);

  async function runElevationSampling(viewer: Viewer, start: LonLatPoint, end: LonLatPoint) {
    const sampleCount = 20;
    const totalDist = computePolylineDistanceMeters([start, end]);
    const cartos: Cartographic[] = [];
    for (let i = 0; i <= sampleCount; i++) {
      const t = i / sampleCount;
      const lon = start.lon + (end.lon - start.lon) * t;
      const lat = start.lat + (end.lat - start.lat) * t;
      cartos.push(Cartographic.fromDegrees(lon, lat));
    }

    let sampled = cartos;
    let usedDem = false;
    const terrainBacked = Boolean(terrainEnabled && effectiveIonToken);
    if (terrainBacked) {
      try {
        sampled = await sampleTerrainMostDetailed(viewer.terrainProvider, cartos);
        usedDem = sampled.some((c) => Number.isFinite(c.height) && Math.abs(c.height) > 0.001);
      } catch {
        usedDem = false;
      }
    }
    setElevationDemBacked(usedDem);

    setElevationSamples(
      sampled.map((c, idx) => ({
        distanceM: (totalDist * idx) / sampleCount,
        elevationM: Number.isFinite(c.height) ? c.height : 0,
        lon: CesiumMath.toDegrees(c.longitude),
        lat: CesiumMath.toDegrees(c.latitude),
      })),
    );
  }

  function clearTools() {
    drawPtsRef.current = [];
    setMeasurePoints([]);
    setElevationSamples([]);
    setDrawnGeometry(null);
    setMapToolMode("pan");
  }

  function handleSaveBookmark() {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || !newBookmarkName.trim()) return;
    const cam = viewer.camera.positionCartographic;
    createBookmarkMut.mutate({
      name: newBookmarkName.trim(),
      aoi_id: activeAoiId,
      project_id: activeProjectId,
      lon: CesiumMath.toDegrees(cam.longitude),
      lat: CesiumMath.toDegrees(cam.latitude),
      height_m: Math.max(50, cam.height),
      heading_deg: CesiumMath.toDegrees(viewer.camera.heading),
      pitch_deg: CesiumMath.toDegrees(viewer.camera.pitch),
    });
  }

  function resetNorth() {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    const cam = viewer.camera.positionCartographic;
    viewer.camera.flyTo({
      destination: Cartesian3.fromRadians(cam.longitude, cam.latitude, cam.height),
      orientation: { heading: 0, pitch: CesiumMath.toRadians(-89.9), roll: 0 },
      duration: 0.6,
    });
  }

  function toggleFullscreen() {
    const el = containerRef.current;
    if (!el) return;
    if (!document.fullscreenElement) {
      el.requestFullscreen?.().catch(() => {});
    } else {
      document.exitFullscreen?.().catch(() => {});
    }
  }

  function submitDrawnAoi(e: React.FormEvent) {
    e.preventDefault();
    if (!drawnGeometry || !drawnAoiId.trim() || !drawnAoiName.trim()) return;
    const bbox = extractBboxFromGeometry(drawnGeometry);
    if (!bbox) return;
    registerDrawnAoiMut.mutate({
      aoi_id: drawnAoiId.trim().toLowerCase().replace(/[^a-z0-9_-]/g, "_"),
      name: drawnAoiName.trim(),
      bbox,
      project_id: activeProjectId,
      imagery_source: "stac_auto",
      ingest_osm: true,
    });
  }

  if (webglFallback) {
    return (
      <div className="relative h-full w-full">
        <MapViewportPreview />
        <div className="absolute top-3 left-1/2 z-30 -translate-x-1/2 rounded-md border border-amber-500/40 bg-amber-500/15 px-3 py-1 text-[11px] text-amber-200">
          Cesium WebGL unavailable ({webglFallback}); rendering 2D GeoJSON fallback canvas.
        </div>
      </div>
    );
  }

  const measureDist = computePolylineDistanceMeters(measurePoints);
  const measureArea = computePolygonAreaSqm(measurePoints);
  const measurePerim = computePolygonPerimeterMeters(measurePoints);

  const tools: Array<{
    id: MapToolMode;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
  }> = [
    { id: "pan", label: "Pan & Pick Features", icon: MousePointer2 },
    { id: "measure_distance", label: "Measure Distance", icon: Ruler },
    { id: "measure_area", label: "Measure Area & Perimeter", icon: PencilRuler },
    { id: "elevation_profile", label: "Elevation Profile Line", icon: Mountain },
    { id: "draw_rectangle", label: "Draw Rectangle AOI", icon: Square },
    { id: "draw_circle", label: "Draw Circle AOI", icon: Circle },
    { id: "draw_polygon", label: "Draw Polygon AOI (Right-Click Finish)", icon: Hexagon },
  ];

  return (
    <div ref={containerRef} className="relative h-full w-full overflow-hidden bg-slate-950">
      {/* Cesium Mount Container */}
      <div ref={viewerContainerRef} className="h-full w-full" />

      {/* Top Responsive Floating Map Controls (non-overlapping wrap layout) */}
      <div className="pointer-events-none absolute top-3 right-3 left-3 z-20 flex flex-wrap items-start justify-between gap-2">
        {/* Top Left Interactive Map Toolbar */}
        <div className="flex flex-col gap-2">
          <div className="pointer-events-auto flex items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-900/90 p-1 shadow-xl backdrop-blur-md">
            {tools.map((tool) => {
              const Icon = tool.icon;
              const active = mapToolMode === tool.id;
              return (
                <button
                  key={tool.id}
                  type="button"
                  title={tool.label}
                  aria-label={tool.label}
                  onClick={() => {
                    drawPtsRef.current = [];
                    setMeasurePoints([]);
                    setDrawnGeometry(null);
                    setMapToolMode(tool.id);
                  }}
                  className={cn(
                    "flex h-7 w-7 items-center justify-center rounded-md transition-colors cursor-pointer",
                    active
                      ? "bg-emerald-600 text-white"
                      : "text-slate-300 hover:bg-slate-800 hover:text-white",
                  )}
                >
                  <Icon className="h-3.5 w-3.5" />
                </button>
              );
            })}

            {mapToolMode !== "pan" && (
              <button
                type="button"
                title="Clear Active Measurement or Drawing"
                onClick={clearTools}
                className="ml-1 flex h-7 items-center gap-1 rounded-md border border-slate-700 px-2 text-[11px] text-rose-300 hover:bg-rose-500/20 cursor-pointer"
              >
                <X className="h-3 w-3" />
                Clear
              </button>
            )}
          </div>

          {/* Live Measurement Readout Pill */}
          {measurePoints.length > 0 &&
            (mapToolMode === "measure_distance" || mapToolMode === "measure_area") && (
              <div className="pointer-events-auto flex items-center gap-3 rounded-lg border border-sky-500/40 bg-slate-900/90 px-3 py-1.5 font-mono text-[11px] text-sky-200 backdrop-blur-md">
                {mapToolMode === "measure_distance" && (
                  <span>Distance: {formatDistance(measureDist)} ({measurePoints.length} pts)</span>
                )}
                {mapToolMode === "measure_area" && (
                  <span>
                    Area: {formatArea(measureArea)} · Perim: {formatDistance(measurePerim)}
                  </span>
                )}
              </div>
            )}

          {/* Inline Drawn AOI Registration Box */}
          {drawnGeometry && (
            <form
              onSubmit={submitDrawnAoi}
              className="pointer-events-auto w-72 space-y-2 rounded-xl border border-emerald-500/50 bg-slate-900/95 p-3 text-xs text-slate-100 shadow-2xl backdrop-blur-md"
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold text-emerald-300">Register Drawn AOI</span>
                <button type="button" onClick={clearTools} className="text-slate-400 hover:text-white">
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
              <input
                required
                type="text"
                value={drawnAoiId}
                onChange={(e) => setDrawnAoiId(e.target.value)}
                placeholder="aoi_slug (e.g. rotterdam_port)"
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 font-mono text-[11px]"
              />
              <input
                required
                type="text"
                value={drawnAoiName}
                onChange={(e) => setDrawnAoiName(e.target.value)}
                placeholder="Descriptive AOI Name"
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs"
              />
              <Button
                type="submit"
                size="sm"
                className="w-full"
                disabled={registerDrawnAoiMut.isPending}
              >
                {registerDrawnAoiMut.isPending ? "Registering..." : "Save Drawn AOI"}
              </Button>
            </form>
          )}
        </div>

        {/* Top Right Map Engine & Navigation Controls */}
        <div className="pointer-events-auto flex max-w-full flex-col items-end gap-2">
          <div className="flex max-w-full flex-wrap items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900/90 p-1.5 text-xs text-slate-200 shadow-xl backdrop-blur-md">
            {/* Basemap Dropdown */}
            <Layers className="ml-1 h-3.5 w-3.5 shrink-0 text-emerald-400" />
            <select
              aria-label="Basemap imagery provider"
              value={basemapId}
              onChange={(e) => setBasemapId(e.target.value as BasemapId)}
              className="max-w-36 truncate rounded bg-slate-800 px-1.5 py-1 text-[11px] text-slate-100 focus:outline-none sm:max-w-none"
            >
              {Object.values(BASEMAP_OPTIONS).map((opt) => (
                <option key={opt.id} value={opt.id}>
                  {opt.label}
                </option>
              ))}
            </select>

            {/* 3D Building Extrusions Toggle */}
            <button
              type="button"
              aria-label="Toggle Estimated 3D Building Extrusions"
              title="Toggle Estimated 3D Building Extrusions"
              onClick={() => setBuildingExtrusion3D(!buildingExtrusion3D)}
              className={cn(
                "flex h-7 items-center gap-1 rounded px-2 text-[11px] cursor-pointer",
                buildingExtrusion3D
                  ? "bg-indigo-600 text-white"
                  : "text-slate-300 hover:bg-slate-800",
              )}
            >
              <Building2 className="h-3.5 w-3.5" />
              <span className="hidden xl:inline">3D Bldgs</span>
            </button>

            {/* Terrain Toggle (honestly notes Cesium Ion requirement if absent) */}
            <button
              type="button"
              aria-label="Toggle 3D Terrain DEM"
              title={
                sysConfig?.cesium_ion_configured || effectiveIonToken
                  ? "Toggle World Terrain DEM"
                  : "Ellipsoid baseline active (set VITE_CESIUM_ION_TOKEN in .env or Settings for 3D DEM terrain)"
              }
              onClick={() => setTerrainEnabled(!terrainEnabled)}
              className={cn(
                "flex h-7 items-center gap-1 rounded px-2 text-[11px] cursor-pointer",
                terrainEnabled && effectiveIonToken
                  ? "bg-emerald-600 text-white"
                  : "text-slate-300 hover:bg-slate-800",
              )}
            >
              <Mountain className="h-3.5 w-3.5" />
              <span className="hidden xl:inline">Terrain</span>
            </button>

            {/* Photorealistic 3D Tiles Toggle */}
            <button
              type="button"
              aria-label="Toggle Photorealistic 3D Tiles"
              title={
                effectiveIonToken
                  ? "Toggle Photorealistic 3D Tiles via Cesium Ion"
                  : "Requires Cesium Ion token in Settings or .env"
              }
              onClick={() => setPhotorealisticTilesEnabled(!photorealisticTilesEnabled)}
              className={cn(
                "flex h-7 items-center gap-1 rounded px-2 text-[11px] cursor-pointer",
                photorealisticTilesEnabled && effectiveIonToken
                  ? "bg-amber-600 text-white"
                  : "text-slate-300 hover:bg-slate-800",
              )}
            >
              <Box className="h-3.5 w-3.5" />
              <span className="hidden 2xl:inline">3D Tiles</span>
            </button>

            {/* Fly to Active AOI */}
            <button
              type="button"
              title="Zoom to Active AOI"
              onClick={() => {
                const bbox = extractBboxFromGeometry(activeAoi?.bounds_geojson ?? null);
                if (bbox) {
                  triggerFlyTo({
                    lon: (bbox[0] + bbox[2]) / 2,
                    lat: (bbox[1] + bbox[3]) / 2,
                    height: 3200,
                  });
                }
              }}
              className="flex h-7 w-7 items-center justify-center rounded text-slate-300 hover:bg-slate-800 cursor-pointer"
            >
              <MapPin className="h-3.5 w-3.5 text-emerald-400" />
            </button>

            {/* Compass Reset North */}
            <button
              type="button"
              title={`Heading ${Math.round(cursorCoords.headingDeg)} deg — Click to reset North`}
              onClick={resetNorth}
              className="flex h-7 w-7 items-center justify-center rounded text-slate-300 hover:bg-slate-800 cursor-pointer"
            >
              <Compass
                className="h-3.5 w-3.5 text-sky-400 transition-transform"
                style={{ transform: `rotate(${-cursorCoords.headingDeg}deg)` }}
              />
            </button>

            {/* Bookmarks Popover Trigger */}
            <button
              type="button"
              title="Camera Bookmarks"
              onClick={() => setBookmarksOpen(!bookmarksOpen)}
              className={cn(
                "flex h-7 w-7 items-center justify-center rounded cursor-pointer",
                bookmarksOpen ? "bg-emerald-600 text-white" : "text-slate-300 hover:bg-slate-800",
              )}
            >
              <Bookmark className="h-3.5 w-3.5" />
            </button>

            {/* Fullscreen */}
            <button
              type="button"
              title="Toggle Fullscreen"
              onClick={toggleFullscreen}
              className="flex h-7 w-7 items-center justify-center rounded text-slate-300 hover:bg-slate-800 cursor-pointer"
            >
              <Maximize2 className="h-3.5 w-3.5" />
            </button>
          </div>

          {/* Exaggeration Bar */}
          {terrainEnabled && (
            <div className="flex items-center gap-2 rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 py-1 font-mono text-[10px] text-slate-300">
              <span>Exaggeration: {verticalExaggeration.toFixed(1)}x</span>
              <input
                type="range"
                min="1"
                max="5"
                step="0.5"
                value={verticalExaggeration}
                onChange={(e) => setVerticalExaggeration(Number(e.target.value))}
                className="h-1 w-20 accent-emerald-500"
              />
            </div>
          )}

          {/* Bookmarks Panel */}
          {bookmarksOpen && (
            <div className="w-72 rounded-xl border border-slate-700 bg-slate-900/95 p-3 text-xs text-slate-100 shadow-2xl backdrop-blur-md">
              <div className="mb-2 flex items-center justify-between font-semibold">
                <span>Camera Bookmarks</span>
                <button
                  type="button"
                  onClick={() => setBookmarksOpen(false)}
                  className="text-slate-400 hover:text-white"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
              <div className="mb-2 flex gap-1.5">
                <input
                  type="text"
                  value={newBookmarkName}
                  onChange={(e) => setNewBookmarkName(e.target.value)}
                  placeholder="Save current camera view..."
                  className="flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs"
                />
                <Button size="sm" onClick={handleSaveBookmark} disabled={!newBookmarkName.trim()}>
                  <Plus className="h-3.5 w-3.5" />
                </Button>
              </div>
              <div className="max-h-44 space-y-1 overflow-y-auto">
                {bookmarks.length === 0 ? (
                  <div className="py-3 text-center text-[11px] text-slate-500">
                    No bookmarks saved for {activeAoiId}.
                  </div>
                ) : (
                  bookmarks.map((bm) => (
                    <div
                      key={bm.id}
                      className="flex items-center justify-between rounded bg-slate-950/70 px-2 py-1.5"
                    >
                      <button
                        type="button"
                        onClick={() =>
                          triggerFlyTo({
                            lon: bm.lon,
                            lat: bm.lat,
                            height: bm.height_m,
                            headingDeg: bm.heading_deg,
                            pitchDeg: bm.pitch_deg,
                          })
                        }
                        className="flex-1 truncate text-left font-medium text-emerald-300 hover:underline cursor-pointer"
                      >
                        {bm.name}
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteBookmarkMut.mutate(bm.id)}
                        className="ml-2 text-slate-500 hover:text-rose-400 cursor-pointer"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Feature Inspector & Elevation Profile Overlays */}
      <FeatureInspectorPopup />
      <ElevationProfileModal
        samples={elevationSamples}
        terrainBacked={elevationDemBacked}
        onClose={() => setElevationSamples([])}
      />

      {/* Bottom Attribution + Telemetry Coordinate Bar */}
      <div className="pointer-events-none absolute right-0 bottom-0 left-0 z-10 flex h-7 items-center justify-between gap-2 border-t border-slate-800/80 bg-slate-950/90 px-3 font-mono text-[10px] text-slate-300 backdrop-blur-xs">
        <div className="flex min-w-0 items-center gap-2 overflow-hidden">
          <Badge variant="default" className="max-w-44 truncate text-[9px] sm:max-w-xs">
            {BASEMAP_OPTIONS[basemapId].attribution}
          </Badge>
          {activeAoi && (
            <span className="hidden shrink-0 text-slate-400 lg:inline">
              UTM EPSG:{activeAoi.utm_epsg}
            </span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2 tabular-nums sm:gap-3">
          <span className="flex items-center gap-1 border-r border-slate-800 pr-2 text-emerald-300 sm:pr-3">
            <Expand className="h-3 w-3 shrink-0" />
            <span className="inline-block w-12 border-b-2 border-emerald-400 text-center sm:w-14">
              {cursorCoords.scaleLabel}
            </span>
          </span>
          <span className="whitespace-nowrap">
            {cursorCoords.lat.toFixed(5)}°, {cursorCoords.lon.toFixed(5)}°
          </span>
          <span className="hidden whitespace-nowrap text-slate-400 xl:inline">
            Elev {cursorCoords.elevM.toFixed(1)} m · Alt{" "}
            {cursorCoords.camAltM >= 1000
              ? `${(cursorCoords.camAltM / 1000).toFixed(2)} km`
              : `${Math.round(cursorCoords.camAltM)} m`}
          </span>
        </div>
      </div>
    </div>
  );
}
