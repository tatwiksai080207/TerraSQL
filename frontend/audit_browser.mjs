import fs from "node:fs";
import path from "node:path";
import { chromium } from "@playwright/test";

const BASE_URL = process.env.AUDIT_URL || "http://127.0.0.1:5173";
const MODE_TAG = process.env.AUDIT_MODE || "dev";
const SHOT_DIR = path.resolve(import.meta.dirname, "../docs/audit/screenshots");
fs.mkdirSync(SHOT_DIR, { recursive: true });

async function shot(page, name) {
  const file = path.join(SHOT_DIR, `${MODE_TAG}_${name}.png`);
  await page.screenshot({ path: file, fullPage: false });
  return `docs/audit/screenshots/${MODE_TAG}_${name}.png`;
}

async function runAudit() {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
  const page = await context.newPage();

  const consoleErrors = [];
  const pageErrors = [];
  const httpErrors = [];
  const brokenImages = [];
  const checks = [];

  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push({ url: page.url(), text: msg.text() });
  });
  page.on("pageerror", (err) => {
    pageErrors.push({ url: page.url(), text: err.message });
  });
  page.on("response", (res) => {
    if (res.status() >= 400) {
      httpErrors.push({ status: res.status(), url: res.url(), method: res.request().method() });
    }
  });

  const t0 = Date.now();
  await page.goto(BASE_URL, { waitUntil: "domcontentloaded" });
  await page.locator("canvas").first().waitFor({ state: "visible", timeout: 25000 });
  const domLoadedMs = Date.now() - t0;
  // Wait briefly for imagery tiles and vector GeoJSON layers to settle
  await page.waitForTimeout(4000);
  const firstUsableMs = Date.now() - t0;

  // Verify Cesium canvas actually draws non-uniform imagery/globe pixels
  const canvasStats = await page.evaluate(() => {
    const c = document.querySelector("canvas");
    if (!c) return { ok: false };
    try {
      const url = window.__terrasqlCaptureMap ? window.__terrasqlCaptureMap() : c.toDataURL("image/png");
      return {
        ok: Boolean(url && url.length > 2000),
        dataUrlLen: url ? url.length : 0,
        width: c.width,
        height: c.height,
        hasRenderErrorDialog: document.body.innerText.includes("An error occurred while rendering"),
      };
    } catch (e) {
      return { ok: false, err: String(e) };
    }
  });
  checks.push({ step: "initial_3d_globe_1920x1080", ...canvasStats, shot: await shot(page, "01_workspace_3d_dark_1920") });

  // 2. Test Scene Modes: 2D -> 2.5D -> 3D + verify zero DeveloperError
  const errBefore2D = consoleErrors.length + pageErrors.length;
  await page.getByRole("button", { name: "2D", exact: true }).click();
  await page.waitForTimeout(1200);
  checks.push({ step: "scene_2d", newErrors: consoleErrors.length + pageErrors.length - errBefore2D, shot: await shot(page, "02_workspace_2d") });

  await page.getByRole("button", { name: "2.5D", exact: true }).click();
  await page.waitForTimeout(1000);
  checks.push({ step: "scene_25d", shot: await shot(page, "03_workspace_25d") });

  await page.getByRole("button", { name: "3D", exact: true }).click();
  await page.waitForTimeout(1000);

  // 3. Test Light / Dark Theme Switch
  await page.getByRole("button", { name: /Switch to light mode/i }).click();
  await page.waitForTimeout(400);
  checks.push({ step: "light_mode", shot: await shot(page, "04_workspace_light_1920") });
  await page.getByRole("button", { name: /Switch to dark mode/i }).click();
  await page.waitForTimeout(300);

  // 4. Test AOI Switch: bengaluru_peenya -> houston_tanks
  await page.getByLabel("Active area of interest").selectOption("bengaluru_peenya");
  await page.waitForTimeout(3500);
  const bengaluruHud = await page.locator("body").innerText();
  checks.push({
    step: "switch_aoi_bengaluru",
    epsg32643: bengaluruHud.includes("EPSG:32643"),
    shot: await shot(page, "05_bengaluru_peenya"),
  });
  await page.getByLabel("Active area of interest").selectOption("houston_tanks");
  await page.waitForTimeout(2500);

  // 5. Test Basemap switcher & 3D Bldgs / Terrain / Bookmarks / Attribution
  await page.getByLabel("Basemap imagery provider").selectOption("osm_street");
  await page.waitForTimeout(1800);
  checks.push({ step: "basemap_osm", shot: await shot(page, "06_basemap_osm") });
  await page.getByLabel("Basemap imagery provider").selectOption("carto_dark");
  await page.waitForTimeout(1500);
  await page.getByLabel("Basemap imagery provider").selectOption("esri_satellite");
  await page.waitForTimeout(1200);

  // Open Camera Bookmarks popover
  await page.getByRole("button", { name: "Camera Bookmarks" }).click();
  await page.waitForTimeout(300);
  checks.push({ step: "bookmarks_popover", visible: await page.getByPlaceholder("Save current camera view...").isVisible() });
  await page.getByRole("button", { name: "Camera Bookmarks" }).click();

  // 6. Test LeftSidebar ALL 6 tabs + New AOI Modal
  await page.getByRole("button", { name: "New AOI" }).click();
  await page.waitForTimeout(300);
  checks.push({ step: "global_aoi_modal_open", shot: await shot(page, "07_global_aoi_modal") });
  await page.getByRole("button", { name: "Cancel" }).click();

  for (const tab of ["Layers", "Detect", "Tools", "Imagery", "Exports", "AOIs"]) {
    await page.getByRole("button", { name: tab, exact: true }).click();
    await page.waitForTimeout(500);
    const bodyImgs = await page.evaluate(() =>
      Array.from(document.querySelectorAll("img")).map((img) => ({
        alt: img.alt,
        complete: img.complete,
        naturalWidth: img.naturalWidth,
      }))
    );
    for (const bi of bodyImgs) {
      if (bi.complete && bi.naturalWidth === 0) brokenImages.push({ tab, ...bi });
    }
    if (tab === "Imagery" || tab === "Detect" || tab === "Tools") {
      checks.push({ step: `left_tab_${tab.toLowerCase()}`, shot: await shot(page, `08_tab_${tab.toLowerCase()}`) });
    }
  }

  // 7. Test Command Palette (Ctrl+K) & Auth Modal
  await page.keyboard.press("Control+k");
  await page.waitForTimeout(300);
  checks.push({ step: "command_palette", open: await page.getByPlaceholder(/Jump to AOI/i).isVisible() });
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: "Sign In" }).click();
  await page.waitForTimeout(300);
  checks.push({ step: "auth_modal_open", shot: await shot(page, "09_auth_modal") });
  await page.locator("div.fixed button").first().click().catch(() => {});
  // Ensure modal closed if backdrop click needed
  if (await page.getByPlaceholder("analyst@domain.com").isVisible().catch(() => false)) {
    await page.keyboard.press("Escape");
  }
  await page.mouse.click(20, 20);
  await page.waitForTimeout(200);

  // 8. Test Right Assistant Quick SQL + Bottom Drawer
  await page.getByRole("button", { name: /Quick SQL/i }).click();
  await page.locator("#terra-query-input").fill("How many storage tanks are within 500 meters of waterways?");
  await page.getByRole("button", { name: /Run Spatial SQL/i }).click();
  await page.getByText("Computed Scalar Result").waitFor({ state: "visible", timeout: 25000 });
  const scalarText = await page.locator("body").innerText();
  await page.getByRole("button", { name: "Inspect Table" }).click();
  await page.waitForTimeout(400);
  checks.push({
    step: "quick_sql_and_attribute_table",
    hasScalar: scalarText.includes("Computed Scalar Result"),
    shot: await shot(page, "10_sql_attribute_drawer"),
  });

  // 9. Test Analytics, Projects, Exports, Settings routes + Viewport responsiveness
  for (const [routeName, pathUrl, heading] of [
    ["analytics", "/analytics", /Spatial Analytics/i],
    ["exports", "/exports", /Geospatial Exports/i],
    ["projects", "/projects", /Projects, Collaboration/i],
    ["settings", "/settings", /System Diagnostics/i],
  ]) {
    await page.getByRole("link", { name: routeName[0].toUpperCase() + routeName.slice(1) }).click();
    await page.getByText(heading).waitFor({ state: "visible", timeout: 15000 });
    await page.waitForTimeout(1500);
    checks.push({ step: `route_${routeName}`, shot: await shot(page, `11_route_${routeName}`) });
  }

  // Return to Map and test all target viewport sizes (1536x864, 1366x768, 1280x720, 1024x768, 768x1024, 390x844)
  await page.getByRole("link", { name: "Map" }).click();
  await page.locator("canvas").first().waitFor({ state: "visible", timeout: 15000 });
  await page.waitForTimeout(1000);

  const viewportMetrics = [];
  for (const [vw, vh, label] of [
    [1536, 864, "1536x864"],
    [1366, 768, "1366x768"],
    [1280, 720, "1280x720"],
    [1024, 768, "tablet_land"],
    [768, 1024, "tablet_port"],
    [390, 844, "mobile"],
  ]) {
    await page.setViewportSize({ width: vw, height: vh });
    await page.waitForTimeout(600);
    const layoutInfo = await page.evaluate(() => {
      const nav = document.querySelector("header nav");
      const navStyle = nav ? window.getComputedStyle(nav) : null;
      const toolLeft = document.querySelector("[aria-label='Pan & Pick Features']")?.parentElement?.getBoundingClientRect();
      const toolRight = document.querySelector("[aria-label='Basemap imagery provider']")?.parentElement?.getBoundingClientRect();
      const overlapToolbars = Boolean(
        toolLeft && toolRight &&
        !(toolLeft.right < toolRight.left || toolRight.right < toolLeft.left || toolLeft.bottom < toolRight.top || toolRight.bottom < toolLeft.top)
      );
      return {
        scrollW: document.documentElement.scrollWidth,
        innerW: window.innerWidth,
        horizontalOverflow: document.documentElement.scrollWidth > window.innerWidth,
        navVisible: navStyle ? navStyle.display !== "none" : false,
        overlapToolbars,
      };
    });
    const sPath = await shot(page, `12_vp_${label}`);
    viewportMetrics.push({ label, vw, vh, ...layoutInfo, shot: sPath });
  }

  await browser.close();
  const report = {
    mode: MODE_TAG,
    baseUrl: BASE_URL,
    domLoadedMs,
    firstUsableMs,
    consoleErrors,
    pageErrors,
    httpErrors,
    brokenImages,
    checks,
    viewportMetrics,
  };
  const outPath = path.resolve(import.meta.dirname, `../docs/audit/evidence/browser_audit_${MODE_TAG}.json`);
  fs.writeFileSync(outPath, JSON.stringify(report, null, 2));
  console.log(`Browser audit (${MODE_TAG}) complete: consoleErrors=${consoleErrors.length}, pageErrors=${pageErrors.length}, httpErrors=${httpErrors.length}, brokenImages=${brokenImages.length}`);
}

runAudit().catch((e) => {
  console.error(e);
  process.exit(1);
});
