import { explorationColumnId } from "./explorationColumns";
import { formatNumber } from "../../shared/formatNumber";
import type { VisualizationPlotData } from "../../shared/api/visualizations";
import {
  availabilityColors,
  plotColors,
  categoryColor,
  sequentialColor,
} from "../../shared/scientificVisuals";
import { spatialNumericBounds } from "./explorationMap";
import "./spatial-reading.css";

type Data = Pick<VisualizationPlotData, "descriptive" | "variables">;

export function SpatialReadingLegend({
  data,
  variableId,
  mode,
  usableOnly = false,
  unlocatedSites = 0,
  hasTree = false,
}: {
  usableOnly?: boolean;
  unlocatedSites?: number;
  hasTree?: boolean;
  data: Data;
  variableId: string | null | undefined;
  mode: "value" | "availability";
}) {
  const common = !variableId;
  const distribution = data.descriptive.variables.find(
    (v) => explorationColumnId(v) === variableId,
  );
  const categories = mode === "value" ? distribution?.categories : undefined;
  const bounds = spatialNumericBounds(distribution);
  const availability = common || mode === "availability";
  const entries = availability
    ? [
        {
          key: "usable",
          label: common ? "共同可用" : "可用",
          color: availabilityColors.usable,
        },
      ]
    : (categories ?? []).map((category) => ({
        key: `category:${category.code}`,
        label: category.label,
        color: categoryColor(category.code, variableId),
      }));
  if (!usableOnly) entries.push(
    { key: "excluded_by_selection", label: "未纳入", color: plotColors.axis },
    {
      key: "unavailable",
      label: common ? "未共同可用" : "缺失／不可用",
      color: availabilityColors.unavailable,
    },
    {
      key: "unresolved",
      label: "未确定",
      color: availabilityColors.unresolved,
    },
  );
  return (
    <div
      className="spatial-color-key"
      role="group"
      aria-label="当前图形的颜色图例"
    >
      {!availability && distribution?.kind === "continuous" && bounds && (
        <span
          className="spatial-key-range"
          aria-label={`原值范围 ${formatNumber(bounds[0])} 至 ${formatNumber(bounds[1])}`}
        >
          <span>{formatNumber(bounds[0])}</span>
          <i
            className="spatial-numeric-ramp"
            aria-hidden="true"
            style={{
              background: `linear-gradient(to right, ${sequentialColor(bounds[0], ...bounds)}, ${sequentialColor(bounds[1], ...bounds)})`,
            }}
          />
          <span>{formatNumber(bounds[1])}</span>
        </span>
      )}
      <ul aria-label={availability ? "当前可用性颜色" : "当前取值颜色"}>
        {entries.map((item) => (
          <li key={item.key} title={item.label}>
            <i aria-hidden="true" style={{ background: item.color, color: item.key === "unavailable" ? plotColors.text : undefined }}>
              {item.key === "unresolved"
                ? "?"
                : item.key === "unavailable"
                  ? "×"
                  : ""}
            </i>
            <span>{item.label}</span>
          </li>
        ))}
      </ul>
      {hasTree && <span>谱系按来源记录计数。</span>}
      {unlocatedSites > 0 && (
        <span>选区内 {formatNumber(unlocatedSites)} 个位置缺少有效坐标。</span>
      )}
    </div>
  );
}
