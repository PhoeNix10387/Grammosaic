import { useState } from "react";
import { request } from "../../shared/api/client";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { base, type S, type Target } from "./editions";

type Stage = S["Contribution"]["stage"];
type Group = "focal" | "reference";
type Side = "left" | "right";
type Statistic = {
  group: Group | null;
  estimate: number | null;
  observed_units: number;
  observed_event_count: number;
  weight_denominator: number | null;
  weighted_numerator: number | null;
  contributing_units: number;
};
type Step = {
  stage: Stage;
  label: string;
  scope: string;
  show: boolean;
  origin: Side;
  weight_origin: Side;
  estimate: number | null;
  units: number;
  language_ids: number | null;
  groups: Statistic[];
};
type Frame = {
  criteria: S["Frame"];
  unit?: string;
  key?: string[];
  key_meanings?: Record<string, string>;
  scope?: string | null;
  revision: number;
  title: string;
  outcome_meaning: string;
  group_meaning?: string;
  group_labels?: Partial<Record<Group, string>>;
  outcome_label?: string;
  considered: number;
  included: number;
  excluded: number;
  overlapping_reasons: Record<string, number>;
};
export type Comparison = {
  event: string;
  unit: string | null;
  identity?: { status: string; reason: string };
  key_alignment?: S["KeyAlignment"] | null;
  question: string;
  changed_conditions: string[];
  left: Frame;
  right: Frame;
  stages: Step[];
  fixed_outcome: boolean | null;
  membership: { shared: number; left_only: number; right_only: number } | null;
  changes: Record<string, number>;
  directions: { from: Group; to: Group; count: number }[];
};
type Query = {
  label: string;
  view: S["Contrast"]["view"];
  contribution?: S["Contribution"];
};
type Member = {
  key?: string[];
  language_id?: string | null;
  value: string | null;
  group?: Group | null;
  target?: Target;
  weight: number | null;
  excluded_by: string[];
};
type Records = {
  records: { key: string[]; left?: Member; right?: Member }[];
  next_offset?: number;
  matched: number | null;
  identity?: Comparison["identity"];
};
type Props = {
  research: string;
  data: Comparison;
  select: (t: Target) => void;
};
const reason: Record<string, string> = {
  outside_selection: "超出所选范围",
  undetermined_group: "分组未定",
  other_group: "其他组",
  undetermined_outcome: "结果未定",
  missing_weight: "缺少权重",
};
const percent = (x: number | null) =>
  x == null ? "无法估计" : (100 * x).toFixed(2) + "%";
const difference = (x: number | null) =>
  x == null
    ? "无法估计"
    : (x > 0 ? "+" : "") + (100 * x).toFixed(2) + " 个百分点";
const nameOf = (f: Frame, k?: Group | null) =>
  k ? f.criteria.group?.[k === "focal" ? "comparison" : "reference"] : "";
const describeGroup = (f: Frame, k: Group) =>
  f.group_labels?.[k] || nameOf(f, k) + " 组";
const weight = (n: number | null) =>
  n == null ? "超出范围" : Number(n.toPrecision(8)).toString();

export function recordLabel(left: string[], right?: string[]) {
  return right && JSON.stringify(left) !== JSON.stringify(right)
    ? left.join(" / ") + " ↔ " + right.join(" / ")
    : left.join(" / ");
}

