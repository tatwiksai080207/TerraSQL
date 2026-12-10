# TerraSQL 2.0 UI and UX Browser Audit

## 1. Test Methodology and Environment

All browser checks were executed against real running services using headless Chrome via Playwright (`frontend/audit_browser.mjs`), backed by the live FastAPI server (`http://127.0.0.1:8000`), PostgreSQL 16 + PostGIS 3.4.3 (`terrasql_postgis`), and Redis (`terrasql_redis`). Both the Vite development server (`http://127.0.0.1:5173`, `browser_audit_dev.json`) and the Vite production bundle preview (`http://127.0.0.1:4173`, `dist/`) were audited independently.

Desktop, laptop, tablet, and mobile viewports evaluated:
- Desktop FHD: `1920 x 1080`
- Laptop HD+: `1536 x 864`
- Laptop WXGA: `1366 x 768`
- Compact Desktop / Small Laptop: `1280 x 720`
- Tablet Landscape: `1024 x 768`
- Tablet Portrait: `768 x 1024`
- Mobile Portrait: `390 x 844`

## 2. Critical Development vs Production Findings

### P0: Production Bundle Crashes CesiumJS SkyBox Rendering (`dist/`)

When testing the built production bundle served on `http://127.0.0.1:4173`, CesiumJS threw an uncaught WebGL render stop dialog immediately upon load:

```text
An error occurred while rendering. Rendering has stopped.
InvalidStateError: The source image could not be decoded.
```

