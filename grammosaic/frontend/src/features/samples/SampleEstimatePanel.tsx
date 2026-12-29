import type { components } from "../../shared/api/generated";
import { request } from "../../shared/api/client";
import { sourceNumber } from "../../shared/materials";
import { useReaderControls } from "../../shared/readerPlace";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { requestResearchAttachment } from "../../shared/ResearchElement";
import { useObjectRead } from "../../shared/useObjectRead";
import { TraceButton } from "../evidence/EvidenceReader";
import type { Sample } from "./CommonSampleFormation";
import {
  allocationExplanation,
  allocationLabels,
  contributionNames,
  contributionWeight,
  correspondence,
  type SampleReading,
} from "./sampleReadings";
import { coded, difference, EstimateFigure } from "./EstimateFigure";
import { useSampleDetail } from "../evidence/ParallelWindow";

type S = components["schemas"];
type Position = S["EstimatePosition"];
type Part = Position["part"];
type Weighting = SampleReading["weighting"];
type Target = Pick<Position, "outcome_id" | "category" | "contrast">;
type Plan = {
  label: string;
  unit: Sample["unit"];
  sample_ref: string;
  weighting: Weighting;
  target?: Partial<Target>;
};
type Props = {
  initialOffset?: number;
  research: string;
  sample: Sample;
  initial?: SampleReading | null;
  designRef?: string;
  back: () => void;
  close: () => void;
};

const exactSuffix = "/exact_glottocode";
const pageSize = 12;
type Rule = keyof typeof allocationLabels;

function useSample(research: string, query: object | null) {
  const body = JSON.stringify(query);
  return useObjectRead(query && research + body, (signal) =>
    request<Sample>(`/researches/${research}/samples/read`, { method: "POST", body, signal, readOnly: true }),
  );
}

function columnName(sample: Sample, key: string) {
  const col = sample.columns[key];
  if (!col) return "未选测量";
  const catalogue = col.measurement_id && sourceNumber(col.measurement_id);
  return catalogue ? coded(catalogue, col.name) : col.name;
}

const codeReasons: Record<string, string> = {
  unknown: "按本表解释为未知",
  uncertain: "按本表解释为不确定",
  not_applicable: "按本表解释为不适用",
  source_missing: "来源缺失",
  mixed: "含义混合或冲突",
  uninterpreted: "含义未定",
  outside_selection: "本表未纳入此类别",
  undeclared_empty_code: "本表未采用空串作为事件",
  whitespace_code: "当前比较方法不接受纯空白代码",
  empty_group: "空串不能作组别",
};

function levelMenu(view: Sample | undefined, role: "event" | "group") {
  const labels = view?.levels ?? {};
  const reasons = new Map(Object.entries(view?.unavailable_codes ?? {}));
  if (role === "group" && !reasons.has("")) reasons.set("", "empty_group");
  const limit = view?.unavailable_roles?.[role];
  const blank = limit === "observed_empty_code" ? "空串" : "纯空白代码";
  const use = role === "event" ? "选择事件" : "分组";
  // An adopted event may itself be the empty string.
  let placeholder = "";
  while (Object.hasOwn(labels, placeholder)) placeholder += " ";
  return {
    placeholder,
    warning: limit && `原表中有${blank}，当前比较方法无法用这列${use}。请改选测量。`,
    allows: (code?: string | null) =>
      !limit && code != null && Object.hasOwn(labels, code) && !reasons.has(code),
    options: (except?: string) =>
      Object.entries(labels).map(([code, label]) => {
        const reason = reasons.get(code);
        return (
          <option key={code} value={code} disabled={!!reason || code === except}>
            {reason && `（${codeReasons[reason] ?? "本表不可用"}）`}
            {coded(code, label)}
          </option>
        );
      }),
  };
}

