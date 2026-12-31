import { useLayoutEffect, useRef, useState } from "react";
import {
  CiteSelection,
  writeResearchElementDrag,
} from "../shared/ResearchElement";
import { ReadFeedback } from "../shared/ReadFeedback";
import { useObjectRead } from "../shared/useObjectRead";
import { request } from "../shared/api/client";
import {
  databaseName,
  materialLimits,
  sourceNumber,
} from "../shared/materials";
import {
  base,
  useEditionChanges,
  type Target,
  type S,
} from "../features/knowledge/editions";
import { EvidenceReader } from "../features/evidence/EvidenceReader";
import type { CodeLocator } from "../features/evidence/codeLocator";
import {
  describeSample,
  loadTables,
  pairingMime,
  type SavedSample,
} from "./tableInputs";
import "./table-browser.css";
import { TableUses } from "./TableUses";
import { BrowseMembers } from "../shared/MemberLists";

export type TableActions = {
  locate?: (sample: SavedSample) => void;
  browse: (where: CodeLocator & {
    kind: "sample" | "analysis" | "run" | "question";
    id: string;
    artifact?: string;
    questionId?: string;
    reading?: S["SampleReading"];
    scenario?: string;
  }) => void;
  research: string;
  refresh: string;
  inputs?: { links: S["SampleLinks"]; tables: SavedSample[] };
  canApply: boolean;
  open: (sample: SavedSample, formation: boolean) => void;
  apply: (sample: SavedSample, here: boolean) => void;
};
const kinds = { pairs: "配对表", samples: "共同样本", observation: "多行观察" };
type Category = keyof typeof kinds;

function ObservationTables({
  research,
  refresh,
  active,
}: {
  research: string;
  refresh: string;
  active: boolean;
}) {
  const [input, setInput] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, choose] = useState<Target>();
  const revision = useEditionChanges();
  const body = JSON.stringify({
    collection: "study",
    tables_only: true,
    query: search,
    offset,
  });
  const tables = useObjectRead(
    research + body,
    (signal) =>
      request<S["ReadingPage"]>(base(research) + "/find", {
        method: "POST",
        readOnly: true,
        body,
        signal,
      }),
    refresh + "/" + revision,
    { enabled: active, reuseCompleted: true },
  );
  return (
    <>
      {(!!tables.value?.total || !!search || !!input) && <form
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          setOffset(0);
          setSearch(input.trim());
        }}
      >
        <input
          type="search"
          placeholder="查找已保存的编码表"
          aria-label="查找已保存的编码表"
          value={input}
          onChange={(e) => {
            setInput(e.target.value);
            if (!e.target.value) {
              setOffset(0);
              setSearch("");
            }
          }}
        />
        <button disabled={!offset && input.trim() === search}>查找</button>
      </form>}
      <ReadFeedback label="多行观察" {...tables} />
      {tables.value?.total === 0 && (
        <p>
          {search
            ? "没有找到相符的表。"
            : "还没有保存逐条观察的编码表。上传的原件可从文件中打开。"}
        </p>
      )}
      {tables.value?.items.map((item) => (
        <article key={item.id}>
          <button
            type="button"
            className="material-name"
            title={item.target ? "查看编码与原件" : "原件不可用"}
            disabled={!item.target}
            onClick={() => item.target && choose(item.target)}
          >
            {item.title}
          </button>
          <span>{item.row_count} 条记录</span>
          <small>版本 {item.revision}</small>
        </article>
      ))}
      {offset > 0 && (
        <button onClick={() => setOffset(offset - 20)}>上一页</button>
      )}
      {tables.value?.next_offset != null && (
        <button onClick={() => setOffset(tables.value!.next_offset!)}>
          下一页
        </button>
      )}
      {active && selected && (
        <EvidenceReader
          research={research}
          target={selected}
          close={() => choose(undefined)}
        />
      )}
    </>
  );
}

function title(sample: SavedSample) {
  return sample.columns
    .map((c) => sourceNumber(c.measurement_id) ?? c.name)
    .join(" × ");
}

function detail(sample: SavedSample) {
  const match = sample.matching;
  const conditions = sample.columns.flatMap((c) =>
    c.material && materialLimits(c.material)
      ? [materialLimits(c.material)]
      : [],
  );
  if (sample.member_list_title) conditions.unshift("名单「" + sample.member_list_title + "」");
  if (match) {
    conditions.unshift(
      `${databaseName(match.language_source)} 参照，${match.society_collection_id.replace(/^dplace-dataset-/, "").toUpperCase()}`,
    );
    if (match.reused_from)
      conditions.push(match.reused_from.scenario_ref ? "另选对应" : "沿用配对");
  }
  if (sample.counterfactual) conditions.unshift("另作试算");
  return conditions.join("，");
}

