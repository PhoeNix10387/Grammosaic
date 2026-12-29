import { useState } from "react";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { PairingReview } from "./PairingReview";
import { languageEntries, sampleReason, stageNames, unitNames } from "./sampleReasons";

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
export type FormationRecord = {
  id?: string;
  kind?: "original" | "derived" | "gap";
  observation_id?: string | null;
  observation_time?: { raw: number | string | null; year: number | null };
  location?: SourceLocation | null;
  uploaded_file?: UploadedFile | null;
  source?: SourceIdentity | null;
  execution_ref?: string | null;
  value?: string | number | null;
  raw_value?: components["schemas"]["JsonValue"];
  raw_code?: components["schemas"]["JsonValue"];
  inputs?: FormationInput[];
  origins?: {
    file: string;
    variable_id: string;
    scope: string;
    record_indices?: number[];
    anchor_indices?: number[];
  }[];
};

type FormationInput = Pick<
  FormationRecord,
  "observation_id" | "location" | "uploaded_file" | "source" | "execution_ref" | "raw_code" | "raw_value"
> & { measurement_id: string; object_key: string; roles?: string[] };

type FormationStage = components["schemas"]["SampleFormationStage"];

export type FormationRow = FormationRecord & {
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

export function RecordIdentity({ record }: { record: FormationRecord }) {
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
      {record.observation_time && (
        <span>这条记录所指的时期　{String(record.observation_time.raw ?? "").trim() || "未注明"}</span>
      )}
      {source && (
        <span>
          {source.source}
          {location && `　${location.table} 第 ${location.ordinal} 行`}
        </span>
      )}
      {uploadedFile?.file && <span>原件：{uploadedFile.file}</span>}
      {uploadedFile?.sheet && <span>工作表：{uploadedFile.sheet}</span>}
      {uploadedFile?.worksheet_row != null && (
        <span>工作表第 {uploadedFile.worksheet_row} 行</span>
      )}
      {observationId && (
        <span>
          观察编号 <code>{observationId}</code>
        </span>
      )}
      {record.value != null && record.value !== record.raw_code && (
        <span>测量值：{record.value}</span>
      )}
      {record.raw_code != null && (
        <span>
          原始编码：
          {typeof record.raw_code === "string"
            ? record.raw_code
            : JSON.stringify(record.raw_code)}
        </span>
      )}
      {record.raw_value != null && record.raw_value !== record.raw_code &&
        record.raw_value !== record.value && (
          <span>来源原值：{JSON.stringify(record.raw_value)}</span>
        )}
      {(source?.version || !!location?.path.length || executionRef) && (
        <details>
          <summary>版本与定位</summary>
          {source?.version && <code>数据版本　{source.version}</code>}
          {!!location?.path.length && (
            <span>
              字段路径 <code>{JSON.stringify(location.path)}</code>
            </span>
          )}
          {executionRef && <code>运行记录　{executionRef}</code>}
        </details>
      )}
      {!location &&
        !uploadedFile &&
        !observationId &&
        !executionRef &&
        "未保存来源行标识"}
      {!!record.origins?.length && (
        <details>
          <summary>计算依据与可追溯范围</summary>
          {record.origins.map((origin) => (
            <div
              key={JSON.stringify([origin.file, origin.variable_id])}
              className="formation-record"
            >
              <code>
                {origin.file}　{origin.variable_id}
              </code>
              {origin.scope === "records"
                ? `程序声明使用 ${origin.record_indices?.length} 条已定位观察`
                : origin.scope === "table"
                  ? "程序声明使用整表，无法分解到单行"
                  : origin.scope === "unused"
                    ? "本项未使用这列"
                    : origin.scope === "anchor"
                      ? "确定输出对象，未声明参与计算的原行"
                      : "使用范围未说明，无法确定原行"}
            </div>
          ))}
        </details>
      )}
      {!!record.inputs?.length && (
        <details>
          <summary>查看直接输入</summary>
          {record.inputs.map((input, index) => (
            <div key={index} className="formation-record">
              {!!input.roles?.length && (
                <strong>
                  {input.roles
                    .map((role) =>
                      role === "anchor" ? "输出对象" : "计算输入",
                    )
                    .join("、")}
                </strong>
              )}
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

export function SourceRecords({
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
  const columnName = (column: string) => sample.columns[column]?.name ?? column;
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
            {stage.language_count > 0 && `，涉及 ${languageEntries(stage.language_count, stage.language_object_levels)}`}
            {stage.society_count > 0 && `，涉及 ${stage.society_count.toLocaleString()} 个社会`}
            {stage.unit === "fixed_link_or_unlinked_original" && "。候选记录数不能用作配对总数。"}
          </p>
          {stage.exclusion_counts &&
            Object.keys(stage.exclusion_counts).length > 0 && (
              <div className="formation-reasons">
                <span>同一成员可能有多种排除原因</span>
                {Object.entries(stage.exclusion_counts).map(
                  ([reason, count]) => (
                    <strong title={reason} key={reason}>
                      {sampleReason(reason)} {count}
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
