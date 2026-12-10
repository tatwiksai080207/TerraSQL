import {
  OpenStreetMapImageryProvider,
  UrlTemplateImageryProvider,
  type ImageryProvider,
} from "cesium";
import type { BasemapId } from "@/types/api";

export interface BasemapOption {
  id: BasemapId;
  label: string;
  attribution: string;
  createProvider: () => ImageryProvider;
}

export const BASEMAP_OPTIONS: Record<BasemapId, BasemapOption> = {
  esri_satellite: {
    id: "esri_satellite",
    label: "Satellite (Esri World Imagery)",
    attribution:
      "Imagery © Esri, Maxar, Earthstar Geographics, GIS User Community",
    createProvider: () =>
      new UrlTemplateImageryProvider({
        url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        maximumLevel: 19,
        credit: "Esri World Imagery",
      }),
  },
  osm_street: {
    id: "osm_street",
    label: "OpenStreetMap Streets",
    attribution: "© OpenStreetMap contributors (ODbL)",
    createProvider: () =>
      new OpenStreetMapImageryProvider({
        url: "https://tile.openstreetmap.org/",
        credit: "OpenStreetMap",
      }),
  },
  carto_dark: {
    id: "carto_dark",
    label: "CartoDB Dark Matter",
    attribution: "© OpenStreetMap contributors · © CARTO",
    createProvider: () =>
      new UrlTemplateImageryProvider({
        url: "https://basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png",
        maximumLevel: 19,
        credit: "CARTO Dark Matter",
      }),
  },
};
