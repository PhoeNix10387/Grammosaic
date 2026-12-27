import { useState } from "react";
import {
  codeApi,
  type ResultSource,
  type ScientificReading,
} from "../../shared/api/code";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { useObjectRead } from "../../shared/useObjectRead";
import { csvRows } from "./csvRows";
import "./completion-comparison.css";

type Item = ScientificReading["items"][number];
type Props = {
  researchId: string;
  item: Item;
  onReference?: (r: ResearchObjectReference | null) => void;
  close: () => void;
};

function sources(item: Item) {
  if (item.kind !== "society_completion") return;
  const byRole = (role: string) =>
    item.relations.filter((r) => r.role === role);
  const frames = byRole("frame"),
    plans = byRole("design"),
    draws = byRole("imputations");
  if (
    frames.length !== 1 ||
    plans.length !== 1 ||
    [frames[0], plans[0], ...draws].some(
      (s) => s.row_indices || s.pointer || s.run_id !== item.source.run_id,
    ) ||
    (Number(item.values.completed_sets) > 0 && !draws.length)
  )
    return;
  return { frame: frames[0], plan: plans[0], draws };
}

export function canShowCompletionEvidence(item: Item) {
  return !!sources(item);
}

function check(valid: unknown): asserts valid {
  if (!valid) throw new Error("原表与方案无法逐行核对。");
}

function table(text: string, source: ResultSource) {
  const [columns, ...rows] = csvRows(text);
  check(columns && new Set(columns).size === columns.length);
  return rows.map((row, index) => {
    check(row.length === columns.length);
    const fields: Record<string, string> = Object.fromEntries(
      columns.map((c, i) => [c, row[i]]),
    );
    return { fields, source, index };
  });
}

type Row = ReturnType<typeof table>[number];
type Fill = { row: Row; donor?: Row };

async function loadEvidence({ researchId, item }: Props, signal: AbortSignal) {
  const links = sources(item);
  check(links);
  const read = (s: ResultSource) =>
    codeApi.text(
      codeApi.fileUrl(researchId, s.run_id, s.artifact_name),
      signal,
    );
  const [original, design, ...parts] = await Promise.all([
    read(links.frame),
    read(links.plan),
    ...links.draws.map(read),
  ]);
  const { key, target, exclusions, failures, csv_target_encoding } = JSON.parse(design);
  check(
    typeof key === "string" &&
      typeof target === "string" &&
      exclusions &&
      typeof exclusions === "object",
  );
  const frame = table(original, links.frame);
  const keys = new Set<string>();
  const roster = frame.filter(({ fields }) => {
    check(
      fields[key] && !keys.has(fields[key]) && Object.hasOwn(fields, target),
    );
    keys.add(fields[key]);
    return !Object.hasOwn(exclusions, fields[key]);
  });
  const gaps = roster.filter((r) => r.fields[target] === "");
  check(
    roster.length === item.values.eligible &&
      gaps.length === item.values.missing &&
      roster.length - gaps.length === item.values.observed,
  );
  const lookup = (raw: string, id: string) => {
    const record = frame[Number(raw)];
    check(
      /^\d+$/.test(raw) &&
        record &&
        record.fields[key] === id &&
        !Object.hasOwn(exclusions, id),
    );
    return record;
  };
  const rounds = new Map<number, Map<number, Fill>>();
  parts.forEach((part, i) => {
    for (const row of table(part, links.draws[i])) {
      const f = row.fields;
      const n = Number(f.repetition);
      const recipient = lookup(f.original_row, f.unit_id);
      check(
        Number.isSafeInteger(n) &&
          n > 0 &&
          n <= Number(item.values.completed_sets) &&
          recipient.fields[target] === "" &&
          f.imputed_value !== undefined,
      );
      const donor =
        f.donor_unit || f.donor_original_row
          ? lookup(f.donor_original_row, f.donor_unit)
          : undefined;
      check(!donor || donor.fields[target] !== "");
      const values = rounds.get(n) ?? new Map<number, Fill>();
      check(!values.has(recipient.index));
      values.set(recipient.index, { row, donor });
      rounds.set(n, values);
    }
  });
  check(!parts.length || rounds.size);
  const failed = new Set<number>(
    (failures ?? []).map((f: { repetition: number }) => f.repetition),
  );
  return { roster, gaps, rounds, failed, typed: csv_target_encoding === "json_scalar", target: String(target) };
}

export function CompletionEvidence(props: Props) {
  const { researchId, item, close } = props;
  const identity = JSON.stringify([researchId, item.key, sources(item)]);
  const read = useObjectRead(identity, (signal) => loadEvidence(props, signal));
  return (
    <section className="completion-evidence" aria-label="原表对照">
      <header className="scientific-toolbar">
        <button type="button" autoFocus className="text-button" onClick={close}>
          返回逐项结果
        </button>
        <h3>{item.label}的原表对照</h3>
      </header>
      {read.error ? (
        <p role="alert">
          无法核对原表与方案，请从计算依据查看原件。
          <button type="button" onClick={read.retry}>
            重试
          </button>
        </p>
      ) : read.value ? (
        <EvidenceTable key={identity} data={read.value} {...props} />
      ) : (
        <p role="status">正在核对原表…</p>
      )}
    </section>
  );
}

