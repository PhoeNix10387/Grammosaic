import { useLayoutEffect, useRef, useState } from "react";
import type { components } from "../../shared/api/generated";
import { request } from "../../shared/api/client";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import "./masked-prediction.css";

type S = components["schemas"];
type Read = S["ValidationRead"];
type Protocol = Read["protocol"];
type Scope = Read["scope"];
type Scores = Partial<
  Record<"mae" | "brier_score" | "accuracy", number | null>
>;
type Summary = {
  group_key: "area" | "family";
  training_membership: "other_groups" | "other_partition_same_group";
  masked_units: number;
  paired_scored_units: number;
  excluded_unknown_group_units: number;
  unsupported_units: number;
  unsupported_reasons: Partial<Record<Scope, number>>;
  test_units_sharing_training_endpoint?: Record<string, number>;
  paired_baseline: Scores | null;
  paired_informative: Scores | null;
};
type Measure = { name: string; measurement_id: string };
export type ValidationSummary = {
  target: Measure;
  predictors: Measure[];
  target_kind: string;
  protocols: Partial<Record<Protocol, Summary>>;
  target_units: number;
  known_target_units: number;
  seed: number;
  neighbor_count: number;
};

const cause = {
  paired: "两种方法都能评分",
  unsupported: "不能同时评分",
  no_training_targets: "没有可供训练的对象",
  no_comparable_predictors: "没有可比的辅助测量",
  excluded: "分组未知，未参与检验",
  missing: "原本缺少目标值",
  training: "训练记录",
  test: "检验记录",
};
function name(reading: Summary) {
  const grouping = reading.group_key === "family" ? "语系" : "地区";
  return reading.training_membership === "other_groups"
    ? "留出整个" + grouping
    : "同一" + grouping + "内";
}
const count = (n: number) => n.toLocaleString("zh-CN");
function score(value: number, percent: boolean) {
  return percent
    ? +(value * 100).toFixed(2) + "%"
    : Number(value.toPrecision(4)).toString();
}

function Comparison({ row, metric }: { row: Summary; metric: keyof Scores }) {
  const a = row.paired_baseline?.[metric],
    b = row.paired_informative?.[metric];
  if (a == null || b == null) return <>无法比较</>;
  const percent = metric === "accuracy";
  const sameDisplay = a !== b && score(a, percent) === score(b, percent);
  const label = (x: number) =>
    sameDisplay
      ? String(percent ? x * 100 : x) + (percent ? "%" : "")
      : score(x, percent);
  return (
    <span className="mask-comparison">
      <span title={String(a)}>{label(a)}</span>
      <span aria-label="到">→</span>
      <strong title={String(b)}>{label(b)}</strong>
    </span>
  );
}
type Selection = Pick<Read, "protocol" | "scope">;