function firstTarget(sample: Sample, initial?: SampleReading | null, plan?: Plan): Target {
  if (initial?.estimate) return initial.estimate;
  const target = plan?.target;
  const axes = initial?.axes;
  const groupAxis = initial?.metric === "column_proportion" ? 1 : 0;
  const eventAxis = groupAxis === 0 ? 1 : 0;
  const keys = Object.keys(sample.columns);
  const categorical = keys.filter((key) => sample.columns[key].kind !== "continuous");
  const outcome_id =
    target?.outcome_id ??
    axes?.[eventAxis] ??
    keys.find((key) => sample.columns[key].kind === "continuous") ??
    keys[0];
  const column = axes?.[groupAxis] ?? categorical.find((key) => key !== outcome_id) ?? "";
  return {
    outcome_id,
    category: target ? target.category : initial?.cell?.[eventAxis],
    contrast: target?.contrast ?? {
      column,
      reference: initial?.cell?.[groupAxis] ?? "",
      comparison: "",
    },
  };
}

export function SampleEstimatePanel(props: Props) {
  const { research, sample, initial, designRef, back } = props;
  const parent = sample.sample_ref.split("/")[0];
  const options = sample.design_refs ?? [];
  const [{ design, chosen }, choose] = useReaderControls<{
    design?: string;
    chosen?: string | null;
  }>(
    JSON.stringify(["comparisonDesign", research, sample.sample_ref, designRef, options, initial]),
    { design: initial?.design?.design_ref ?? designRef ?? options[0], chosen: initial?.design?.use },
    !initial?.estimate && !initial?.design,
  );
  // Reopening a cited comparison needs only its frozen position.
  const resolve = !initial?.estimate && design;
  const read = useObjectRead(resolve ? research + design : null, (signal) =>
    request<{ uses: Plan[]; joint: { sample_ref: string } }>(
      `/researches/${research}/samples/form`,
      {
        method: "POST",
        signal,
        body: JSON.stringify({ mode: "read", design_ref: design }),
      },
    ),
  );
  const plans =
    read.value?.uses.filter(
      (use) =>
        use.unit === sample.unit &&
        (use.sample_ref === parent || read.value?.joint.sample_ref === parent) &&
        use.target?.outcome_id &&
        use.target.contrast &&
        sample.columns[use.target.outcome_id] &&
        sample.columns[use.target.contrast.column],
    ) ?? [];
  const plan = plans.find((use) => use.label === chosen) ?? plans[0];
  return (
    <section className="sample-estimate">
      <header className="estimate-actions">
        <button className="text-button" onClick={back}>
          ← 返回共同样本
        </button>
        {!initial?.estimate && options.length > 1 && (
          <label>
            样本方案
            <select
              value={design}
              onChange={(e) => choose({ design: e.target.value, chosen: undefined })}
            >
              {options.map((id, i) => (
                <option value={id} key={id}>
                  第 {i + 1} 组
                </option>
              ))}
            </select>
          </label>
        )}
        {plans.length > 1 && (
          <label>
            方案中的比较
            <select value={plan.label} onChange={(e) => choose({ chosen: e.target.value })}>
              {plans.map((use) => (
                <option key={use.label}>{use.label}</option>
              ))}
            </select>
          </label>
        )}
      </header>
      <ReadFeedback label="样本方案" {...read} />
      {!read.pending && (
        <Comparison
          key={JSON.stringify([design, plan?.label])}
          {...props}
          parent={parent}
          plan={plan}
          designRef={design}
        />
      )}
    </section>
  );
}

type ComparisonControls = {
  target: Target;
  binding?: SampleReading["design"];
  rule: Rule;
  exact: boolean;
  retain: boolean;
  index?: Position["parent_index"];
  part?: Part;
  search: string;
  offset: number;
  editing?: boolean;
};

