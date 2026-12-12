import { useState } from "react";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useRelationshipRead } from "../analysis/useRelationships";
import { sampleReason } from "./sampleReasons";

type SourceIdentity = { source: string; version: string | null };
type SourceLocation = {
  source: SourceIdentity;
  table: string;
  ordinal: number;
  path: (string | number)[];
};
type UploadedFile = {
  file?: string;
  sheet?: string;
  worksheet_row?: number;
};
type FormationRecord = {
  id?: string;
  kind?: "original" | "derived" | "gap";
  observation_id?: string | null;
  location?: SourceLocation | null;
  uploaded_file?: UploadedFile | null;
  source?: SourceIdentity | null;
  execution_ref?: string | null;
  value?: string | number | null;
  raw_code?: components["schemas"]["JsonValue"];
  inputs?: FormationInput[];
};

type FormationInput = Pick<
  FormationRecord,
  "observation_id" | "location" | "uploaded_file" | "source" | "execution_ref"
> & { measurement_id: string; object_key: string };

type FormationStage = components["schemas"]["SampleFormationStage"];

type FormationRow = FormationRecord & {
  id: string;
  label?: string | null;
  object_key?: string | null;
  language_key?: string | null;
  society_key?: string | null;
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

const stageNames: Record<string, string> = {
  source_records: "来源记录",
  applicable_population: "适用总体",
  candidate_pairs: "候选总体",
  actual_correspondence: "实际对应",
  joint_usable: "联合可用",
};
const unitNames: Record<string, string> = {
  source_observation_record: "条来源观察",
  original_language_record: "条语言记录",
  original_society_record: "条社会记录",
  external_record: "条外部记录",
  original_language: "条语言记录",
  original_society: "条社会记录",
  fixed_link_or_unlinked_original: "个候选单位",
  language_society_pair: "对语言–社会配对",
};
const pageSize = 20;

function FormationSummary({ stages, single }: { stages: FormationStage[]; single: boolean }) {
  const usable = stages.find((item) => item.stage === "joint_usable");
  if (!usable) return null;
  // Linked and unlinked candidates are not pairs. Compare a paired sample
  // only with its actual correspondences, and never with a source row count.
  const before = ["candidate_pairs", "actual_correspondence"]
    .map((stage) => stages.find((item) => item.stage === stage && item.unit === usable.unit))
    .find((item) => item && item.count >= usable.count && item.count > 0);
  const ratio = before && usable.count / before.count;
  return <div className="formation-summary">
    <div>
      <strong>{single ? "有效成员" : "联合可用"} <b>{usable.count.toLocaleString()}</b> {unitNames[usable.unit] ?? usable.unit}</strong>
      {before && ratio != null && <span>
        {stageNames[before.stage]} {before.count.toLocaleString()} · 未纳入 {(before.count - usable.count).toLocaleString()} · 有效率 {(ratio * 100).toFixed(1)}%
      </span>}
    </div>
    {ratio != null && <div className="formation-track" aria-hidden="true">
      <span style={{ width: `${ratio * 100}%` }} />
    </div>}
    {usable.unit === "language_society_pair" && <span>
      {usable.language_count} 种语言 · {usable.society_count} 个社会
      {usable.total_weight != null && <> · 权重合计 {formatNumber(usable.total_weight)}</>}
    </span>}
  </div>;
}

function RecordIdentity({ record }: { record: FormationRecord }) {
  const {
    location,
    uploaded_file: uploadedFile,
    observation_id: observationId,
    execution_ref: executionRef,
  } = record;
  if (record.kind === "gap") return <>无原观察</>;
  const source = location?.source ?? record.source;
  return (
    <>
      {record.kind === "derived" && <span>加工记录</span>}
      {source && (
        <span>
          {source.source}
          {source.version && ` · ${source.version}`}
        </span>
      )}
      {location && (
        <>
          <span>
            {location.table} · 第 {location.ordinal} 行
          </span>
          {location.path.length > 0 && (
            <code>{JSON.stringify(location.path)}</code>
          )}
        </>
      )}
      {uploadedFile?.file && <span>原件：{uploadedFile.file}</span>}
      {uploadedFile?.sheet && <span>工作表：{uploadedFile.sheet}</span>}
      {uploadedFile?.worksheet_row != null && (
        <span>工作表第 {uploadedFile.worksheet_row} 行</span>
      )}
      {observationId && <code>{observationId}</code>}
      {executionRef && <code>{executionRef}</code>}
      {record.value != null && <span>测量值：{record.value}</span>}
      {record.raw_code != null && (
        <span>
          原始编码：
          {typeof record.raw_code === "string"
            ? record.raw_code
            : JSON.stringify(record.raw_code)}
        </span>
      )}
      {!location &&
        !uploadedFile &&
        !observationId &&
        !executionRef &&
        "未保存来源行标识"}
      {!!record.inputs?.length && (
        <details>
          <summary>查看直接输入</summary>
          {record.inputs.map((input, index) => (
            <div key={index} className="formation-record">
              <code>{input.measurement_id}</code>
              <code>{input.object_key}</code>
              <RecordIdentity record={input} />
            </div>
          ))}
        </details>
      )}
    </>
  );
}

function SourceRecords({
  row,
  columnName,
}: {
  row: FormationRow;
  columnName: (column: string) => string;
}) {
  const materials = Object.entries(row.materials ?? {});
  if (materials.length === 0 && !row.records?.length) {
    return row.location ||
      row.uploaded_file ||
      row.observation_id ||
      row.execution_ref ||
      row.source ? (
      <div className="formation-record">
        <RecordIdentity record={row} />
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
              <RecordIdentity record={record} />
            </div>
          ))}
        </div>
      ))}
      {row.records?.map((record, index) => (
        <div key={record.id ?? index} className="formation-record">
          <RecordIdentity record={record} />
        </div>
      ))}
    </details>
  );
}

