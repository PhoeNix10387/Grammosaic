import { useRef, useState, type FormEvent } from "react";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { request } from "../../shared/api/client";
import { useObjectRead } from "../../shared/useObjectRead";
import {
  base,
  type S,
  type Summary,
  type Edition,
  type Target,
} from "./editions";
import { ContrastFigure, recordLabel, type Comparison } from "./ContrastFigure";

type Props = { research: string; select: (target: Target) => void };
type RecordSide = {
  key?: string[];
  target?: Target;
  values: Record<string, string>;
};
type Definition = { field: string; meaning: string; undetermined: string[] };
type Side = Summary & {
  statement: string;
  table?: Pick<S["TableInfo"], "fields" | "unit" | "key"> | null;
};
type Alignment = {
  left: Definition;
  right: Definition;
  raw_equal: number;
  raw_different: number;
  both_undetermined: number;
  left_undetermined: number;
  right_undetermined: number;
  relation: string;
  reason?: string;
};
type Conditions = S["CompareReadings"]["fields"];
type View = S["CompareReadings"]["view"];
export type Paired = {
  left: Side;
  right: Side;
  alignment: string;
  identity?: Comparison["identity"];
  key_alignment?: S["KeyAlignment"] | null;
  unit_labels_equal: boolean;
  sources: {
    overlap: {
      by: "location" | "work" | "identified_observation" | "native_row" | "file" | "physical_page";
      key: string | [string, number] | [string, string, number];
      left: number[];
      right: number[];
    }[];
    left: { scope: S["ObservationContext"] }[];
    right: { scope: S["ObservationContext"] }[];
  };
  membership?: { common: number; left_only: number; right_only: number };
  fields?: Alignment[];
  raw_change_patterns?: { changed_fields: number[]; count: number }[];
  records?: { key: string[]; left?: RecordSide; right?: RecordSide }[];
  next_offset?: number;
  matched?: number;
};
const explanation = {
  location: "同一位置",
  native_row: "同一版数据库的同一观察行",
  file: "同一份文件",
  physical_page: "同一文件的同一物理页",
  work: "共同引用",
  identified_observation: "同一观察标识",
};
function headers(s: Side) {
  return Object.entries(s.table?.fields ?? {}).map(([name, desc]) => (
    <option key={name} value={name}>
      {name}　{desc}
    </option>
  ));
}

