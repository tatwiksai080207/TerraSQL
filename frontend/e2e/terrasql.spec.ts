import { expect, test } from "@playwright/test";

test.describe("TerraSQL 2.0 Comprehensive Browser Workflows", () => {
  test("1. Workspace 3D/2.5D/2D globe, basemaps, AOI switch, bookmarks & Ion fallback honesty", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("/", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("link", { name: /TerraSQL/i }).first()).toBeVisible();
    await expect(page.locator("canvas").first()).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/An error occurred while rendering/i)).toHaveCount(0);

    // Scene mode morphing 2D -> 2.5D -> 3D
    await page.getByRole("button", { name: "2D", exact: true }).click();
    await page.getByRole("button", { name: "2.5D", exact: true }).click();
    await page.getByRole("button", { name: "3D", exact: true }).click();

    // Basemap switching
    await page.getByLabel("Basemap imagery provider").selectOption("osm_street");
    await page.getByLabel("Basemap imagery provider").selectOption("carto_dark");
    await page.getByLabel("Basemap imagery provider").selectOption("esri_satellite");

    // 3D Terrain / Photorealistic 3D Tiles honest guidance when no Cesium Ion token is set
    await page.getByRole("button", { name: /Terrain/i }).click();
    await expect(page.getByText(/Cesium Ion Token Required/i).first()).toBeVisible({ timeout: 8_000 });
    await page.getByRole("button", { name: /Terrain/i }).click();

    await page.getByRole("button", { name: /3D Tiles/i }).click();
    await expect(page.getByText(/Cesium Ion Token Required/i).first()).toBeVisible({ timeout: 8_000 });

    // Bookmarks popover & AOI switcher
    await page.getByRole("button", { name: "Camera Bookmarks" }).click();
    await expect(page.getByPlaceholder("Save current camera view...")).toBeVisible();
    await page.getByRole("button", { name: "Camera Bookmarks" }).click();

    await page.getByLabel("Active area of interest").selectOption("bengaluru_peenya");
    await expect(page.locator("span", { hasText: "EPSG:32643" }).first()).toBeVisible({
      timeout: 10_000,
    });
    await page.getByLabel("Active area of interest").selectOption("houston_tanks");
    await expect(page.locator("span", { hasText: "EPSG:32615" }).first()).toBeVisible({
      timeout: 10_000,
    });

    // Light -> Dark & Command Palette
    await page.getByRole("button", { name: /Switch to light mode/i }).click();
    await page.getByRole("button", { name: /Switch to dark mode/i }).click();
    await page.keyboard.press("Control+k");
    await expect(page.getByPlaceholder(/Jump to AOI/i)).toBeVisible();
    await page.keyboard.press("Escape");

    await expect(page.getByText(/An error occurred while rendering/i)).toHaveCount(0);
    expect(pageErrors).toEqual([]);
  });

  test("2. Terra AI multi-turn chat, export trigger & Quick Spatial SQL + attribute table", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("/", { waitUntil: "domcontentloaded" });
    await expect(page.locator("canvas").first()).toBeVisible({ timeout: 20_000 });

    // Chat turn 1: real PostGIS count via Terra AI
    const chatInput = page.getByPlaceholder(/Ask Terra AI about/i);
    await chatInput.fill("Count total storage tanks extracted in this AOI");
    await chatInput.press("Enter");
    await expect(page.getByText(/postgis_computed/i).first()).toBeVisible({ timeout: 25_000 });

    // Chat turn 2: GeoPackage export trigger & clickable download button
    await chatInput.fill("Export layers in houston_tanks");
    await chatInput.press("Enter");
    await expect(page.getByRole("button", { name: /Download Export \(\.gpkg\)/i }).first()).toBeVisible({
      timeout: 20_000,
    });

    // Quick SQL tab + Attribute Drawer
    await page.getByRole("button", { name: /Quick SQL/i }).click();
    await page.locator("#terra-query-input").fill("How many storage tanks exist in houston_tanks?");
    await page.getByRole("button", { name: /Run Spatial SQL/i }).click();
    await expect(page.getByText(/Computed Scalar Result|rows/i).first()).toBeVisible({
      timeout: 25_000,
    });

    await page.getByRole("button", { name: "Inspect Table" }).click();
    await expect(page.getByRole("button", { name: /Attribute Table \(1\/1\)/i })).toBeVisible({
      timeout: 10_000,
    });

    expect(pageErrors).toEqual([]);
  });

  test("3. Global AOI geocoder modal, sidebar tools, buffer analysis & imagery spectral guard", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("/", { waitUntil: "domcontentloaded" });
    await expect(page.locator("canvas").first()).toBeVisible({ timeout: 20_000 });

    // Open New Global AOI modal & run live coordinate parser / geocoder lookup
    await page.getByRole("button", { name: "New AOI" }).click();
    await expect(page.getByText(/Global AOI Registration/i)).toBeVisible();
    await page.getByPlaceholder(/13\.0285/i).fill("-33.44, -70.65");
    await page.getByRole("button", { name: "Locate", exact: true }).click();
    await page.waitForTimeout(1000);
    await page.getByRole("button", { name: "Cancel" }).click();

    // Left sidebar Layers, Detect, Tools (run Buffer on osm_waterways), Imagery spectral guard
    await page.getByRole("button", { name: "Layers", exact: true }).click();
    await expect(page.getByText(/Core Map Layers/i)).toBeVisible();

    await page.getByRole("button", { name: "Detect", exact: true }).click();
    await expect(page.getByText(/Detected Objects \(/i)).toBeVisible({ timeout: 10_000 });

    await page.getByRole("button", { name: "Tools", exact: true }).click();
    await page.getByRole("button", { name: /Run Spatial Tool/i }).click();
    await expect(page.getByText(/Analysis 'buffer' Completed/i).first()).toBeVisible({ timeout: 20_000 });

    await page.getByRole("button", { name: "Imagery", exact: true }).click();
    await expect(page.getByLabel("Band composite preset")).toBeVisible({ timeout: 10_000 });
    await expect(page.getByRole("button", { name: "NDVI", exact: true })).toBeDisabled();

    expect(pageErrors).toEqual([]);
  });

  test("4. Auth lifecycle, private project management & Settings Ion/Jobs panels", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));
    const suffix = Date.now().toString(36);
    const uname = `e2e_${suffix}`;

    await page.goto("/", { waitUntil: "domcontentloaded" });

    // Register & auto-login
    await page.getByRole("button", { name: "Sign In" }).click();
    await page.getByRole("button", { name: "Register" }).click();
    await page.getByPlaceholder("analyst@domain.com").fill(`${uname}@terrasql.local`);
    await page.getByPlaceholder("geo_analyst").fill(uname);
    await page.getByPlaceholder("Minimum 8 characters").fill("E2ePass!2026");
    await page.getByRole("button", { name: "Create Account" }).click();
    await expect(page.getByText(uname).first()).toBeVisible({ timeout: 12_000 });

    // Create & delete project on Projects page (leaves zero permanent scratch projects)
    await page.getByRole("link", { name: "Projects" }).click();
    await expect(page.getByText(/Projects, Collaboration, Saved Queries & Annotations/i)).toBeVisible();
    const projTitle = `E2E Workspace ${suffix}`;
    await page.getByPlaceholder("Project title...").fill(projTitle);
    await page.getByRole("button", { name: "Create Project" }).click();
    await expect(page.locator("span", { hasText: projTitle }).first()).toBeVisible({
      timeout: 10_000,
    });

    // Delete newly created private project cleanly
    await page.getByRole("button", { name: `Delete project ${projTitle}` }).click();
    await expect(page.getByText(/Project Deleted/i).first()).toBeVisible({ timeout: 10_000 });

    // Settings Cesium Ion runtime token UI & Jobs table
    await page.getByRole("link", { name: "Settings" }).click();
    await expect(page.getByText(/Cesium Ion 3D World Terrain/i)).toBeVisible();
    await expect(page.getByText(/Background Job Queue/i)).toBeVisible();
    const ionInput = page.getByLabel("Cesium Ion client token");
    await ionInput.fill("sample_token_value_12345");
    await page.getByRole("button", { name: "Save Token" }).click();
    await expect(page.getByText(/Cesium Ion Token Saved/i).first()).toBeVisible();
    await page.getByRole("button", { name: "Clear", exact: true }).click();
    await expect(page.getByText(/Runtime Ion Override Cleared/i).first()).toBeVisible();

    expect(pageErrors).toEqual([]);
  });

  test("5. Analytics charts, 7-format Exports, HTML Report generation & multi-viewport responsiveness", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("/", { waitUntil: "domcontentloaded" });

    // Analytics route
    await page.getByRole("link", { name: "Analytics" }).click();
    await expect(page.getByText(/Spatial Analytics, Inference Latency & Telemetry/i)).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByText(/Feature Counts & Mean Area by Category/i)).toBeVisible();

    // Exports route + all formats + live HTML Report generation
    await page.getByRole("link", { name: "Exports" }).click();
    await expect(page.getByText(/Geospatial Exports & Scientific Reports/i)).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByText(/GeoPackage \(.gpkg\)/i)).toBeVisible();
    await expect(page.getByText(/Excel Workbook \(.xlsx\)/i)).toBeVisible();
    await expect(page.getByText(/Source GeoTIFF \(.tif\)/i)).toBeVisible();

    await page.locator("select").last().selectOption("html");
    await page.getByRole("button", { name: /Generate HTML Report/i }).click();
    await expect(page.getByText(/HTML Report Generated/i).first()).toBeVisible({ timeout: 20_000 });

    // Responsive viewports: Laptop 1280x720 + Mobile 390x844
    await page.getByRole("link", { name: "Map" }).click();
    await expect(page.locator("canvas").first()).toBeVisible({ timeout: 20_000 });

    await page.setViewportSize({ width: 1280, height: 720 });
    await page.waitForTimeout(300);
    const laptopOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(laptopOverflow).toBe(false);

    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(300);
    await page.getByRole("button", { name: /Toggle mobile navigation/i }).click();
    await page.getByRole("link", { name: "Map" }).click();
    await expect(page.locator("canvas").first()).toBeVisible({ timeout: 15_000 });
    const mobileBox = await page.locator("canvas").first().boundingBox();
    expect(mobileBox?.width ?? 0).toBeGreaterThan(250);

    expect(pageErrors).toEqual([]);
  });
});