export function CommonSampleFormation({
  research,
  sample,
  single = false,
}: {
  research: string;
  sample: Sample;
  single?: boolean;
}) {
  const [selection, setSelection] = useState<number | null>(null);
  const [offset, setOffset] = useState(0);
  const rootRef = sample.sample_ref.split("/")[0];
  const exact =
    sample.sample_ref !== rootRef || sample.match_filter === "exact_glottocode";
  const overviewBody = JSON.stringify({
    sample_ref: rootRef,
    view: "formation",
  });
  const readFormation = (body: string, signal: AbortSignal) =>
    request<FormationPage>(`/researches/${research}/samples/read`, {
      method: "POST",
      body,
      signal,
    });
  const overviewRead = useRelationshipRead(
    exact && !sample.formation ? research + overviewBody : null,
    (signal) => readFormation(overviewBody, signal),
  );
  const formation = overviewRead.value?.formation ?? sample.formation;
  const stages = formation?.stages ?? [];
  const stage = selection === null ? undefined : stages[selection];
  const body = stage
    ? JSON.stringify({
        sample_ref: rootRef,
        view: "formation",
        stage: stage.stage,
        column_id: stage.column_id ?? undefined,
        offset,
        limit: pageSize,
      })
    : null;
  const rowsRead = useRelationshipRead(
    body ? research + body : null,
    (signal) => readFormation(body!, signal),
  );
  const rows = rowsRead.value?.formation_rows;
  const columnName = (column: string) => sample.columns[column]?.name ?? column;
  const stageName = (item: FormationStage) => {
    const name =
      single && item.stage === "joint_usable"
        ? "有效成员"
        : (stageNames[item.stage] ?? item.stage);
    return item.column_id ? `${name} · ${columnName(item.column_id)}` : name;
  };
  return (
    <section className="common-sample-formation" aria-label="样本形成">
      {exact && <p>以下显示全部配对的形成过程。</p>}
      <ReadFeedback label="样本形成" {...overviewRead} />
      {!overviewRead.pending && !overviewRead.error && stages.length === 0 && (
        <p>这份样本没有保存形成记录。</p>
      )}
      {stages.length > 0 && <>
        <FormationSummary stages={stages} single={single} />
        <div className="sample-scroll formation-stages">
        <table>
          <caption>形成阶段 · 选择阶段核对成员和来源行</caption>
          <colgroup>
            <col />
            <col />
            <col />
            <col />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">阶段</th>
              <th scope="col">数量</th>
              <th scope="col">语言</th>
              <th scope="col">社会</th>
            </tr>
          </thead>
          <tbody>
            {stages.map((item, index) => (
              <tr key={JSON.stringify([item.stage, item.column_id])} data-current={selection === index || undefined}>
                <th scope="row">
                  <button
                    className="text-button"
                    aria-pressed={selection === index}
                    onClick={() => {
                      setSelection(index);
                      setOffset(0);
                    }}
                  >
                    {stageName(item)}
                  </button>
                </th>
                <td>
                  {item.count} {unitNames[item.unit] ?? item.unit}
                  {formation?.weighting === "language_equal_paired" &&
                    item.total_weight != null && (
                      <small className="formation-total-weight">
                        语言等权合计 {formatNumber(item.total_weight)}
                      </small>
                    )}
                </td>
                <td>{item.language_count}</td>
                <td>{item.society_count}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </>}
      {stage && (
        <>
          {stage.exclusion_counts && Object.keys(stage.exclusion_counts).length > 0 && (
            <div className="formation-reasons">
              <span>同一成员可能有多种排除原因</span>
              {Object.entries(stage.exclusion_counts).map(([reason, count]) =>
                <strong title={reason} key={reason}>{sampleReason(reason)} {count}</strong>
              )}
            </div>
          )}
          <ReadFeedback label="阶段成员" {...rowsRead} />
          {rows &&
            (rows.length > 0 ? (
              <div className="sample-scroll formation-members" key={`${selection}:${offset}`}>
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
                    <th scope="col">排除原因</th>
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
                                  {column && <>{columnName(column)}：</>}
                                  {sampleReason(reason)}
                                </li>
                              ),
                            )}
                          </ul>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        <SourceRecords row={row} columnName={columnName} />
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
