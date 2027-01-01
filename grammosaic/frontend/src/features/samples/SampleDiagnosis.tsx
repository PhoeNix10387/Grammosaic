import { useLayoutEffect, useRef, useState } from "react";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { CiteSelection } from "../../shared/ResearchElement";
import { sourceNumber } from "../../shared/materials";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { SourceRecords, type FormationRow } from "./CommonSampleFormation";
import { SampleAuditAtlas, type Atlas } from "./SampleAuditAtlas";
import { useSampleDetail } from "../evidence/ParallelWindow";
import { auditBasis, auditFocus, auditObjects, conditionNames, patternLabel, sampleReason, type AuditCounts } from "./sampleReasons";
import "./sample-diagnosis.css";

type Audit = components["schemas"]["AuditPosition"];
type Pattern = components["schemas"]["LossPattern"];
type Counts = AuditCounts & {
  repeated_languages: number;
  largest_language_contribution: number;
};
type RecordEntry = {
  id: string;
  label: string;
  language_key: string | null;
  society_key: string | null;
  family_name?: string | null;
  language_area?: string | null;
  society_area?: string | null;
  causes: { column_id: string | null; reason: string }[];
  original: FormationRow;
};
type Diagnosis = {
  unit: string;
  unavailable_by_column: Record<string, number>;
  matching?: components["schemas"]["SampleMatchingBinding"];
  base: Counts;
  selected: Counts;
  conditions?: Partial<Record<keyof typeof conditionNames, number>>;
  multiple_unavailable: number;
  pairing_context?: {
    lost: number;
    retained: number;
    lost_sites: number[];
    retained_sites: number[];
    repeated: Record<string, { members: string[]; joint: number }>;
  };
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
  outside,
  initialOffset = 0,
  back,
}: {
  research: string;
  sampleRef: string;
  initial?: Audit | null;
  outside?: boolean;
  initialOffset?: number;
  back: () => void;
}) {
  const [selection, setSelection] = useState<Audit>(
    initial ?? { base: "candidates", complement: false },
  );
  const [offset, setOffset] = useState(initialOffset);
  const [prior, setPrior] = useState<{ selection: Audit; offset: number; top: number }[]>([]);
  const panel = useRef<HTMLElement>(null);
  const restore = useRef<number | undefined>(undefined);
  const viewport = () => panel.current?.closest<HTMLElement>(
    ".paired-originals .paired-current, .paired-originals .paired-fixed, .modal-body",
  );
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
  const reference = value && {
    kind: "common_sample" as const, sample_ref: sampleRef,
    sample_reading: { weighting: "members" as const, audit: selection },
  };
  useSampleDetail(reference, offset);
  useLayoutEffect(() => {
    const host = viewport();
    if (value && host && restore.current != null) {
      host.scrollTop = restore.current;
      restore.current = undefined;
    }
  }, [value]);
  const name = (key: string) => value?.columns[key]?.name ?? key;
  const frame: Audit = {
    base: selection.base,
    base_scope: selection.base_scope,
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
  const change = (next: Audit) => {
    const top = viewport()?.scrollTop ?? 0;
    setPrior([...prior, { selection, offset, top }]);
    setOffset(0);
    restore.current = undefined;
    setSelection(next);
  };
  const backToSelection = () => {
    const previous = prior.at(-1);
    if (!previous) return;
    setPrior(prior.slice(0, -1));
    setOffset(previous.offset);
    restore.current = previous.top;
    setSelection(previous.selection);
  };
  const page = (next: number) => {
    restore.current = viewport()?.scrollTop;
    setOffset(next);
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
  const focus = auditFocus(selection, describeColumn, (key) => value?.atlas.nodes[key] ?? key);
  const basis = auditBasis(selection, key =>
    sourceNumber(value?.columns[key]?.measurement_id ?? key) ?? name(key), value?.matching);
  const unit = value?.unit === "language_society_pair" ? "对" : "条";
  const joint = value?.base_patterns.find(({ pattern, units }) =>
    (pattern.connection === "connected" || pattern.connection === "single") &&
    pattern.unavailable.length === 0 && units === value.base.joint,
  );
  const loss = value ? value.base.units - value.base.joint : 0;
  const losses = Object.entries(value?.unavailable_by_column ?? {});
  const overlap = value?.multiple_unavailable ?? 0;
  const twoColumns = value && Object.keys(value.columns).length === 2 && losses.length === 2 &&
    losses[0][1] + losses[1][1] - overlap === value.selected.units - value.selected.joint &&
    value.patterns.every(({ pattern }) => ["single", "connected"].includes(pattern.connection));
  const pairs = value?.pairing_context;
  const excluded = !!(selection.complement && selection.pattern && joint &&
    selection.pattern.connection === joint.pattern.connection && !selection.pattern.unavailable.length &&
    !selection.group && !selection.lineage && !selection.codes?.length && !selection.condition_state &&
    !selection.members && !selection.site_indices);
  const title = excluded ? "未纳入共同样本" : focus
    ? selection.complement ? "除去「" + focus + "」后" : focus
    : selection.base_scope ? "图中参照" : frameNames[selection.base];
  return (
    <article className="sample-audit" ref={panel}>
      <header className="audit-head">
        <button className="text-button" onClick={back}>
          ← 返回样本
        </button>
        <label>
          参照范围{" "}
          <select
            disabled={sampleRef.includes("/")}
            value={selection.base_scope ? "chart" : selection.base}
            onChange={(e) =>
              change(e.target.value === "chart"
                ? { ...frame, base: "candidates", base_scope: initial?.base_scope }
                : { ...frame, base: e.target.value as Audit["base"], base_scope: undefined })
            }
          >
            {initial?.base_scope && <option value="chart">{outside ? "本组候选" : "图中参照"}</option>}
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
            onClick={backToSelection}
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
              {excluded ? "查看共同可用" : selection.complement ? "回到选区" : "查看其余记录"}
            </button>
            <button className="text-button" onClick={() => change(frame)}>
              清除选区
            </button>
          </>
        )}
        {reference && value && (
          <CiteSelection researchId={research} reference={reference}
            selectionLabel={title + "　" + value.selected.units + " / " + value.base.units + " " + unit}
            label={selected ? "用这组选区继续研究" : "讨论样本缺口"} />
        )}
      </header>
      <ReadFeedback {...read} label="样本核查" />
      {value && (
        <>
          <div className="audit-insight">
            <div>
              <span>{title}</span>
              <strong>
                {selected ? (
                  <>{value.selected.units.toLocaleString()}{" "}
                    <small>/ {value.base.units.toLocaleString()} {unit}</small></>
                ) : (
                  <>{value.base.units.toLocaleString()} <small>{unit}</small></>
                )}
              </strong>
            </div>
            <div>
              <p>
                {value.selected.units === 0 ? "选区内没有记录" : [
                  auditObjects(value.selected),
                  !excluded && "其中 " + value.selected.joint + " " + unit + "共同可用",
                ].filter(Boolean).join("，")}
              </p>
              {pairs && (pairs.lost > 0 || pairs.retained > 0) ? (
                <div className="audit-affected">
                  {pairs.lost > 0 && <button className="text-button"
                    onClick={() => change({ ...frame, site_indices: pairs.lost_sites })}>
                    {pairs.lost} 个语言侧对象没有可用配对
                  </button>}
                  {pairs.retained > 0 && <button className="text-button"
                    onClick={() => change({ ...frame, site_indices: pairs.retained_sites })}>
                    {pairs.retained} 个语言侧对象仍有其他可用配对
                  </button>}
                </div>
              ) : value.selected.repeated_languages > 0 && (
                <small>
                  {value.selected.repeated_languages}{" "}
                  个语言侧对象出现多次，单个对象最多出现{" "}
                  {value.selected.largest_language_contribution} 次。
                </small>
              )}
            </div>
          </div>
          {outside && !prior.length && (
            <p className="audit-basis">这组记录在原图的参照范围外。这里按{selection.base_scope?.group ? "本组" : ""}全部候选核查。</p>
          )}
          {(basis || selection.condition) && (
            <p className="audit-basis">
              {basis}
              {selection.condition &&
                " 条件核查依据为 " + selection.condition.basis}
            </p>
          )}
          {selection.condition && value.conditions && !selection.condition_state && !selection.complement && (
            <details className="audit-legend">
              <summary>按「{describeColumn(selection.condition.target)}」的编码条件核对</summary>
              <div className="audit-conditions">
                {(Object.keys(value.conditions) as (keyof typeof conditionNames)[]).map(state => (
                  <button key={state} className="text-button"
                    onClick={() => change({ ...selection, condition_state: state })}>
                    {conditionNames[state]} {value.conditions?.[state]?.toLocaleString()} 条
                  </button>
                ))}
              </div>
            </details>
          )}
          <section className="audit-losses" aria-label="缺口组合">
            <div>
              <h3>参照范围内的构成</h3>
              <p>
                {value.base.units.toLocaleString()} {unit}中，
                {loss > 0 && <>扣除 {loss.toLocaleString()} {unit}，剩下 </>}
                {value.base.joint.toLocaleString()} {unit}共同可用。
                {value.unit === "pairs_and_unpaired_endpoints" && "未配对的对象各计一条。"}
              </p>
              {joint && loss > 0 && !selected && (
                <button className="text-button" onClick={() =>
                  change({ ...frame, pattern: joint.pattern, complement: true })}>
                  查看未纳入的 {loss.toLocaleString()} {unit}
                </button>
              )}
              <small>
                {twoColumns
                  ? (selected ? "选区内" : "") + losses.map(([key, n]) =>
                      describeColumn(key) + " 不可用 " + n + " " + unit).join("，") +
                    (overlap ? "，其中 " + overlap + " " + unit + "两项都不可用，只扣一次。" : "，两者没有重叠。")
                  : overlap > 0 && "当前" + (selected ? "选区" : "范围") + "有 " + overlap +
                    " " + unit + "同时有多列不可用，按记录只计一次。"}
              </small>
            </div>
            <div className="audit-patterns">
              <small>按组合分开计数，点选可查成员</small>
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
                    <span>{patternLabel(pattern, describeColumn)}</span>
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
            countLabel={unit === "对"
              ? (excluded ? "未纳入配对" : "选中配对") + " / 分支内配对"
              : "选中记录 / 分支内记录"}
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
                    {value.rows.map((r) => {
                      const links = r.language_key && pairs?.repeated[r.language_key];
                      return <tr key={r.id}>
                        <th>
                          <button
                            className="text-button"
                            onClick={() => setIds([r.id])}
                          >
                            {r.label}
                          </button>
                          <small>
                            {[r.family_name, r.language_area,
                              r.society_area && r.society_area !== r.language_area ? "社会在 " + r.society_area : null,
                            ].filter(Boolean).join("，")}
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
                          {links && (
                            <>
                              {!(selection.members?.length === links.members.length &&
                                !selection.complement && value.selected.languages === 1 &&
                                value.selected.units === links.members.length) && (
                                <button className="text-button" onClick={() => setIds(links.members)}>
                                  查看同一语言的 {links.members.length} 对
                                </button>
                              )}
                              <small>
                                {r.causes.length ? "本对未纳入" :
                                  links.joint > 1 && "按语言等权，本对计 1/" + links.joint}
                              </small>
                            </>
                          )}
                        </td>
                        <td>
                          <SourceRecords row={r.original} columnName={name} research={research}
                            sampleRef={sampleRef} audit={selection} />
                        </td>
                      </tr>;
                    })}
                  </tbody>
                </table>
                {value.selected.units > pageSize && (
                  <nav>
                    <button
                      className="text-button"
                      disabled={offset === 0}
                      onClick={() => page(offset - pageSize)}
                    >
                      上一页
                    </button>
                    {offset + 1} – {offset + value.rows.length} /{" "}
                    {value.selected.units}
                    <button
                      className="text-button"
                      disabled={offset + pageSize >= value.selected.units}
                      onClick={() => page(offset + pageSize)}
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
