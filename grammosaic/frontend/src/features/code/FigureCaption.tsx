import { createContext, useContext, useState, type ReactNode } from "react";
import type { NativeView } from "../../shared/api/code";
import { formatPoints } from "../../shared/formatNumber";
import { ComparisonMembers, memberSelection, type Operand } from "./ComparisonMembers";
import { chartReading } from "./chartMeasure";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { plotColors } from "../../shared/scientificVisuals";

type Comparison = NonNullable<NativeView["resolved_key_comparisons"]>[number];
type Group = Comparison["focal"];

// Only a single, directly attached finding can take over the figure's calculation link.
export const FindingComparisons = createContext<readonly Comparison[]>([]);

function binding(item: Comparison) {
  const source = (s: Group["numerator"]) => Array.isArray(s)
    ? s.map(c => [c.run_id, c.artifact_name, c.row_index, c.column, "value" in c ? c.value : null])
    : [s.run_id, s.artifact_name, s.where?.map(c => [c.column, c.value])];
  const group = (g: Group) => [g.label, source(g.numerator), source(g.denominator)];
  return JSON.stringify([item.kind, item.scope, item.outcome, item.weighting, group(item.focal),
    item.reference && group(item.reference)]);
}

// Partial comparisons and weighted sums need not have a chart-wide group_rates
// reading. Never let conversion to a JS number turn a near endpoint into a tie.
function matchesRate(raw: string, scale: number, group: Group, count: number, total: number) {
  const value = Number(raw);
  if (!(value >= 0 && value <= scale)) return false;
  // For equal numeric values, distinguish precision loss from trailing zeros or an exponent.
  const digits = (s: string) => s.split(/[eE]/, 1)[0].replace(".", "").match(/[1-9](?:\d*[1-9])?/)?.[0];
  if (value === 0 || count === 0) {
    return value === 0 && count === 0 && !digits(raw) &&
      !("numerator_weight" in group && digits(group.numerator_weight));
  }
  if (value === scale || count === total) {
    return value === scale && count === total && digits(raw) === "1" &&
      (!("numerator_weight" in group) || digits(group.numerator_weight) === digits(group.denominator_weight));
  }
  const minority = Math.min(count, total - count) / total;
  return Math.abs(value - group.rate * scale) <= scale * Math.min(Number.EPSILON, 1e-10 * minority);
}

/** A comparison cell belongs to this plotted rate only if the original counts
 * (or weights), the declared operand columns and the unrounded rate agree. */
function plottedRate(view: NativeView, runId: string, group: Group, scale: number) {
  const { chart } = view;
  const { numerator, denominator } = group;
  if (!Array.isArray(numerator) || !Array.isArray(denominator) ||
      numerator.length !== 1 || denominator.length !== 1 || chart.denominator_columns?.length !== 1) return;
  const [n] = numerator, [d] = denominator;
  if (chart.numerator_columns?.length &&
      (chart.numerator_columns.length !== 1 || chart.numerator_columns[0] !== n.column)) return;
  if ((chart.measure?.weighting || chart.contributions?.weight) && "numerator_count" in group) return;
  if (d.column !== chart.denominator_columns[0] || n.row_index !== d.row_index ||
      ![n, d].every(c => c.run_id === (chart.source.run_id ?? runId) && c.artifact_name === chart.source.artifact_name)) return;
  const index = view.row_indices.indexOf(d.row_index);
  const row = view.rows[index];
  const cell = (column: string) => row?.[view.columns.indexOf(column)]?.trim();
  const value = cell(chart.y);
  const count = "numerator_count" in group ? group.numerator_count : Number(group.numerator_weight);
  const total = "denominator_count" in group ? group.denominator_count : Number(group.denominator_weight);
  if ("numerator_count" in group && (!Number.isSafeInteger(count) || !Number.isSafeInteger(total))) return;
  if (!value || !(count >= 0 && count <= total && total > 0 && Number.isFinite(total)) ||
      !cell(n.column) || Number(cell(n.column)) !== count || Number(cell(d.column)) !== total) return;
  const verified = view.group_rates;
  if (verified) {
    const checked = verified.cells[index];
    if (!("numerator_count" in group) || verified.scale !== scale ||
        checked?.count !== count || checked.total !== total) return;
  } else if (!matchesRate(value, scale, group, count, total)) return;
  return {column:n.column, row:d.row_index, key:row[view.columns.indexOf(chart.x)],
    numerator:count, denominator:total, count:`${count}/${total}`};
}

