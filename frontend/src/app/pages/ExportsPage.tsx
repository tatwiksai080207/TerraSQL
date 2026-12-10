import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Camera, Download, FileJson, FileSpreadsheet, FileText, Globe, Layers } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { useAoisQuery } from "@/hooks/useTerraData";
import { apiClient } from "@/services/apiClient";
import { useAuthStore } from "@/stores/useAuthStore";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { ExportFormat } from "@/types/api";

const FORMAT_ITEMS: Array<{ fmt: ExportFormat; label: string; desc: string }> = [
  { fmt: "geojson", label: "GeoJSON (.geojson)", desc: "WGS84 RFC 7946 feature collection" },
  { fmt: "gpkg", label: "GeoPackage (.gpkg)", desc: "Multi-layer OGC database for QGIS" },
  { fmt: "shapefile", label: "ESRI Shapefile (.zip)", desc: "Zipped .shp/.dbf/.shx/.prj archive" },
  { fmt: "kml", label: "Google Earth KML (.kml)", desc: "Keyhole Markup Language polygons" },
  { fmt: "csv", label: "Attribute CSV (.csv)", desc: "Tabular metadata + centroids" },
  { fmt: "xlsx", label: "Excel Workbook (.xlsx)", desc: "Formatted spreadsheet metrics" },
  { fmt: "geotiff", label: "Source GeoTIFF (.tif)", desc: "Georeferenced imagery raster" },
];

