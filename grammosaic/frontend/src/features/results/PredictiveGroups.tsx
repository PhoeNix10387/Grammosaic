import {
  FrozenRecordMap,
  worldViewport,
  type RecordMapPoint,
} from "../samples/FrozenRecordMap";
import { useEffect, useRef, useState } from "react";
import type { components } from "../../shared/api/generated";
import { PredictiveInterval, PredictiveLegend } from "./PredictiveStatistics";
import { formatNumber } from "../../shared/formatNumber";
type Group = components["schemas"]["PredictiveGroup"];
const PAGE = 8;
const text = (value: unknown) =>
  typeof value === "string" && value ? value : undefined;

export function savedPredictionGroupLabels(
  contributions: Record<string, unknown>[],
) {
  const labels: Record<string, string> = {};
  for (const row of contributions) {
    const classification = row.language_classification;
    if (
      typeof row.family_root === "string" &&
      classification &&
      typeof classification === "object" &&
      !Array.isArray(classification)
    ) {
      const name = text(
        (classification as Record<string, unknown>)
          .language_classification_root_name,
      );
      if (name) labels[`family:${row.family_root}`] = name;
    }
    const area = text(row.society_area_label);
    if (area) labels[`society_area:${area}`] = area;
  }
  return labels;
}

export function PredictiveGroups({
  groups,
  selected,
  label,
  onSelect,
}: {
  groups: Group[];
  selected?: Group;
  label: (group: Group) => string;
  onSelect: (group: Group) => void;
}) {
  const ordered = [...groups].sort((a, b) => b.denominator - a.denominator);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const internalSelection = useRef<Group | undefined>(undefined);
  useEffect(() => {
    if (selected && internalSelection.current === selected) {
      internalSelection.current = undefined;
      return;
    }
    internalSelection.current = undefined;
    setQuery("");
    setPage(Math.max(0, Math.floor(ordered.indexOf(selected!) / PAGE)));
  }, [groups[0]?.dimension, selected]);
  const filtered = ordered.filter((group) =>
    label(group).toLocaleLowerCase().includes(query.toLocaleLowerCase()),
  );
  const current = Math.min(
    page,
    Math.max(0, Math.ceil(filtered.length / PAGE) - 1),
  );
  return (
    <section className="predictive-groups" aria-label="组别预测并置">
      <div className="prediction-controls">
        <label>
          搜索组别
          <input
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(0);
            }}
          />
        </label>
        <span>{filtered.length} 组</span>
      </div>
      <PredictiveLegend
        has50={groups.some((group) => !!group.event_fraction.interval50)}
      />
      <p className="prediction-key">各组共用 0–100% 事件率尺度；组别可重叠。</p>
      <div className="predictive-scale">
        <span>事件率</span>
        <div>
          <span>0%</span>
          <span>50%</span>
          <span>100%</span>
        </div>
      </div>
      {filtered.slice(current * PAGE, (current + 1) * PAGE).map((group) => {
        const d = group.event_fraction;
        return (
          <button
            className="predictive-group-row"
            type="button"
            key={JSON.stringify([
              group.dimension,
              group.variable_id,
              group.value,
            ])}
            aria-pressed={group === selected}
            onClick={() => {
              internalSelection.current = group;
              onSelect(group);
            }}
          >
            <span className="predictive-group-label">
              {label(group)}
              <small>
                {group.denominator_kind === "original_contribution_weight_sum"
                  ? "原贡献权重和"
                  : "不同原语言数"}{" "}
                · {formatNumber(group.denominator)}
              </small>
            </span>
            <PredictiveInterval
              distribution={d}
              label={label(group)}
              sharedAxis
            />
          </button>
        );
      })}
      {!filtered.length && <p>没有符合搜索的组别。</p>}
      {filtered.length > PAGE && (
        <nav className="prediction-controls" aria-label="组别分页">
          <button
            type="button"
            disabled={current === 0}
            onClick={() => setPage(current - 1)}
          >
            上一页组别
          </button>
          <span>
            {current + 1} / {Math.ceil(filtered.length / PAGE)}
          </span>
          <button
            type="button"
            disabled={(current + 1) * PAGE >= filtered.length}
            onClick={() => setPage(current + 1)}
          >
            下一页组别
          </button>
        </nav>
      )}
    </section>
  );
}