function selectedComparison(view: NativeView, selection?: {runId:string; rows:number[]}) {
  if (!selection || selection.rows.length !== 2 || view.chart.kind !== "bar") return;
  const { percentage, unit } = chartReading(view.chart);
  const scale = percentage === "%" ? 100 : unit === "fraction" ? 1 : undefined;
  if (!scale) return;
  const matches = view.resolved_key_comparisons?.filter(item => {
    if (view.chart.measure?.weighting && view.chart.measure.weighting !== item.weighting) return false;
    const a = plottedRate(view, selection.runId, item.focal, scale);
    const b = item.reference && plottedRate(view, selection.runId, item.reference, scale);
    return a && b && a.column === b.column && a.row !== b.row &&
      selection.rows.includes(a.row) && selection.rows.includes(b.row);
  });
  return matches?.length === 1 ? matches[0] : undefined;
}

/** Only connect two percentages with an explicit, one-to-one binding to the same two CSV rows. */
export function pairedBarReading(view: NativeView, runId: string) {
  const { chart, resolved_key_comparisons: comparisons } = view;
  if (chart.kind !== "bar" || chart.group || view.rows.length !== 2 || comparisons?.length !== 1 ||
      chartReading(chart).percentage !== "%" || chart.denominator_columns?.length !== 1) return;
  const { focal, reference, difference, weighting } = comparisons[0];
  if (!reference || difference == null || weighting) return;
  if (!("numerator_count" in focal) || !("numerator_count" in reference)) return;
  const a = plottedRate(view, runId, focal, 100), b = plottedRate(view, runId, reference, 100);
  if (!a || !b || a.column !== b.column || a.key === b.key) return;
  return { focal, reference, difference, counts: new Map([[a.key, a.count], [b.key, b.count]]),
    emptyNumerators: new Map([a, b].filter(entry => entry.numerator === 0)
      .map(entry => [entry.row, entry.denominator])) };
}

export function barContrast(reading: ReturnType<typeof pairedBarReading>, bars: {cx: number; cy: number}[]) {
  if (!reading?.difference || bars.length !== 2) return;
  const { focal, reference, difference } = reading;
  const [short, long] = bars[0].cx < bars[1].cx ? bars : [bars[1], bars[0]];
  const label = focal.label + " 比 " + reference.label + (difference > 0 ? " 高 " : " 低 ") +
    formatPoints(Math.abs(difference) * 100) + " 个百分点";
  const middle = (short.cx + long.cx) / 2;
  if (long.cx - short.cx < label.length * 15 + 40) return;
  return <g data-role="bar-contrast" pointerEvents="none" role="img"
    aria-label={`${focal.label}比${reference.label}${difference > 0 ? "高" : "低"} ${label}`}>
    <text x={middle} y={short.cy + 5} textAnchor="middle" fontWeight={600} fontSize={15}
      fill={plotColors.estimate}>{label}</text>
  </g>;
}

function groupReading(group: Group) {
  const value = "numerator_count" in group
    ? `${group.numerator_count}/${group.denominator_count}`
    : `${formatPoints(group.rate * 100)}%`;
  return <span className="figure-reading-part">{group.label} <span className="figure-count">{value}</span></span>;
}

function differenceReading(difference: number) {
  return <span className="figure-reading-part">
    {difference > 0 ? "高" : "低"} <strong>{formatPoints(Math.abs(difference) * 100)}</strong> 个百分点
  </span>;
}