export function PairView({
  data,
  select,
}: {
  data: Paired;
  select: Props["select"];
}) {
  const { membership: counts, fields, sources } = data;
  const same = data.left.id === data.right.id;
  const show = (s?: RecordSide) => {
    if (!s) return "没有此项";
    const text =
      Object.entries(s.values)
        .map(([k, v]) => k + " = " + (v || "空值"))
        .join("，") || "查看记录";
    return s.target ? (
      <button
        type="button"
        className="text-button"
        onClick={() => select(s.target!)}
      >
        {text}
      </button>
    ) : (
      text
    );
  };
  return (
    <section className="knowledge-text knowledge-grid">
      {!same && (
        <div className="edition-pair">
          {([data.left, data.right] as Side[]).map((s, i) => (
            <section key={i}>
              <b>
                {i ? "后者" : "前者"}　{s.title}
              </b>
              <small>
                第 {s.revision} 版　
                {s.collection === "study" ? "本研究" : "个人笔记"}
              </small>
              <p>{s.statement}</p>
              {s.scope && <p>{s.scope}</p>}
              {s.table && (
                <small>
                  按{s.table.unit}计，记录键为{" "}
                  {s.table.key
                    .map((k) => k + "（" + s.table!.fields[k] + "）")
                    .join("、")}
                </small>
              )}
              {sources[i ? "right" : "left"].map(({ scope: c }, idx) => (
                <p key={idx}>
                  {[
                    c.language,
                    c.variety,
                    c.community,
                    c.time,
                    c.setting,
                    c.uncertainty,
                  ]
                    .filter(Boolean)
                    .join("，")}
                </p>
              ))}
            </section>
          ))}
        </div>
      )}
      {!same && sources.overlap.length > 0 && (
        <details>
          <summary>两处依据有交集，核对是否同一观察</summary>
          {sources.overlap.map((x, i) => (
            <p key={i}>
              {explanation[x.by]}　
              {x.by === "physical_page" && Array.isArray(x.key) && `第 ${x.key[1]} 页，`}
              {(x.by === "work" || x.by === "identified_observation") &&
                x.key + "，"}
              前者出处 {x.left.map((n) => n + 1).join("、")}，后者出处{" "}
              {x.right.map((n) => n + 1).join("、")}
            </p>
          ))}
          <small>
            引用同一著作的不同记录可能来自不同调查。未标明共同来源也不能据此认定彼此独立。
          </small>
        </details>
      )}
      {data.alignment === "unresolved_key_dimensions" && (
        <p>两表记录键的组成不同，需先确定对应关系。</p>
      )}
      {data.identity?.status === "unresolved" && (
        <p>{data.identity.reason}仍可分别试算比例。</p>
      )}
      {counts && (
        <>
          {same ? (
            <strong>
              同表逐行核对，共 {counts.common} 条。这里比较原始取值。
            </strong>
          ) : (
            <>
              <strong>
                共同记录 {counts.common} 条，仅前者 {counts.left_only}{" "}
                条，仅后者 {counts.right_only} 条
              </strong>
              <small>
                {!data.unit_labels_equal && "两表的分析单位标注不同。"}
                {data.identity?.reason ?? "先按所列记录键依次匹配。"}
                {data.key_alignment?.basis ??
                  "相同的键或数值不能确定两边含义相同。"}
              </small>
            </>
          )}
          {fields?.length ? (
            fields.map(({ left: a, right: b, ...x }, i) => (
              <section className="field-diff" key={i}>
                <span>
                  {a.field}（{a.meaning}） 与 {b.field}（{b.meaning}）
                </span>
                <strong>
                  相同 {x.raw_equal}　不同 {x.raw_different}
                </strong>
                <div aria-hidden="true">
                  <i
                    style={{
                      width:
                        (100 * x.raw_different) / Math.max(1, counts.common) +
                        "%",
                    }}
                  />
                </div>
                {x.relation !== "unresolved" && (
                  <p>
                    {x.relation === "comparable"
                      ? "按同一含义比较"
                      : "两列含义不同"}
                    　{x.reason}
                  </p>
                )}
                {x.both_undetermined +
                  x.left_undetermined +
                  x.right_undetermined >
                  0 && (
                  <small>
                    未定值包括两边均未定 {x.both_undetermined}，仅前者未定{" "}
                    {x.left_undetermined}，仅后者未定 {x.right_undetermined}。
                  </small>
                )}
              </section>
            ))
          ) : (
            <p>没有自动配上的字段，请选择要核对的两列。</p>
          )}
          {!!fields && fields.length > 1 && (
            <details>
              <summary>同时发生哪些变动</summary>
              {data.raw_change_patterns?.map((p, i) => (
                <p key={i}>
                  {p.changed_fields
                    .map(
                      (n) =>
                        fields[n].left.field + " 与 " + fields[n].right.field,
                    )
                    .join("、") || "选定列均无变动"}
                  　{p.count} 条
                </p>
              ))}
            </details>
          )}
          {!!data.records?.length && (
            <table>
              <thead>
                <tr>
                  <th>记录键</th>
                  <th>前者</th>
                  <th>后者</th>
                </tr>
              </thead>
              <tbody>
                {data.records.map((r) => (
                  <tr key={JSON.stringify([!!r.left, r.key])}>
                    <th>{recordLabel(r.key, r.right?.key)}</th>
                    <td>{show(r.left)}</td>
                    <td>{show(r.right)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  );
}

function Trial({
  research,
  select,
  data,
}: Props & { data: Pick<Paired, "left" | "right" | "key_alignment"> }) {
  const options = useRef<HTMLDetailsElement>(null);
  const [group, split] = useState(false);
  const [args, change] = useState<string | null>(null);
  const trial = useObjectRead(args, (signal) =>
    request<Comparison>(base(research) + "/contrast", {
      method: "POST",
      readOnly: true,
      signal,
      body: args,
    }),
  );
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const get = (key: string) => String(f.get(key) ?? "") || undefined;
    const frame = (s: Side, key: string) => ({
      id: s.id,
      label: get(key + "label"),
      outcome: get(key + "outcome"),
      group: group
        ? {
            column: get(key + "group"),
            reference: get(key + "reference"),
            comparison: get(key + "comparison"),
          }
        : undefined,
      weight: get(key + "weight"),
      language: get(key + "language"),
    });
    change(
      JSON.stringify({
        event: get("event"),
        question: get("question"),
        key_alignment: data.key_alignment,
        left: frame(data.left, "a"),
        right: frame(data.right, "b"),
      }),
    );
    if (options.current) options.current.open = false;
  }
  return (
    <>
      <details ref={options}>
        <summary>{args ? "调整试算条件" : "试算两种读法下的比例"}</summary>
        <small>
          请核对两边的事件含义和编码。尚未确认记录对应时分别计算各表比例。试算不改变采用。
        </small>
        <form
          className="knowledge-entry"
          onChange={() => change(null)}
          onSubmit={submit}
        >
          <label>
            比较的问题
            <input name="question" required />
          </label>
          <label>
            两边都计入分子的取值
            <input required name="event" />
          </label>
          <label>
            <input
              type="checkbox"
              checked={group}
              onChange={(e) => split(e.target.checked)}
            />{" "}
            比较两组之差
          </label>
          <div className="edition-pair">
            {([data.left, data.right] as Side[]).map((s, i) => {
              const key = i ? "b" : "a";
              const menu = (name: string, label: string, required = false) => (
                <label>
                  {label}
                  <select name={key + name} required={required}>
                    <option value="">{required ? "选择一列" : "不指定"}</option>
                    {headers(s)}
                  </select>
                </label>
              );
              return (
                <fieldset key={key}>
                  <legend>
                    {i ? "后者" : "前者"}　{s.title}
                  </legend>
                  <label>
                    图中名称
                    <input
                      name={key + "label"}
                      defaultValue={i ? "第二种读法" : "第一种读法"}
                      required
                    />
                  </label>
                  {menu("outcome", "结果", true)}
                  {group && (
                    <>
                      {menu("group", "分组", true)}
                      <label>
                        比较组编码
                        <input name={key + "comparison"} required />
                      </label>
                      <label>
                        减去参照组编码
                        <input name={key + "reference"} required />
                      </label>
                    </>
                  )}
                  <details>
                    <summary>语言标识与权重</summary>
                    {menu("language", "语言标识")}
                    {menu("weight", "权重，默认各条等权")}
                  </details>
                </fieldset>
              );
            })}
          </div>
          <button type="submit" disabled={trial.pending}>
            按所选条件试算
          </button>
        </form>
      </details>
      {args && <ReadFeedback {...trial} label="两种读法下的结果" />}
      {args && trial.value && (
        <ContrastFigure
          key={args}
          {...{ research, select }}
          data={trial.value}
        />
      )}
    </>
  );
}

function Compare({
  research,
  entry,
  right,
  select,
}: Props & { entry: Edition; right: Summary }) {
  const [fields, align] = useState<Conditions>();
  const [basis, declare] = useState<string>();
  const [view, choose] = useState<View>("summary");
  const [offset, go] = useState(0);
  const [draftFields, update] = useState<{ left: string; right: string }[]>([]);
  const body = JSON.stringify({
    left: entry.id,
    right: right.id,
    offset,
    view,
    fields,
    key_alignment: basis ? { basis } : undefined,
  });
  const same = entry.id === right.id;
  const pair = useObjectRead(
    same && !fields ? null : research + body,
    (signal) =>
      request<Paired>(base(research) + "/compare", {
        method: "POST",
        body,
        signal,
        readOnly: true,
      }),
  );
  const v = pair.value;
  const sides = same ? { left: entry, right: entry } : v;
  return (
    <>
      <ReadFeedback label="核对两版" {...pair} />
      {v && <PairView data={v} select={select} />}
      {basis ? (
        <button
          type="button"
          className="text-button"
          onClick={() => {
            go(0);
            choose("summary");
            declare(undefined);
          }}
        >
          取消本次对应
        </button>
      ) : (
        v?.identity?.status === "unresolved" &&
        v.unit_labels_equal &&
        v.left.table?.key.length === v.right.table?.key.length && (
          <details>
            <summary>说明两表可按相同键值对应的依据</summary>
            <form
              className="knowledge-entry"
              onSubmit={(e) => {
                e.preventDefault();
                const text = String(
                  new FormData(e.currentTarget).get("basis") ?? "",
                ).trim();
                if (text) declare(text);
              }}
            >
              <label>
                为什么两表的编号代表同一对象
                <input
                  name="basis"
                  required
                  pattern=".*\S.*"
                  placeholder="请核对来源、观察范围和时期"
                />
              </label>
              <button type="submit">本次按相同键值核对</button>
            </form>
          </details>
        )
      )}
      {sides && (same || v?.membership) && (
        <>
          <details>
            <summary>按题意选择对应列</summary>
            {draftFields.map((p, i) => (
              <div className="knowledge-filter" key={i}>
                {(["left", "right"] as const).map((side) => (
                  <select
                    key={side}
                    value={p[side]}
                    aria-label={
                      (side === "left" ? "前者" : "后者") + "字段 " + (i + 1)
                    }
                    onChange={(e) =>
                      update(
                        draftFields.map((old, j) =>
                          j !== i ? old : { ...old, [side]: e.target.value },
                        ),
                      )
                    }
                  >
                    <option value="">选一列</option>
                    {headers(sides[side])}
                  </select>
                ))}
                <button
                  type="button"
                  className="text-button"
                  onClick={() => update(draftFields.filter((_, j) => i !== j))}
                >
                  移除
                </button>
              </div>
            ))}
            <div className="knowledge-controls">
              <button
                type="button"
                className="text-button"
                onClick={() =>
                  update([...draftFields, { left: "", right: "" }])
                }
              >
                添加一组对应列
              </button>
              {(!same || draftFields.length > 0) && (
                <button
                  type="button"
                  className="text-button"
                  disabled={draftFields.some(
                    (p) => !p.left || !p.right || (same && p.left === p.right),
                  )}
                  onClick={(e) => {
                    go(0);
                    choose("summary");
                    align(
                      draftFields.length
                        ? draftFields.map((pair) => ({
                            ...pair,
                            relation: "unresolved" as const,
                          }))
                        : undefined,
                    );
                    e.currentTarget.closest("details")?.removeAttribute("open");
                  }}
                >
                  {draftFields.length ? "核对所选列" : "按同名列核对"}
                </button>
              )}
            </div>
          </details>
          {v && (
            <div className="knowledge-controls">
              <select
                aria-label="查看记录范围"
                value={view}
                onChange={(e) => {
                  choose(e.target.value as View);
                  go(0);
                }}
              >
                <option value="summary">仅看汇总</option>
                <option value="changes">
                  {same ? "两列不同的记录" : "有变化的记录"}
                </option>
                {!same && (
                  <>
                    <option value="left_only">仅前者有</option>
                    <option value="right_only">仅后者有</option>
                    <option value="common">共同记录</option>
                  </>
                )}
                {(v.fields?.length ?? 0) > 1 && (
                  <option value="joint_changes">所选列均变动</option>
                )}
                <option value="all">全部记录</option>
              </select>
              {view !== "summary" && <small>共 {v.matched} 条</small>}
              {offset > 0 && (
                <button
                  type="button"
                  className="text-button"
                  onClick={() => go(Math.max(offset - 12, 0))}
                >
                  上一页
                </button>
              )}
              {v.next_offset != null && (
                <button
                  type="button"
                  className="text-button"
                  onClick={() => go(v.next_offset!)}
                >
                  下一页
                </button>
              )}
            </div>
          )}
        </>
      )}
      {sides?.left.table && sides.right.table && (
        <Trial {...{ research, select }} data={sides} />
      )}
    </>
  );
}

export function CompareEditions({
  research,
  entry,
  select,
}: Props & { entry: Edition }) {
  const [right, choose] = useState<Summary>();
  const [query, search] = useState("");
  const [offset, go] = useState(0);
  const [series, restrict] = useState(false);
  const body = JSON.stringify({
    query,
    offset,
    series: series ? entry.series : undefined,
    limit: 8,
  });
  const list = useObjectRead(right ? null : research + body, (signal) =>
    request<S["ReadingPage"]>(base(research) + "/find", {
      method: "POST",
      body,
      signal,
      readOnly: true,
    }),
  );
  if (right)
    return (
      <div className="knowledge-entry">
        <button
          type="button"
          className="text-button"
          onClick={() => choose(undefined)}
        >
          重新选择比较对象
        </button>
        <Compare {...{ research, select, entry, right }} />
      </div>
    );
  return (
    <section className="knowledge-entry">
      <input
        aria-label="查找比较对象"
        placeholder="查找另一份笔记、判据或编码"
        type="search"
        value={query}
        onChange={(e) => {
          search(e.target.value);
          go(0);
        }}
      />
      {entry.revision > 1 && (
        <label>
          <input
            type="checkbox"
            checked={series}
            onChange={(e) => {
              restrict(e.target.checked);
              go(0);
            }}
          />{" "}
          查找同一条笔记的其他版本
        </label>
      )}
      <ReadFeedback label="比较对象" {...list} />
      {list.value?.items.map((s) =>
        s.id !== entry.id || entry.table ? (
          <button
            type="button"
            className="knowledge-item"
            key={s.id}
            onClick={() => choose(s)}
          >
            <small>
              {s.collection === "study" ? "本研究" : "个人笔记"}　第{" "}
              {s.revision} 版
            </small>
            {s.id === entry.id ? "比较本表中的两列" : s.title}
          </button>
        ) : null,
      )}
      {list.value &&
        !list.value.items.some((s) => s.id !== entry.id || entry.table) && (
          <small>没有其他符合条件的笔记。</small>
        )}
      <div className="knowledge-controls">
        {offset > 0 && (
          <button
            type="button"
            className="text-button"
            onClick={() => go(offset - 8)}
          >
            上一页
          </button>
        )}
        {list.value?.next_offset != null && (
          <button
            type="button"
            className="text-button"
            onClick={() => go(list.value!.next_offset!)}
          >
            下一页
          </button>
        )}
      </div>
    </section>
  );
}
