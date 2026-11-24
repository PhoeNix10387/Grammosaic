import { savedMeasurementReason as reasonLabel } from "../samples/sampleReasons";
import { formatNumber, formatNumericText } from "../../shared/formatNumber";
import { useEffect, useMemo, useRef, useState } from "react";
import type { components } from "../../shared/api/generated";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { Icon } from "../../shared/Icon";
import { dragSelectedMark, ResearchElement } from "../../shared/ResearchElement";
import { operationLabel, TransformDistribution } from "./TransformEditor";
import "./TransformComparisonView.css";

type Comparison = components["schemas"]["TransformComparison"];
type Row = Comparison["rows"][number];
type Variable = Comparison["variables"][number];
type Value = Row["values"][string];
function reading(value: Value | undefined, isNumeric = false) {
  if (!value) return "无原观察";
  if (value.reason !== "usable") return reasonLabel(value.reason);
  const text = String(value.value ?? "—");
  return isNumeric ? formatNumericText(text) : text;
}
function numeric(value: Value | undefined): value is Value & { value: number } {
  return (
    value?.reason === "usable" &&
    typeof value.value === "number" &&
    Number.isFinite(value.value)
  );
}
function categoryKey(value: Value | undefined) {
  return JSON.stringify(
    value?.reason === "usable"
      ? ["value", value.value]
      : ["reason", value?.reason ?? "no_observation"],
  );
}
function categoryLabel(variable: Variable, value: Value | undefined) {
  if (variable.distribution.kind === "continuous") return reading(value, true);
  return value?.reason === "usable"
    ? (variable.distribution.categories?.find(
        (item) => item.code === String(value.value),
      )?.label ?? reading(value))
    : reading(value);
}
function groups(rows: Row[], variable: Variable) {
  const result = new Map<string, { key: string; label: string; rows: Row[] }>();
  for (const row of rows) {
    const value = row.values[variable.variable_id];
    const key = categoryKey(value);
    const group = result.get(key) ?? {
      key,
      label: categoryLabel(variable, value),
      rows: [] as Row[],
    };
    group.rows.push(row);
    result.set(key, group);
  }
  return [...result.values()];
}

