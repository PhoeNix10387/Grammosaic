import { Fragment, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { NativeView } from "../../shared/api/code";
import { Modal } from "../../shared/Modal";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { askAboutSelection } from "../../shared/ResearchElement";
import { formatPoints } from "../../shared/formatNumber";
import { categoryScale } from "../../shared/scientificVisuals";
import { readCodeTable } from "./readCodeTable";
import {
  compareContributions,
  contributions,
  fractionText,
  headline,
  percent,
  tiles,
  type Member,
  type Spec,
} from "./contributionReading";
import "./contributions.css";

const sum = (ms: Member[]) => ms.reduce((n, m) => n + m.share, 0);
const label = (spec: Spec, key: string) => spec.category_labels?.[key] || key;

function Strip({
  color,
  spec,
  members,
  scale,
  chosen,
  pick,
}: {
  color: (key: string) => string;
  spec: Spec;
  members: Member[];
  scale: number;
  chosen?: string;
  pick: (set: Member[]) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [wide, setWidth] = useState(280);
  useLayoutEffect(() => {
    const bar = ref.current!;
    const observe = new ResizeObserver(() => setWidth(bar.clientWidth || 280));
    observe.observe(bar);
    return () => observe.disconnect();
  }, []);
  return (
    <div className="contribution-strip">
      <div className="contribution-bar" ref={ref}>
        {tiles(members, wide / scale, spec.target).map(
          ({ members: block, share }) => {
            const first = block[0];
            if (share === 0) return null;
            const title =
              (block.length === 1 ? first.name : block.length + " 种语言") +
              "，" +
              label(spec, first.category) +
              "，占" +
              spec.groups[first.group] +
              "组 " +
              percent(share);
            return (
              <button
                key={first.row}
                title={title}
                aria-label={title}
                aria-pressed={
                  chosen !== undefined && block.some((m) => m.key === chosen)
                }
                style={{
                  width: (share / scale) * 100 + "%",
                  backgroundColor: color(first.category),
                }}
                onClick={() => pick(block)}
              />
            );
          },
        )}
      </div>
      {members.length ? (
        <>
          <span>{members.length} 种</span>
          <b>{percent(sum(members))}</b>
        </>
      ) : (
        <span>无记录</span>
      )}
    </div>
  );
}

export function LanguageContributions({
  research,
  view,
  selected,
  close,
}: {
  research: string;
  view: NativeView;
  selected: number[];
  close: () => void;
}) {
  const spec = view.chart.contributions!,
    id = spec.run_id!;
  const read = useObjectRead(
    JSON.stringify([research, id, spec.artifact_name]),
    (signal) => readCodeTable(research, id, spec.artifact_name, signal),
  );
  const opts = view.contribution_readings!;
  const [pos, setPos] = useState(() =>
    Math.max(
      0,
      opts.findIndex((o) => selected.includes(o.plot_row)),
    ),
  );
  const [from, setFrom] = useState<number>();
  const [area, setArea] = useState<string>();
  const [key, setKey] = useState<string>();
  const [shared, setShared] = useState(false);
  const [subset, setSubset] = useState<Member[]>();
  const [query, setQuery] = useState("");
  const [original, setOriginal] = useState<number>();
  const reading = opts[pos];
  const table = read.value?.table;
  const groups = useMemo(
    () => (table ? contributions(spec, reading, table) : []),
    [table, spec, reading],
  );
  const members = groups.flatMap((g) => g.members);
  const categories = [...new Set([spec.target, ...members.map((m) => m.category)])];
  const color = categoryScale(categories, spec.category);
  const both = new Set(groups[1]?.members.map((m) => m.key));
  const repeated = new Set(
    groups[0]?.members.filter((m) => both.has(m.key)).map((m) => m.key),
  );
  const ordered = [...new Set(members.map((m) => m.stratum))];
  const portions = ordered
    .map((s) => ({
      s,
      parts: groups.map((g) => g.members.filter((m) => m.stratum === s)),
    }))
    .sort(
      (a, b) => b.parts[0].length - a.parts[0].length || a.s.localeCompare(b.s),
    );
  // Every scenario in this view uses one common, zero-based scale.
  const scale = useMemo(() => {
    if (!table) return 1;
    let largest = 0;
    for (const option of opts)
      for (const group of contributions(spec, option, table)) {
        const byPlace = new Map<string, number>();
        for (const m of group.members) {
          const share = (byPlace.get(m.stratum) ?? 0) + m.share;
          largest = Math.max(largest, share);
          byPlace.set(m.stratum, share);
        }
      }
    return Math.min(1, Math.max(0.25, Math.ceil(largest * 4 - 1e-12) / 4));
  }, [table, spec, opts]);
  const x = view.columns.indexOf(view.chart.x);
  const scenario = (i: number) => {
    const { plot_row, groups } = opts[i];
    const name = view.rows[plot_row][x];
    return view.chart.group && groups.length === 1
      ? name + "（" + spec.groups[groups[0].group] + "）"
      : name;
  };
  const previous =
    table && from !== undefined
      ? contributions(spec, opts[from], table).flatMap((g) => g.members)
      : undefined;
  const clear = () => {
    setArea(undefined);
    setKey(undefined);
    setSubset(undefined);
    setShared(false);
    setOriginal(undefined);
    setQuery("");
  };
  const pick = (block: Member[]) => {
    clear();
    if (block.length === 1) setKey(block[0].key);
    else setSubset(block);
  };
  const visible = (subset ?? members)
    .filter(
      (m) =>
        (!area || m.stratum === area) &&
        (!key || m.key === key) &&
        (!shared || repeated.has(m.key)) &&
        (!query.trim() ||
          [m.name, m.key, m.partners].some((t) =>
            t.toLowerCase().includes(query.trim().toLowerCase()),
          )),
    )
    .sort((a, b) => b.share - a.share || a.name.localeCompare(b.name));
  const attach = (rows: Member[]) =>
    askAboutSelection(
      research,
      {
        kind: "code",
        run_id: id,
        artifact_name: spec.artifact_name,
        row_indices: rows.map((m) => m.row),
      },
      {
        context: {
          kind: "code",
          run_id: view.chart.source.run_id!,
          artifact_name: view.chart.source.artifact_name,
          row_indices: [reading.plot_row],
        },
        label:
          rows.length === 1
            ? rows[0].name + " 的权重"
            : "组内贡献（" + rows.length + " 条）",
      },
    );
  const selectedArea = portions.find((p) => p.s === area);
  const merged =
    members.some((m) => m.share > 0 && m.share / scale < 0.02) &&
    portions.some((p) =>
      p.parts.some(
        (part) => part.length > 1 && part.some((m) => m.share / scale < 0.02),
      ),
    );
  return (
    <Modal
      title="每种语言占多少分量"
      className="contribution-dialog"
      layout="reading"
      close={close}
    >
      <ReadFeedback label="语言贡献" {...read} />
      {table && (
        <article
          className="contribution-reading"
          style={{ "--sides": groups.length } as React.CSSProperties}
        >
          <header>
            <label>
              比较方案
              <select
                aria-label="比较方案"
                value={pos}
                onChange={(e) => {
                  setFrom(pos);
                  setPos(Number(e.target.value));
                  clear();
                }}
              >
                {opts.map((o, i) => (
                  <option key={o.plot_row} value={i}>
                    {scenario(i)}
                  </option>
                ))}
              </select>
            </label>
            <span>{label(spec, spec.target)}的语言占比</span>
            <h3>{headline(reading, spec)}</h3>
            <p>
              {previous && from !== undefined
                ? "与“" +
                  scenario(from) +
                  "”相比，" +
                  compareContributions(previous, members)
                : "共 " + reading.distinct + " 种不同的语言"}
              {repeated.size > 0 && (
                <>
                  ，
                  <button
                    className="text-button"
                    aria-pressed={shared}
                    onClick={() => {
                      clear();
                      setShared(!shared);
                    }}
                  >
                    {repeated.size} 种同时在两组
                  </button>
                </>
              )}
              。
            </p>
          </header>
          <div className="contribution-matrix">
            <div className="contribution-line contribution-totals">
              <small>{spec.weight ? "按权重计算" : "按语言计数"}</small>
              {groups.map((g) => (
                <div key={g.group}>
                  <strong>{g.label}</strong>
                  <b>{formatPoints(g.rate * 100)}%</b>
                  <span>
                    {g.members.length} 种中有 {g.positive} 种
                    {label(spec, spec.target)}
                  </span>
                </div>
              ))}
            </div>
            <div className="contribution-line contribution-axis">
              <span>{spec.stratum ? "分区" : "范围"}</span>
              {groups.map((g) => (
                <div key={g.group}>
                  <div>
                    <span>0</span>
                    <span>{percent(scale / 2)}</span>
                    <span>{percent(scale)}</span>
                  </div>
                  <span>语言数</span>
                  <span>组内权重</span>
                </div>
              ))}
            </div>
            {portions.map(({ s, parts }) => (
              <div
                className="contribution-line contribution-band"
                data-active={area === s}
                key={s}
              >
                <button
                  className="contribution-place"
                  onClick={() => {
                    clear();
                    if (area !== s) setArea(s);
                  }}
                  aria-pressed={area === s}
                >
                  {s}
                </button>
                {parts.map((ms, i) => (
                  <Strip
                    color={color}
                    key={groups[i].group}
                    spec={spec}
                    members={ms}
                    scale={scale}
                    chosen={key}
                    pick={pick}
                  />
                ))}
              </div>
            ))}
          </div>
          <div className="contribution-legend">
            {categories.map(
              (c) => (
                <span key={c}>
                  <i style={{ background: color(c) }} />
                  {label(spec, c)}
                </span>
              ),
            )}
            <span>
              格宽表示组内权重。
              {merged
                ? "较窄的同类等权格会合并，点开可逐项核对。"
                : "点选格子可查语言。"}
            </span>
          </div>
          <section className="contribution-members">
            <header>
              <h4>
                {area ||
                  (shared
                    ? "两组共有的语言"
                    : key
                      ? visible[0]?.name
                      : subset
                        ? "同类等权的语言"
                        : "语言与权重")}
              </h4>
              {(area || shared || subset || key) && (
                <button className="text-button" onClick={clear}>
                  查看全部
                </button>
              )}
              <input
                aria-label="查找成员"
                type="search"
                placeholder={spec.partners ? "语言或对应对象" : "查找语言"}
                value={query}
                onChange={(e) => {
                  clear();
                  setQuery(e.target.value);
                }}
              />
              <button disabled={!visible.length} onClick={() => attach(visible)}>带入追问</button>
            </header>
            {selectedArea && (
              <p>
                {selectedArea.parts
                  .map((ms, i) =>
                    ms.length === 0
                      ? groups[i].label + "组没有记录"
                      : groups[i].label +
                        "组" +
                        (ms.length === 1
                          ? "只有 " + ms[0].name
                          : "有 " + ms.length + " 种语言") +
                        "，占本组 " +
                        percent(sum(ms)) +
                        (ms.length > 1 &&
                        ms.every((m) => m.weight === ms[0].weight)
                          ? "，每种占 " + percent(ms[0].share)
                          : ""),
                  )
                  .join("。")}
                。
              </p>
            )}
            {!visible.length ? (
              <p>没有找到对应记录。</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>语言</th>
                    <th>组别</th>
                    {spec.partners && <th>对应对象</th>}
                    <th>类别</th>
                    <th>组内权重</th>
                    <th>原表</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((m) => (
                    <Fragment key={m.row}>
                      <tr>
                        <td>
                          <button
                            className="text-button"
                            onClick={() => pick([m])}
                          >
                            {m.name}
                          </button>
                        </td>
                        <td>{spec.groups[m.group]}</td>
                        {spec.partners && <td>{m.partners || "未记录"}</td>}
                        <td>{label(spec, m.category)}</td>
                        <td title={String(m.weight)}>
                          {fractionText(m.share)}　{percent(m.share)}
                        </td>
                        <td>
                          <button
                            className="text-button"
                            aria-expanded={original === m.row}
                            onClick={() =>
                              setOriginal(
                                m.row === original ? undefined : m.row,
                              )
                            }
                          >
                            第 {m.row + 1} 条
                          </button>
                        </td>
                      </tr>
                      {original === m.row && (
                        <tr>
                          <td colSpan={spec.partners ? 6 : 5}>
                            <details open>
                              <summary>{spec.artifact_name}</summary>
                              <dl>
                                {table.columns.map((c, i) => (
                                  <div key={i}>
                                    <dt>{c}</dt>
                                    <dd>{table.rows[m.row][i]}</dd>
                                  </div>
                                ))}
                              </dl>
                            </details>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </article>
      )}
    </Modal>
  );
}
