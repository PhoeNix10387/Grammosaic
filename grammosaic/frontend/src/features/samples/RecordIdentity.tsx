import type { components } from "../../shared/api/generated";

type SourceIdentity = { source: string; version: string | null };
type SourceLocation = {
  source: SourceIdentity;
  table: string;
  ordinal: number;
  path: (string | number)[];
};
type UploadedFile = {
  ordinal?: number;
  file?: string;
  sheet?: string;
  worksheet_row?: number;
};
export type FormationRecord = {
  id?: string;
  object_key?: string | null;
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
      {record.raw_value != null && record.raw_value !== "" && record.raw_value !== record.raw_code &&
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