export function TransformComparisonView({
  value,
  onSelection,
  selectedObjects,
  inputVariableId,
  onInputChange,
  researchId,
  onReferenceChange,
  referenceActive = true,
}: {
  value: Comparison;
  onSelection?: (keys: string[]) => void;
  selectedObjects?: string[];
  inputVariableId?: string;
  onInputChange?: (variableId: string) => void;
  researchId?: string;
  onReferenceChange?: (reference: ResearchObjectReference | null) => void;
  referenceActive?: boolean;
}) {
  const inputs = value.variables.filter(
    (variable) => variable.variable_id !== value.variable_id,
  );
  const [inputId, setInputId] = useState(inputs[0]?.variable_id ?? "");
  const [localSelection, setLocalSelection] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [reasonFilter, setReasonFilter] = useState("");
  const [hideMissing, setHideMissing] = useState(false);
  const [categoryQuery, setCategoryQuery] = useState("");
  const [categoryPage, setCategoryPage] = useState(0);
  const objectTable = useRef<HTMLDetailsElement>(null);
  const selection = selectedObjects ?? localSelection;
  const selected = new Set(selection);
  const source =
    inputs.find(
      (variable) => variable.variable_id === (inputVariableId ?? inputId),
    ) ?? inputs[0];
  const output = value.variables.find(
    (variable) => variable.variable_id === value.variable_id,
  );
  const reference = useMemo<ResearchObjectReference | null>(
    () =>
      source
        ? {
            kind: "transform",
            variable_id: value.variable_id,
            input_variable_id: source.variable_id,
            object_keys: selection.length ? selection : undefined,
          }
        : null,
    [source, value.variable_id, selection],
  );
  const referenceCallback = useRef(onReferenceChange);
  referenceCallback.current = onReferenceChange;
  useEffect(() => {
    referenceCallback.current?.(referenceActive ? reference : null);
  }, [referenceActive, reference]);
  useEffect(() => () => referenceCallback.current?.(null), []);
  if (!source || !output) return <p>没有可比较的原输入与实际产物。</p>;
  const choose = (rows: Row[]) => {
    const keys = [...new Set(rows.map((row) => row.object_key))];
    setLocalSelection(keys);
    onSelection?.(keys);
  };
  const sourceNumeric = source.distribution.kind === "continuous";
  const outputNumeric = output.distribution.kind === "continuous";
  const categorical = !sourceNumeric && !outputNumeric;
  const figureTitle = categorical ? "类别流向" : "同一对象的加工前后配对";
  const available = (variable: Variable, isNumeric: boolean, row: Row) => {
    const item = row.values[variable.variable_id];
    return isNumeric
      ? numeric(item)
      : item?.reason === "usable" && item.value != null;
  };
  const unavailable = new Map<string, Row[]>();
  if (!categorical) {
    for (const row of value.rows) {
      const issues = [
        !available(source, sourceNumeric, row) &&
          `原输入 · ${reading(row.values[source.variable_id], sourceNumeric)}`,
        !available(output, outputNumeric, row) &&
          `产物 · ${reading(row.values[output.variable_id], outputNumeric)}`,
      ].filter(Boolean);
      if (issues.length) {
        const label = issues.join("／");
        const rows = unavailable.get(label) ?? [];
        rows.push(row);
        unavailable.set(label, rows);
      }
    }
  }
  const filtered = (unavailable.get(reasonFilter) ?? value.rows).filter((row) =>
    `${row.name ?? row.object_key} ${row.object_key}`
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  const pageCount = Math.max(1, Math.ceil(filtered.length / 12));
  const currentPage = Math.min(page, pageCount - 1);
  const focused =
    selection.length === 1
      ? value.rows.find((row) => row.object_key === selection[0])
      : undefined;
  const flowRows = categorical && hideMissing
    ? value.rows.filter(row => available(source, false, row) && available(output, false, row))
    : value.rows;
  const left = groups(flowRows, source);
  const right = groups(flowRows, output);
  const categoryFilter = (items: ReturnType<typeof groups>) =>
    items.filter((group) =>
      group.label.toLowerCase().includes(categoryQuery.toLowerCase()),
    );
  const matchedTargets = new Set(
    categoryFilter(right).map((group) => group.key),
  );
  const leftFiltered = sourceNumeric
    ? []
    : categorical
      ? left.filter(
          (group) =>
            group.label.toLowerCase().includes(categoryQuery.toLowerCase()) ||
            group.rows.some((row) =>
              matchedTargets.has(categoryKey(row.values[output.variable_id])),
            ),
        )
      : categoryFilter(
          left.filter((group) => available(source, false, group.rows[0])),
        );
  const rightFiltered = outputNumeric
    ? []
    : categoryFilter(
        categorical
          ? right
          : right.filter((group) => available(output, false, group.rows[0])),
      );
  const categoryPageSize = categorical ? 14 : 10;
  const categoryPages = Math.max(
    1,
    Math.ceil(
      (categorical
        ? leftFiltered.length
        : Math.max(leftFiltered.length, rightFiltered.length)) /
        categoryPageSize,
    ),
  );
  const catPage = Math.min(categoryPage, categoryPages - 1);
  const leftVisible = leftFiltered.slice(
    catPage * categoryPageSize,
    (catPage + 1) * categoryPageSize,
  );
  const connectedTargets = new Set(
    leftVisible.flatMap((group) =>
      group.rows.map((row) => categoryKey(row.values[output.variable_id])),
    ),
  );
  const rightVisible = categorical
    ? right.filter((group) => connectedTargets.has(group.key))
    : rightFiltered.slice(
        catPage * categoryPageSize,
        (catPage + 1) * categoryPageSize,
      );
  const flowRowHeight = 48;
  const flowHeight =
    Math.max(1, leftVisible.length, rightVisible.length) * flowRowHeight;
  const flows = new Map<string, { a: number; b: number; rows: Row[] }>();
  if (categorical)
    for (const row of flowRows) {
      const a = leftVisible.findIndex(
        (group) => group.key === categoryKey(row.values[source.variable_id]),
      );
      const b = rightVisible.findIndex(
        (group) => group.key === categoryKey(row.values[output.variable_id]),
      );
      if (a < 0 || b < 0) continue;
      const key = `${a}:${b}`;
      const flow = flows.get(key) ?? { a, b, rows: [] as Row[] };
      flow.rows.push(row);
      flows.set(key, flow);
    }
  const axis = (
    variable: Variable,
    isNumeric: boolean,
    start: number,
    end: number,
  ) => {
    if (isNumeric) {
      const values = value.rows
        .map((row) => row.values[variable.variable_id])
        .filter(numeric)
        .map((item) => item.value);
      const low = values.length ? Math.min(...values) : 0;
      const high = values.length ? Math.max(...values) : 0;
      return {
        position: (row: Row) => {
          const item = row.values[variable.variable_id];
          return numeric(item)
            ? low === high
              ? (start + end) / 2
              : start + ((end - start) * (item.value - low)) / (high - low)
            : null;
        },
        ticks: values.length
          ? low === high
            ? [{ label: formatNumber(low), position: (start + end) / 2 }]
            : [
                { label: formatNumber(low), position: start },
                { label: formatNumber(high), position: end },
              ]
          : [],
      };
    }
    const categories = variable === source ? leftVisible : rightVisible;
    return {
      position: (row: Row) => {
        const i = categories.findIndex(
          (item) => item.key === categoryKey(row.values[variable.variable_id]),
        );
        return i < 0
          ? null
          : start +
              ((end - start) * (i + 0.5)) / Math.max(1, categories.length);
      },
      ticks: categories.map((item, i) => ({
        label: item.label,
        position: start + ((end - start) * (i + 0.5)) / categories.length,
      })),
    };
  };
  const x = axis(source, sourceNumeric, 160, 700);
  const y = axis(output, outputNumeric, 340, 45);
  const plottedRows = value.rows.filter(
    (row) => x.position(row) !== null && y.position(row) !== null,
  );
  const unavailableCount = [...unavailable.values()].reduce(
    (count, rows) => count + rows.length,
    0,
  );
  const flowCount = [...flows.values()].reduce(
    (count, flow) => count + flow.rows.length,
    0,
  );
  const maxFlow = Math.max(
    1,
    ...[...flows.values()].map((flow) => flow.rows.length),
  );
  const objectLabel =
    value.unit === "original_language_record"
      ? "原语言"
      : value.unit === "original_society_record"
        ? "原社会"
        : "原对象";
  const flowLabels = (
    items: ReturnType<typeof groups>,
    side: "来源" | "目标",
  ) => (
    <div
      className="comparison-flow-labels"
      style={{ gridAutoRows: flowRowHeight }}
    >
      {items.map((group) => (
        <button
          key={group.key}
          type="button"
          aria-pressed={group.rows.some((row) => selected.has(row.object_key))}
          aria-label={`${side}类别 ${group.label}：${group.rows.length} 个原对象`}
          title={group.label}
          onClick={() => choose(group.rows)}
        >
          <span>{group.label}</span>
          <strong>{group.rows.length}</strong>
        </button>
      ))}
    </div>
  );
  const detailValue = (variable: Variable, label: string) => {
    const item = focused?.values[variable.variable_id];
    return (
      <div key={variable.variable_id}>
        <dt>
          {label} · {variable.name}
        </dt>
        <dd>
          <strong>{categoryLabel(variable, item)}</strong>
          {item?.reason === "usable" && variable.measurement_unit && (
            <small>{variable.measurement_unit}</small>
          )}
          {!!item?.observations.length && (
            <ul>
              {item.observations.map((observation, i) => (
                <li key={i}>
                  观察 {observation.observation_id ?? "无编号"} · 原值{" "}
                  {String(observation.raw_value ?? observation.value ?? "—")} ·
                  原编码 {String(observation.raw_code ?? "—")} · 状态{" "}
                  {reasonLabel(observation.status)}
                  {observation.transform_reason
                    ? ` · ${reasonLabel(observation.transform_reason)}`
                    : ""}
                </li>
              ))}
            </ul>
          )}
        </dd>
      </div>
    );
  };
  return (
    <section
      className="saved-transform-comparison"
      aria-label="加工前后联动比较"
    >
      <figure className="comparison-figure" onMouseDownCapture={e => dragSelectedMark(e, researchId, selection.length ? reference : null)}>
        <figcaption>
          <div className="comparison-caption">
            <h4 aria-label={figureTitle}>
              {researchId ? (
                <ResearchElement
                  researchId={researchId}
                  reference={reference}
                  label={figureTitle}
                  detail="拖入助手讨论"
                />
              ) : (
                figureTitle
              )}
            </h4>
            <p>
              {categorical
                ? "从左侧原类别读到右侧新类别。连线越宽，经过该对应的原对象越多。"
                : "每个点对应一个原对象。横轴为原输入，纵轴为已保存产物。"}
            </p>
          </div>
          <div className="comparison-figure-tools">
            {categorical && <label><input type="checkbox" checked={hideMissing} onChange={e => {setHideMissing(e.target.checked); setCategoryPage(0);}}/>隐藏缺失值</label>}
            {(!sourceNumeric || !outputNumeric) && (
              <input
                aria-label="搜索比较类别"
                placeholder="搜索类别或状态"
                value={categoryQuery}
                onChange={(event) => {
                  setCategoryQuery(event.target.value);
                  setCategoryPage(0);
                }}
              />
            )}
            {categoryPages > 1 && (
              <div
                className="comparison-pagination"
                role="group"
                aria-label="类别分页"
              >
                <button
                  className="icon-button"
                  type="button"
                  aria-label="上一组类别"
                  title="上一组类别"
                  disabled={catPage === 0}
                  onClick={() => setCategoryPage(catPage - 1)}
                >
                  <Icon name="chevron-left" size={16} />
                </button>
                <span>
                  {catPage + 1} / {categoryPages}
                </span>
                <button
                  className="icon-button"
                  type="button"
                  aria-label="下一组类别"
                  title="下一组类别"
                  disabled={catPage + 1 >= categoryPages}
                  onClick={() => setCategoryPage(catPage + 1)}
                >
                  <Icon name="chevron-right" size={16} />
                </button>
              </div>
            )}
          </div>
        </figcaption>
        <div className="comparison-variable-headings">
          <div className="comparison-material">
            <small>加工前 · 原材料</small>
            <strong>{source.name}</strong>
            {source.measurement_unit && <span>{source.measurement_unit}</span>}
            {inputs.length > 1 && (
              <label>
                比较输入
                <select
                  value={source.variable_id}
                  onChange={(event) => {
                    setInputId(event.target.value);
                    onInputChange?.(event.target.value);
                    setCategoryPage(0);
                    setReasonFilter("");
                    setPage(0);
                  }}
                >
                  {inputs.map((input) => (
                    <option key={input.variable_id} value={input.variable_id}>
                      {input.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          <div className="comparison-operation">
            <small>加工方法</small>
            <strong>{operationLabel[value.method.kind]}</strong>
            <Icon name="arrow-right" />
          </div>
          <div className="comparison-material">
            <small>加工后 · 已保存的新材料</small>
            <strong>{output.name}</strong>
            {output.measurement_unit && <span>{output.measurement_unit}</span>}
          </div>
          {inputs.length > 1 && (
            <p className="comparison-input-note">
              此产物来自 {inputs.length} 项原输入。切换比较输入只改变图中读法。
            </p>
          )}
        </div>
        <div className="comparison-plot">
          {categorical ? (
            <>
              {flows.size ? (
                <div className="comparison-flow">
                  <span className="comparison-flow-heading">原类别</span>
                  <span className="comparison-flow-heading">新类别</span>
                  {flowLabels(leftVisible, "来源")}
                  <svg
                    viewBox={`0 0 100 ${flowHeight}`}
                    preserveAspectRatio="none"
                    style={{ height: flowHeight }}
                    className="comparison-main-chart comparison-flow-chart"
                    aria-label="类别流向，线宽表示原对象数"
                  >
                    {[...flows.entries()].map(([key, flow]) => {
                      const from = (flow.a + 0.5) * flowRowHeight;
                      const to = (flow.b + 0.5) * flowRowHeight;
                      const label = `${leftVisible[flow.a].label} → ${rightVisible[flow.b].label}：${flow.rows.length} 个原对象`;
                      return (
                        <path
                          key={key}
                          role="button"
                          tabIndex={0}
                          aria-label={label}
                          aria-pressed={flow.rows.some((row) =>
                            selected.has(row.object_key),
                          )}
                          d={`M 0 ${from} C 44 ${from},56 ${to},100 ${to}`}
                          strokeWidth={(28 * flow.rows.length) / maxFlow}
                          vectorEffect="non-scaling-stroke"
                          className={
                            flow.rows.some((row) =>
                              selected.has(row.object_key),
                            )
                              ? "is-selected"
                              : ""
                          }
                          onClick={() => choose(flow.rows)}
                          onKeyDown={(event) => {
                            if (event.key === "Enter" || event.key === " ") {
                              event.preventDefault();
                              choose(flow.rows);
                            }
                          }}
                        >
                          <title>{label}</title>
                        </path>
                      );
                    })}
                  </svg>
                  {flowLabels(rightVisible, "目标")}
                </div>
              ) : (
                <p className="comparison-paired-note">
                  {value.rows.length
                    ? "当前显示条件下没有可绘制的对象。"
                    : "这份加工记录没有可对照的原对象。"}
                </p>
              )}
              {flowCount > 0 && flowCount < value.rows.length && (
                <p className="comparison-paired-note">
                  当前流向含 {flowCount}{" "}
                  / {value.rows.length} 个原对象。
                </p>
              )}
            </>
          ) : (
            <div className="comparison-paired-overview">
              <div className="comparison-axis-name">
                纵轴 · {output.name}
                {output.measurement_unit
                  ? `（${output.measurement_unit}）`
                  : ""}
              </div>
              <svg
                viewBox="0 0 760 400"
                className="comparison-main-chart"
                aria-label="原对象加工前后配对图"
              >
                <line x1="160" x2="700" y1="350" y2="350" />
                <line x1="150" x2="150" y1="40" y2="350" />
                {x.ticks.map((tick, i) => (
                  <text key={i} x={tick.position} y="375" textAnchor="middle">
                    {tick.label}
                  </text>
                ))}
                {y.ticks.map((tick, i) => (
                  <text key={i} x="140" y={tick.position + 4} textAnchor="end">
                    {tick.label}
                  </text>
                ))}
                {[...plottedRows]
                  .sort(
                    (a, b) =>
                      Number(selected.has(a.object_key)) -
                      Number(selected.has(b.object_key)),
                  )
                  .map((row) => (
                    <circle
                      key={row.object_key}
                      cx={x.position(row)!}
                      cy={y.position(row)!}
                      r={selected.has(row.object_key) ? 7 : 4}
                      className={
                        selected.has(row.object_key) ? "is-selected" : ""
                      }
                      role="button"
                      tabIndex={0}
                      aria-pressed={selected.has(row.object_key)}
                      aria-label={`选择对象 ${row.name ?? row.object_key}（${row.object_key}）`}
                      onClick={() => choose([row])}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          choose([row]);
                        }
                      }}
                    >
                      <title>
                        {row.name ?? row.object_key} ·{" "}
                        {categoryLabel(source, row.values[source.variable_id])}{" "}
                        →{" "}
                        {categoryLabel(output, row.values[output.variable_id])}
                      </title>
                    </circle>
                  ))}
              </svg>
              <div className="comparison-axis-name comparison-axis-x">
                横轴 · {source.name}
                {source.measurement_unit
                  ? `（${source.measurement_unit}）`
                  : ""}
              </div>
              <p className="comparison-paired-note">
                当前配对 {plottedRows.length} 个原对象。
                {unavailableCount > 0 &&
                  `${unavailableCount} 个对象因数值未可用或缺少有效类别而留在对象列表。`}
                {value.rows.length > plottedRows.length + unavailableCount &&
                  `另有 ${value.rows.length - plottedRows.length - unavailableCount} 个配对在当前类别之外。`}
              </p>
            </div>
          )}
        </div>
        {selected.size > 0 && (
          <div className="comparison-selection">
            <span>
              已选 {selected.size} 个{objectLabel}
            </span>
            <button
              className="text-button"
              type="button"
              onClick={() => choose([])}
            >
              清除选择
            </button>
          </div>
        )}
      </figure>
      {!categorical && (
        <div className="comparison-distributions" aria-label="加工前后的分布">
          <div>
            <small>加工前分布</small>
            <TransformDistribution
              value={source.distribution}
              label={source.name}
              unit={source.measurement_unit}
            />
          </div>
          <div>
            <small>加工后分布</small>
            <TransformDistribution
              value={output.distribution}
              label={output.name}
              unit={output.measurement_unit}
            />
          </div>
        </div>
      )}
      {unavailable.size > 0 && (
        <details className="comparison-unavailable">
          <summary>无法配对的对象 · {unavailableCount}</summary>
          <div className="comparison-reason-list">
            {[...unavailable].map(([label, rows]) => (
              <button
                type="button"
                aria-pressed={reasonFilter === label}
                key={label}
                onClick={() => {
                  setReasonFilter(reasonFilter === label ? "" : label);
                  setQuery("");
                  setPage(0);
                  choose(reasonFilter === label ? [] : rows);
                  if (reasonFilter !== label && objectTable.current)
                    objectTable.current.open = true;
                }}
              >
                <span>{label}</span>
                <span className="comparison-reason-count">
                  {" "}
                  · {rows.length}
                </span>
              </button>
            ))}
          </div>
        </details>
      )}
      {focused && (
        <section
          className="comparison-object-detail"
          aria-label="原对象全部组成与结果"
        >
          <h4 title={focused.object_key}>{focused.name ?? "未命名对象"}</h4>
          <div className="comparison-detail-values">
            <dl>{inputs.map((variable) => detailValue(variable, "原输入"))}</dl>
            <Icon name="arrow-right" />
            <dl>{detailValue(output, "产物")}</dl>
          </div>
        </section>
      )}
      <details className="comparison-object-reading" ref={objectTable}>
        <summary>
          <strong>逐个对象对照</strong>
          <span>
            {value.rows.length} 个{objectLabel}
          </span>
        </summary>
        <div className="comparison-object-table">
          <div className="comparison-toolbar">
            <input
              aria-label="搜索比较对象"
              placeholder="搜索原对象名称或身份"
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setPage(0);
              }}
            />
            <button
              className="text-button"
              type="button"
              onClick={() => choose(filtered)}
            >
              选择搜索结果 · {filtered.length}
            </button>
            {pageCount > 1 && (
              <div
                className="comparison-pagination"
                role="group"
                aria-label="对象分页"
              >
                <button
                  className="icon-button"
                  type="button"
                  aria-label="上一页对象"
                  title="上一页对象"
                  disabled={!currentPage}
                  onClick={() => setPage(currentPage - 1)}
                >
                  <Icon name="chevron-left" size={16} />
                </button>
                <span>
                  {currentPage + 1} / {pageCount}
                </span>
                <button
                  className="icon-button"
                  type="button"
                  aria-label="下一页对象"
                  title="下一页对象"
                  disabled={currentPage + 1 >= pageCount}
                  onClick={() => setPage(currentPage + 1)}
                >
                  <Icon name="chevron-right" size={16} />
                </button>
              </div>
            )}
          </div>
          {filtered.length ? (
            <div className="comparison-objects">
              <div className="comparison-object-columns" aria-hidden="true">
                <span>对象</span>
                <span>加工前</span>
                <span />
                <span>加工后</span>
              </div>
              {filtered
                .slice(currentPage * 12, currentPage * 12 + 12)
                .map((row) => (
                  <button
                    key={row.object_key}
                    title={row.object_key}
                    type="button"
                    className="comparison-object-columns"
                    aria-pressed={selected.has(row.object_key)}
                    onClick={() => choose([row])}
                  >
                    <strong>{row.name ?? "未命名对象"}</strong>
                    <span>
                      {categoryLabel(source, row.values[source.variable_id])}
                    </span>
                    <span className="comparison-row-arrow">→</span>
                    <span>
                      {categoryLabel(output, row.values[output.variable_id])}
                    </span>
                  </button>
                ))}
            </div>
          ) : (
            <p className="comparison-paired-note">没有匹配的原对象。</p>
          )}
        </div>
      </details>
      {value.conditions.length > 0 && (
        <details className="comparison-conditions">
          <summary>当前比较条件</summary>
          <ul>
            {value.conditions.map((condition, i) => (
              <li key={i}>{condition}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
