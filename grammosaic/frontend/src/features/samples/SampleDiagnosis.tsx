import { useState } from "react";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { requestResearchAttachment } from "../../shared/ResearchElement";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { SourceRecords, type FormationRow } from "./CommonSampleFormation";
import { SampleAuditAtlas, type Atlas } from "./SampleAuditAtlas";
import { useSampleDetail } from "../evidence/ParallelWindow";
import { sampleReason } from "./sampleReasons";
import "./sample-diagnosis.css";

type Audit = components["schemas"]["AuditPosition"];
type Pattern = components["schemas"]["LossPattern"];
type Counts = {
  units: number;
  languages: number;
  societies: number;
  joint: number;
  repeated_languages: number;
  largest_language_contribution: number;
};
type RecordEntry = {
  id: string;
  label: string;
  language_key: string | null;
  society_key: string | null;
  causes: { column_id: string | null; reason: string }[];
  original: FormationRow;
};
type Diagnosis = {
  base: Counts;
  selected: Counts;
  atlas: Atlas;
  columns: Record<string, { name: string; measurement_id: string }>;
  patterns: { pattern: Pattern; units: number }[];
  shared_measurements: {
    columns: string[];
    shared_measurement_ids: string[];
  }[];
  base_patterns: { pattern: Pattern; units: number }[];
  rows: RecordEntry[];
};
const linkText: Record<Pattern["connection"], string> = {
  language_without_society: "语言没有对应社会",
  society_without_language: "社会没有对应语言",
  unresolved_correspondence: "对应关系未定",
  connected: "已有对应",
  single: "原始对象",
};
function describe(pattern: Pattern, name: (key: string) => string) {
  const losses = pattern.unavailable.map(name);
  const linked = ["single", "connected"].includes(pattern.connection);
  return linked
    ? losses.length
      ? losses.join("、") + " 不可用"
      : "全部可用"
    : linkText[pattern.connection] +
        (losses.length ? "，且 " + losses.join("、") + " 不可用" : "，已有值");
}

