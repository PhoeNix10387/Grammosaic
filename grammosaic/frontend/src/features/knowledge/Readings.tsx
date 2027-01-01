import { useEffect, useState, type FormEvent } from "react";
import { ApiError, operationId, request } from "../../shared/api/client";
import {
  base,
  changed,
  kept,
  kinds,
  type Edition,
  type S,
  type Summary,
  type Target,
  useEditionChanges,
} from "./editions";
import { EditionActions } from "./EditionActions";
import { CodingTable } from "./CodingTable";
import { Decisions } from "./Decisions";
import { PublicEvidence, RecordFields, valueText } from "./PublicEvidence";
export type { Edition } from "./editions";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import "./readings.css";

type ViewProps = {
  research: string;
  selection?: Target;
  select: (t: Target) => void;
  viewPersonal?: (s: Summary | null) => void;
};

function Excerpt({ value }: { value: unknown }) {
  if (
    value &&
    typeof value === "object" &&
    "rows" in value &&
    Array.isArray(value.rows) &&
    "columns" in value &&
    Array.isArray(value.columns)
  ) {
    return (
      <div className="knowledge-cells">
        <table>
          <thead>
            <tr>
              {value.columns.map((v, i) => (
                <th key={i}>{String(v)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {value.rows.map((row, i) => (
              <tr key={i}>
                {row.map((v: unknown, k: number) => (
                  <td key={k}>{v == null ? "" : valueText(v)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  if (value && typeof value === "object" && !Array.isArray(value)) {
    const fields = <RecordFields row={value as Record<string, unknown>} />;
    return Object.keys(value).length <= 4 ? (
      fields
    ) : (
      <details>
        <summary>查看摘录字段</summary>
        {fields}
      </details>
    );
  }
  return <blockquote>{valueText(value)}</blockquote>;
}

function Source({
  source: s,
  index,
  entry,
  research,
  select,
}: {
  source: Edition["sources"][number];
  index: number;
  entry: Edition;
} & ViewProps) {
  const ctx = s.context;
  const copy = s.address.type === "page_image"
    ? entry.sources.findIndex((item, i) => i < index && item.key === s.key)
    : -1;
  const role = (
    { counterexample: "反例", reported: "转引", context: "背景" } as Record<
      string,
      string
    >
  )[s.role ?? "original"];
  return (
    <div className="knowledge-source">
      {!!entry.relations?.length && <small>出处 {index + 1}　</small>}
      <strong>{s.citation ?? s.label}</strong>
      {copy >= 0 && <small>与{entry.relations?.length
        ? `出处 ${copy + 1}` : entry.sources[copy].label}定位到同一文件的同一页、同一区域</small>}
      {s.described_by && <span>　{s.described_by}</span>}
      {role && <small>　{role}</small>}
      {ctx && (
        <p>
          {[ctx.language, ctx.variety, ctx.community, ctx.time, ctx.setting]
            .filter(Boolean)
            .join("，")}
        </p>
      )}
      {ctx?.uncertainty && <p>范围待查　{ctx.uncertainty}</p>}
      {ctx?.works?.map((work) => (
        <small key={work}>{work}</small>
      ))}
      {s.excerpt != null && <Excerpt value={s.excerpt} />}
      {s.rights && <small>使用条件　{s.rights}</small>}
      {s.target && (
        <button
          type="button"
          className="text-button"
          onClick={() => select(s.target!)}
        >
          查看原件
        </button>
      )}
      <PublicEvidence
        research={research}
        id={entry.id}
        address={s.address}
        index={index}
      />
    </div>
  );
}

export function EditionText({
  entry,
  ...props
}: { entry: Edition } & ViewProps) {
  const [show, setShow] = useState(!!props.selection?.row_indices?.length);
  return (
    <div className="knowledge-text">
      <small className="edition-meta">
        <span>{kinds[entry.kind]}</span>
        <span>第 {entry.revision} 版</span>
        <span>
          {entry.recorded_by === "assistant" ? "助手记录" : "研究者记录"}
        </span>
        {entry.retention && (
          <span>{kept[entry.retention]}</span>
        )}
      </small>
      <p>{entry.statement}</p>
      {entry.scope && (
        <p>
          <b>适用范围</b>　{entry.scope}
        </p>
      )}
      {entry.unresolved && <p>尚待核对　{entry.unresolved}</p>}
      {entry.protocol && (
        <details>
          <summary>比较判据与例外</summary>
          <p>比较单位　{entry.protocol.unit}</p>
          {entry.protocol.comparable_when && (
            <p>适用条件　{entry.protocol.comparable_when}</p>
          )}
          {entry.protocol.undecided_when && (
            <p>保留未定　{entry.protocol.undecided_when}</p>
          )}
          {entry.protocol.exceptions?.map((x, i) => (
            <p key={i}>例外　{x}</p>
          ))}
          {entry.protocol.motivated_by && (
            <p>判据来源　{entry.protocol.motivated_by}</p>
          )}
        </details>
      )}
      {entry.table && (
        <details open={show} onToggle={(e) => setShow(e.currentTarget.open)}>
          <summary>
            查看编码表　{entry.table.rows} 条
            {props.selection?.column
              ? "　" + entry.table.fields[props.selection.column]
              : ""}
          </summary>
          {show && <CodingTable entry={entry} {...props} />}
        </details>
      )}
      {entry.sources.length > 0 && (
        <details>
          <summary>记录与出处</summary>
          {!!entry.relations?.length && (
            <section className="knowledge-relations" aria-label="本版来源关系判读">
              <small>第 {entry.revision} 版　{entry.recorded_by === "assistant" ? "助手" : "研究者"}对出处关系的判读</small>
              {entry.relations.map(({ left, right, relation, basis }, i) => {
                const a = `出处 ${left + 1}`;
                const b = `出处 ${right + 1}`;
                const source = entry.sources[left];
                const samePage = source.address.type === "page_image" && source.key === entry.sources[right].key;
                const label = {
                  transcription: `${a} 与${b} 转录了同一条观察`,
                  independent_readings: `${a} 与${b} 对同一材料各自判读，不能据此多算一条观察`,
                  includes: samePage ? `${a} 与${b} 指向相同的书页区域` : `${a} 的范围包含${b}`,
                  conflict: `${a} 与${b} 的记载冲突`,
                  unresolved: `${a} 与${b} 的关系未明`,
                }[relation];
                return <p key={i}><strong>{label}</strong><br />{basis}</p>;
              })}
            </section>
          )}
          {entry.sources.map((s, i) => (
            <Source
              key={JSON.stringify([props.research, entry.id, i])}
              entry={entry}
              source={s}
              index={i}
              {...props}
            />
          ))}
        </details>
      )}
      <Decisions key={"decisions:" + entry.id} entry={entry} {...props} />
      <EditionActions key={"actions:" + entry.id} entry={entry} {...props} />
    </div>
  );
}

export function PersonalDetail({
  summary,
  backLabel = "返回个人笔记",
  ...props
}: { summary: Pick<Summary, "id">; backLabel?: string } & ViewProps) {
  const revision = useEditionChanges();
  const result = useObjectRead(
    props.research + summary.id,
    (signal) =>
      request<Edition>(
        base(props.research) + "/editions/" + encodeURIComponent(summary.id),
        { signal },
      ).catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }),
    String(revision),
  );
  return (
    <div className="knowledge-list">
      <button
        className="text-button"
        type="button"
        onClick={() => props.viewPersonal?.(null)}
      >
        {backLabel}
      </button>
      <ReadFeedback label="个人笔记" {...result} />
      {result.value === null && (
        <p role="status">这版笔记已撤回或无法访问。当前答复仍可阅读。</p>
      )}
      {result.value && (
        <>
          <strong>{result.value.title}</strong>
          <EditionText {...props} entry={result.value} />
        </>
      )}
    </div>
  );
}

export function LocateReadings({
  research,
  source,
  select,
}: {
  research: string;
  source: Target;
  select: (value: Target) => void;
}) {
  const [open, setOpen] = useState(false);
  if (
    ![
      "upload",
      "observation",
      "passage",
      "message",
      "code",
      "common_sample",
      "measurement",
      "knowledge",
      "input",
      "inquiry",
      "record",
    ].includes(source.kind)
  )
    return null;
  return (
    <details
      open={open}
      className="knowledge-inline"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>查看或添加注释</summary>
      {open && <Readings research={research} source={source} select={select} />}
    </details>
  );
}

function AddNote({
  research,
  source,
  saved,
  hidden,
}: {
  research: string;
  source?: Target;
  saved: (s: Summary) => void;
  hidden: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [key, setKey] = useState(operationId);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    const statement = String(data.get("statement") ?? "").trim();
    if (!statement || busy) return;
    setBusy(true);
    setError("");
    try {
      const entry = {
        kind: source ? "annotation" : "criterion",
        title:
          String(data.get("title") ?? "").trim() || statement.split("\n")[0],
        statement,
        sources: source
          ? [
              {
                target: source,
                ...Object.fromEntries(
                  ["citation", "described_by", "rights", "quote"].map((k) => [
                    k,
                    String(data.get(k) ?? "").trim() || undefined,
                  ]),
                ),
              },
            ]
          : [],
      };
      const [result] = await request<Summary[]>(base(research), {
        method: "POST",
        body: JSON.stringify({ operation_id: key, entries: [entry] }),
      });
      form.reset();
      setKey(operationId());
      saved(result);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      hidden={hidden}
      onSubmit={submit}
      className="knowledge-entry"
      onChange={() => setKey(operationId())}
    >
      <input
        name="title"
        aria-label="简短名称"
        placeholder="简短名称（选填）"
        disabled={busy}
      />
      <textarea
        name="statement"
        rows={3}
        aria-label={source ? "注释" : "比较判据"}
        required
        disabled={busy}
        placeholder={
          source ? "这处记录说明了什么？" : "哪些情况可以归为同一类？"
        }
      />
      {source && (
        <details>
          <summary>引文与出处（选填）</summary>
          <label>
            选段原文
            <textarea name="quote" rows={2} />
          </label>
          <label>
            出处与位置
            <input name="citation" />
          </label>
          <label>
            原始记录者
            <input name="described_by" />
          </label>
          <label>
            来源注明的使用条件
            <input name="rights" />
          </label>
        </details>
      )}
      {error && <span role="alert">{error}</span>}
      <button className="text-button" disabled={busy}>
        {busy ? "保存中…" : "存入本研究"}
      </button>
    </form>
  );
}

export function Readings({
  research,
  source,
  select,
  refresh,
  initialSearch,
}: {
  research: string;
  source?: Target;
  select: (target: Target) => void;
  refresh?: number;
  initialSearch?: { query: string; collection: "study" | "personal" };
}) {
  const [input, setInput] = useState(initialSearch?.query ?? "");
  const [query, setQuery] = useState(initialSearch?.query ?? "");
  const [offset, setOffset] = useState(0);
  const [editor, setEditor] = useState<"open" | "folded">();
  const revision = useEditionChanges();
  const [collection, setCollection] = useState<"personal" | "study">(
    initialSearch?.collection ?? "study",
  );
  const [personal, viewPersonal] = useState<Summary | null>(null);
  useEffect(() => {
    const id = setTimeout(() => {
      setOffset(0);
      setQuery(input);
    }, 200);
    return () => clearTimeout(id);
  }, [input]);
  const body = JSON.stringify({ source, query, offset, collection });
  const result = useObjectRead(
    research + body,
    (signal) =>
      request<S["ReadingPage"]>(base(research) + "/find", {
        method: "POST",
        readOnly: true,
        signal,
        body,
      }),
    String(revision) + "/" + String(refresh),
  );
  const data = result.value;
  const editing = collection === "study" && editor === "open";
  const label = collection === "study" ? "研究笔记" : "个人笔记";
  const list = (
    <div className="knowledge-list" hidden={!!personal}>
      <div className="knowledge-controls" role="group" aria-label="笔记范围">
        {(["study", "personal"] as const).map((name) => (
          <button
            type="button"
            key={name}
            className="text-button"
            aria-pressed={collection === name}
            onClick={() => {
              if (collection === name) return;
              setCollection(name);
              setOffset(0);
            }}
          >
            {name === "study" ? "本研究" : "个人笔记"}
          </button>
        ))}
      </div>
      {!source && (
        <input
          type="search"
          placeholder={"搜索" + label}
          aria-label={"搜索" + label}
          value={input}
          onChange={(e) => setInput(e.target.value)}
        />
      )}
      {collection === "study" && (
        <button
          type="button"
          className="text-button"
          aria-expanded={editing}
          onClick={() => setEditor(editing ? "folded" : "open")}
        >
          {editing ? "收起编辑" : source ? "添加注释" : "新建比较判据"}
        </button>
      )}
      {editor && (
        <AddNote
          key={JSON.stringify([research, source])}
          hidden={!editing}
          research={research}
          source={source}
          saved={() => {
            setEditor(undefined);
            setInput("");
            setOffset(0);
            changed();
          }}
        />
      )}
      <ReadFeedback label={label} {...result} />
      {data?.total === 0 && !editing && (
        <p className="knowledge-empty">
          {query
            ? "没有找到相关记录。"
            : collection === "personal"
              ? "这里仅显示你明确留给今后研究的笔记。可以打开本研究的笔记选择留存范围。"
              : source
                ? "这处记录还没有注释。"
                : "核对原行或原文时可以添加注释，也可以请助手记录你们用过的分类办法。"}
        </p>
      )}
      {data?.items.map((item) => {
        const newer = data.newer_revisions?.[item.id];
        const uses = data.current_uses?.filter((use) => use.edition_id === item.id);
        return (
          <button
            type="button"
            className="knowledge-item reading-choice"
            key={item.id}
            onClick={() => item.target ? select(item.target) : viewPersonal(item)}
          >
            <span className="reading-title">
              <strong>{item.title}</strong>
              <small>{kinds[item.kind]}　第 {item.revision} 版</small>
              {newer && <small>另有第 {newer} 版</small>}
            </span>
            {item.scope && <small>适用范围　{item.scope}</small>}
            {item.retention === "locations" && <small>仅出处，未留存判读</small>}
            {uses?.map((use) => (
              <small className="reading-use" key={JSON.stringify([use.question_id, use.purpose])}>
                <span>已采用</span>　{use.question}（{use.purpose}）
              </small>
            ))}
          </button>
        );
      })}
      {offset > 0 && (
        <button
          type="button"
          className="text-button"
          onClick={() => setOffset(Math.max(0, offset - 20))}
        >
          上一页
        </button>
      )}
      {data?.next_offset != null && (
        <button
          type="button"
          className="text-button"
          onClick={() => setOffset(data.next_offset!)}
        >
          下一页
        </button>
      )}
    </div>
  );
  return (
    <>
      {list}
      {personal && (
        <PersonalDetail
          key={personal.id}
          summary={personal}
          viewPersonal={viewPersonal}
          research={research}
          select={select}
        />
      )}
    </>
  );
}
