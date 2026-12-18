import { useEffect, useRef, useState } from "react";
import { readingModule } from "./readingModule";
import type { EChartsType } from "echarts/core";
import type { EChartsOption } from "echarts";

/** A local renderer lifecycle, not research state. Hidden disclosures resize when opened. */
export function EChart({
  option,
  label,
  height = 140,
  className = "",
}: {
  option: EChartsOption;
  label: string;
  height?: number;
  className?: string;
}) {
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const element = useRef<HTMLDivElement>(null);
  const instance = useRef<EChartsType | undefined>(undefined);
  const current = useRef({ option, label });
  current.current = { option, label };
  const apply = (chart: EChartsType) => {
    const reduced = window.matchMedia?.(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    chart.setOption(
      {
        ...current.current.option,
        animation: !reduced,
        animationDuration: 200,
        animationDurationUpdate: 200,
        aria: { enabled: true, description: current.current.label },
      },
      { notMerge: true },
    );
  };
  useEffect(() => {
    const node = element.current!;
    let disposed = false;
    let loading = false;
    const resize = () => {
      if (node.clientWidth <= 0 || node.clientHeight <= 0) return;
      if (!instance.current) {
        if (loading) return;
        loading = true;
        void readingModule("echartsRuntime", () => import("./echartsRuntime"), attempt)
          .then(({ init }) => {
            if (disposed) return;
            loading = false;
            if (node.clientWidth <= 0 || node.clientHeight <= 0) return;
            const fontFamily = getComputedStyle(node).fontFamily;
            instance.current = init(node, { textStyle: { fontFamily } }, { renderer: "svg" });
            apply(instance.current);
          })
          .catch(() => {
            if (disposed) return;
            setFailed(true);
          });
      } else instance.current.resize();
    };
    const observer =
      typeof ResizeObserver === "undefined"
        ? undefined
        : new ResizeObserver(resize);
    observer?.observe(node);
    window.addEventListener("resize", resize);
    resize();
    return () => {
      disposed = true;
      observer?.disconnect();
      window.removeEventListener("resize", resize);
      instance.current?.dispose();
      instance.current = undefined;
    };
  }, [attempt]);
  useEffect(() => {
    if (instance.current) apply(instance.current);
  }, [option, label]);
  if (failed) return <div role="alert">图表暂时无法打开。 <button type="button" onClick={() => {
    setFailed(false);
    setAttempt(n => n + 1);
  }}>重试</button></div>;
  return (
    <div
      ref={element}
      className={`research-echart ${className}`}
      role="img"
      aria-label={label}
      style={{ width: "100%", minWidth: 0, height }}
    />
  );
}
