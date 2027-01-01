import { useState } from "react";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";
import { sourceNumber } from "../../shared/materials";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { PairingReview } from "./PairingReview";
import { languageEntries, sampleReason, stageNames, unitNames } from "./sampleReasons";
import { RecordIdentity, type FormationRecord } from "./RecordIdentity";
import { ObservationActions } from "../evidence/EvidenceReader";

type FormationStage = components["schemas"]["SampleFormationStage"];

export type FormationRow = FormationRecord & {
  id: string;
  label?: string | null;
  language_key?: string | null;
  society_key?: string | null;
  member_indices?: number[];
  source_groups?: Record<string, string>;
  exclusions?: { column_id?: string | null; reason: string }[];
  records?: FormationRecord[];
  materials?: Record<
    string,
    { object_keys: string[]; records: FormationRecord[] }
  >;
};

export type Sample = components["schemas"]["CommonSampleView"];
type FormationPage = Omit<Sample, "formation_rows"> & {
  formation_rows?: FormationRow[] | null;
};

const pageSize = 20;

function FormationSummary({
  stages,
  single,
  original,
  weighted,
}: {
  stages: FormationStage[];
  weighted: boolean;
  single: boolean;
  original: boolean;
}) {
  const usable = stages.find((item) => item.stage === "joint_usable");
  if (!usable) return null;
  // Linked and unlinked candidates are not pairs. Compare a paired sample
  // only with its actual correspondences, and never with a source row count.
  const before = ["actual_correspondence", "candidate_pairs"]
    .map((stage) =>
      stages.find((item) => item.stage === stage && item.unit === usable.unit),
    )
    .find((item) => item && item.count >= usable.count && item.count > 0);
  const ratio = before && usable.count / before.count;
  return (
    <div className="formation-summary" data-original={original || undefined}>
      <div>
        <strong>
          {original ? "原样本联合可用" : single ? "有效成员" : "联合可用"}{" "}
          <b>{usable.count.toLocaleString()}</b>{" "}
          {unitNames[usable.unit] ?? usable.unit}
        </strong>
        {before && ratio != null && (
          <span>
            {stageNames[before.stage]} {before.count.toLocaleString()}，未纳入{" "}
            {(before.count - usable.count).toLocaleString()}，共同可用比例{" "}
            {(ratio * 100).toFixed(1)}%
          </span>
        )}
      </div>
      {ratio != null && (
        <div className="formation-track" aria-hidden="true">
          <span style={{ width: `${ratio * 100}%` }} />
        </div>
      )}
      {usable.unit === "language_society_pair" && (
        <span>
          {languageEntries(usable.language_count, usable.language_object_levels)}，{usable.society_count} 个社会
          {usable.total_weight != null && (
            <>，{weighted ? "语言等权合计" : "权重合计"} {formatNumber(usable.total_weight)}</>
          )}
        </span>
      )}
    </div>
  );
}

export function SourceRecords({
  row,
  columnName,
  research,
  sampleRef,
  columnId,
  audit,
}: {
  row: FormationRow;
  columnName: (column: string) => string;
  research: string;
  sampleRef: string;
  columnId?: string | null;
  audit?: components["schemas"]["AuditPosition"];
}) {
  const reading = (record: FormationRecord, column?: string | null) => (
    <>
      <RecordIdentity record={record} />
      {column && (
        <ObservationActions research={research} sampleRef={sampleRef} column={column}
          record={record} audit={audit} label={row.label} />
      )}
    </>
  );
  const materials = Object.entries(row.materials ?? {});
  if (materials.length === 0 && !row.records?.length) {
    return row.location ||
      row.uploaded_file ||
      row.observation_id ||
      row.execution_ref ||
      row.source ? (
      <div className="formation-record">
        {reading(row, columnId)}
      </div>
    ) : (
      "—"
    );
  }

  return (
    <details>
      <summary>查看来源记录</summary>
      {materials.map(([column, material]) => (
        <div key={column}>
          <strong>{columnName(column)}</strong>
          {[...new Set(material.object_keys)].map((key) => (
            <code key={key}>{key}</code>
          ))}
          {material.records.map((record, index) => (
            <div key={record.id ?? index} className="formation-record">
              {reading(record, column)}
            </div>
          ))}
        </div>
      ))}
      {row.records?.map((record, index) => (
        <div key={record.id ?? index} className="formation-record">
          {reading(record, columnId)}
        </div>
      ))}
    </details>
  );
}

import type {PairingReuse} from './PairingReview';