function Members({
  research,
  data,
  select,
  query,
  close,
}: Props & { query: Query; close: () => void }) {
  const [offset, go] = useState(0);
  const args = {
    left: data.left.criteria,
    right: data.right.criteria,
    question: data.question,
    event: data.event,
    key_alignment: data.key_alignment,
    view: query.view,
    contribution: query.contribution,
    limit: 10,
    offset,
  };
  const result = useObjectRead(research + JSON.stringify(args), (signal) =>
    request<Records>(base(research) + "/contrast", {
      signal,
      method: "POST",
      body: JSON.stringify(args),
      readOnly: true,
    }),
  );
  const page = result.value;
  function cell(frame: Frame, row?: Member) {
    if (!row)
      return data.membership && page?.identity?.status !== "unresolved"
        ? "无对应记录"
        : "未作对应";
    const label = row.excluded_by.length
      ? row.excluded_by.map((x) => reason[x] ?? x).join("、")
      : [
          row.group ? describeGroup(frame, row.group) : null,
          frame.criteria.language ? (row.language_id ?? "语言标识未定") : null,
          row.value === data.event && frame.outcome_label
            ? frame.outcome_label
            : row.value,
          frame.criteria.weight ? "权重 " + row.weight : null,
        ]
          .filter(Boolean)
          .join("，");
    return row.target ? (
      <button
        type="button"
        className="text-button"
        onClick={() => select(row.target!)}
      >
        {label}
      </button>
    ) : (
      label
    );
  }
  return (
    <div className="knowledge-grid contrast-members">
      <div className="knowledge-controls">
        <strong>
          {query.label}
          {page?.matched != null &&
          (query.contribution || query.view === "excluded")
            ? "　" + page.matched + " 条"
            : ""}
        </strong>
        <button type="button" className="text-button" onClick={close}>
          收起清单
        </button>
      </div>
      <ReadFeedback label="成员清单" {...result} />
      {page && page.matched == null && <p>{page.identity?.reason}</p>}
      {page?.matched != null && (
        <>
          <table>
            <thead>
              <tr>
                <th>记录键</th>
                <th>{data.left.criteria.label}</th>
                <th>{data.right.criteria.label}</th>
              </tr>
            </thead>
            <tbody>
              {page.records.map((r) => (
                <tr key={JSON.stringify([!!r.left, r.key])}>
                  <th>{recordLabel(r.key, r.right?.key)}</th>
                  <td>{cell(data.left, r.left)}</td>
                  <td>{cell(data.right, r.right)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="knowledge-controls">
            {offset > 0 && (
              <button
                type="button"
                className="text-button"
                onClick={() => go(offset - 10)}
              >
                上一页
              </button>
            )}
            {page.next_offset != null && (
              <button
                type="button"
                className="text-button"
                onClick={() => go(page.next_offset!)}
              >
                下一页
              </button>
            )}
          </div>
        </>
      )}
    </div>
  );
}

export function ContrastFigure({
  data,
  research,
  select,
  pointer,
}: Props & { pointer?: string | null }) {
  const [open, set] = useState<Query>();
  const citation = pointer?.match(/^\/data\/value\/stages\/(\d+)/)?.[1];
  const selected = (i: number) => citation != null && i === Number(citation);
  const two = !!data.left.criteria.group;
  const { shared, left_only, right_only } = data.membership ?? {};
  const button = (query: Query) => (
    <button
      type="button"
      className="text-button"
      aria-expanded={open?.label === query.label}
      onClick={() => set(open?.label === query.label ? undefined : query)}
    >
      {query.label}
    </button>
  );
  const entries = (query: Query) => (
    <Members
      {...{ data, research, select, query }}
      close={() => set(undefined)}
      key={JSON.stringify(query)}
    />
  );
  return (
    <section
      className="knowledge-text knowledge-contrast"
      aria-label="编码与样本比较"
    >
      <div className="contrast-intro">
        <strong>{data.question}</strong>
        <p>
          {data.unit ? "以" + data.unit + "为单位，" : "分别按两边的单位，"}
          {data.left.outcome_label &&
          data.left.outcome_label === data.right.outcome_label
            ? "比较“" + data.left.outcome_label + "”的比例。"
            : "比较" +
              data.left.outcome_meaning +
              (data.left.outcome_meaning === data.right.outcome_meaning
                ? ""
                : "与" + data.right.outcome_meaning) +
              "中取值为“" +
              data.event +
              "”的比例。"}
          {two
            ? describeGroup(data.left, "focal") ===
                describeGroup(data.right, "focal") &&
              describeGroup(data.left, "reference") ===
                describeGroup(data.right, "reference")
              ? "差值为“" +
                describeGroup(data.left, "focal") +
                "”减“" +
                describeGroup(data.left, "reference") +
                "”。"
              : "每一步均用上组减下组。"
            : ""}
        </p>
      </div>
      {!data.membership && (
        <p>{data.identity?.reason}仅列出各表的估计，暂不分解变化。</p>
      )}
      {shared === 0 && (
        <p>两边没有共同记录，无法区分更换判据和更换样本的影响。</p>
      )}
      {data.key_alignment && (
        <p>
          {data.identity?.reason}对应依据为{data.key_alignment.basis}
        </p>
      )}
      {data.stages.map((step, i) => {
        if (!step.show && !selected(i)) return null;
        const frame = data[step.origin],
          w = data[step.weight_origin].criteria.weight;
        return (
          <section
            className="contrast-step"
            key={step.stage}
            data-current={selected(i) || undefined}
          >
            <div className="contrast-heading">
              <b>{step.label}</b>
              <small>
                {step.scope}　{step.units} 个{frame.unit ?? data.unit}
                {step.language_ids != null
                  ? "，涉及 " + step.language_ids + " 个语言标识"
                  : ""}
                {w ? "，按 " + w + " 加权" : ""}
              </small>
              <strong>
                {two ? difference(step.estimate) : percent(step.estimate)}
              </strong>
            </div>
            {[...step.groups].reverse().map((g) => {
              const k = g.group;
              const group = k ? describeGroup(frame, k) : "占比";
              const title = step.label + "，" + step.scope + "，" + group;
              const cells = (numerator: boolean) => {
                const label =
                  title + "，" + (numerator ? "符合条件" : "全部纳入");
                return (
                  <button
                    type="button"
                    aria-label={
                      label +
                      " " +
                      (numerator ? g.observed_event_count : g.observed_units) +
                      " 条"
                    }
                    title={label}
                    aria-expanded={open?.label === label}
                    onClick={() =>
                      set(
                        open?.label === label
                          ? undefined
                          : {
                              view: "members",
                              label,
                              contribution: {
                                stage: step.stage,
                                group: k,
                                numerator,
                              },
                            },
                      )
                    }
                  >
                    {numerator ? g.observed_event_count : g.observed_units}
                  </button>
                );
              };
              return (
                <div key={k ?? "rate"}>
                  <div className="contrast-bar">
                    <span>{group}</span>
                    <span aria-hidden="true">
                      <i
                        data-side={k ?? "rate"}
                        style={{ width: 100 * (g.estimate ?? 0) + "%" }}
                      />
                    </span>
                    <span>{percent(g.estimate)}</span>
                    <span>
                      {cells(true)} / {cells(false)}
                    </span>
                  </div>
                  {w && (
                    <small>
                      加权分子与分母　{weight(g.weighted_numerator)} /{" "}
                      {weight(g.weight_denominator)}，非零权重{" "}
                      {g.contributing_units} 条
                    </small>
                  )}
                </div>
              );
            })}
            {open?.contribution?.stage === step.stage && entries(open)}
          </section>
        );
      })}
      <small>点分子看符合条件的记录，点分母看本组全部已观察记录。</small>
      <div className="knowledge-controls">
        {shared != null && button({ view: "shared", label: "共同 " + shared })}
        {!!data.changes.group_changed &&
          button({
            view: "group_changed",
            label: "换组 " + data.changes.group_changed,
          })}
        {!!left_only &&
          button({ view: "left_only", label: "退出 " + left_only })}
        {!!right_only &&
          button({ view: "right_only", label: "新增 " + right_only })}
        {(data.left.excluded > 0 || data.right.excluded > 0) &&
          button({ view: "excluded", label: "查看未纳入原因" })}
      </div>
      {open && !open.contribution && entries(open)}
      {!!data.directions.length && (
        <p>
          {data.directions
            .map(
              (d) =>
                describeGroup(data.left, d.from) +
                "转为" +
                describeGroup(data.right, d.to) +
                "的有 " +
                d.count +
                " 条",
            )
            .join("，")}
          。
        </p>
      )}
      {data.fixed_outcome != null && (
        <p>
          {data.fixed_outcome
            ? "共同记录的结果值不变。"
            : "共同记录中 " + data.changes.value_changed + " 条结果值改变。"}
          {!!data.changes.language_cluster_changed &&
            data.left.criteria.language &&
            data.right.criteria.language &&
            "有 " +
              data.changes.language_cluster_changed +
              " 条记录的语言标识不同。"}
          {!!data.changed_conditions?.length &&
            "涉及" + data.changed_conditions.join("、") + "。"}
          {(data.changed_conditions?.length > 1 ||
            Object.values(data.changes).filter(Boolean).length > 1) &&
            "同时改变的条件无法单独归因。"}
        </p>
      )}
      <details>
        <summary>核对比较条件和未纳入范围</summary>
        {[data.left, data.right].map((f) => (
          <section key={f.criteria.label}>
            <b>
              {f.criteria.label}　{f.title}（第 {f.revision} 版）
            </b>
            {f.scope && <p>{f.scope}</p>}
            {f.key && (
              <p>
                记录键为{" "}
                {f.key
                  .map((k) =>
                    f.key_meanings?.[k]
                      ? k + "（" + f.key_meanings[k] + "）"
                      : k,
                  )
                  .join("、")}
                。
              </p>
            )}
            <p>
              {f.group_meaning && f.group_meaning + "。"}
              {f.criteria.group &&
                "比较组 " +
                  f.criteria.group.comparison +
                  "，参照组 " +
                  f.criteria.group.reference +
                  "。"}
              结果列为 {f.criteria.outcome}，取值 {data.event}。
            </p>
            {Object.entries(f.criteria.where ?? {}).map(([k, v]) => (
              <small key={k}>
                {k} = {v}　
              </small>
            ))}
            <p>
              符合范围和分组条件 {f.considered} 条，纳入 {f.included} 条。
              {f.excluded > 0 &&
                "排除原因可重叠。" +
                  Object.entries(f.overlapping_reasons)
                    .map(([k, v]) => (reason[k] ?? k) + " " + v)
                    .join("，") +
                  "。"}
            </p>
          </section>
        ))}
      </details>
    </section>
  );
}
