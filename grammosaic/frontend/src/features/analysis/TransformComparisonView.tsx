import { sampleReason as reasonLabel } from "../samples/sampleReasons";
import { formatNumber, formatNumericText } from "../../shared/formatNumber";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import type { components } from "../../shared/api/generated";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { categoryFlowLayout } from "./categoryFlowLayout";
import { availabilityColors } from "../../shared/scientificVisuals";
import { Icon } from "../../shared/Icon";
import { CiteSelection, dragSelectedMark, ResearchElement } from "../../shared/ResearchElement";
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
function groups(rows: Row[], variable: Variable, binary?: { event: string }) {
  const result = new Map<string, { key: string; label: string; definition: string; unavailable: boolean; rows: Row[] }>();
  for (const row of rows) {
    const value = row.values[variable.variable_id];
    const key = categoryKey(value);
    let group = result.get(key);
    if (!group) {
      const definition = categoryLabel(variable, value);
      const code = value?.reason === "usable" ? String(value.value) : "";
      let label = definition;
      if (binary && code === "0") label = "0 · 其余有效类别";
      if (binary && code === "1") label = `1 · ${binary.event}`;
      group = { key, label, definition, unavailable: value?.reason !== "usable", rows: [] };
      result.set(key, group);
    }
    group.rows.push(row);
  }
  // A missing record can occur anywhere in the source file. Keep its band
  // below the substantive categories on both sides, preserving their order.
  return [...result.values()].sort((a, b) => Number(a.unavailable) - Number(b.unavailable));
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
  // The list keeps the group opened for inspection while an individual row is in focus.
  const [listFilter, setListFilter] = useState<string | ReadonlySet<string>>("");
  const [hideMissing, setHideMissing] = useState(false);
  const [categoryQuery, setCategoryQuery] = useState("");
  const [categoryPage, setCategoryPage] = useState(0);
  const objectTable = useRef<HTMLDetailsElement>(null);
  const rowDetail = useRef<HTMLElement>(null);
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
  useLayoutEffect(() => {
    referenceCallback.current?.(referenceActive ? reference : null);
  }, [referenceActive, reference]);
  useLayoutEffect(() => () => referenceCallback.current?.(null), []);
  if (!source || !output) return <p>没有可比较的原输入与实际产物。</p>;
  const choose = (rows: Row[]) => {
    const keys = [...new Set(rows.map((row) => row.object_key))];
    setLocalSelection(keys);
    onSelection?.(keys);
  };
  const showRows = (filter: string | ReadonlySet<string>) => {
    setListFilter(filter);
    setQuery("");
    setPage(0);
  };
  const chooseFromFigure = (rows: Row[]) => {
    if (listFilter) showRows("");
    choose(rows);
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
  const reviewing = typeof listFilter !== "string";
  const listed = reviewing
    ? value.rows.filter(row => listFilter.has(row.object_key))
    : unavailable.get(listFilter) ?? value.rows;
  const filtered = listed.filter((row) =>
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
  const left = sourceNumeric ? [] : groups(flowRows, source);
  const selectedCodes = value.method.kind === "binary" ? value.method.selected_codes : [];
  const singleEvent = selectedCodes.length === 1
    ? source.distribution.categories?.find((item) => item.code === selectedCodes[0])?.label
    : undefined;
  const right = outputNumeric ? [] : groups(flowRows, output, selectedCodes.length ? { event: singleEvent || "所选类别" } : undefined);
  const binaryLabels = new Map(selectedCodes.length ? right.map(group => [group.key, group.label]) : []);
  const outputValue = (item: Value | undefined) =>
    binaryLabels.get(categoryKey(item)) ?? categoryLabel(output, item);
  const categoryFilter = (items: ReturnType<typeof groups>) =>
    items.filter((group) =>
      [group.label, group.definition].some(text => text.toLowerCase().includes(categoryQuery.toLowerCase())),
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
  if (categorical) {
    const sourceIndex = new Map(leftVisible.map((group, i) => [group.key, i]));
    const targetIndex = new Map(rightVisible.map((group, i) => [group.key, i]));
    for (const row of flowRows) {
      const a = sourceIndex.get(categoryKey(row.values[source.variable_id]));
      const b = targetIndex.get(categoryKey(row.values[output.variable_id]));
      if (a == null || b == null) continue;
      const key = `${a}:${b}`;
      const flow = flows.get(key) ?? { a, b, rows: [] as Row[] };
      flow.rows.push(row);
      flows.set(key, flow);
    }
  }
  const { targetSlots, strokes } = categoryFlowLayout([...flows.values()], leftVisible.length, rightVisible.length, flowRowHeight);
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
  const objectLabel =
    value.unit === "original_language_record"
      ? "语言记录"
      : value.unit === "original_society_record"
        ? "社会记录"
        : "对象";
  const recordCount = (count: number) => `${count.toLocaleString("zh-CN")} ${objectLabel === "对象" ? "个" : "条"}${objectLabel}`;
  const selectedCount = (rows: Row[]) =>
    rows.reduce((count, row) => count + Number(selected.has(row.object_key)), 0);
  const pressedState = (count: number, total: number): boolean | "mixed" =>
    count > 0 && count < total ? "mixed" : count > 0;
  const flowLabels = (
    items: ReturnType<typeof groups>,
    side: "来源" | "目标",
  ) => (
    <div
      className="comparison-flow-labels"
      style={{ gridAutoRows: flowRowHeight }}
    >
      {items.map((group, index) => {
        const count = selectedCount(group.rows);
        const pressed = pressedState(count, group.rows.length);
        const partial = pressed === "mixed" ? `已选 ${recordCount(count)}，共 ${recordCount(group.rows.length)}` : undefined;
        return (
          <button
            key={group.key}
            style={side === "目标" ? { gridRow: targetSlots[index] + 1 } : undefined}
            data-unavailable={group.unavailable || undefined}
            type="button"
            aria-pressed={pressed}
            aria-description={partial}
            aria-label={`${side}类别 ${group.label}：${recordCount(group.rows.length)}`}
            title={partial ? `${group.definition} · ${partial}` : group.definition}
            onClick={() => chooseFromFigure(group.rows)}
          >
            <span>{group.label}</span>
            <strong>{partial && `${count} / `}{group.rows.length}</strong>
          </button>
        );
      })}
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
          <strong>{variable === output ? outputValue(item) : categoryLabel(variable, item)}</strong>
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
                ? `左侧是原类别，右侧是加工后的类别。连线越宽，对应的${objectLabel}越多。`
                : `每个点对应${recordCount(1)}。横轴是加工前的值，纵轴是加工后的值。`}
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
                    showRows("");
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
                    {strokes.map(({ a, b, rows, from, to, width }) => {
                      const key = `${a}:${b}`;
                      const label = `${leftVisible[a].label} → ${rightVisible[b].label}：${recordCount(rows.length)}`;
                      const path = `M 0 ${from} C 44 ${from},56 ${to},100 ${to}`;
                      const missing = leftVisible[a].unavailable || rightVisible[b].unavailable;
                      return (
                        <g
                          key={key}
                          role="button"
                          tabIndex={0}
                          aria-label={label}
                          aria-pressed={pressedState(selectedCount(rows), rows.length)}
                          onClick={() => chooseFromFigure(rows)}
                          onKeyDown={(event) => {
                            if (event.key === "Enter" || event.key === " ") {
                              event.preventDefault();
                              chooseFromFigure(rows);
                            }
                          }}
                        >
                          <title>{label}</title>
                          <path className="flow-hit" d={path} strokeWidth={Math.max(14, width + 4)} vectorEffect="non-scaling-stroke" />
                          <path className="flow-focus" d={path} strokeWidth={width + 3} vectorEffect="non-scaling-stroke" />
                          <path className="flow-mark" d={path} strokeWidth={width} style={{ stroke: missing ? availabilityColors.unavailableInk : availabilityColors.usable }} vectorEffect="non-scaling-stroke" />
                        </g>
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
                  / {recordCount(value.rows.length)}。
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
                      onClick={() => chooseFromFigure([row])}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          chooseFromFigure([row]);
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
                当前配对 {recordCount(plottedRows.length)}。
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
              已选 {recordCount(selected.size)}
            </span>
            <button
              className="text-button"
              type="button"
              onClick={() => {
                showRows(selected);
                if (objectTable.current) objectTable.current.open = true;
                requestAnimationFrame(() => {
                  objectTable.current?.querySelector("summary")?.focus({ preventScroll: true });
                  objectTable.current?.scrollIntoView?.({ block: "start" });
                });
              }}
            >
              核对所选
            </button>
            {researchId && reference && (
              <CiteSelection researchId={researchId} reference={reference} />
            )}
            <button
              className="text-button"
              type="button"
              onClick={() => chooseFromFigure([])}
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
                aria-pressed={listFilter === label}
                key={label}
                onClick={() => {
                  showRows(listFilter === label ? "" : label);
                  choose(listFilter === label ? [] : rows);
                  if (listFilter !== label && objectTable.current)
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
          ref={rowDetail}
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
            {reviewing ? "选区内 " : listFilter ? "符合条件的 " : ""}
            {recordCount(listed.length)}
          </span>
        </summary>
        <div className="comparison-object-table">
          <div className="comparison-toolbar">
            {listFilter && (
              <button type="button" className="text-button" onClick={() => showRows("")}>
                查看全部 {recordCount(value.rows.length)}
              </button>
            )}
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
                    onClick={() => {
                      choose([row]);
                      requestAnimationFrame(() => rowDetail.current?.scrollIntoView?.({ block: "nearest" }));
                    }}
                  >
                    <strong>{row.name ?? "未命名对象"}</strong>
                    <span>
                      {categoryLabel(source, row.values[source.variable_id])}
                    </span>
                    <span className="comparison-row-arrow">→</span>
                    <span title={selectedCodes.length ? categoryLabel(output, row.values[output.variable_id]) : undefined}>
                      {outputValue(row.values[output.variable_id])}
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
