import { useEffect, useMemo, useRef, useState } from "react";
import type { CardRef } from "../../shared/contracts";
import { Icon } from "../../shared/Icon";
import { databaseName, type sourceMaterialState } from "../../shared/materials";
import { RelatedReadings } from "../knowledge/RelatedReadings";
import "./variable-lookup.css";

type Measurement = Pick<CardRef, "id" | "sha256">;
const key = (item: Measurement) => JSON.stringify([item.id, item.sha256]);
const code = (item: CardRef) => item.id.split(":").at(-1)!;
const normalize = (value: string) => value.normalize("NFKC").toLowerCase().trim();
const pageSize = 30;

export const variableStatus = {
  pinned: { label: "已加入研究", hint: undefined },
  saved: { label: "已保存，未固定", hint: "可在“全部材料”中勾选原件，选择“固定所选”。" },
  excluded: { label: "已排除", hint: "可在“全部材料”的“已排除”中解除排除。" },
};

// Direct lookup searches the loaded manifest. It is independent of assistant
// recommendations and cannot add a catalogue hit to a saved candidate group.
export function VariableLookup({
  cards, stateFor, save, saving, openCard, active, research,
}: {
  research: string;
  cards: CardRef[];
  stateFor: (item: Measurement) => ReturnType<typeof sourceMaterialState>;
  save: (measurements: Measurement[]) => Promise<void>;
  saving?: "lookup" | "candidates";
  openCard: (card: CardRef) => void;
  active: boolean;
}) {
  const [query, setQuery] = useState("");
  const [source, setSource] = useState("");
  const [page, setPage] = useState(0);
  const [chosen, setChosen] = useState<string[]>([]);
  const [error, setError] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const index = useMemo(
    () =>
      cards.map((card) => ({
        card,
        key: key(card),
        code: normalize(code(card)),
        full: normalize(
          [card.id, card.name, databaseName(card.database)].join(" "),
        ),
      })),
    [cards],
  );
  const [sources, matches] = useMemo(() => {
    const counts = new Map<string, number>();
    const terms = normalize(query).split(/\s+/);
    const exact: typeof index = [];
    const other: typeof index = [];
    for (const item of index) {
      const db = item.card.database;
      if (!counts.has(db)) counts.set(db, 0);
      if (!terms.every((term) => item.full.includes(term))) continue;
      counts.set(db, counts.get(db)! + 1);
      if (!source || source === db) (terms.includes(item.code) ? exact : other).push(item);
    }
    return [counts, exact.concat(other)] as const;
  }, [index, query, source]);
  const total = [...sources.values()].reduce((a, b) => a + b, 0);
  const pages = Math.max(1, Math.ceil(matches.length / pageSize));
  const current = Math.min(page, pages - 1);
  const start = current * pageSize;
  const visible = matches.slice(start, start + pageSize);
  const pending = new Set(chosen);
  const selected = pending.size ? index.filter((item) =>
    pending.has(item.key) && !stateFor(item.card)
  ) : [];
  useEffect(() => {
    if (selected.length !== chosen.length) setChosen(selected.map((item) => item.key));
  }, [selected, chosen.length]);
  useEffect(() => {
    if (active) field.current?.focus({ preventScroll: true });
  }, [active]);
  useEffect(() => {
    if (list.current) list.current.scrollTop = 0;
  }, [current, source, query]);
  const toggle = (id: string) => {
    setError("");
    setChosen((before) => before.includes(id) ? before.filter((v) => v !== id) : [...before, id]);
  };
  const submit = async () => {
    if (!selected.length || saving) return;
    setError("");
    try {
      await save(selected.map(({ card: { id, sha256 } }) => ({ id, sha256 })));
      setChosen([]);
    } catch (cause) {
      setError((cause as Error).message);
    }
  };
  return (
    <section className="variable-lookup" aria-label="按名称或编号查找" hidden={!active}>
      <label className="lookup-field">
        <Icon name="search" size={18} />
        <input
          ref={field}
          type="search"
          aria-label="变量名或编号"
          placeholder="输入原名或编号，例如 word order、WALS 81A"
          value={query}
          onChange={(event) => { setQuery(event.target.value); setPage(0); }}
        />
      </label>
      <div className="lookup-filters">
        <div className="lookup-sources" role="group" aria-label="按数据库筛选">
          {[
            ["", total] as const,
            ...sources,
          ].map(([db, count]) => (
            <button
              key={db}
              type="button"
              aria-pressed={db === source}
              onClick={() => {
                if (db === source) return;
                setSource(db);
                setPage(0);
              }}
            >
              {db ? databaseName(db) : "全部"} <span>{count}</span>
            </button>
          ))}
        </div>
        <div className="lookup-summary">
          {active && !source && query.trim() && <RelatedReadings research={research} query={query.trim()} />}
          <span role="status">
            {pages > 1 ? `${start + 1}–${start + visible.length} / ${matches.length}` : `${matches.length} 项`}
          </span>
          {pages > 1 && (
            <nav aria-label="变量检索翻页">
              <button
                aria-label="上一页变量"
                disabled={!current}
                onClick={() => setPage(current - 1)}
              >
                <Icon name="chevron-left" />
              </button>
              <button
                aria-label="下一页变量"
                disabled={current + 1 >= pages}
                onClick={() => setPage(current + 1)}
              >
                <Icon name="chevron-right" />
              </button>
            </nav>
          )}
        </div>
      </div>
      <ul className="lookup-list" ref={list}>
        {!visible.length && <li className="lookup-none">
          {source && total ? <>
            <p role="status">{databaseName(source)} 没有匹配项，其他数据库有 {total} 项。</p>
            <button type="button" className="text-button" onClick={() => {
              setSource("");
              setPage(0);
              field.current?.focus();
            }}>查看其他数据库的结果</button>
          </> : <>
            <p role="status">没有匹配的变量</p>
            <span>试试英文名称或编号，也可以在「按研究问题」里描述你关心的现象。</span>
          </>}
        </li>}
        {visible.map(({ card, key: id }) => {
          const state = stateFor(card);
          const checked = !state && pending.has(id);
          return (
            <li key={id} data-selected={checked || undefined}>
              <input
                type="checkbox"
                aria-label={`选择 ${card.name}（${card.id}）`}
                checked={checked}
                disabled={saving === "lookup" || !!state}
                onChange={() => toggle(id)}
              />
              <button
                type="button"
                onClick={() => openCard(card)}
                aria-label={`查看原定义 ${card.name}（${card.id}）`}
              >
                <span className="lookup-origin">
                  <span>{databaseName(card.database)}</span>{" "}
                  <code>{code(card)}</code>
                </span>
                <strong>{card.name}</strong>
                {state ? (
                  <small title={variableStatus[state].hint}>{variableStatus[state].label}</small>
                ) : (
                  <span className="lookup-read"><Icon name="book" size={15} /> 定义</span>
                )}
              </button>
            </li>
          );
        })}
      </ul>
      {error && (
        <p role="alert" className="candidate-error">
          {error}
        </p>
      )}
      {selected.length > 0 && (
        <footer className="candidate-decision">
          <ul
            className="candidate-selection-tags"
            aria-label="待加入的目录变量"
          >
            {selected.map(({ key: id, card }) => (
              <li key={id}>
                <button
                  className="candidate-selection-tag"
                  disabled={saving === "lookup"}
                  title={card.name}
                  aria-label={`取消选择 ${card.id}`}
                  onClick={() => toggle(id)}
                >
                  <span>
                    {databaseName(card.database)} {code(card)}
                  </span>
                  <Icon name="close" size={14} />
                </button>
              </li>
            ))}
          </ul>
          <button
            className="primary"
            disabled={!!saving}
            onClick={() => void submit()}
          >
            {saving === "lookup" ? "正在加入…" : `加入研究（${selected.length}）`}
          </button>
        </footer>
      )}
    </section>
  );
}
