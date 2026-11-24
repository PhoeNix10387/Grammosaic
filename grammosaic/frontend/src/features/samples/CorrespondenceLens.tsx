import { explorationColumnId } from "./explorationColumns";
import { formatNumber, formatNumericText } from "../../shared/formatNumber";
import { useState } from "react";
import type { ExplorationResult } from "../../shared/api/workspace";
import { availabilityColors, plotColors } from "../../shared/scientificVisuals";
import {
  observationAvailability,
  selectionExcludedSite,
  spatialNumericBounds,
  spatialPointColor,
} from "./explorationMap";
import { availabilityLabel } from "./wideMap";
import "./CorrespondenceLens.css";

type Observation = ExplorationResult["observations"][number];
type Variable = ExplorationResult["variables"][number];
export interface CorrespondenceLensProps {
  data: ExplorationResult;
  languageKey: string;
  selected: string[];
  /** Click replaces with this site's exact originals; Ctrl/Meta/Shift toggles them. */
  onSelection: (keys: string[], operation: "replace" | "toggle") => void;
  name: (variableId: string) => string;
}
const PAGE_SIZE = 6;
function weightLabel(weight: number, count: number | null) {
  if (
    count != null &&
    Number.isInteger(count) &&
    count > 0 &&
    weight === 1 / count
  )
    return `1/${count}`;
  return formatNumber(weight);
}

