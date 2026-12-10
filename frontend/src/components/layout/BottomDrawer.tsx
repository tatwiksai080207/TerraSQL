import { useMemo, useState } from "react";
import { ArrowUpDown, ChevronDown, ChevronUp, Search, Table2, Terminal, X } from "lucide-react";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import { cn } from "@/utils/cn";

export function BottomDrawer() {
  const bottomDrawerOpen = useWorkspaceStore((s) => s.bottomDrawerOpen);
  const setBottomDrawerOpen = useWorkspaceStore((s) => s.setBottomDrawerOpen);
  const bottomDrawerHeight = useWorkspaceStore((s) => s.bottomDrawerHeight);
  const activeBottomTab = useWorkspaceStore((s) => s.activeBottomTab);
  const setActiveBottomTab = useWorkspaceStore((s) => s.setActiveBottomTab);
  const lastQueryResponse = useWorkspaceStore((s) => s.lastQueryResponse);
  const selectedFeatureIds = useWorkspaceStore((s) => s.selectedFeatureIds);
  const setSelectedFeatureIds = useWorkspaceStore((s) => s.setSelectedFeatureIds);

  const [filterText, setFilterText] = useState("");
  const [sortCol, setSortCol] = useState<string | null>(null);
  const [sortAsc, setSortAsc] = useState(true);

  const columns = lastQueryResponse?.columns ?? [];
  const rawRows = lastQueryResponse?.rows ?? [];

  const filteredSortedRows = useMemo(() => {
    let rows = rawRows;
    if (filterText.trim()) {
      const q = filterText.toLowerCase();
      rows = rows.filter((r) =>
        Object.values(r).some((v) => String(v ?? "").toLowerCase().includes(q)),
      );
    }
    if (sortCol) {
      rows = [...rows].sort((a, b) => {
        const av = a[sortCol];
        const bv = b[sortCol];
        if (typeof av === "number" && typeof bv === "number") {
          return sortAsc ? av - bv : bv - av;
        }
        return sortAsc
          ? String(av ?? "").localeCompare(String(bv ?? ""))
          : String(bv ?? "").localeCompare(String(av ?? ""));
      });
    }
    return rows;
  }, [rawRows, filterText, sortCol, sortAsc]);

  function toggleSort(col: string) {
    if (sortCol === col) {
      setSortAsc(!sortAsc);
    } else {
      setSortCol(col);
      setSortAsc(true);
    }
  }

  return (
    <section
      style={{ height: bottomDrawerOpen ? `${bottomDrawerHeight}px` : "32px" }}
      className="flex shrink-0 flex-col border-t border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-950"
    >
      {/* Header Tabs Bar */}
      <div className="flex min-h-8 shrink-0 flex-wrap items-center justify-between gap-2 px-3 py-1 text-xs">
        <div className="flex items-center gap-2 overflow-x-auto whitespace-nowrap">
          <button
            type="button"
            onClick={() => setActiveBottomTab("attributes")}
            className={cn(
              "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded px-2 py-1 text-[11px] font-medium cursor-pointer",
              bottomDrawerOpen && activeBottomTab === "attributes"
                ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
                : "text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100",
            )}
          >
            <Table2 className="h-3.5 w-3.5 shrink-0" />
            <span>
              Attribute Table ({filteredSortedRows.length}/{rawRows.length})
            </span>
          </button>

          <button
            type="button"
            onClick={() => setActiveBottomTab("sql")}
            className={cn(
              "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded px-2 py-1 text-[11px] font-medium cursor-pointer",
              bottomDrawerOpen && activeBottomTab === "sql"
                ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
                : "text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100",
            )}
          >
            <Terminal className="h-3.5 w-3.5 shrink-0" />
            <span>SQL & Latency</span>
          </button>

          {selectedFeatureIds.length > 0 && (
            <button
              type="button"
              onClick={() => setSelectedFeatureIds([])}
              className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-600 dark:text-amber-300 cursor-pointer"
            >
              <span>{selectedFeatureIds.length} selected</span>
              <X className="h-3 w-3" />
            </button>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2 sm:gap-3">
          {bottomDrawerOpen && activeBottomTab === "attributes" && rawRows.length > 0 && (
            <div className="relative flex items-center">
              <Search className="pointer-events-none absolute left-2 h-3 w-3 text-slate-400" />
              <input
                type="text"
                value={filterText}
                onChange={(e) => setFilterText(e.target.value)}
                placeholder="Filter rows..."
                className="h-6 w-28 rounded border border-slate-300 bg-slate-50 pl-6 pr-2 text-[11px] sm:w-36 dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
          )}

          <button
            type="button"
            aria-label={bottomDrawerOpen ? "Collapse bottom drawer" : "Expand bottom drawer"}
            onClick={() => setBottomDrawerOpen(!bottomDrawerOpen)}
            className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-[11px] text-slate-500 hover:text-slate-900 dark:hover:text-slate-100 cursor-pointer"
          >
            {bottomDrawerOpen ? (
              <>
                <span>Hide</span>
                <ChevronDown className="h-3.5 w-3.5" />
              </>
            ) : (
              <>
                <span>Show Panel</span>
                <ChevronUp className="h-3.5 w-3.5" />
              </>
            )}
          </button>
        </div>
      </div>

      {/* Content Body */}
      {bottomDrawerOpen && (
        <div className="flex-1 overflow-auto border-t border-slate-200 p-2 dark:border-slate-800">
          {activeBottomTab === "attributes" && (
            <>
              {filteredSortedRows.length === 0 ? (
                <div className="flex h-full items-center justify-center text-xs text-slate-500">
                  {rawRows.length === 0
                    ? "Run a spatial query in the right assistant panel to populate attribute rows."
                    : "No rows match your current filter."}
                </div>
              ) : (
                <table className="w-full border-collapse text-left font-mono text-[11px]">
                  <thead className="sticky top-0 bg-slate-100 text-slate-600 dark:bg-slate-900 dark:text-slate-300">
                    <tr>
                      {columns.map((col) => (
                        <th
                          key={col}
                          onClick={() => toggleSort(col)}
                          className="cursor-pointer border-b border-slate-200 px-2.5 py-1.5 font-semibold hover:text-emerald-500 dark:border-slate-800"
                        >
                          <span className="inline-flex items-center gap-1">
                            {col}
                            <ArrowUpDown className="h-2.5 w-2.5 opacity-60" />
                          </span>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {filteredSortedRows.map((row, idx) => {
                      const rowId = row.id != null ? String(row.id) : "";
                      const isSelected = rowId !== "" && selectedFeatureIds.includes(rowId);
                      return (
                        <tr
                          key={idx}
                          onClick={() => {
                            if (rowId) {
                              setSelectedFeatureIds(isSelected ? [] : [rowId]);
                            }
                          }}
                          className={cn(
                            "cursor-pointer border-b border-slate-100 dark:border-slate-800/60",
                            isSelected
                              ? "bg-amber-500/15"
                              : "hover:bg-emerald-500/5",
                          )}
                        >
                          {columns.map((col) => {
                            const val = row[col];
                            return (
                              <td
                                key={col}
                                className="max-w-56 truncate px-2.5 py-1 text-slate-800 dark:text-slate-200"
                              >
                                {typeof val === "number"
                                  ? Number.isInteger(val)
                                    ? val
                                    : val.toFixed(3)
                                  : val == null
                                    ? "null"
                                    : String(val)}
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </>
          )}

          {activeBottomTab === "sql" && (
            <div className="space-y-2 p-2 font-mono text-xs">
              <div className="flex flex-wrap gap-4 text-[11px] text-slate-600 dark:text-slate-400">
                <span>
                  Total: {lastQueryResponse?.total_latency_ms.toFixed(2) ?? 0} ms
                </span>
                <span>
                  LLM Planning + SQL: {lastQueryResponse?.llm_latency_ms.toFixed(2) ?? 0} ms
                </span>
                <span>
                  PostGIS Execution: {lastQueryResponse?.postgis_latency_ms.toFixed(2) ?? 0} ms
                </span>
              </div>
              <pre className="overflow-x-auto rounded border border-slate-200 bg-slate-950 p-3 text-[11px] text-emerald-300 dark:border-slate-800">
                {lastQueryResponse?.sql || "-- No SQL executed yet in this session --"}
              </pre>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