function Comparison({
  sample,
  initial,
  initialOffset,
  research,
  parent,
  plan,
  designRef,
  close,
}: Props & { parent: string; plan?: Plan }) {
  const initiallyFiltered = !!sample.match_filter || sample.sample_ref.endsWith(exactSuffix);
  const position = initial?.estimate;
  const [controls, update] = useReaderControls<ComparisonControls>(
    JSON.stringify(["twoGroups", research, sample.sample_ref, designRef, plan?.label, initial]),
    {
      target: firstTarget(sample, initial, plan),
      binding: position
        ? initial?.design
        : plan && designRef
          ? { design_ref: designRef, use: plan.label }
          : undefined,
      rule: position?.allocation_scope === "compared"
        ? "compared"
        : plan?.weighting ?? initial?.weighting ?? sample.weighting,
      exact: initiallyFiltered,
      retain: position?.retain_parent_weights ?? false,
      index: position?.parent_index,
      part: position?.part,
      search: position?.search ?? "",
      offset: initialOffset ?? 0,
    },
    !position,
  );
  const { target, binding, rule, exact, retain, index, part, search, offset } = controls;
  const weighting = rule === "compared" ? "equal_language" : rule;
  const original = useSample(
    research,
    initiallyFiltered ? { sample_ref: parent, view: "overview" } : null,
  );
  const full = initiallyFiltered ? original.value : sample;
  const paired = sample.unit === "language_society_pair";
  const { outcome_id: outcome, category, contrast } = target;
  const continuous = sample.columns[outcome]?.kind === "continuous";
  const complete = !!(
    outcome &&
    (continuous || category != null) &&
    contrast.column &&
    contrast.reference &&
    contrast.comparison &&
    contrast.reference !== contrast.comparison
  );
  const editing = controls.editing ?? !complete;
  const eventLevels = useSample(
    research,
    editing && !continuous && outcome
      ? { sample_ref: parent, view: "levels", column_id: outcome }
      : null,
  );
  const groupLevels = useSample(
    research,
    editing && contrast.column
      ? { sample_ref: parent, view: "levels", column_id: contrast.column }
      : null,
  );
  const events = levelMenu(eventLevels.value, "event");
  const sides = levelMenu(groupLevels.value, "group");
  const ready =
    complete &&
    (!editing ||
      ((continuous || events.allows(category)) &&
        sides.allows(contrast.reference) &&
        sides.allows(contrast.comparison)));
  function inspect(next?: Part) {
    update({ offset: 0, part: next, index: undefined, search: "" });
  }
  function change(next: Target) {
    update({ target: next, binding: undefined, editing: true });
    inspect();
  }
  const updateGroups = (patch: Partial<Position["contrast"]>) =>
    change({ ...target, contrast: { ...contrast, ...patch } });
  const columns = Object.keys(sample.columns);
  const groups = columns.filter((key) => sample.columns[key].kind !== "continuous");
  const query = {
    sample_ref: parent,
    exact_only: exact,
    weighting,
    design: binding,
    estimate: {
      outcome_id: outcome,
      category: continuous ? undefined : category,
      contrast,
      allocation_scope: rule === "compared" ? "compared" : "sample",
      retain_parent_weights: exact && retain,
      part: "compared",
    },
  };
  const summary = useSample(research, ready ? { ...query, view: "overview" } : null);
  const members = useSample(
    research,
    ready && part
      ? {
          ...query,
          view: "members",
          offset,
          limit: pageSize,
          estimate: {
            ...query.estimate,
            part,
            search: search.trim() || undefined,
            parent_index: index ?? undefined,
          },
        }
      : null,
  );
  const result = summary.value?.estimate;
  const active = part ? members.value : summary.value;
  useSampleDetail(active?.sample_reading ? {
    kind: "common_sample", sample_ref: active.sample_ref, sample_reading: active.sample_reading,
  } : undefined, part ? offset : 0);
  const weights = weighting !== "members";
  const noun = paired ? "对" : "条";
  return (
    <>
      <div className="estimate-intro">
        <span>
          <strong>{columnName(sample, outcome)}</strong>
          {continuous
            ? "的均值"
            : category != null && (
                <>中「{coded(category, result?.event_label ?? undefined)}」的比例</>
              )}
          {contrast.column && <>，按 {columnName(sample, contrast.column)} 分组</>}
        </span>
        {ready && (
          <button className="text-button" onClick={() => update({ editing: !editing })}>
            {editing ? "收起选择" : "改选"}
          </button>
        )}
      </div>
      {editing && (
        <>
          <div className="estimate-columns">
            <label>
              结果测量
              <select
                value={outcome}
                onChange={(e) => {
                  const key = e.target.value;
                  const keep = key !== contrast.column;
                  change({
                    outcome_id: key,
                    contrast: keep
                      ? contrast
                      : {
                          column: groups.find((id) => id !== key) ?? "",
                          reference: "",
                          comparison: "",
                        },
                  });
                }}
              >
                {columns
                  .filter((key) => groups.some((id) => id !== key))
                  .map((key) => (
                    <option key={key} value={key}>
                      {columnName(sample, key)}
                    </option>
                  ))}
              </select>
            </label>
            {!continuous && (
              <label>
                计入分子的事件
                <select
                  disabled={!!events.warning}
                  value={category ?? events.placeholder}
                  onChange={(e) =>
                    change({
                      ...target,
                      category: e.target.value === events.placeholder ? undefined : e.target.value,
                    })
                  }
                >
                  <option value={events.placeholder}>选择类别</option>
                  {events.options()}
                </select>
              </label>
            )}
            <label>
              分组测量
              <select
                value={contrast.column}
                onChange={(e) =>
                  updateGroups({ column: e.target.value, reference: "", comparison: "" })
                }
              >
                {groups
                  .filter((key) => key !== outcome)
                  .map((key) => (
                    <option key={key} value={key}>
                      {columnName(sample, key)}
                    </option>
                  ))}
              </select>
            </label>
            {(["reference", "comparison"] as const).map((side) => (
              <label key={side}>
                {side === "reference" ? "参照组" : "比较组"}
                <select
                  disabled={!!sides.warning}
                  value={contrast[side] || sides.placeholder}
                  onChange={(e) =>
                    updateGroups({
                      [side]: e.target.value === sides.placeholder ? "" : e.target.value,
                    })
                  }
                >
                  <option value={sides.placeholder}>选择组别</option>
                  {sides.options(side === "reference" ? contrast.comparison : contrast.reference)}
                </select>
              </label>
            ))}
          </div>
          <ReadFeedback label="结果类别" {...eventLevels} />
          <ReadFeedback label="分组类别" {...groupLevels} />
          {events.warning && <p>{events.warning}</p>}
          {sides.warning && <p>{sides.warning}</p>}
        </>
      )}
      {paired && (
        <div className="estimate-actions">
          <label>
            配对范围
            <select
              value={exact ? "exact" : "all"}
              onChange={(e) => {
                update({ exact: e.target.value === "exact", retain: false, index: undefined, offset: 0 });
                if (part === "removed" || part === "reweighted") inspect();
              }}
            >
              <option value="all">全部已配对</option>
              <option value="exact">仅精确匹配</option>
            </select>
          </label>
          <div className="estimate-rules" role="group" aria-label="分配权重">
            {(Object.keys(allocationLabels) as Rule[]).map((choice) => (
              <button
                key={choice}
                aria-pressed={rule === choice}
                onClick={() => {
                  update({
                    rule: choice,
                    offset: 0,
                    index: undefined,
                    retain: choice === "members" ? false : retain,
                  });
                  if (choice === "members" && part === "reweighted") inspect();
                }}
              >
                {allocationLabels[choice]}
              </button>
            ))}
          </div>
        </div>
      )}
      <ReadFeedback label="两组比较" {...summary} />
      {result && (
        <>
          <EstimateFigure
            result={result}
            noun={noun}
            weights={weights}
            part={part}
            inspect={inspect}
          >
            <button
              className="text-button"
              onClick={() =>
                updateGroups({ reference: contrast.comparison, comparison: contrast.reference })
              }
            >
              交换两组
            </button>
          </EstimateFigure>
          {result.estimate == null && <p>至少一组没有可用的分母，无法计算差值。</p>}
          {paired && (
            <div className="estimate-note">
              <ReadFeedback label="原表范围" {...original} />
              <p className="estimate-populations">
                {full && (
                  <span>
                    全表 <b>{full.count}</b> 对，{full.language_count} 个语言条目
                  </span>
                )}
                {exact && summary.value && (
                  <span>
                    仅精确匹配 <b>{summary.value.count}</b> 对，{summary.value.language_count} 个语言条目
                  </span>
                )}
                <span>
                  两组合计 <b>{result.compared_rows}</b> 对，{result.language_count} 个语言条目
                </span>
              </p>
              <p>
                {summary.value?.sample_reading && allocationExplanation(summary.value.sample_reading)}
                {weights && <>分配权重时共 {result.allocation_rows} 对。</>}
                {result.shared_languages > 0 && (
                  <button
                    className="text-button"
                    aria-pressed={part === "shared_languages"}
                    onClick={() => inspect("shared_languages")}
                  >
                    {result.shared_languages} 个语言条目跨组
                  </button>
                )}
                {(result.shared_languages > 0 || result.shared_observations > 0) && (
                  <>{result.shared_languages > 0 && "，"}两组共用 {result.shared_observations} 条结果观察。</>
                )}
              </p>
            </div>
          )}
          {result.restriction && (
            <div className="estimate-restriction">
              <span>全部配对 {difference(result.restriction.full, !continuous)}</span>
              {weights && (
                <>
                  <span aria-hidden="true">→</span>
                  <button
                    aria-pressed={retain}
                    onClick={() => {
                      update({ retain: true, index: undefined });
                    }}
                  >
                    沿用原权重 {difference(result.restriction.retained, !continuous)}
                  </button>
                  <span aria-hidden="true">→</span>
                  <button
                    aria-pressed={!retain}
                    onClick={() => {
                      update({ retain: false, index: undefined });
                    }}
                  >
                    重新分配 {difference(result.restriction.redistributed, !continuous)}
                  </button>
                </>
              )}
              <button
                className="text-button"
                disabled={!result.restriction.removed}
                onClick={() => inspect("removed")}
              >
                退出 {result.restriction.removed} 对
              </button>
              {weights && (
                <button
                  className="text-button"
                  disabled={!result.restriction.reweighted}
                  onClick={() => inspect("reweighted")}
                >
                  重分后改变 {result.restriction.reweighted} 对
                </button>
              )}
            </div>
          )}
          <div className="estimate-actions">
            <button
              className="text-button"
              onClick={() => inspect(part === "compared" ? undefined : "compared")}
            >
              {part === "compared" ? "收起贡献" : paired ? "查看条目贡献" : "查看成员贡献"}
            </button>
            {paired && result.compared_rows > result.language_count && (
              <button
                className="text-button"
                aria-pressed={part === "repeated_languages"}
                onClick={() => inspect("repeated_languages")}
              >
                查看重复条目
              </button>
            )}
            {!!result.other_group && (
              <button className="text-button" onClick={() => inspect("other_group")}>
                其他组 {result.other_group} {noun}
              </button>
            )}
            {active?.sample_reading && (
              <button
                className="text-button estimate-attach"
                onClick={() => {
                  close();
                  requestResearchAttachment(research, {
                    kind: "common_sample",
                    sample_ref: active.sample_ref,
                    sample_reading: active.sample_reading,
                  });
                }}
              >
                用{part ? "所选记录" : "这项比较"}继续讨论 →
              </button>
            )}
          </div>
          {part && (
            <section className="estimate-rows" aria-label="贡献明细">
              <div className="estimate-actions">
                <strong>{contributionNames[part]}</strong>
                {index != null && (
                  <button className="text-button" onClick={() => inspect(part)}>
                    查看全部记录
                  </button>
                )}
                <input
                  type="search"
                  aria-label="查找语言或社会"
                  placeholder="查找语言或社会"
                  value={search}
                  onChange={(e) => {
                    update({ search: e.target.value, offset: 0, index: undefined });
                  }}
                />
                {search && (
                  <button className="text-button" onClick={() => inspect(part)}>
                    清除查找
                  </button>
                )}
                {part !== "compared" && (
                  <button className="text-button" onClick={() => inspect()}>
                    收起明细
                  </button>
                )}
              </div>
              <ReadFeedback label="贡献明细" {...members} />
              {members.value && (
                <Contributions
                  research={research}
                  page={members.value}
                  part={part}
                  target={target}
                  offset={offset}
                  setOffset={(offset) => update({ offset })}
                />
              )}
            </section>
          )}
        </>
      )}
    </>
  );
}