function Measurement({
  rows,
  reason,
  label,
  color,
}: {
  rows: Observation[];
  reason?: string;
  label: (row: Observation) => string;
  color: (row: Observation) => string;
}) {
  if (!rows.length)
    return (
      <span className="correspondence-absent">
        {reason
          ? (availabilityLabel[reason as Observation["status"]] ?? reason)
          : "当前读取未含原观察"}
      </span>
    );
  const duplicate =
    rows.length > 1 || rows.some((row) => row.unit_observation_count > 1);
  return (
    <div className="correspondence-measurement">
      {duplicate && <strong>多个原观察，未确定</strong>}
      {rows.map((row, index) => (
        <details key={`${row.observation_id}:${index}`}>
          <summary>
            <i
              style={{
                background: duplicate
                  ? availabilityColors.unresolved
                  : color(row),
              }}
            />
            {row.value == null ? availabilityLabel[row.status] : label(row)}
            {!duplicate && row.unit_usable && row.selection_eligible === false
              ? " · 未纳入"
              : row.value != null && row.status !== "usable"
                ? ` · ${availabilityLabel[row.status]}`
                : ""}
          </summary>
          <div className="correspondence-raw">
            <span>
              {row.source}
              {row.source_version ? ` · ${row.source_version}` : ""} ·{" "}
              {availabilityLabel[row.status]}
            </span>
            <span>
              原值：
              {typeof row.raw_value === "string" ||
              typeof row.raw_value === "number"
                ? String(row.raw_value)
                : row.value == null
                  ? "—"
                  : String(row.value)}
            </span>
            {row.transform_reason && <span>{row.transform_reason}</span>}
          </div>
        </details>
      ))}
    </div>
  );
}
function Definition({
  variable,
  label,
}: {
  variable: Variable;
  label: string;
}) {
  return (
    <details className="correspondence-definition">
      <summary>{label}</summary>
      <p>{variable.measurement?.definition || "当前来源未提供定义正文"}</p>
      <small>{variable.measurement?.name}</small>
    </details>
  );
}
export function CorrespondenceLens({
  data,
  languageKey,
  selected,
  onSelection,
  name,
}: CorrespondenceLensProps) {
  const [paging, setPaging] = useState({ languageKey, page: 0, column: 0 });
  const page = paging.languageKey === languageKey ? paging.page : 0;
  const column = paging.languageKey === languageKey ? paging.column : 0;
  const languageRows = data.observations.filter(
    (row) =>
      row.object_key === languageKey && row.unit === "original_language_record",
  );
  const languageVariables = data.variables.filter(
    (item) => item.unit === "original_language_record",
  );
  const societyVariables = data.variables.filter(
    (item) => item.unit === "original_society_record",
  );
  const sites = (data.descriptive.sample_sites ?? []).filter(
    (site) => site.language_key === languageKey,
  );
  const societies = sites.filter((site) => site.society_key !== null);
  const visible = societies.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const variable = societyVariables[column] ?? societyVariables[0];
  const rowsFor = (societyKey: string | null) =>
    data.observations.filter(
      (row) =>
        row.object_key === societyKey && row.unit === "original_society_record",
    );
  const distribution = data.descriptive.variables?.find(
    (item) =>
      explorationColumnId(item) ===
      (variable ? explorationColumnId(variable) : ""),
  );
  const continuous =
    distribution?.kind === "continuous" ||
    variable?.distribution_kind === "continuous";
  const numericValues = societies.flatMap((site) => {
    const rows = rowsFor(site.society_key).filter(
      (row) =>
        explorationColumnId(row) ===
        (variable ? explorationColumnId(variable) : ""),
    );
    return rows.length === 1 &&
      observationAvailability(rows[0]) === "usable" &&
      typeof rows[0].value === "number" &&
      Number.isFinite(rows[0].value)
      ? [rows[0].value]
      : [];
  });
  const savedBounds = spatialNumericBounds(distribution);
  const [minimum, maximum] =
    savedBounds ??
    (numericValues.length
      ? [Math.min(...numericValues), Math.max(...numericValues)]
      : [null, null]);
  const graphHeight = Math.max(180, visible.length * 108);
  const languageName =
    languageRows.find((row) => row.name)?.name ?? "语言（当前读取未含名称）";
  const located = languageRows.some(
    (row) => row.latitude != null && row.longitude != null,
  );
  const valueColor = (row: Observation) => {
    const distribution = data.descriptive.variables?.find(
      (item) => explorationColumnId(item) === explorationColumnId(row),
    );
    const variable = data.variables.find(
      (item) => explorationColumnId(item) === explorationColumnId(row),
    );
    return spatialPointColor(
      row,
      distribution,
      "value",
      distribution?.kind === "continuous" ||
        variable?.distribution_kind === "continuous",
    );
  };
  const valueLabel = (row: Observation) => {
    const item = data.variables.find(
      (item) => explorationColumnId(item) === explorationColumnId(row),
    );
    const distribution = data.descriptive.variables?.find(
      (item) => explorationColumnId(item) === explorationColumnId(row),
    );
    const code = item?.measurement?.value_domain.categories?.find(
      (item) =>
        String(item.code) === String(row.value) ||
        (row.raw_code != null && String(item.code) === String(row.raw_code)),
    );
    if (typeof code?.label === "string") {
      return typeof code.description === "string" &&
        code.description !== code.label &&
        code.label.trim() !== "" &&
        Number.isFinite(Number(code.label))
        ? `${code.label} · ${code.description}`
        : code.label;
    }
    const text = String(row.value);
    return (
      distribution?.categories?.find((item) => item.code === text)?.label ??
      (distribution?.kind === "continuous" ||
      item?.distribution_kind === "continuous"
        ? formatNumericText(text)
        : text)
    );
  };
  const navigate = (nextPage: number, nextColumn: number) =>
    setPaging({ languageKey, page: nextPage, column: nextColumn });
  return (
    <section className="correspondence-lens" aria-label="语言与社会对应明细">
      <p className="correspondence-summary">
        当前范围 {societies.length} 个对应社会 · 共同可用{" "}
        {societies.filter((site) => site.common_usable === true).length} ·
        共同可用性未知{" "}
        {societies.filter((site) => site.common_usable === null).length}
      </p>
      {!societies.length && (
        <p>
          当前范围无对应社会记录。
          {sites.some((site) => site.society_key === null)
            ? "已保留无社会连接的语言。"
            : "当前读取未提供连接，不能据此推断其他范围。"}
        </p>
      )}
      {variable && (
        <div className="correspondence-toolbar">
          <label>
            社会测量{" "}
            <select
              aria-label="社会测量"
              value={explorationColumnId(variable)}
              onChange={(event) =>
                navigate(
                  page,
                  societyVariables.findIndex(
                    (item) => explorationColumnId(item) === event.target.value,
                  ),
                )
              }
            >
              {societyVariables.map((item) => (
                <option
                  key={explorationColumnId(item)}
                  value={explorationColumnId(item)}
                >
                  {name(explorationColumnId(item))}
                </option>
              ))}
            </select>
          </label>
          <Definition variable={variable} label="当前测量定义" />
          <small>
            {continuous
              ? minimum == null
                ? "当前范围没有可定位的连续值"
                : `同轴范围：${formatNumber(minimum)} — ${formatNumber(maximum)}（${savedBounds ? "原变量分布" : "当前语言全部对应社会"}）`
              : "色块表示原类别；斜线表示缺失，虚线框表示未确定"}
          </small>
        </div>
      )}
      <p className="correspondence-note">
        连线表示来源已有对应；多个社会不代表多个独立语言响应。点选社会联动其他视图。
      </p>
      <div className="correspondence-graph" style={{ minHeight: graphHeight }}>
        <div
          className="correspondence-language"
          style={{ maxHeight: graphHeight }}
        >
          <h3>{languageName}</h3>
          <small>语言原观察{!located && " · 无语言坐标"}</small>
          {languageVariables.map((variable) => (
            <div
              className="correspondence-language-value"
              key={explorationColumnId(variable)}
            >
              <Definition
                variable={variable}
                label={name(explorationColumnId(variable))}
              />
              <Measurement
                label={valueLabel}
                color={valueColor}
                rows={languageRows.filter(
                  (row) =>
                    explorationColumnId(row) === explorationColumnId(variable),
                )}
              />
            </div>
          ))}
        </div>

        <svg
          className="correspondence-links"
          style={{ height: graphHeight }}
          viewBox={`0 0 100 ${graphHeight}`}
          preserveAspectRatio="none"
          aria-label="原语言与社会对应连线"
          role="img"
        >
          {visible.map((site, index) => (
            <path
              key={`${site.society_key}:${index}`}
              className={
                selected.includes(site.society_key!) ? "is-selected" : ""
              }
              d={`M 0 ${graphHeight / 2} C 48 ${graphHeight / 2}, 52 ${index * 108 + 54}, 100 ${index * 108 + 54}`}
            />
          ))}
        </svg>
        <div className="correspondence-nodes">
          {visible.map((site, index) => {
            const rows = rowsFor(site.society_key).filter(
              (row) =>
                explorationColumnId(row) ===
                (variable ? explorationColumnId(variable) : ""),
            );
            const duplicate =
              rows.length > 1 ||
              rows.some((row) => row.unit_observation_count > 1);
            const row = rows[0];
            const status: string = duplicate
              ? "unresolved"
              : (row?.status ??
                site.reasons?.[
                  (variable ? explorationColumnId(variable) : "") ?? ""
                ] ??
                "absent");
            const state =
              duplicate || !row ? "unresolved" : observationAvailability(row);
            const usable = row && state === "usable";
            const label =
              rowsFor(site.society_key).find((item) => item.name)?.name ??
              site.name;
            const position =
              usable &&
              typeof row.value === "number" &&
              minimum != null &&
              maximum != null
                ? maximum === minimum
                  ? 50
                  : 100 *
                    Math.max(
                      0,
                      Math.min(1, (row.value - minimum) / (maximum - minimum)),
                    )
                : null;
            return (
              <article
                className="correspondence-society"
                key={`${site.society_key}:${index}`}
              >
                <button
                  className="correspondence-select"
                  title={label}
                  disabled={!site.object_keys.length}
                  aria-pressed={selected.includes(site.society_key!)}
                  onClick={(event) =>
                    onSelection(
                      [...site.object_keys],
                      event.ctrlKey || event.metaKey || event.shiftKey
                        ? "toggle"
                        : "replace",
                    )
                  }
                >
                  {label}
                </button>
                <div className="correspondence-value" data-state={state}>
                  {continuous && usable && position != null ? (
                    <span
                      className="correspondence-axis"
                      aria-label={`连续值 ${valueLabel(row)}；范围 ${formatNumber(minimum)} 至 ${formatNumber(maximum)}`}
                    >
                      <i
                        style={{
                          left: `${position}%`,
                          background: valueColor(row),
                        }}
                      />
                    </span>
                  ) : (
                    <i
                      className="correspondence-swatch"
                      style={{
                        backgroundColor: usable
                          ? valueColor(row)
                          : state === "excluded_by_selection"
                            ? plotColors.axis
                            : availabilityColors[state],
                      }}
                    />
                  )}
                  <span>
                    {duplicate
                      ? "多个原观察，未确定"
                      : row
                        ? row.value == null
                          ? availabilityLabel[row.status]
                          : valueLabel(row)
                        : (availabilityLabel[status as Observation["status"]] ??
                          (status === "absent"
                            ? "当前读取未含原观察"
                            : status))}
                    {row && row.value != null && !usable && !duplicate
                      ? ` · ${state === "excluded_by_selection" ? "未纳入" : availabilityLabel[row.status]}`
                      : ""}
                  </span>
                </div>
                <small>
                  {selectionExcludedSite(site)
                    ? "未纳入"
                    : site.common_usable === true
                      ? "共同可用"
                      : site.common_usable === false
                        ? "非共同可用"
                        : "共同可用性未知"}
                  {" · "}
                  <span
                    title={`贡献／描述权重 ${site.weight == null ? "未定" : formatNumber(site.weight)}；完整社会数 ${site.complete_societies ?? "未知"}`}
                  >
                    {site.weight == null
                      ? "权重未定"
                      : `贡献权重 ${weightLabel(site.weight, site.complete_societies)}`}
                  </span>
                </small>
              </article>
            );
          })}
        </div>
      </div>
      {societies.length > PAGE_SIZE && (
        <footer>
          <button disabled={!page} onClick={() => navigate(page - 1, column)}>
            上一组社会
          </button>
          <span>
            {page + 1} / {Math.ceil(societies.length / PAGE_SIZE)}
          </span>
          <button
            disabled={(page + 1) * PAGE_SIZE >= societies.length}
            onClick={() => navigate(page + 1, column)}
          >
            下一组社会
          </button>
        </footer>
      )}
      {!!visible.length && (
        <details className="correspondence-all-details">
          <summary>原观察与全部测量（本页社会）</summary>
          {visible.map((site, index) => (
            <section key={`${site.society_key}:${index}`}>
              <h4>
                {rowsFor(site.society_key).find((row) => row.name)?.name ??
                  site.name}
              </h4>
              <small>
                原社会：{site.society_key} · 完整社会数{" "}
                {site.complete_societies ?? "未知"}
              </small>
              {societyVariables.map((item) => (
                <div
                  className="correspondence-detail-value"
                  key={explorationColumnId(item)}
                >
                  <Definition
                    variable={item}
                    label={name(explorationColumnId(item))}
                  />
                  <Measurement
                    label={valueLabel}
                    color={valueColor}
                    rows={rowsFor(site.society_key).filter(
                      (row) =>
                        explorationColumnId(row) === explorationColumnId(item),
                    )}
                    reason={site.reasons?.[explorationColumnId(item)]}
                  />
                </div>
              ))}
            </section>
          ))}
        </details>
      )}
    </section>
  );
}
