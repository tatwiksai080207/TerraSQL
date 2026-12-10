import { Cartographic, EllipsoidGeodesic } from "cesium";
import type { GeoJSONGeometry } from "@/types/api";

export interface LonLatPoint {
  lon: number;
  lat: number;
  heightM?: number;
}

const EARTH_RADIUS_M = 6371008.8;

export function computePolylineDistanceMeters(points: LonLatPoint[]): number {
  if (points.length < 2) return 0;
  let total = 0;
  const geodesic = new EllipsoidGeodesic();
  for (let i = 1; i < points.length; i++) {
    const start = Cartographic.fromDegrees(points[i - 1].lon, points[i - 1].lat);
    const end = Cartographic.fromDegrees(points[i].lon, points[i].lat);
    geodesic.setEndPoints(start, end);
    total += geodesic.surfaceDistance;
  }
  return total;
}

export function computePolygonAreaSqm(points: LonLatPoint[]): number {
  if (points.length < 3) return 0;
  // Spherical excess shoelace approximation (accurate for local & regional GIS polygons)
  let total = 0;
  const len = points.length;
  for (let i = 0; i < len; i++) {
    const p1 = points[i];
    const p2 = points[(i + 1) % len];
    const lon1 = (p1.lon * Math.PI) / 180;
    const lat1 = (p1.lat * Math.PI) / 180;
    const lon2 = (p2.lon * Math.PI) / 180;
    const lat2 = (p2.lat * Math.PI) / 180;
    total += (lon2 - lon1) * (2 + Math.sin(lat1) + Math.sin(lat2));
  }
  return Math.abs((total * EARTH_RADIUS_M * EARTH_RADIUS_M) / 2.0);
}

export function computePolygonPerimeterMeters(points: LonLatPoint[]): number {
  if (points.length < 2) return 0;
  return computePolylineDistanceMeters([...points, points[0]]);
}

export function rectangleToGeoJSON(p1: LonLatPoint, p2: LonLatPoint): GeoJSONGeometry {
  const minLon = Math.min(p1.lon, p2.lon);
  const maxLon = Math.max(p1.lon, p2.lon);
  const minLat = Math.min(p1.lat, p2.lat);
  const maxLat = Math.max(p1.lat, p2.lat);
  return {
    type: "Polygon",
    coordinates: [
      [
        [minLon, minLat],
        [maxLon, minLat],
        [maxLon, maxLat],
        [minLon, maxLat],
        [minLon, minLat],
      ],
    ],
  };
}

export function circleToGeoJSON(
  center: LonLatPoint,
  edge: LonLatPoint,
  steps = 48,
): GeoJSONGeometry {
  const radiusM = Math.max(computePolylineDistanceMeters([center, edge]), 25);
  const latRad = (center.lat * Math.PI) / 180;
  const degLat = radiusM / 111320;
  const degLon = radiusM / (111320 * Math.max(Math.cos(latRad), 0.1));
  const ring: number[][] = [];
  for (let i = 0; i <= steps; i++) {
    const theta = (i / steps) * 2 * Math.PI;
    ring.push([
      Number((center.lon + Math.cos(theta) * degLon).toFixed(6)),
      Number((center.lat + Math.sin(theta) * degLat).toFixed(6)),
    ]);
  }
  return {
    type: "Polygon",
    coordinates: [ring],
  };
}

export function polygonToGeoJSON(points: LonLatPoint[]): GeoJSONGeometry {
  const ring = points.map((p) => [
    Number(p.lon.toFixed(6)),
    Number(p.lat.toFixed(6)),
  ]);
  if (ring.length > 0) {
    ring.push([...ring[0]]);
  }
  return {
    type: "Polygon",
    coordinates: [ring],
  };
}

export function formatDistance(meters: number): string {
  if (meters >= 1000) return `${(meters / 1000).toFixed(2)} km`;
  return `${meters.toFixed(1)} m`;
}

export function formatArea(sqm: number): string {
  if (sqm >= 1_000_000) return `${(sqm / 1_000_000).toFixed(3)} km²`;
  if (sqm >= 10_000) return `${(sqm / 10_000).toFixed(2)} ha`;
  return `${sqm.toFixed(1)} m²`;
}