export function CommonSampleFormation({
  startWithPairing,
  onReusePairing,
  research,
  sample,
  scenario,
  single = false,
}: {
  startWithPairing?:boolean;
  onReusePairing?: (ref:PairingReuse) => void;
  research: string;
  sample: Sample;
  scenario?: string;
  single?: boolean;
}) {
  const [selection, setSelection] = useState<number | null>(null);
  const [offset, setOffset] = useState(0);
  const rootRef = sample.sample_ref.split("/")[0];
  const exact =
    sample.sample_ref !== rootRef || sample.match_filter === "exact_glottocode";
  const overviewBody = JSON.stringify({
    sample_ref: rootRef,
    weighting: sample.weighting,
    view: "formation",
  });
  const readFormation = (body: string, signal: AbortSignal) =>
    request<FormationPage>(`/researches/${research}/samples/read`, {
      method: "POST",
      readOnly: true,
      body,
      signal,
    });
  const overviewRead = useObjectRead(
    exact && !sample.formation ? research + overviewBody : null,
    (signal) => readFormation(overviewBody, signal),
  );
  const formation = overviewRead.value?.formation ?? sample.formation;
  const stages = formation?.stages ?? [];
  const stage = selection === null ? undefined : stages[selection];
  const body = stage
    ? JSON.stringify({
        sample_ref: rootRef,
        weighting: sample.weighting,
        view: "formation",
        stage: stage.stage,
        column_id: stage.column_id ?? undefined,
        offset,
        limit: pageSize,
      })
    : null;
  const rowsRead = useObjectRead(body ? research + body : null, (signal) =>
    readFormation(body!, signal),
  );
  const rows = rowsRead.value?.formation_rows;
  const columnName = (column: string) => {
    const material = sample.columns[column];
    const name = material?.name ?? column;
    const code = sourceNumber(material?.measurement_id ?? column);
    return code && !name.includes(code) ? `${code}　${name}` : name;
  };
  const chooseStage = (index: number) => {
    setSelection(selection === index ? null : index);
    setOffset(0);
  };
  const stageName = (item: FormationStage) => {
    const name =
      single && item.stage === "joint_usable"
        ? "有效成员"
        : (stageNames[item.stage] ?? item.stage);
    return item.column_id ? `${name}　${columnName(item.column_id)}` : name;
  };
  const review = sample.unit === "language_society_pair" && (
    <PairingReview
      startWithPairing={startWithPairing}
      onReusePairing={onReusePairing}
      key={rootRef}
      columns={sample.columns}
      scenario={scenario}
      sample={rootRef}
      research={research}
    />
  );
  return (
    <section className="common-sample-formation" aria-label="样本形成">
      {exact && <p>以下显示全部配对的形成过程。</p>}
      <ReadFeedback label="样本形成" {...overviewRead} />
      {!overviewRead.pending && !overviewRead.error && stages.length === 0 && (
        <p>这份样本没有保存形成记录。</p>
      )}
      {stages.length > 0 && (
        <>
          {scenario && review}
          <FormationSummary
            stages={stages} single={single} original={!!scenario}
            weighted={sample.weighting === "equal_language"}
          />
          {!scenario && review}
          <nav className="formation-choices" aria-label="按阶段核对成员">
            {stages.map((item, index) => item.column_id ? null : (
              <button key={item.stage} className="text-button" aria-pressed={selection === index}
                aria-label={stageName(item)} onClick={() => chooseStage(index)}>
                {stageName(item)} <span>{item.count.toLocaleString()} {unitNames[item.unit] ?? item.unit}</span>
              </button>
            ))}
          </nav>
          {stages.some(item => item.column_id) && (
            <details className="formation-inputs">
              <summary>按材料核对范围和来源记录</summary>
              {[...new Set(stages.map(item => item.column_id).filter(Boolean))].map(column => (
                <div key={column}>
                  <strong>{columnName(column!)}</strong>
                  {stages.map((item, index) => item.column_id !== column ? null : (
                    <button className="text-button" key={item.stage} aria-label={stageName(item)}
                      aria-pressed={selection === index} onClick={() => chooseStage(index)}>
                      {stageNames[item.stage] ?? item.stage}　{item.count.toLocaleString()}
                    </button>
                  ))}
                </div>
              ))}
            </details>
          )}
        </>
      )}
      {stage && (
        <>
          <p className="formation-stage-summary">
            {stageName(stage)}　{stage.count.toLocaleString()} {unitNames[stage.unit] ?? stage.unit}
            {stage.language_count > 0 && (!stage.object_counts || stage.language_object_levels) &&
              `，涉及 ${languageEntries(stage.language_count, stage.language_object_levels)}`}
            {stage.society_count > 0 && !stage.object_counts && `，涉及 ${stage.society_count.toLocaleString()} 个社会`}
            {stage.unit === "fixed_link_or_unlinked_original" && "。候选记录数不能用作配对总数。"}
          </p>
          {stage.object_counts && (
            <div className="formation-counts" role="group" aria-label="按该材料的原始对象计数">
              <span>有记录 <b>{stage.object_counts.with_record.toLocaleString()}</b></span>
              <span>有取值 <b>{stage.object_counts.with_value.toLocaleString()}</b></span>
              <span>单列可用 <b>{stage.object_counts.eligible.toLocaleString()}</b></span>
              {!single && <span>进入共同样本 <b>{stage.object_counts.contributing.toLocaleString()}</b></span>}
              <small>同一对象只计一次</small>
            </div>
          )}
          {stage.exclusion_counts &&
            Object.keys(stage.exclusion_counts).length > 0 && (
              <div className="formation-reasons">
                {Object.keys(stage.exclusion_counts).length > 1 && (
                  <span>同一成员可能有多种排除原因</span>
                )}
                {Object.entries(stage.exclusion_counts).map(
                  ([reason, count]) => (
                    <strong title={reason} key={reason}>
                      {sampleReason(reason)} {count.toLocaleString()}
                    </strong>
                  ),
                )}
              </div>
            )}
          <ReadFeedback label="阶段成员" {...rowsRead} />
          {rows &&
            (rows.length > 0 ? (
              <div
                className="sample-scroll formation-members"
                key={`${selection}:${offset}`}
              >
                <table>
                  <caption>
                    {single && stage.stage === "joint_usable"
                      ? "有效成员"
                      : `${stageName(stage)}的成员`}
                  </caption>
                  <colgroup>
                    <col />
                    <col />
                    <col />
                  </colgroup>
                  <thead>
                    <tr>
                      <th scope="col">成员</th>
                      <th scope="col">{stage.object_counts ? "纳入情况" : "排除原因"}</th>
                      <th scope="col">来源行标识</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => (
                      <tr key={row.id}>
                        <th scope="row">
                          {row.label && <span>{row.label}</span>}
                          {[
                            ...new Set([
                              row.object_key,
                              row.language_key,
                              row.society_key,
                            ]),
                          ]
                            .filter(Boolean)
                            .map((key) => (
                              <code key={key}>{key}</code>
                            ))}
                          {row.source_groups?.["dplace.societies.main_focal_year"] && (
                            <small>社会参照年 {row.source_groups["dplace.societies.main_focal_year"]}</small>
                          )}
                          {row.source_groups?.["dplace.societies.xd_id"] && (
                            <small>跨调查对照 {row.source_groups["dplace.societies.xd_id"]}</small>
                          )}
                        </th>
                        <td>
                          {row.exclusions?.length ? (
                            <ul>
                              {row.exclusions.map(
                                ({ column_id: column, reason }) => (
                                  <li
                                    key={JSON.stringify([column, reason])}
                                    title={reason}
                                  >
                                    {column && column !== stage.column_id && <>{columnName(column)}：</>}
                                    {sampleReason(reason)}
                                  </li>
                                ),
                              )}
                            </ul>
                          ) : row.member_indices ? (
                            row.member_indices.length
                              ? single ? "已纳入" : `进入共同样本 ${row.member_indices.length} 行`
                              : "单列可用，未进入共同样本"
                          ) : (
                            "—"
                          )}
                        </td>
                        <td>
                          <SourceRecords row={row} columnName={columnName} research={research}
                            sampleRef={rootRef} columnId={stage.column_id} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p>这个阶段没有成员。</p>
            ))}
          {stage.count > pageSize && (
            <nav aria-label="阶段成员翻页">
              <button
                disabled={!offset || rowsRead.pending}
                onClick={() => setOffset(offset - pageSize)}
              >
                上一页
              </button>
              <span>
                {offset + 1}–{Math.min(offset + pageSize, stage.count)} /{" "}
                {stage.count}
              </span>
              <button
                disabled={offset + pageSize >= stage.count || rowsRead.pending}
                onClick={() => setOffset(offset + pageSize)}
              >
                下一页
              </button>
            </nav>
          )}
        </>
      )}
    </section>
  );
}