function comparisonReading({ focal, reference, difference, weighting, outcome }: Comparison) {
  if (!reference)
    return <>{outcome}，{focal.label} <strong>{formatPoints(focal.rate * 100)}%</strong>
      {"numerator_count" in focal && <>（{focal.numerator_count}/{focal.denominator_count}）</>}</>;
  if (difference == null) return <>{groupReading(focal)} 与 {groupReading(reference)}</>;
  return <>
    {weighting && "加权后，"}{groupReading(focal)}
    {difference === 0
      ? <> 与 {groupReading(reference)} 的比例相同</>
      : <> 比 {groupReading(reference)} {differenceReading(difference)}</>}
  </>;
}

function location(source: Group["numerator"], distinguishRuns: boolean) {
  const file = (s: { artifact_name: string; run_id: string }) =>
    distinguishRuns ? `${s.artifact_name}（运行 ${s.run_id}）` : s.artifact_name;
  if (!Array.isArray(source)) {
    const where = source.where?.map(c => `${c.column} = ${c.value}`).join(" 且 ");
    return `${file(source)}（${where || "全部记录"}）`;
  }
  return source.map(cell =>
    `${file(cell)} 第 ${cell.row_index + 1} 条「${cell.column}」${"value" in cell ? " " + cell.value : ""}`
  ).join(" + ");
}

/** Use the exact saved operands. Do not reconstruct rates by parsing a caption or a plotted label. */
function ComparisonBasis({ item, distinguishRuns, research }: {
  item: Comparison; distinguishRuns: boolean; research?: string;
}) {
  const [shown, setShown] = useState<Operand>();
  const selected = shown && memberSelection(item,shown);
  const operand = (group: Group, side: Operand["side"], role: Operand["role"]) => {
    const value = "numerator_count" in group
      ? (role === "numerator" ? group.numerator_count : group.denominator_count)
      : (role === "numerator" ? group.numerator_weight : group.denominator_weight);
    const selector = research && memberSelection(item,{side,role});
    if (!selector) return value;
    const current = shown?.side === side && shown.role === role;
    return <button className="comparison-operand-link" type="button"
      aria-expanded={current} title={selector.label + "的原始记录"}
      aria-label={selector.label + " " + value + "，查看原始记录"}
      onClick={() => setShown(current ? undefined : {side,role})}>{value}</button>;
  };
  const groups = item.reference ? [item.focal, item.reference] : [item.focal];
  const difference = item.difference;
  return <section className="comparison-basis">
    <h3>{item.scope}</h3>
    {item.weighting && <p>{item.weighting}</p>}
    <table>
      <caption>{item.outcome}</caption>
      <thead><tr>
        <th scope="col">比较对象</th>
        <th scope="col">分子{item.weighting && "权重和"}</th>
        <th scope="col">分母{item.weighting && "权重和"}</th>
        <th scope="col">{item.weighting && "加权"}比例</th>
      </tr></thead>
      <tbody>{groups.map((group,i) => <tr key={i}>
        <th scope="row">{group.label}</th>
        <td>{operand(group, i ? "reference" : "focal", "numerator")}</td>
        <td>{operand(group, i ? "reference" : "focal", "denominator")}</td>
        <td>{formatPoints(group.rate * 100)}%</td>
      </tr>)}</tbody>
    </table>
    {difference != null && item.reference && <p className="comparison-result">
      {item.focal.label} 减 {item.reference.label}
      <strong>{formatPoints(difference * 100).replace(/^-/, "−")} 个百分点</strong>
    </p>}
    {selected && research && <ComparisonMembers research={research} selection={selected} />}
    <details>
      <summary>原表位置与计算原值</summary>
      {groups.map((group, i) => <div key={i} className="comparison-operand">
        <b>{group.label}</b>　比例 {group.rate}
        <div>分子　{location(group.numerator, distinguishRuns)}</div>
        <div>分母　{location(group.denominator, distinguishRuns)}</div>
      </div>)}
      {difference != null && <p>按原始分子、分母计算的比例差为 {difference}，乘以 100 后以百分点表示。</p>}
    </details>
  </section>;
}

type CalculationProps = { items: readonly Comparison[]; children?: ReactNode; research?: string };