Evidence screenshots:
- [`prod_01_workspace_3d_dark_1920.png`](file:///c:/Projects/GIS/docs/audit/screenshots/prod_01_workspace_3d_dark_1920.png)
- [`prod_05_bengaluru_peenya.png`](file:///c:/Projects/GIS/docs/audit/screenshots/prod_05_bengaluru_peenya.png)
- [`prod_06_basemap_osm.png`](file:///c:/Projects/GIS/docs/audit/screenshots/prod_06_basemap_osm.png)

Root cause verified by filesystem inspection of `frontend/dist/cesiumStatic`:
In `frontend/vite.config.ts`, `viteStaticCopy` targets preserve parent directory segments by default, writing Cesium assets to `dist/cesiumStatic/node_modules/cesium/Build/Cesium/{Assets,Workers,ThirdParty,Widgets}` instead of `dist/cesiumStatic/{Assets,Workers,ThirdParty,Widgets}`. While dev mode passes because `serveCesiumStaticInDev()` resolves `/cesiumStatic/` directly from `node_modules`, production servers (`vite preview` and Nginx SPA fallback in `frontend/nginx.conf`) return `index.html` HTML bytes for missing `.jpg`/`.js` assets, breaking image decoding and blocking pointer events (`cesium-widget-errorPanel` modal overlay intercepted clicks on `Camera Bookmarks`, timing out the automation run at step 5).

### P1: Camera Position Lost Across 2D, 2.5D, and 3D Scene Transitions

Visual evidence in [`dev_02_workspace_2d.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_02_workspace_2d.png), [`dev_03_workspace_25d.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_03_workspace_25d.png), and [`dev_04_workspace_light_1920.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_04_workspace_light_1920.png) shows that switching from 3D zoomed over `houston_tanks` (`Alt 1.81 km`) to 2D and 2.5D resets the Cesium camera out to the full global extent (`Alt 22556.12 km` / `31890.69 km` centered near `0.00000 deg, 0.00000 deg`), losing active AOI focus and layer context.

## 3. Desktop Visual Quality Evaluation (`1920 x 1080` Dev Mode)

In Dev mode at `1920 x 1080`:
- [`dev_01_workspace_3d_dark_1920.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_01_workspace_3d_dark_1920.png): High visual craft. The Cesium 3D globe displays clear Esri World Imagery over the Houston Ship Channel, sharply aligned green storage tank polygons (`83` VLM detections), blue OSM waterway vector (`11` features), clean HUD attribution (`Imagery (C) Esri, Maxar, Earthstar Geographics, GIS User Community`), metric scale bar (`325 m`), and live cursor telemetry (`29.72750 deg, -95.20500 deg Elev 0.0 m Alt 1.81 km`).
- [`dev_05_bengaluru_peenya.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_05_bengaluru_peenya.png): Switching to `bengaluru_peenya` updates UTM projection badge to `EPSG:32643`, flies cleanly to Peenya Industrial Area (`13.03000 deg, 77.51600 deg, Alt 1.20 km`), and overlays `318` green industrial building/warehouse polygons accurately atop rooftops.
- [`dev_06_basemap_osm.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_06_basemap_osm.png): Basemap switch to OpenStreetMap Streets updates both map imagery and bottom attribution (`OpenStreetMap contributors (ODbL)`) accurately, with vector polygons aligning tightly onto mapped circular tank symbols.
- [`dev_08_tab_detect.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_08_tab_detect.png): Per-object detection cards display real overhead image crops, honest confidence scores (`44%`, `44%`, `41%`), accurate areas (`37 m^2`, `6697 m^2`, `8311 m^2`), and sequential GPU readiness banner (`RTX 4GB Ready`).
- [`dev_08_tab_imagery.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_08_tab_imagery.png): Scientifically honest UI disabling `NDVI`, `NDWI`, `NDBI` when the active Houston NAIP raster only has 3 RGB optical bands, accompanied by explicit explanation (`RGB optical bands only; multispectral vegetation/water/built indices require NIR/SWIR bands`).
- [`dev_10_sql_attribute_drawer.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_10_sql_attribute_drawer.png): Quick SQL runner executes spatial query cleanly (`How many storage tanks are within 500 meters of waterways?`), showing `COMPUTED SCALAR RESULT 76`, separate timing pills (`LLM 1355 ms`, `PostGIS 18.8 ms`), inspected PostGIS SQL using `ST_DWithin` on UTM geometries, and populated bottom Attribute Table (`76`).
- [`dev_11_route_analytics.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_11_route_analytics.png), [`dev_11_route_exports.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_11_route_exports.png), [`dev_11_route_projects.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_11_route_projects.png), [`dev_11_route_settings.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_11_route_settings.png): Consistent typography, clear dark palette contrast, ECharts distributions populated from live PostGIS aggregations, and live PostgreSQL/Redis/GPU/GRASS 8.5 diagnostics cleanly rendered.

## 4. Responsive Layout, Overlap, and Clipping Defects

Browser viewport sweep (`browser_audit_dev.json` + screenshots) identified concrete responsive defects:

1. **Mobile Canvas Collapse (`390 x 844`, `P1`)**:
   In [`dev_12_vp_mobile.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_12_vp_mobile.png), both side rails stay expanded simultaneously, reducing the center map canvas width to `0 px`, pushing `RightAssistantRail` off screen, and hiding navigation links (`navVisible: false`) without a mobile navigation drawer button.
2. **Tablet Map Squeeze (`768 x 1024` and `1024 x 768`, `P2`)**:
   In [`dev_12_vp_tablet_port.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_12_vp_tablet_port.png) and [`dev_12_vp_tablet_land.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_12_vp_tablet_land.png), fixed side rail widths compress the map viewport into a narrow strip (`~100 px` at `768 px` portrait), causing floating toolbars, bottom scale pills, attribution text, and drawer tabs to overlap.
3. **Floating Map Toolbar Collision (`1366 x 768` and `1280 x 720`, `P2`)**:
   [`dev_12_vp_1366x768.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_12_vp_1366x768.png) and [`dev_12_vp_1280x720.png`](file:///c:/Projects/GIS/docs/audit/screenshots/dev_12_vp_1280x720.png) both flagged `overlapToolbars: true`: the top right basemap/3D toolbar covers the right buttons of the top left drawing toolbar inside the canvas, while bottom HUD attribution collides with the green scale pill.
4. **TopBar Search Crush and Header Truncation (`1366 x 768` and `1920 x 1080`, `P3`)**:
   In `1366 x 768`, the top search button wraps `"Search workspace or jump to AOI..."` onto multiple broken lines (`worksp / or iump`) and wraps `"RTX 4GB Ready"` onto two lines. Across desktop widths, the workspace dropdown truncates `"TerraSQL Public GeoAI W..."` and the `RightAssistantRail` `+ New` button is partially clipped along the right viewport edge.
5. **Network Timing Console Message (`P4`)**:
   One console error (`net::ERR_CONNECTION_TIMED_OUT`) occurred when rapidly switching external tile basemaps before prior tiles finished fetching; zero JavaScript exceptions (`pageErrors: 0`), zero broken `<img>` crops (`brokenImages: 0`), and zero API HTTP error responses (`httpErrors: 0`) occurred across the full Dev run.