export function TableBrowser({
  actions,
  active,
  compact = false,
  initial = "pairs",
}: {
  actions: TableActions;
  active: boolean;
  compact?: boolean;
  initial?: Category;
}) {
  const [tab, setTab] = useState<Category>(initial);
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const pane = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (pane.current) pane.current.scrollTop = 0;
  }, [tab, search, offset]);
  const { research } = actions;
  const read = useObjectRead(
    research,
    (signal) => loadTables(research, signal),
    actions.refresh,
    { enabled: active && tab !== "observation", reuseCompleted: true },
  );
  const samples = (read.value?.samples ?? []).filter((s) => tab === "samples" || s.matching);
  const filtered = samples.filter(
    (s) => [title(s), detail(s), ...s.columns.map((c) => c.name)]
        .join(" ")
        .toLocaleLowerCase()
        .includes(search.trim().toLocaleLowerCase()),
  );
  // One set of link choices can be used with several sets of measurements.
  // Keep the derived samples separately addressable without multiplying identical pair tables.
  const [byTable, setByTable] = useState<Record<string, string>>({});
  const tables = new Map<string, SavedSample[]>();
  for (const sample of filtered) {
    const key =
      (tab === "pairs" && sample.matching?.table_ref) || sample.sample_ref;
    const options = tables.get(key) ?? [];
    if (sample.matching?.reused_from) options.push(sample);
    else options.unshift(sample);
    tables.set(key, options);
  }
  const matches = [...tables.entries()];
  const size = 12;
  const start = offset >= matches.length ? 0 : offset;
  return (
    <div className="table-browser" ref={pane} data-compact={compact}
      data-desk-reader={JSON.stringify([tab, search, start, matches[start]?.[0]])}>
      <div className="table-reader-nav">
        <div role="group" aria-label="表的种类">
          {(Object.keys(kinds) as Category[]).map((key) => (
            <button
              type="button"
              key={key}
              aria-pressed={key === tab}
              onClick={() => {
                if (tab === key) return;
                setTab(key);
                setOffset(0);
              }}
            >
              {kinds[key]}
            </button>
          ))}
        </div>
        <BrowseMembers />
        {tab !== "observation" && samples.length > 0 && (
          <input
            type="search"
            aria-label="查找表中测量"
            placeholder="按测量或来源查找"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
          />
        )}
      </div>
      {tab === "observation" ? (
        <ObservationTables research={research} refresh={actions.refresh} active={active} />
      ) : (
        <>
          <ReadFeedback label="研究用表" {...read} />
          {read.value && !matches.length && (
            <p>
              {samples.length
                ? "没有符合条件的表。"
                : tab === "pairs"
                  ? "一起探索语言和社会测量后，可在这里查看和复用配对。"
                  : "尚无共同样本。"}
            </p>
          )}
          {matches.slice(start, start + size).map(([key, variants]) => {
            const sample =
              variants.find((s) => s.sample_ref === byTable[key]) ??
              variants[0];
            const label = title(sample);
            const ref = {
              kind: "common_sample",
              sample_ref: sample.sample_ref,
            } as const;
            const paired = tab === "pairs";
            const info = detail(sample);
            return (
              <article
                key={sample.sample_ref}
                draggable
                onDragStart={(e) => {
                  writeResearchElementDrag(e.dataTransfer, research, ref);
                  if (paired)
                    e.dataTransfer.setData(pairingMime, sample.sample_ref);
                }}
              >
                <div className="table-title">
                  <button
                    type="button"
                    className="material-name"
                    title={`${paired ? "核对配对" : "查看原表"}　${sample.columns.map((c) => c.name).join(" × ")}`}
                    aria-description={paired ? "核对配对" : "查看原表"}
                    onClick={() => actions.open(sample, paired)}
                  >
                    {label}
                  </button>
                  <small title={info}>{info}</small>
                  {variants.length > 1 && (
                    <select
                      aria-label={
                        "选择" +
                        databaseName(sample.matching!.language_source) +
                        "配对表的测量组合"
                      }
                      value={sample.sample_ref}
                      onChange={(e) =>
                        setByTable({ ...byTable, [key]: e.target.value })
                      }
                    >
                      {variants.map((item) => (
                        <option value={item.sample_ref} key={item.sample_ref}>
                          {title(item)}（{item.count} 对
                          {item.matching?.reused_from ? "，沿用" : ""}）
                        </option>
                      ))}
                    </select>
                  )}
                </div>
                <div className="table-count">
                  <span>{describeSample(sample)}</span>
                  {!!sample.matching?.outside_table && (
                    <small>
                      另有 {sample.matching.outside_table} 个社会在原表外
                    </small>
                  )}
                </div>
                <div className="table-controls">
                  {paired && (
                    <button
                      type="button"
                      onClick={() => actions.apply(sample, false)}
                    >
                      探索原表
                    </button>
                  )}
                  {paired && actions.canApply && (
                    <button
                      type="button"
                      onClick={() => actions.apply(sample, true)}
                    >
                      本页沿用
                    </button>
                  )}
                  <CiteSelection
                    researchId={research}
                    reference={ref}
                    selectionLabel={`${label}，${describeSample(sample)}`}
                  />
                </div>
                <TableUses sample={sample} actions={actions} samples={read.value?.samples} />
              </article>
            );
          })}
          {matches.length > size && (
            <div className="table-paging">
              <button
                disabled={start === 0}
                onClick={() => setOffset(start - size)}
              >
                上一页
              </button>
              <span>
                {start + 1}–{Math.min(start + size, matches.length)} /{" "}
                {matches.length}
              </span>
              <button
                disabled={start + size >= matches.length}
                onClick={() => setOffset(start + size)}
              >
                下一页
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