export function MaskedPrediction({
  value,
  research,
  resultRef,
}: {
  value: ValidationSummary;
  research: string;
  resultRef: string;
}) {
  const numeric = value.target_kind === "numeric";
  const entries = Object.entries(value.protocols) as [Protocol, Summary][];
  const [choice, select] = useState<Selection>();
  const current = choice && value.protocols[choice.protocol];
  const missing = value.target_units - value.known_target_units;
  const reference = numeric ? "训练记录的中位数" : "训练记录中各类别的比例";
  const short = (m: Measure) =>
    m.measurement_id.startsWith("material:")
      ? m.name
      : m.measurement_id
          .replace(/^grambank:/, "Grambank ")
          .replace(/^wals:/, "WALS ");
  const label = value.predictors.map(short).join("、");
  const scopeButton = (
    protocol: Protocol,
    scope: Scope,
    n: number,
    text: string,
  ) => (
    <button
      type="button"
      aria-pressed={choice?.protocol === protocol && choice.scope === scope}
      onClick={() => select({ protocol, scope })}
    >
      {count(n)} {text}
    </button>
  );
  return (
    <section className="mask-reading" aria-label="遮盖已知值做预测检验">
      <div className="mask-heading">
        <h3>
          用 {label} 预测 {short(value.target)}
        </h3>
        <p>
          箭头左侧以{reference}
          为基准，右侧按辅助测量寻找相近的记录。每行只比较双方都能评分的记录，每条等权。
        </p>
      </div>
      <div className="mask-table">
        <table aria-label="同一批记录上的预测比较">
          <thead>
            <tr>
              <th>如何留出</th>
              <th>可比较 / 遮盖</th>
              {numeric ? (
                <th>
                  平均绝对误差<small>越低越好</small>
                </th>
              ) : (
                <>
                  <th>
                    猜对的比例<small>越高越好</small>
                  </th>
                  <th>
                    概率误差<small>越低越好</small>
                  </th>
                </>
              )}
            </tr>
          </thead>
          <tbody>
            {entries.map(([key, row]) => (
              <tr key={key} data-active={choice?.protocol === key}>
                <th scope="row">{name(row)}</th>
                <td>
                  {scopeButton(
                    key,
                    "paired",
                    row.paired_scored_units,
                    "/ " + count(row.masked_units),
                  )}
                  {row.unsupported_units > 0 &&
                    scopeButton(
                      key,
                      "unsupported",
                      row.unsupported_units,
                      "条不能同时评分",
                    )}
                  {row.excluded_unknown_group_units > 0 &&
                    scopeButton(
                      key,
                      "excluded",
                      row.excluded_unknown_group_units,
                      "条分组未知",
                    )}
                </td>
                {numeric ? (
                  <td>
                    <Comparison row={row} metric="mae" />
                  </td>
                ) : (
                  <>
                    <td>
                      <Comparison row={row} metric="accuracy" />
                    </td>
                    <td>
                      <Comparison row={row} metric="brier_score" />
                    </td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {missing > 0 &&
        entries.length > 0 &&
        scopeButton(entries[0][0], "missing", missing, "条原本缺值，未遮盖")}
      <details>
        <summary>查看测量与检验方法</summary>
        {[value.target, ...value.predictors].map((m) => (
          <p key={m.measurement_id}>
            {short(m)}
            {short(m) !== m.name && "　" + m.name}
          </p>
        ))}
        <p>
          原本已知 {count(value.known_target_units)}{" "}
          条。组内检验把同组记录分成两份，交替作训练和检验。整组留出时仅用其他组训练。分组不明的对象不参与对应的划分。随机种子为{" "}
          {value.seed}。
        </p>
        <p>
          相近记录由训练组的测量值确定，取前 {value.neighbor_count}{" "}
          个并保留边界处的并列记录。
          {!numeric &&
            "概率误差为各类别预测概率与实际结果的平方差之和，再对记录取平均（Brier 分数）。"}{" "}
          这项检验不会填补原本缺失的值。
        </p>
      </details>
      {entries.map(([key, row]) =>
        Object.entries(row.test_units_sharing_training_endpoint ?? {}).map(
          ([axis, n]) =>
            n > 0 && (
              <p key={key + axis}>
                {name(row)}仍有 {count(n)} 条检验记录与训练记录共用
                {axis === "society" ? "社会" : "语言"}，不能视为完全独立。
              </p>
            ),
        ),
      )}
      {!choice && (
        <p className="mask-hint">
          点选表中的数量，查阅检验对象和对应的训练记录。
        </p>
      )}
      {choice && current && (
        <MaskingMembers
          key={JSON.stringify([choice, resultRef])}
          research={research}
          selection={choice}
          summary={current}
          resultRef={resultRef}
        />
      )}
    </section>
  );
}

function MaskingMembers({
  research,
  selection,
  summary,
  resultRef,
}: {
  research: string;
  selection: Selection;
  summary: Summary;
  resultRef: string;
}) {
  const [reason, filter] = useState(selection.scope);
  const [split, show] = useState<{
    scope: "training" | "test";
    fold: number;
    label: string;
  }>();
  const [cursor, move] = useState({ offset: 0, search: "" });
  const [source, remember] = useState(cursor);
  const region = useRef<HTMLElement>(null);
  const returnRow = useRef<{id:string; index:number; top:number; left:number}>(undefined);
  const afterRead = useRef<"back" | "record" | "prev" | "next" | "search" | undefined>(undefined);
  const limit = 25;
  const body = {
    result_ref: resultRef,
    ...selection,
    ...cursor,
    limit,
    scope: split?.scope ?? reason,
    fold: split?.fold,
  };
  const read = useObjectRead(JSON.stringify([research, body]), (signal) =>
    request<S["ValidationPage"]>(
      "/researches/" +
        encodeURIComponent(research) +
        "/samples/validation/read",
      { method: "POST", body: JSON.stringify(body), signal },
    ),
  );
  const page = read.value;
  useLayoutEffect(() => {
    const root = region.current;
    if (!root || !afterRead.current) return;
    const doc = root.ownerDocument;
    if (read.pending) {
      // A later focus choice wins, including moving to a different panel.
      const cancel = () => { afterRead.current = undefined; };
      doc.addEventListener("focusin", cancel);
      doc.addEventListener("pointerdown", cancel);
      return () => {
        doc.removeEventListener("focusin", cancel);
        doc.removeEventListener("pointerdown", cancel);
      };
    }
    if (read.error) {
      root.querySelector<HTMLElement>(".read-feedback button")?.focus();
      return;
    }
    const action = afterRead.current;
    afterRead.current = undefined;
    let target = root.querySelector<HTMLElement>(`[data-mask-action="${action}"]:not(:disabled)`);
    if (action === "record" && returnRow.current) {
      const origin = returnRow.current;
      const buttons = root.querySelectorAll<HTMLElement>("[data-mask-unit]");
      target = Array.from(buttons).find(b => b.dataset.maskUnit === origin.id)
        ?? buttons[Math.min(origin.index, buttons.length - 1)];
      const scroll = root.querySelector(".mask-table");
      if (scroll) {
        scroll.scrollTop = origin.top;
        scroll.scrollLeft = origin.left;
      }
    }
    (target ?? root.querySelector<HTMLElement>("[data-mask-paging]:not(:disabled)") ??
      root.querySelector("h4"))?.focus();
  }, [page, read.pending, read.error]);
  const forecast =
    body.scope !== "training" &&
    body.scope !== "excluded" &&
    body.scope !== "missing";
  return (
    <section className="mask-members" aria-label="预测检验记录" ref={region}>
      <h4 tabIndex={-1}>
        {name(summary)}　{cause[reason]}
      </h4>
      {!split && selection.scope === "unsupported" && (
        <div className="mask-filters">
          {(
            [
              "unsupported",
              "no_training_targets",
              "no_comparable_predictors",
            ] as const
          ).map((k) => {
            const n =
              k === "unsupported"
                ? summary.unsupported_units
                : summary.unsupported_reasons[k];
            return (
              !!n && (
                <button
                  key={k}
                  type="button"
                  aria-pressed={reason === k}
                  onClick={() => {
                    filter(k);
                    move({ offset: 0, search: "" });
                  }}
                >
                  {cause[k]} {count(n)}
                </button>
              )
            );
          })}
        </div>
      )}
      {split && (
        <div className="mask-filters">
          <button
            type="button"
            data-mask-action="back"
            onClick={() => {
              afterRead.current = "record";
              show(undefined);
              move(source);
            }}
          >
            ← 返回名单
          </button>
          <span>{split.label} 所在划分</span>
          {(["training", "test"] as const).map((k) => (
            <button
              type="button"
              key={k}
              aria-pressed={split.scope === k}
              onClick={() => {
                show({ ...split, scope: k });
                move({ offset: 0, search: "" });
              }}
            >
              {cause[k]}{" "}
              {page &&
                count(
                  (k === "training" ? page.training_count : page.test_count) ??
                    0,
                )}
            </button>
          ))}
        </div>
      )}
      <form
        className="mask-filters"
        key={JSON.stringify([reason, split, cursor.search])}
        onSubmit={(e) => {
          e.preventDefault();
          afterRead.current = "search";
          move({
            offset: 0,
            search: String(new FormData(e.currentTarget).get("term")).trim(),
          });
        }}
      >
        <input
          data-mask-action="search"
          name="term"
          aria-label="在这份名单内查找"
          type="search"
          defaultValue={cursor.search}
          placeholder="名称、分组或标识"
        />
        <button>查找</button>
        {cursor.search && (
          <button type="button" onClick={() => move({ offset: 0, search: "" })}>
            清除
          </button>
        )}
        {page && (
          <span role="status">
            {page.total
              ? cursor.offset +
                1 +
                "–" +
                (cursor.offset + page.members.length) +
                " / " +
                count(page.total)
              : "没有相应的记录"}
          </span>
        )}
        {page && page.total > limit && (
          <>
            <button
              type="button"
              disabled={!cursor.offset}
              data-mask-paging="" data-mask-action="prev"
              onClick={() => { afterRead.current = "prev"; move({ ...cursor, offset: cursor.offset - limit }); }}
            >
              上一页
            </button>
            <button
              type="button"
              disabled={cursor.offset + limit >= page.total}
              data-mask-paging="" data-mask-action="next"
              onClick={() => { afterRead.current = "next"; move({ ...cursor, offset: cursor.offset + limit }); }}
            >
              下一页
            </button>
          </>
        )}
      </form>
      <ReadFeedback label="检验记录" {...read} retry={() => {
        afterRead.current ??= "search";
        read.retry();
      }} />
      {page && page.members.length > 0 && (
        <div className="mask-table" key={JSON.stringify(body)}>
          <table aria-label={cause[body.scope]}>
            <thead>
              <tr>
                <th>记录</th>
                {body.scope !== "missing" && body.scope !== "excluded" && (
                  <>
                    <th>{summary.group_key === "family" ? "语系" : "地区"}</th>
                    <th>已知值</th>
                  </>
                )}
                {forecast && (
                  <>
                    {body.scope !== "no_training_targets" && <th>基准</th>}
                    {body.scope !== "no_training_targets" &&
                      body.scope !== "no_comparable_predictors" && (
                        <th>加辅助测量</th>
                      )}
                    {!split && <th>划分</th>}
                  </>
                )}
              </tr>
            </thead>
            <tbody>
              {page.members.map((member, index) => {
                const item = member.original;
                const label = String(
                  item.label ??
                    item.object_key ??
                    item.observation_id ??
                    member.unit_id,
                );
                return (
                  <tr key={member.unit_id}>
                    <td>
                      <details>
                        <summary>{label}</summary>
                        <p>
                          {String(item.object_key ?? "")}{" "}
                          {String(item.observation_id ?? "")}
                        </p>
                        <p>{sourceLocation(item)}</p>
                        {member.shared_endpoints?.length ? (
                          <p>
                            训练组也涉及这一
                            {member.shared_endpoints
                              .map((x) => (x === "language" ? "语言" : "社会"))
                              .join("、")}
                          </p>
                        ) : null}
                        {!item.object_key && !item.observation_id && (
                          <small>{member.unit_id}</small>
                        )}
                      </details>
                    </td>
                    {body.scope !== "missing" && body.scope !== "excluded" && (
                      <>
                        <td>{member.group}</td>
                        <td>{String(member.observed ?? "—")}</td>
                      </>
                    )}
                    {forecast && (
                      <>
                        {body.scope !== "no_training_targets" && (
                          <td>
                            <Prediction value={member.baseline} />
                          </td>
                        )}
                        {body.scope !== "no_training_targets" &&
                          body.scope !== "no_comparable_predictors" && (
                            <td>
                              {member.unsupported_reason ? (
                                (cause[member.unsupported_reason as Scope] ??
                                member.unsupported_reason)
                              ) : (
                                <Prediction value={member.informative} />
                              )}
                            </td>
                          )}
                        {!split && (
                          <td>
                            <button
                              type="button"
                              data-mask-unit={member.unit_id}
                              onClick={() => {
                                const scroll = region.current?.querySelector(".mask-table");
                                returnRow.current = {id: member.unit_id, index,
                                  top: scroll?.scrollTop ?? 0, left: scroll?.scrollLeft ?? 0};
                                afterRead.current = "back";
                                remember(cursor);
                                move({ offset: 0, search: "" });
                                show({
                                  scope: "training",
                                  fold: member.fold!,
                                  label,
                                });
                              }}
                            >
                              查看划分
                            </button>
                          </td>
                        )}
                      </>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function sourceLocation(item: S["ValidationCase"]["original"]) {
  const loc = item.location as { path?: string; ordinal?: number } | undefined;
  return [loc?.path, loc?.ordinal != null ? "记录序号 " + loc.ordinal : null]
    .filter(Boolean)
    .join("　");
}
function Prediction({ value }: { value: S["ValidationCase"]["baseline"] }) {
  if (!value) return <>—</>;
  const name = String(value.value ?? "—");
  if (!Array.isArray(value.probabilities)) return <>{name}</>;
  return (
    <details>
      <summary>{name}</summary>
      {(value.probabilities as { category: string; probability: number }[]).map(
        (p) => (
          <p key={p.category}>
            {p.category}　{score(p.probability, true)}
          </p>
        ),
      )}
    </details>
  );
}
