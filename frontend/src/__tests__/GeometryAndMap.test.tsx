import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  circleToGeoJSON,
  computePolygonAreaSqm,
  computePolylineDistanceMeters,
  polygonToGeoJSON,
  rectangleToGeoJSON,
} from "@/features/map/geometryTools";
import { FeatureInspectorPopup } from "@/features/map/FeatureInspectorPopup";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

describe("Geospatial Measurement & Cesium Map Tools", () => {
  it("computes realistic geodesic distance and polygon area in meters", () => {
    // 0.01 degree lat span ~ 1,110 meters
    const d = computePolylineDistanceMeters([
      { lon: -95.1, lat: 29.72 },
      { lon: -95.1, lat: 29.73 },
    ]);
    expect(d).toBeGreaterThan(1080);
    expect(d).toBeLessThan(1140);

    const squareArea = computePolygonAreaSqm([
      { lon: -95.1, lat: 29.72 },
      { lon: -95.09, lat: 29.72 },
      { lon: -95.09, lat: 29.73 },
      { lon: -95.1, lat: 29.73 },
    ]);
    // ~966m * ~1108m ~ 1.07 sq km
    expect(squareArea).toBeGreaterThan(950_000);
    expect(squareArea).toBeLessThan(1_200_000);
  });

  it("converts rectangle, circle, and polygon drawings into closed GeoJSON polygons", () => {
    const rect = rectangleToGeoJSON({ lon: 77.5, lat: 13.0 }, { lon: 77.52, lat: 13.02 });
    expect(rect.type).toBe("Polygon");
    const rectRing = (rect.coordinates as number[][][])[0];
    expect(rectRing.length).toBe(5);
    expect(rectRing[0]).toEqual(rectRing[4]);

    const circ = circleToGeoJSON({ lon: 77.5, lat: 13.0 }, { lon: 77.505, lat: 13.0 });
    const circRing = (circ.coordinates as number[][][])[0];
    expect(circRing.length).toBe(49);
    expect(circRing[0]).toEqual(circRing[48]);

    const poly = polygonToGeoJSON([
      { lon: 1, lat: 1 },
      { lon: 2, lat: 1 },
      { lon: 1.5, lat: 2 },
    ]);
    const polyRing = (poly.coordinates as number[][][])[0];
    expect(polyRing.length).toBe(4);
  });

  it("displays explicit warning in FeatureInspectorPopup for estimated building heights", () => {
    useWorkspaceStore.setState({
      activeAoiId: "houston_tanks",
      pickedFeature: {
        id: "bldg:1",
        layer: "osm_buildings",
        properties: {
          layer: "osm_buildings",
          building_type: "warehouse",
          estimated_height_m: 11.4,
          is_height_measured: false,
        },
      },
    });

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <FeatureInspectorPopup />
      </QueryClientProvider>,
    );

    expect(screen.getByText(/3D extrusion height is estimated from footprint area/i)).toBeInTheDocument();
    expect(screen.getByText("11.400")).toBeInTheDocument();
  });
});
