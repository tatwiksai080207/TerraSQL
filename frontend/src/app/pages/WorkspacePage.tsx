import { useEffect } from "react";
import { BottomDrawer } from "@/components/layout/BottomDrawer";
import { LeftSidebar } from "@/components/layout/LeftSidebar";
import { RightAssistantRail } from "@/components/layout/RightAssistantRail";
import { CesiumMapView } from "@/features/map/CesiumMapView";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

export function WorkspacePage() {
  const activeAoiId = useWorkspaceStore((state) => state.activeAoiId);
  const setLeftSidebarOpen = useWorkspaceStore((state) => state.setLeftSidebarOpen);
  const setRightRailOpen = useWorkspaceStore((state) => state.setRightRailOpen);

  useEffect(() => {
    const syncResponsive = () => {
      if (window.innerWidth < 1024) {
        setRightRailOpen(false);
      }
      if (window.innerWidth < 768) {
        setLeftSidebarOpen(false);
      }
    };
    syncResponsive();
    window.addEventListener("resize", syncResponsive);
    return () => window.removeEventListener("resize", syncResponsive);
  }, [setLeftSidebarOpen, setRightRailOpen]);

  return (
    <div className="relative flex h-full w-full overflow-hidden">
      <LeftSidebar />
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <div className="relative min-h-0 flex-1 overflow-hidden">
          <CesiumMapView />
        </div>
        <BottomDrawer />
      </div>
      <RightAssistantRail key={activeAoiId} />
    </div>
  );
}