function Contributions({
  research,
  page,
  part,
  target,
  offset,
  setOffset,
}: {
  research: string;
  page: Sample;
  part: Part;
  target: Target;
  offset: number;
  setOffset: (n: number) => void;
}) {
  const total = page.estimate?.selected_rows ?? 0;
  if (!total) return <p>该范围内没有符合条件的记录。</p>;
  const paired = page.unit === "language_society_pair";
  const levels = new Map(page.estimate?.groups.map((g) => [g.code, g.label]));
  const mean = page.estimate?.statistic === "mean";
  const language = page.estimate?.selected_language;
  const reading = page.sample_reading;
  const repeated = part === "shared_languages" || part === "repeated_languages";
  return (
    <>
      <div className="sample-scroll" key={offset}>
        <table>
          <caption>
            共 {total} {paired ? "对" : "条记录"}。
            {part === "shared_languages" && "这些条目在两组都有配对。"}
            {part === "repeated_languages" && "这些条目在两组合计至少出现两次，含组内重复。"}
            {repeated && "同一结果观察被多次使用时，不能当作多条独立观察。"}
            {language && (
              <>
                所选记录中，{language.name} 在参照组计 <b>{language.reference}</b> 份，在比较组计{" "}
                <b>{language.comparison}</b> 份。
              </>
            )}
            {part === "removed"
              ? "显示排除前的权重，这些配对已退出当前样本。"
              : "查找只改变下方列表。"}
          </caption>
          <thead>
            <tr>
              {page.unit !== "original_society" && <th>语言</th>}
              {page.unit !== "original_language" && <th>社会</th>}
              <th>组别</th>
              <th>{mean ? "观测值" : "事件"}</th>
              <th>{part === "removed" ? "原权重" : "权重"}</th>
              <th>观察依据</th>
            </tr>
          </thead>
          <tbody>
            {page.members?.map((row) => {
              const index = Number(row.parent_index);
              const values = row.values as Record<string, unknown>;
              const code = String(values[target.contrast.column]);
              const outcome = String(values[target.outcome_id]);
              const observations = row.observation_ids as Record<string, unknown> | undefined;
              const observation = observations?.[target.outcome_id];
              const weight = Number(row.weight);
              const position = reading?.estimate;
              return (
                <tr key={index}>
                  {page.unit !== "original_society" && (
                    <td title={String(row.language_key)}>
                      {String(row.language_name || row.language_key)}
                    </td>
                  )}
                  {page.unit !== "original_language" && (
                    <td title={String(row.society_key)}>
                      {String(row.society_name || row.society_key)}
                      {paired && !!row.qualification && (
                        <small>{correspondence(String(row.qualification))}</small>
                      )}
                    </td>
                  )}
                  <td title={levels.get(code)}>
                    {code}
                    {!!row.side && <small>{row.side === "reference" ? "参照组" : "比较组"}</small>}
                  </td>
                  <td>
                    {outcome}
                    {row.event != null && <small>{row.event ? "计入分子" : "未计入分子"}</small>}
                    {repeated && observation != null && <small>{String(observation)}</small>}
                  </td>
                  <td title={String(weight)}>
                    {contributionWeight(weight, row.share_denominator)}
                    {row.selected_weight == null ? (
                      <small>已退出</small>
                    ) : (
                      row.original_weight !== row.selected_weight && (
                        <small>
                          原 {contributionWeight(Number(row.original_weight))} → 重分{" "}
                          {contributionWeight(Number(row.selected_weight))}
                        </small>
                      )
                    )}
                  </td>
                  <td>
                    {reading && position && Number.isInteger(index) && index >= 0 ? (
                      <TraceButton
                        research={research}
                        label="查看原记录"
                        target={{
                          kind: "common_sample",
                          id: page.sample_ref,
                          sample_reading: {
                            ...reading,
                            estimate: { ...position, parent_index: index, search: undefined },
                          },
                        }}
                      />
                    ) : (
                      "未提供贡献位置"
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {total > pageSize && (
        <nav aria-label="贡献翻页">
          <button disabled={!offset} onClick={() => setOffset(offset - pageSize)}>
            上一页
          </button>
          {offset + 1}–{Math.min(offset + pageSize, total)} / {total}
          <button
            disabled={offset + pageSize >= total}
            onClick={() => setOffset(offset + pageSize)}
          >
            下一页
          </button>
        </nav>
      )}
    </>
  );
}
