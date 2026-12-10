# TerraSQL 2.0 Frontend Control Matrix

Verified against React source components (`frontend/src/`) and live Chrome browser execution (`frontend/audit_browser.mjs`). Every status below reflects pre-remediation behavior inspected in Step 6.

## Top Navigation Bar (`TopBar.tsx`)

| Control | UI Type | Wired Action | Dev Verification | Prod Verification | Identified Defect / Note |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Brand Logo | Link (`/`) | Navigates to main map workspace | Verified | Verified | None |
| Workspace Selector | `<select>` | Switches `activeProjectId` and scopes AOIs/jobs | Verified | Verified | Truncates `"TerraSQL Public GeoAI W..."` on smaller widths |
| Active AOI Selector | `<select>` | Switches `activeAoiId` (`bengaluru_peenya` tested, `EPSG:32643` HUD updated) | Verified | Verified | Truncates long UTM string at tight widths |
| Command Search Trigger (`Ctrl+K`) | `<button>` | Opens `CommandPalette` modal | Verified (`open: true`) | Verified | Wraps/crushes text at `1366 x 768`; hidden at `1280` |
| Route Tabs (`Map`, `Analytics`, `Projects`, `Exports`, `Settings`) | `<NavLink>` | Client router navigation | Verified all 5 routes | Rendered (UI visible) | Missing mobile menu drawer below `768 px` |
| Scene Mode Toggle (`3D`, `2.5D`, `2D`) | Buttons | Updates `sceneMode` and calls Cesium morph | Verified clicks; Defect | Blocked by Cesium error dialog in `dist` | Morphing resets camera zoom to global extent |
| GPU Telemetry Badge | Status Pill | Reads `/health` status; links to GPU state | Verified (`RTX 4GB Ready`) | Verified | Hardcoded display prefix `"RTX 4GB"` (`TopBar.tsx`); wraps at `1366` |
| Theme Toggle (Sun/Moon) | Icon Button | Toggles light and dark CSS classes | Verified (`dev_04`) | Verified | None |
| Auth Button (`Sign In` / User menu) | Button | Opens `AuthModal` or signs out | Verified (`dev_09`) | Verified | None |

## Cesium Map Canvas and Floating Controls (`CesiumMapView.tsx`)

| Control | UI Type | Wired Action | Dev Verification | Identified Defect / Note |
| :--- | :--- | :--- | :--- | :--- |
| 3D Earth Globe Canvas | WebGL Canvas | Renders imagery tiles, GeoJSON vectors, selection, pick popups | Verified (`dataUrlLen: 3,648,434`, `0` render errors) | **P0 in Prod build**: `/cesiumStatic` copy path mismatch broke SkyBox textures |
| Basemap Switcher | `<select>` | Switches Esri Satellite, OSM Streets, CARTO Dark | Verified (`dev_06`, CARTO Dark) | One external tile timeout (`net::ERR_CONNECTION_TIMED_OUT`) during rapid switch |
| 3D Buildings Toggle | Button | Toggles height extruded footprints (`use_3d_buildings`) | Code & click verified | Relies on estimated heights when OSM `height` absent (labeled) |
| Terrain Elevation Toggle | Button | Toggles Cesium World Terrain vs Ellipsoid | Code & click verified | Elevation profile modal lacks `usedTerrainDem` honest indicator on ellipsoid fallback |
| North Reset / Compass | Icon Button | Resets heading to 0 deg north up | Code verified | Collides with left toolbar on `<= 1366 px` viewports |
| Camera Bookmarks Popover | Icon + Input + List | Lists, saves (when signed in), and flies to camera views | Verified open (`dev_06+`) | Unauthenticated bookmark button in API allows anon write (`SECURITY_AUDIT.md`) |
| Fullscreen Button | Icon Button | Requests Fullscreen API on map wrapper | Code verified | None |
| Draw Tools (`Pan`, `Line`, `Measure`, `Elevation`, `Rect`, `Circle`, `Polygon`) | Tool Buttons | Interactive click placement for metrics, AOI bounds, elevation profile | Tool selection verified | Drawn polygon/circle registers in store instead of posting `/api/v2/aois` cleanly on finish |
| Global AOI Modal (`+ New AOI`) | Modal (`GlobalAoiModal.tsx`) | Searches Nominatim (`Locate`), queries Planetary Computer (`Search STAC`), registers `/api/v2/aois` | Verified open (`dev_07`) | Geocoding `Locate` sets point centroid box instead of using returned `hit.bbox`; stale state if closed without reset |

## Left Navigation Rail and Panels (`LeftSidebar.tsx`, `DetectionPanel.tsx`, `SpatialAnalysisPanel.tsx`, `ImageryPanel.tsx`)