function EvidenceTable({
  data,
  onReference,
  item,
}: Props & { data: Awaited<ReturnType<typeof loadEvidence>> }) {
  const { roster, gaps, rounds, target, failed, typed } = data;
  const numbers = [...rounds.keys()].sort((a, b) => a - b);
  const [round, setRound] = useState(numbers[0]);
  const [filter, setFilter] = useState(gaps.length ? "缺口" : "实测");
  const [query, setQuery] = useState("");
  const [selected, select] = useState<Row>();
  const values = rounds.get(round);
  const name = (r: Row) => r.fields.label || "原表第 " + (r.index + 1) + " 条";
  const rows = roster.filter((r) => {
    if (
      filter !== "全部" &&
      filter !== (r.fields[target] === "" ? "缺口" : "实测")
    )
      return false;
    return [name(r), r.fields.family_name, String(r.index + 1)].some((v) =>
      v?.toLowerCase().includes(query.trim().toLowerCase()),
    );
  });
  function inspect(row?: Row) {
    select(row);
    onReference?.(
      row
        ? {
            kind: "code",
            run_id: row.source.run_id,
            artifact_name: row.source.artifact_name,
            row_indices: [row.index],
          }
        : null,
    );
  }
  const link = (r: Row, text: string) => (
    <button
      type="button"
      className="text-button"
      aria-pressed={selected === r}
      onClick={() => inspect(r)}
    >
      {text}
    </button>
  );
  const donors = values && [...values.values()].some((v) => v.donor);
  return (
    <>
      <p>{item.target}</p>
      {typed && <p>引号内是文字编码。数字 1 和文字“1”分开统计，空白单元格表示缺失。</p>}
      {values && (
        <p>每轮只展示一种补全假设。原表缺口仍保留，补值不计作实测。</p>
      )}
      <div className="completion-controls">
        {values && (
          <label>
            补全轮次{" "}
            <select
              value={round}
              onChange={(e) => {
                setRound(Number(e.target.value));
                inspect();
              }}
            >
              {numbers.map((n) => (
                <option key={n} value={n}>
                  第 {n} 轮{failed.has(n) && "（失败）"}
                </option>
              ))}
            </select>
          </label>
        )}
        <div className="completion-switch" role="group" aria-label="原表记录">
          {["缺口", "实测", "全部"].map((label, i) => (
            <button
              type="button"
              key={label}
              aria-pressed={filter === label}
              onClick={() => {
                setFilter(label);
                inspect();
              }}
            >
              {label}{" "}
              {[gaps.length, roster.length - gaps.length, roster.length][i]}
            </button>
          ))}
        </div>
        <input
          type="search"
          aria-label="查找社会"
          placeholder="社会、语系或原表行号"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            inspect();
          }}
        />
      </div>
      {failed.has(round) && (
        <p role="alert">本轮补全失败，已保存的取值仅供核查。</p>
      )}
      {selected && (
        <div className="completion-selection">
          <button
            type="button"
            className="text-button"
            onClick={() => inspect()}
          >
            收起记录
          </button>
          <strong>
            {selected.source.role === "frame" ? "原表" : "补全表"}第{" "}
            {selected.index + 1} 条
          </strong>
          <dl>
            {Object.entries(selected.fields).map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v || "—"}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
      {rows.length ? (
        <div className="completion-scroll">
          <table>
            <thead>
              <tr>
                <th>社会（原表行号）</th>
                <th>实测值</th>
                {values && <th>第 {round} 轮假设值</th>}
                {donors && <th>供体（原表行号）</th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const fill = values?.get(r.index);
                const donor = fill?.donor;
                return (
                  <tr key={r.index}>
                    <td>
                      {link(
                        r,
                        r.fields.label
                          ? name(r) + "（第 " + (r.index + 1) + " 行）"
                          : name(r),
                      )}
                      <small>{r.fields.family_name}</small>
                    </td>
                    <td>
                      {r.fields[target] || "缺口"}
                      <small>{r.fields.reason}</small>
                    </td>
                    {values && (
                      <td>
                        {fill
                          ? link(
                              fill.row,
                              fill.row.fields.imputed_value || "空值",
                            )
                          : r.fields[target]
                            ? "沿用实测"
                            : "无补值"}
                        {fill?.row.fields.applicable === "False" && (
                          <small>不适用</small>
                        )}
                      </td>
                    )}
                    {donors && (
                      <td>
                        {donor
                          ? link(donor, name(donor) + "（第 " + (donor.index + 1) + " 行）")
                          : "—"}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <p role="status">没有符合条件的社会。</p>
      )}
    </>
  );
}
