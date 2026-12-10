import { useEffect, useRef } from "react";
import * as echarts from "echarts";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

interface EChartBoxProps {
  option: echarts.EChartsOption;
  height?: number;
  className?: string;
  onPointClick?: (params: unknown) => void;
}

export function EChartBox({ option, height = 260, className, onPointClick }: EChartBoxProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  const clickCbRef = useRef(onPointClick);
  clickCbRef.current = onPointClick;
  const theme = useWorkspaceStore((s) => s.theme);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const chart = echarts.init(el, theme === "dark" ? "dark" : undefined);
    chartRef.current = chart;
    chart.setOption({
      backgroundColor: "transparent",
      ...option,
    });

    chart.on("click", (params) => {
      clickCbRef.current?.(params);
    });

    const onResize = () => chart.resize();
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      chart.dispose();
      chartRef.current = null;
    };
  }, [theme]);

  useEffect(() => {
    if (chartRef.current) {
      chartRef.current.setOption(
        {
          backgroundColor: "transparent",
          ...option,
        },
        true,
      );
    }
  }, [option]);

  return (
    <div
      ref={containerRef}
      style={{ height: `${height}px`, width: "100%" }}
      className={className}
    />
  );
}