const frameNames: Record<Audit["base"], string> = {
  candidates: "全部候选",
  corresponding: "已有对应",
  joint: "共同可用",
};
const pageSize = 8;
export function SampleDiagnosis({
  research,
  sampleRef,
  initial,
  initialOffset = 0,
  back,
  close,
}: {
  research: string;
  sampleRef: string;
  initial?: Audit | null;
  initialOffset?: number;
  back: () => void;
  close: () => void;
}) {
  const [selection, setSelection] = useState<Audit>(
    initial ?? { base: "candidates", complement: false },
  );
  const [offset, setOffset] = useState(initialOffset);
  const [prior, setPrior] = useState<Audit[]>([]);
  const body = JSON.stringify({
    sample_ref: sampleRef,
    audit: selection,
    view: "records",
    offset,
    limit: pageSize,
  });
  const read = useObjectRead(research + body, (signal) =>
    request<Diagnosis>(
      "/researches/" + research + "/samples/diagnose?atlas=true",
      { method: "POST", body, signal },
    ),
  );
  const value = read.value;
  useSampleDetail(value && {
    kind: "common_sample", sample_ref: sampleRef, sample_reading: { weighting: "members", audit: selection },
  }, offset);
  const name = (key: string) => value?.columns[key]?.name ?? key;
  const frame: Audit = {
    base: selection.base,
    base_codes: selection.base_codes,
    contrast: selection.contrast,
    by: selection.by,
    outcome: selection.outcome,
    condition: selection.condition,
    complement: false,
  };
  const selected = !!(
    selection.group ||
    selection.pattern ||
    selection.condition_state ||
    selection.members ||
    selection.site_indices ||
    selection.lineage ||
    selection.codes?.length
  );
  const change = (next: Audit, undo = false) => {
    setOffset(0);
    setPrior(undo ? prior.slice(0, -1) : [...prior, selection]);
    setSelection(next);
  };
  const setIds = (members: string[]) => change({ ...frame, members });
  const branch = (lineage: string) => {
    if (selection.complement) {
      const active =
        value?.atlas.points.filter(
          (p) => p.selected && p.path.includes(lineage),
        ) ?? [];
      if (active.length) setIds(active.map((p) => p.id));
    } else change({ ...selection, lineage });
  };
  const describeColumn = (key: string) =>
    value?.columns[key]?.measurement_id.split(":").at(-1) || name(key);
  const focus = [
    selection.pattern && describe(selection.pattern, describeColumn),
    selection.group?.join("、"),
    selection.lineage &&
      (value?.atlas.nodes[selection.lineage] ?? selection.lineage),
    selection.site_indices &&
      "图中所选 " + selection.site_indices.length + " 条记录",
    selection.members && "所选 " + selection.members.length + " 条记录",
    selection.condition_state &&
      (
        {
          attested: "有观测",
          supported: "间接支持",
          not_applicable: "明确不适用",
          contrary: "间接相反",
          unknown: "条件未明",
          conflict: "存在冲突",
        } as const
      )[selection.condition_state],
    ...(selection.codes ?? []).map(
      ({ column_id: id, codes }) => describeColumn(id) + " " + codes.join("、"),
    ),
  ]
    .filter(Boolean)
    .join("，");
  return (
    <article className="sample-audit">
      <header className="audit-head">
        <button className="text-button" onClick={back}>
          ← 返回样本
        </button>
        <label>
          参照范围{" "}
          <select
            value={selection.base}
            onChange={(e) =>
              change({ ...frame, base: e.target.value as Audit["base"] })
            }
          >
            {Object.entries(frameNames).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        {prior.length > 0 && (
          <button
            className="text-button"
            onClick={() => change(prior[prior.length - 1], true)}
          >
            返回上一步
          </button>
        )}
        {selected && (
          <>
            <button
              className="text-button"
              onClick={() =>
                change({ ...selection, complement: !selection.complement })
              }
            >
              {selection.complement ? "回到选区" : "查看其余记录"}
            </button>
            <button className="text-button" onClick={() => change(frame)}>
              清除选区
            </button>
          </>
        )}
        <button
          disabled={!value}
          className="text-button sample-continue"
          onClick={() => {
            close();
            requestResearchAttachment(research, {
              kind: "common_sample",
              sample_ref: sampleRef,
              sample_reading: { weighting: "members", audit: selection },
            });
          }}
        >
          {selected ? "用这组选区继续研究" : "讨论样本缺口"} →
        </button>
      </header>
      <ReadFeedback {...read} label="样本核查" />
      {value && (
        <>
          <div className="audit-insight">
            <div>
              <span>
                {focus
                  ? selection.complement
                    ? "除去「" + focus + "」后"
                    : focus
                  : frameNames[selection.base]}
              </span>
              <strong>
                {value.selected.units.toLocaleString()}{" "}
                <small>/ {value.base.units.toLocaleString()} 条</small>
              </strong>
            </div>
            <div>
              <p>
                {[
                  value.selected.languages &&
                    value.selected.languages + " 种语言",
                  value.selected.societies &&
                    value.selected.societies + " 个社会",
                ]
                  .filter(Boolean)
                  .join("，")}
                {value.selected.units > 0 &&
                  "，其中 " + value.selected.joint + " 条共同可用"}
              </p>
              {value.selected.repeated_languages > 0 && (
                <small>
                  {value.selected.repeated_languages}{" "}
                  种语言出现多次，单种语言最多出现{" "}
                  {value.selected.largest_language_contribution} 次。
                </small>
              )}
            </div>
          </div>
          {(selection.contrast ||
            !!selection.base_codes?.length ||
            selection.condition) && (
            <p className="audit-basis">
              {selection.contrast &&
                name(selection.contrast.column_id) +
                  " 分为 " +
                  selection.contrast.codes.join(" 和 ")}
              {(selection.base_codes ?? []).map(
                ({ column_id: id, codes: c }) => (
                  <span key={id}>
                    {name(id)} 仅含 {c.join("、")}
                  </span>
                ),
              )}
              {selection.condition &&
                " 条件核查依据为 " + selection.condition.basis}
            </p>
          )}
          <section className="audit-losses" aria-label="缺口组合">
            <div>
              <h3>哪些记录没有一起进入分析</h3>
              <small>
                每条记录只计一次。未配对的对象单列，未纳入和缺失的具体原因可以在下方查看。
              </small>
            </div>
            <div className="audit-patterns">
              {value.base_patterns.map(({ pattern, units }) => {
                const active =
                  selected &&
                  value.patterns.length === 1 &&
                  value.patterns[0].pattern.connection === pattern.connection &&
                  JSON.stringify(value.patterns[0].pattern.unavailable) ===
                    JSON.stringify(pattern.unavailable);
                return (
                  <button
                    key={JSON.stringify(pattern)}
                    aria-pressed={active && value.selected.units === units}
                    data-includes-selection={active || undefined}
                    onClick={() => change({ ...frame, pattern })}
                  >
                    <span>{describe(pattern, describeColumn)}</span>
                    <i>
                      <span
                        style={{
                          width: (units / value.base.units) * 100 + "%",
                        }}
                      />
                    </i>
                    <b>{units.toLocaleString()}</b>
                  </button>
                );
              })}
            </div>
          </section>
          <details className="audit-legend">
            <summary>测量和来源</summary>
            {Object.entries(value.columns).map(([key, c]) => (
              <p key={key}>
                {c.measurement_id}　{name(key)}
              </p>
            ))}
            {value.shared_measurements.map((relation) => (
              <p key={JSON.stringify(relation.columns)}>
                {relation.columns.map(name).join("、")} 共用测量或计算输入{" "}
                {relation.shared_measurement_ids.join("、")}
              </p>
            ))}
          </details>
          <SampleAuditAtlas
            atlas={value.atlas}
            selectMembers={setIds}
            selectLineage={branch}
          />
          <section className="common-sample-formation audit-records">
            <h3>所选记录</h3>
            {value.rows.length === 0 ? (
              <p>当前选区没有记录。</p>
            ) : (
              <>
                <table>
                  <thead>
                    <tr>
                      <th>对象</th>
                      <th>纳入情况</th>
                      <th>原始依据</th>
                    </tr>
                  </thead>
                  <tbody>
                    {value.rows.map((r) => (
                      <tr key={r.id}>
                        <th>
                          <button
                            className="text-button"
                            onClick={() => setIds([r.id])}
                          >
                            {r.label}
                          </button>
                          <small>
                            {[r.language_key, r.society_key]
                              .filter(Boolean)
                              .join(" / ")}
                          </small>
                        </th>
                        <td>
                          {r.causes.length
                            ? r.causes.map((c, index) => (
                                <div key={index}>
                                  {c.column_id &&
                                    describeColumn(c.column_id) + "　"}
                                  {sampleReason(c.reason)}
                                </div>
                              ))
                            : "共同可用"}
                        </td>
                        <td>
                          <SourceRecords row={r.original} columnName={name} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {value.selected.units > pageSize && (
                  <nav>
                    <button
                      className="text-button"
                      disabled={offset === 0}
                      onClick={() => setOffset(offset - pageSize)}
                    >
                      上一页
                    </button>
                    {offset + 1} – {offset + value.rows.length} /{" "}
                    {value.selected.units}
                    <button
                      className="text-button"
                      disabled={offset + pageSize >= value.selected.units}
                      onClick={() => setOffset(offset + pageSize)}
                    >
                      下一页
                    </button>
                  </nav>
                )}
              </>
            )}
          </section>
        </>
      )}
    </article>
  );
}