export function CheckCalculation({ items, children, research, headline }: CalculationProps & {headline?: ReactNode}) {
  const [open, setOpen] = useState(false);
  return <>
    <button className={headline ? "figure-operand" : "figure-calculation"} type="button"
      title={headline ? "核对两组的计算依据和原始记录" : undefined}
      aria-haspopup="dialog" onClick={() => setOpen(true)}>
      {headline ?? <><Icon name="table" size={15}/> 核对计算</>}
    </button>
    {open && <ModalAssistantContext.Provider value={null}>
      <Modal className="comparison-dialog" title="比较依据与计算" close={() => setOpen(false)}>
        <CalculationContent items={items} research={research}>{children}</CalculationContent>
      </Modal>
    </ModalAssistantContext.Provider>}
  </>;
}

function CalculationContent({ items, children, research }: CalculationProps) {
  const runs = new Set(items.flatMap(item => [item.focal, item.reference].flatMap(group => group
    ? [group.numerator, group.denominator].flat().map(cell => cell.run_id) : [])));
  return <div className="comparison-content">
    {items.map((item, index) => <ComparisonBasis key={index} research={research} item={item} distinguishRuns={runs.size > 1} />)}
    {children && <details className="comparison-record"><summary>研究问题与判断摘要</summary>{children}</details>}
  </div>;
}

type Composition = "aligned" | "full";

/** A different layout can change how to read the marks, never the author's scope or footnotes. */
export function figureReading(view: NativeView, composition?: Composition) {
  const original = view.description?.trim() ?? "";
  if (!composition) return original;
  const unit = view.group_rates?.unit?.trim();
  const instructions = [
    composition === "full"
      ? "段长表示组内比例，数字表示成员数。"
      : "各条从零开始，数字表示这一类的成员数与整组总数。",
    unit && `计数单位为 ${unit}。`,
  ];
  const written = original.replace(/\s/g, "");
  const extra = instructions.filter(text => text && !written.includes(text.replace(/\s/g, "")));
  if (!original && composition === "full") return "每行合计为 100%，" + extra.join(" ");
  return [original, ...extra].filter(Boolean).join(" ");
}

export function FigureCaption({ view, annotated, draft, besideTable, showCalculation, composition, research, selection }: {
  research?: string;
  selection?: {runId:string; rows:number[]};
  view: NativeView; annotated: boolean; draft: boolean; besideTable?: boolean; showCalculation?: boolean;
  composition?: Composition;
}) {
  const notes = useContext(FindingComparisons);
  const comparisons = view.resolved_key_comparisons ?? [];
  const reading = figureReading(view, composition) || (annotated && comparisons[0]?.scope);
  if (!comparisons.length && !reading) return null;
  const current = selectedComparison(view, selection);
  const shared = !showCalculation && !draft && comparisons.every(item => notes.some(n => binding(n) === binding(item)));
  return <figcaption>
    {!annotated && comparisons.map((item, index) => {
      const value = besideTable && item.reference && item.difference
        ? <>{item.focal.label} 比 {item.reference.label} {differenceReading(item.difference)}</>
        : comparisonReading(item);
      return (
      <div className="figure-comparison" key={index} aria-current={item === current || undefined}>
        <div className="figure-contrast">
          {item === current && <span className="figure-selected-label">当前选区</span>}
          {item.reference && !besideTable && <span>{item.outcome}　</span>}
          {research && !draft ? <CheckCalculation research={research} items={[item]} headline={value}/> : value}
        </div>
        {!(besideTable && view.description) && item.scope !== view.description && <p className="figure-weighting">{item.scope}</p>}
        {item.weighting && <p className="figure-weighting">{item.weighting}</p>}
      </div>
    );})}
    <div className="figure-caption-reading">
      {reading && <p className="figure-description">
        {reading}
        {composition === "full" && !view.description?.trim() && "点图例可逐组比较同一类。"}
      </p>}
      {!shared && comparisons.length > 0 && <CheckCalculation items={comparisons} research={research} />}
    </div>
  </figcaption>;
}