| Tab / Control | UI Type | Wired Action | Dev Verification | Identified Defect / Note |
| :--- | :--- | :--- | :--- | :--- |
| `AOIs` Tab (`+ New AOI`, Cards) | Tab + Cards | Lists AOIs with VLM/H2O/Road/Bldg counts and switches active AOI | Verified (`dev_01`, `dev_05`) | Layout stays open at `390 px` mobile, crushing map to `0 px` |
| `Layers` Tab | Visibility / Opacity / Export | Toggles VLM/H2O/Roads/Buildings/Analysis layers, deletes custom layers, exports `.gpkg` | Verified (`dev_01`) | Raw `.gpkg` download link lacks bearer header if private; layer deletion does not clear stale analysis overlay from Cesium |
| `Detect` Tab (`DetectionPanel`) | Form + Crop Cards | Configures prompt classes, thresholds, cleaner engine, runs async detection job, inspects crop images | Verified (`dev_08_tab_detect`) | Loads real JPEG crops; job progress polls live |
| `Tools` Tab (`SpatialAnalysisPanel`) | Operation Form | Runs Buffer, Intersection, Dissolve, Clustering, Density, Terrain, Network ops | Verified (`dev_08_tab_tools`) | Missing UI inputs for `Terrain` (`dem_asset_id`/`band`), `Shortest Path` start/end coordinates, and `Suitability` multi criteria weights |
| `Imagery` Tab (`ImageryPanel`) | Catalog + Upload | Pulls Sentinel-2 STAC, toggles GeoTIFF XYZ overlay, disables NIR indices honestly on RGB, uploads files | Verified (`dev_08_tab_imagery`) | Upload errors silent on invalid extension when toast omitted in callback |
| `Exports` Tab | Quick Links | Navigates to `/exports` or downloads AOI formats | Verified | Consistent with `/exports` |

## Right AI Assistant Rail (`RightAssistantRail.tsx`) and Bottom Drawer (`BottomDrawer.tsx`)

| Control | UI Type | Wired Action | Dev Verification | Identified Defect / Note |
| :--- | :--- | :--- | :--- | :--- |
| `Chat` / `Quick SQL` Switcher | Mode Tabs | Toggles multi-turn conversational SSE Terra AI vs single-shot SQL console | Verified | `+ New` conversation button clipped off right panel border across desktop widths |
| Thread History Dropdown & `+ New` | `<select>` + Button | Switches or clears `conversationId` | Verified | Anon backend threads shared (`SECURITY_AUDIT.md`) |
| SSE Chat Stream + Confirmation Gate | Input + Buttons | Streams tool plans, executes spatial tools, pauses for costly/destructive confirmation | Verified in API + UI | Duplicate Confirm clicks not disabled while streaming; non-GeoJSON tool JSON tables suppressed |
| `Run Spatial SQL` (`Quick SQL`) | Form + Submit | Calls `/api/v2/query`, displays computed scalar (`76`), LLM ms, PostGIS ms, and SQL | Verified (`dev_10`) | Error handling clean in dev; backend `SQLGuard` bypassable (`OR 1=1` / `UNION`) |
| Bottom Drawer (`Attribute Table` / `SQL & Latency`) | Resizable Tabs | Displays tabular feature/scalar attributes, filter search, latency split | Verified (`dev_10`) | Squeezed to `< 100 px` on `768 px` tablet portrait |

## Dedicated Pages (`AnalyticsPage.tsx`, `ExportsPage.tsx`, `ProjectsPage.tsx`, `SettingsPage.tsx`)

| Page | Controls Audited | Dev Verification | Identified Defect / Note |
| :--- | :--- | :--- | :--- |
| `/analytics` | KPI summary cards, Feature Count Bar Chart, Area vs Confidence Scatter, Confidence Histogram, Nearest Waterway Distance Chart, Association Rules Chart | Verified (`dev_11_route_analytics`) | Populated cleanly from live PostGIS values (`83` tanks, `3.2184 km^2`) |
| `/exports` | Layer target selector, Selected-only checkbox, GeoJSON/GPKG/SHP/KML/CSV/XLSX/GeoTIFF downloads, Query GeoJSON, Globe PNG, PDF/HTML Reports | Verified (`dev_11_route_exports`) | `targetLayer` and `selectedOnly` do not reset on AOI change; `Save Globe PNG` relies on live canvas (which unmounted on route switch) instead of cached snapshot |
| `/projects` | Accessible workspaces, Create Project form, Collaborator share role selector, Saved Queries, Spatial Annotations, Activity Logs | Verified (`dev_11_route_projects`) | Backend collaborator share allows arbitrary email PII lookup (`P2`) |
| `/settings` | Live PostgreSQL Admin/ReadOnly check, Redis status, Worker mode, GPU VRAM, GRASS 8.5 path, Vision model IDs, Max quotas | Verified (`dev_11_route_settings`) | Read-only display accurate and honest (`grass85.bat` detected, `embedded` worker active) |