export function PredictiveMembers({
  group,
  contributions,
  openContribution,
}: {
  group: Group;
  contributions: Record<string, unknown>[];
  openContribution: (index: number) => void;
}) {
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [mapOpen, setMapOpen] = useState(false);
  const [viewport, setViewport] = useState(worldViewport);
  const [point, setPoint] = useState<string>();
  const points: RecordMapPoint[] = group.contribution_indices.flatMap(
    (index) => {
      const row = contributions[index];
      if (
        !row ||
        !text(row.society_object_key) ||
        typeof row.latitude !== "number" ||
        typeof row.longitude !== "number" ||
        !Number.isFinite(row.latitude) ||
        !Number.isFinite(row.longitude) ||
        Math.abs(row.latitude) > 90 ||
        Math.abs(row.longitude) > 180
      )
        return [];
      return [
        {
          key: String(index),
          name: [
            text(row.language_name) ?? text(row.language_object_key),
            text(row.society_name) ?? text(row.society_object_key),
          ]
            .filter(Boolean)
            .join(" → "),
          role: "society",
          longitude: row.longitude,
          latitude: row.latitude,
          state: "usable",
          stateLabel: "本组原贡献",
          selected: point === String(index),
          muted: false,
        },
      ];
    },
  );
  const members = group.contribution_indices
    .map((index) => {
      const row = contributions[index];
      const language =
        text(row?.language_name) ?? text(row?.language_object_key);
      const society = text(row?.society_name) ?? text(row?.society_object_key);
      return {
        index,
        row,
        name:
          [language, society].filter(Boolean).join(" → ") ||
          `原贡献 ${index + 1}`,
      };
    })
    .filter((member) =>
      member.name.toLocaleLowerCase().includes(query.toLocaleLowerCase()),
    );
  const current = Math.min(
    page,
    Math.max(0, Math.ceil(members.length / PAGE) - 1),
  );
  return (
    <details className="predictive-members">
      <summary>回查本组原成员与来源</summary>
      {!!points.length && (
        <details onToggle={(event) => setMapOpen(event.currentTarget.open)}>
          <summary>定位本组原社会</summary>
          <p>
            {points.length} / {group.contribution_indices.length}{" "}
            条贡献有社会位置
          </p>
          {mapOpen && (
            <div className="predictive-member-map">
              <FrozenRecordMap
                points={points}
                label="本组原社会位置"
                viewport={viewport}
                onViewport={setViewport}
                onChoose={(key) => setPoint(key)}
              />
            </div>
          )}
          {point !== undefined && (
            <button
              type="button"
              onClick={() => openContribution(Number(point))}
            >
              回查所选社会原来源
            </button>
          )}
        </details>
      )}
      <label>
        搜索原成员
        <input
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setPage(0);
          }}
        />
      </label>
      <ul>
        {members
          .slice(current * PAGE, (current + 1) * PAGE)
          .map(({ index, row, name }) => (
            <li key={index}>
              <span>
                {name}
                {typeof row?.society_area_label === "string" && (
                  <small>{row.society_area_label}</small>
                )}
              </span>
              <button
                type="button"
                onClick={() => openContribution(index)}
                aria-label={
                  name.startsWith("原贡献 ") ? name : `查看 ${name} 的原来源`
                }
              >
                原来源
              </button>
            </li>
          ))}
      </ul>
      {!members.length && (
        <p>
          {group.contribution_indices.length
            ? "没有符合搜索的原成员。"
            : "此组没有保存的贡献。"}
        </p>
      )}
      {members.length > PAGE && (
        <nav className="prediction-controls" aria-label="原成员分页">
          <button
            type="button"
            disabled={!current}
            onClick={() => setPage(current - 1)}
          >
            上一页成员
          </button>
          <span>
            {current + 1} / {Math.ceil(members.length / PAGE)} ·{" "}
            {members.length} 条原贡献
          </span>
          <button
            type="button"
            disabled={(current + 1) * PAGE >= members.length}
            onClick={() => setPage(current + 1)}
          >
            下一页成员
          </button>
        </nav>
      )}
    </details>
  );
}