export function ExportsPage() {
  const activeAoiId = useWorkspaceStore((s) => s.activeAoiId);
  const setActiveAoiId = useWorkspaceStore((s) => s.setActiveAoiId);
  const selectedFeatureIds = useWorkspaceStore((s) => s.selectedFeatureIds);
  const lastQueryResponse = useWorkspaceStore((s) => s.lastQueryResponse);
  const lastMapSnapshot = useWorkspaceStore((s) => s.lastMapSnapshot);
  const pushToast = useWorkspaceStore((s) => s.pushToast);
  const token = useAuthStore((s) => s.token);

  const [selectedLayer, setSelectedLayer] = useState("vlm_extracted_features");
  const [selectedOnly, setSelectedOnly] = useState(false);

  useEffect(() => {
    setSelectedLayer("vlm_extracted_features");
    setSelectedOnly(false);
  }, [activeAoiId]);
  const [reportTitle, setReportTitle] = useState("TerraSQL 2.0 Spatial Intelligence Report");
  const [reportFmt, setReportFmt] = useState<"pdf" | "html">("pdf");
  const [downloadingFmt, setDownloadingFmt] = useState<string | null>(null);
  const [generatingReport, setGeneratingReport] = useState(false);

  const { data: aois = [] } = useAoisQuery();
  const layersQuery = useQuery({
    queryKey: ["layers", activeAoiId],
    queryFn: () => apiClient.listLayers(activeAoiId),
    enabled: Boolean(activeAoiId),
  });

  const activeAoi = aois.find((a) => a.aoi_id === activeAoiId);

  function triggerBlobDownload(blob: Blob, filename: string) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function handleExportFormat(fmt: ExportFormat) {
    setDownloadingFmt(fmt);
    try {
      const fids = selectedOnly && selectedFeatureIds.length > 0 ? selectedFeatureIds : undefined;
      const url = apiClient.getExportUrl(activeAoiId, fmt, selectedLayer, fids);
      const headers: Record<string, string> = {};
      if (token) headers.Authorization = `Bearer ${token}`;
      const res = await fetch(url, { headers });
      if (!res.ok) {
        const text = await res.text();
        throw new Error(text || `Export failed (${res.status})`);
      }
      const blob = await res.blob();
      const ext = fmt === "shapefile" ? "zip" : fmt === "geotiff" ? "tif" : fmt;
      triggerBlobDownload(blob, `${activeAoiId}_${selectedLayer}.${ext}`);
      pushToast({ variant: "success", title: `Downloaded ${fmt.toUpperCase()}` });
    } catch (err) {
      pushToast({
        variant: "error",
        title: "Export Failed",
        description: err instanceof Error ? err.message : "Export failed.",
      });
    } finally {
      setDownloadingFmt(null);
    }
  }

  function handleDownloadQueryGeoJson() {
    if (!lastQueryResponse) return;
    const blob = new Blob([JSON.stringify(lastQueryResponse.geojson, null, 2)], {
      type: "application/geo+json",
    });
    triggerBlobDownload(blob, `${activeAoiId}_query_results.geojson`);
  }

  async function handleGenerateReport() {
    setGeneratingReport(true);
    try {
      const cap = (window as unknown as { __terrasqlCaptureMap?: () => string | null })
        .__terrasqlCaptureMap;
      const screenshot = (cap ? cap() : null) ?? lastMapSnapshot;
      const blob = await apiClient.generateReport({
        aoi_id: activeAoiId,
        format: reportFmt,
        project_title: reportTitle,
        map_screenshot_data_url: screenshot,
      });
      triggerBlobDownload(blob, `${activeAoiId}_scientific_report.${reportFmt}`);
      pushToast({
        variant: "success",
        title: `${reportFmt.toUpperCase()} Report Generated`,
        description: "Populated from live PostGIS analytics and provenance records.",
      });
    } catch (err) {
      pushToast({
        variant: "error",
        title: "Report Failed",
        description: err instanceof Error ? err.message : "Could not generate report.",
      });
    } finally {
      setGeneratingReport(false);
    }
  }

  function handleCaptureSnapshot() {
    const cap = (window as unknown as { __terrasqlCaptureMap?: () => string | null })
      .__terrasqlCaptureMap;
    const dataUrl = (cap ? cap() : null) ?? lastMapSnapshot;
    if (!dataUrl) {
      pushToast({
        variant: "info",
        title: "Open Map Workspace First",
        description: "Navigate to the 3D Globe view at least once so a globe snapshot is captured.",
      });
      return;
    }
    const a = document.createElement("a");
    a.href = dataUrl;
    a.download = `${activeAoiId}_globe_snapshot.png`;
    a.click();
    pushToast({ variant: "success", title: "Saved PNG Map Snapshot" });
  }

  return (
    <div className="h-full w-full overflow-y-auto p-6">
      <div className="mx-auto max-w-5xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4 dark:border-slate-800">
          <div>
            <h1 className="text-lg font-bold text-slate-900 dark:text-slate-100">
              Geospatial Exports & Scientific Reports
            </h1>
            <p className="text-xs text-slate-500">
              Export validated GIS vector layers, Excel tables, source imagery GeoTIFFs, or publication reports.
            </p>
          </div>
          <select
            value={activeAoiId}
            onChange={(e) => setActiveAoiId(e.target.value)}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
          >
            {aois.map((a) => (
              <option key={a.aoi_id} value={a.aoi_id}>
                {a.name} ({a.aoi_id})
              </option>
            ))}
          </select>
        </div>

        {/* Scope & Layer Controls */}
        <div className="flex flex-wrap items-center gap-4 rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-2 text-xs">
            <Layers className="h-4 w-4 text-emerald-500" />
            <span className="font-semibold">Target Layer:</span>
            <select
              value={selectedLayer}
              onChange={(e) => setSelectedLayer(e.target.value)}
              className="rounded border border-slate-300 bg-slate-50 px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="vlm_extracted_features">
                AI Extracted Features ({activeAoi?.counts.vlm_features ?? 0})
              </option>
              <option value="osm_buildings">OSM Buildings ({activeAoi?.counts.buildings ?? 0})</option>
              <option value="osm_roads">OSM Roads ({activeAoi?.counts.roads ?? 0})</option>
              <option value="osm_waterways">
                OSM Waterways ({activeAoi?.counts.waterways ?? 0})
              </option>
              {(layersQuery.data?.custom_layers ?? []).map((cl) => (
                <option key={cl.id} value={cl.id}>
                  Analysis: {cl.name}
                </option>
              ))}
            </select>
          </div>

          <label className="flex items-center gap-2 text-xs">
            <input
              type="checkbox"
              checked={selectedOnly}
              disabled={selectedFeatureIds.length === 0}
              onChange={(e) => setSelectedOnly(e.target.checked)}
            />
            <span>
              Selected Features Only ({selectedFeatureIds.length} active)
            </span>
          </label>
        </div>

        {/* 7 Export Formats */}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {FORMAT_ITEMS.map((item) => (
            <div
              key={item.fmt}
              className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
            >
              <div>
                <div className="flex items-center gap-2 text-xs font-semibold">
                  {item.fmt === "xlsx" || item.fmt === "csv" ? (
                    <FileSpreadsheet className="h-4 w-4 text-emerald-500" />
                  ) : item.fmt === "geotiff" ? (
                    <Globe className="h-4 w-4 text-sky-500" />
                  ) : (
                    <FileJson className="h-4 w-4 text-emerald-500" />
                  )}
                  <span>{item.label}</span>
                </div>
                <p className="mt-1 text-[11px] text-slate-500">{item.desc}</p>
              </div>
              <Button
                size="sm"
                variant="outline"
                className="mt-3 w-full"
                disabled={downloadingFmt === item.fmt}
                onClick={() => void handleExportFormat(item.fmt)}
              >
                <Download className="h-3.5 w-3.5" />
                {downloadingFmt === item.fmt ? "Preparing..." : "Download"}
              </Button>
            </div>
          ))}

          {/* Latest Query GeoJSON */}
          <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div>
              <div className="flex items-center gap-2 text-xs font-semibold">
                <FileJson className="h-4 w-4 text-amber-500" />
                <span>Latest Spatial Query GeoJSON</span>
              </div>
              <p className="mt-1 text-[11px] text-slate-500">
                {lastQueryResponse?.geojson.features.length ?? 0} geometry feature(s) in current session.
              </p>
            </div>
            <Button
              size="sm"
              variant="outline"
              className="mt-3 w-full"
              disabled={!lastQueryResponse || lastQueryResponse.geojson.features.length === 0}
              onClick={handleDownloadQueryGeoJson}
            >
              <Download className="h-3.5 w-3.5" />
              Export Query GeoJSON
            </Button>
          </div>

          {/* Map Snapshot */}
          <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <div>
              <div className="flex items-center gap-2 text-xs font-semibold">
                <Camera className="h-4 w-4 text-sky-500" />
                <span>Map Canvas Screenshot</span>
              </div>
              <p className="mt-1 text-[11px] text-slate-500">
                High-resolution PNG capture of the Cesium 3D globe canvas.
              </p>
            </div>
            <Button size="sm" variant="outline" className="mt-3 w-full" onClick={handleCaptureSnapshot}>
              <Camera className="h-3.5 w-3.5" />
              Save Globe PNG
            </Button>
          </div>
        </div>

        {/* Scientific PDF / HTML Report Builder */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold">
              <FileText className="h-4 w-4 text-emerald-500" />
              <span>Scientific Intelligence Report Generator</span>
            </div>
            <Badge variant="emerald">Verified Metrics & Provenance</Badge>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Generates a structured PDF or standalone HTML report embedding PostGIS feature counts, imagery source dates, model provenance, and methodology notes without fabricated claims.
          </p>

          <div className="mt-4 flex flex-wrap items-center gap-3">
            <input
              type="text"
              value={reportTitle}
              onChange={(e) => setReportTitle(e.target.value)}
              placeholder="Report title..."
              className="min-w-[260px] flex-1 rounded-md border border-slate-300 bg-slate-50 px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
            />
            <select
              value={reportFmt}
              onChange={(e) => setReportFmt(e.target.value as "pdf" | "html")}
              className="rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="pdf">PDF Document (.pdf)</option>
              <option value="html">HTML Report (.html)</option>
            </select>
            <Button
              size="sm"
              disabled={generatingReport || !reportTitle.trim()}
              onClick={() => void handleGenerateReport()}
            >
              <Download className="h-3.5 w-3.5" />
              {generatingReport ? "Generating..." : `Generate ${reportFmt.toUpperCase()} Report`}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
