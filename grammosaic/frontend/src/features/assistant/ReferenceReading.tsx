import { ReferencedDefinition, materialBasis, variableLabel } from "../measurements/ReferencedDefinition";
import { materialScopeText } from "../../shared/materials";
import { formatNumber } from "../../shared/formatNumber";
import { memberFocusLabel, sameUpload, uploadReference } from "../code/chartMemberTables";
import { DomainVisualizationReading } from "../samples/LazyDomainVisualization";
import { CodeRunReading, CodeSelectionSource } from "../code/CodeRunsPanel";
import { FileReferenceReading } from "../files/DiscussionFiles";
import { OriginalSelection } from "../evidence/EvidenceReader";
import type { UploadReference } from "../files/discussionFiles";
import { SavedReportPreview } from "../report/SavedReportPreview";
import { codeApi } from "../../shared/api/code";
import { reportApi } from "../../shared/api/report";
import { operationLabel } from "../analysis/TransformEditor";
import { ReductionResult } from "../analysis/ReductionResult";
import { SavedTransformComparison } from "../analysis/SavedTransformComparison";
import { useObjectRead } from "../../shared/useObjectRead";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useContext, useEffect, useState } from "react";
import { ReplyReading } from "./ReplyReading";
import type { components } from "../../shared/api/generated";
import {
  workspaceApi,
  type ResearchObjectReference,
} from "../../shared/api/workspace";
import { availabilityLabel } from "../samples/sampleReasons";
import { coverageBucketLabel } from "../samples/coverageSelection";
import { explorationViews } from "../samples/readingLabels";
import { literatureAuthors, webReadingLabel } from "../../shared/literature";
import { LiteratureLocations } from "../../shared/LiteratureLocations";
import "./reference-reading.css";
import { MarkdownReading } from "../../shared/MarkdownReading";

export type ReferenceSnapshot =
  components["schemas"]["TaskOut"]["references"][number];

export type OpenExploration = (
  reference: Extract<ResearchObjectReference, { kind: "exploration" }>,
) => void;

type Props = {
  research: string;
  onResearchChanged?: () => Promise<void> | void;
  measurementVersion?: string;
  variableNames?: Record<string, string>;
  openSource?: (source: { document_id: string; release: string; identity?: string | null }) => void;
  onExplore?: OpenExploration;
};

function UploadRows({ research, source }: { research: string; source: UploadReference }) {
  return <OriginalSelection research={research} target={{
    kind: "upload", id: source.file_id, version: source.sha256,
    row_indices: source.row_indices, column: source.column,
  }} />;
}

export function PendingReferenceReading({
  reference,
  retained = false,
  openCard,
  ...props
}: Props & {
  reference: ResearchObjectReference;
  retained?: boolean;
  openCard?: (measurement: components["schemas"]["Measurement"]) => void;
}) {
  const [snapshot, setSnapshot] = useState<ReferenceSnapshot>();
  const [error, setError] = useState("");
  const identity = JSON.stringify(reference);
  useEffect(() => {
    if (reference.kind === "variable" || (reference.kind === "upload" && reference.row_indices)) return;
    const controller = new AbortController();
    setSnapshot(undefined);
    setError("");
    workspaceApi
      .readReference(props.research, reference, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setSnapshot(value);
      })
      .catch((reason) => {
        if (!controller.signal.aborted)
          setError(reason instanceof Error ? reason.message : String(reason));
      });
    return () => controller.abort();
  }, [props.research, identity, props.measurementVersion]);
  if (reference.kind === "upload" && reference.row_indices)
    return <UploadRows research={props.research} source={reference} />;
  if (reference.kind === "variable") {
    const { measurement } = reference;
    if (!retained && openCard && props.variableNames?.[`${measurement.id}@${measurement.sha256}`])
      return <button type="button" onClick={() => openCard(measurement)}>查看变量定义</button>;
    return <ReferencedDefinition research={props.research} basis={{ measurement }} />;
  }
  if (error) return <p role="alert">无法读取原对象：{error}</p>;
  return snapshot ? (
    <ReferenceReading {...props} snapshot={snapshot} retained={retained} />
  ) : (
    <p role="status">正在读取原对象…</p>
  );
}

function SavedRows({selection, uploaded = false}:{selection:components["schemas"]["CodeTableSelection"]; uploaded?:boolean}) {
  return <div className="code-artifact-table"><table aria-label="讨论时保存的记录">
   <thead><tr><th scope="col">{uploaded ? "原表行号（含表头）" : "原表序号"}</th>{selection.columns.map((column,i)=><th key={i} scope="col">{column}</th>)}</tr></thead>
   <tbody>{selection.rows.map((row,i)=>
      <tr key={i}><th scope="row">{selection.row_indices[i]+(uploaded ? 2 : 1)}</th>{row.map((cell,j)=><td key={j}>{cell}</td>)}</tr>)}</tbody>
  </table></div>
}

function OriginalUpload({research, reference}: {research: string; reference: components["schemas"]["UploadRows"]}) {
  const [open, setOpen] = useState(false);
  const {upload, row_indices} = reference;
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary title={upload.sha256}>打开上传原件　{upload.filename} · {upload.sha256.slice(0, 8)}</summary>
    {open && <UploadRows research={research} source={uploadReference(upload, row_indices)} />}
  </details>;
}

function FocusedRows({snapshot}: {snapshot:Extract<ReferenceSnapshot,{kind:"code"}>}) {
  const focus=snapshot.request.member_focus;
  if (!focus || !snapshot.visual_selection) return null;
  const saved = new Map<number,string[]>();
  let columns:string[]=[];
  for(const item of snapshot.visual_selection.items) for(const source of item.sources){
    const ref=source.reference;
    if (!source.sample_members || (source.member_role === "excluded") !== (focus.role === "excluded")) continue;
    if (ref.kind === "upload"
      ? !sameUpload(ref.upload, focus.upload)
      : focus.upload || ref.run_id !== focus.run_id || ref.artifact_name !== focus.artifact_name) continue;
    columns=source.selection.columns;
    source.selection.row_indices.forEach((index,i)=>saved.set(index,source.selection.rows[i]));
  }
  const records = (indices:number[]) => indices.every(i=>saved.has(i))
    ? <SavedRows uploaded={!!focus.upload} selection={{columns,row_indices:indices,rows:indices.map(i=>saved.get(i)!)}}/>
    : <p role="alert">这份引用的原行不完整。</p>;
  return <section className="reference-member-focus" aria-label="随问题带入的名单">
    <h3>{memberFocusLabel(focus, snapshot.visual_selection.items.length > 1)}</h3>
    <p>{snapshot.visual_selection.items.map(item=>item.label).join("，")}</p>
    {focus.upload && <p title={focus.upload.sha256}>上传原件　{focus.upload.filename} · {focus.upload.sha256.slice(0, 8)}</p>}
    {focus.row_indices.length>0 && records(focus.row_indices)}
    {focus.reference_rows && <details><summary>查看参照范围的原始记录</summary>{records(focus.reference_rows)}</details>}
  </section>;
}

function OriginalSelectionRun({
  research,
  snapshot,
  onResearchChanged,
  measurementVersion,
}: Props & {
  snapshot: Extract<ReferenceSnapshot, { kind: "code" }>;
}) {
  const { run_id, artifact_name, row_indices, selection_ids } =
    snapshot.request;
  const read = useObjectRead(
    JSON.stringify([research, run_id]),
    (signal) => codeApi.read(research, run_id, signal),
  );
  return (
    <>
      {!read.value && snapshot.selection && <section>
        <h3>讨论时选中的 {snapshot.selection.rows.length} 条记录</h3>
        <SavedRows selection={snapshot.selection}/>
      </section>}
      <ReadFeedback label="所选图表与数表" {...read} />
      {read.value && (
        <CodeRunReading
          run={read.value}
          onSaved={onResearchChanged}
          measurementVersion={measurementVersion}
          artifactName={artifact_name}
          rowIndices={row_indices}
          selectionIds={selection_ids}
          memberFocus={snapshot.request.member_focus}
        />
      )}
    </>
  );
}

function SavedReportReading({
  research,
  snapshot,
}: {
  research: string;
  snapshot: Extract<ReferenceSnapshot, { kind: "report" }>;
}) {
  const read = useObjectRead(
    JSON.stringify([research, snapshot.request.report_id]),
    async (signal) => {
      const report = await reportApi.read(
        research,
        snapshot.request.report_id,
        signal,
      );
      if (
        report.id !== snapshot.request.report_id ||
        report.research_id !== research
      )
        throw new Error("读取的报告不属于原报告或当前研究。");
      return report;
    },
  );
  return (
    <>
      <h3 className="sr-only">{snapshot.value.title}</h3>
      <ReadFeedback label="原研究报告" {...read} />
      {read.value && <SavedReportPreview report={read.value} />}
    </>
  );
}

function Scope({ material }: { material: components["schemas"]["Material"] }) {
  return (
    <div className="reference-scope">
      <strong>范围</strong>
      <p>{material.scope.kind === "language" ? "语系" : "社会地区"}：{materialScopeText(material)}</p>
    </div>
  );
}

function ScientificValue({ value }: { value: unknown }) {
  if (typeof value === "number") return <>{formatNumber(value)}</>;
  if (value == null) return <>未提供</>;
  if (Array.isArray(value))
    return (
      <ul>
        {value.map((item, index) => (
          <li key={index}>
            <ScientificValue value={item} />
          </li>
        ))}
      </ul>
    );
  if (typeof value === "object")
    return (
      <dl>
        {Object.entries(value).map(([key, item]) => (
          <div key={key}>
            <dt>{key}</dt>
            <dd>
              <ScientificValue value={item} />
            </dd>
          </div>
        ))}
      </dl>
    );
  return (
    <>{typeof value === "boolean" ? (value ? "是" : "否") : String(value)}</>
  );
}

function Members({
  rows,
  objectCount,
  names = {},
}: {
  rows: object[];
  objectCount: number;
  names?: Record<string, string>;
}) {
  const [page, setPage] = useState(0);
  const absent = rows.filter(row => "status" in row && row.status === "no_observation").length;
  return (
    <section aria-label="原成员">
      <p>
        所选原对象 {formatNumber(objectCount)} 个，原观察表 {formatNumber(rows.length)} 行
        {absent > 0 && `，其中 ${formatNumber(absent)} 行无原观察`}。
      </p>
      {rows.slice(page * 20, page * 20 + 20).map((value, index) => {
        const row = value as Record<string, unknown>;
        const column =
          typeof row.column_id === "string"
            ? row.column_id
            : typeof row.variable_id === "string"
              ? row.variable_id
              : null;
        const name =
          row.language_name ??
          row.society_name ??
          row.name ??
          row.glottocode ??
          `原记录 ${page * 20 + index + 1}`;
        return (
          <details key={page * 20 + index}>
            <summary className="reference-member-summary">
              <span>
                {String(name)}
                {row.society_name && row.language_name
                  ? ` · ${row.society_name}`
                  : ""}
                {row.unit_observation_count === 1 &&
                row.unit_usable === true &&
                row.selection_eligible === false
                  ? " · 未纳入"
                  : typeof row.included === "boolean"
                    ? row.included
                      ? " · 已纳入"
                      : " · 未纳入"
                    : ""}
              </span>
              {column && (
                <small title={names[column] ?? column}>
                  {names[column] ?? column}
                </small>
              )}
              {typeof row.status === "string" && (
                <span className="reference-member-status">
                  {availabilityLabel[
                    row.status as keyof typeof availabilityLabel
                  ] ?? row.status}
                </span>
              )}
            </summary>
            {column && <p>变量：{names[column] ?? column}</p>}
            {typeof row.status === "string" && (
              <p>
                状态：
                {availabilityLabel[
                  row.status as keyof typeof availabilityLabel
                ] ?? row.status}
              </p>
            )}
            {("value" in row || "raw_value" in row) && (
              <div className="reference-value">
                原取值：
                <ScientificValue
                  value={"raw_value" in row ? row.raw_value : row.value}
                />
              </div>
            )}
            {"raw_value" in row &&
              row.value != null &&
              row.value !== row.raw_value && (
                <div className="reference-value">
                  测量取值：
                  <ScientificValue value={row.value} />
                </div>
              )}
            <dl>
              {Object.entries(row)
                .filter(
                  ([key, item]) =>
                    [
                      "family",
                      "family_name",
                      "area",
                      "y_code",
                      "paired_societies",
                      "unit_observation_count",
                      "usable_societies",
                      "family_root",
                      "society_area",
                      "language_area",
                      "source_version",
                      "glottocode",
                      "raw_code",
                      "transform_reason",
                      "latitude",
                      "longitude",
                      "language_latitude",
                      "language_longitude",
                      "society_latitude",
                      "society_longitude",
                      "phylogeny_effect_mean",
                      "spatial_effect_mean",
                    ].includes(key) && item != null,
                )
                .map(([key, item]) => (
                  <div key={key}>
                    <dt>
                      {
                        (
                          {
                            family: "语系",
                            family_name: "语系",
                            area: "Area",
                            y_code: "Y 原码",
                            paired_societies: "配对社会",
                            unit_observation_count: "原观察数",
                            usable_societies: "可用社会",
                            family_root: "语系",
                            society_area: "社会 Area",
                            language_area: "语言 Area",
                            source_version: "来源版本",
                            glottocode: "Glottocode",
                            raw_code: "原编码",
                            transform_reason: "加工未定义原因",
                            latitude: "纬度",
                            longitude: "经度",
                            language_latitude: "语言纬度",
                            language_longitude: "语言经度",
                            society_latitude: "社会纬度",
                            society_longitude: "社会经度",
                            phylogeny_effect_mean: "谱系效应均值",
                            spatial_effect_mean: "空间效应均值",
                          } as Record<string, string>
                        )[key]
                      }
                    </dt>
                    <dd>
                      <ScientificValue value={item} />
                    </dd>
                  </div>
                ))}
            </dl>
            {typeof row.source === "string" && (
              <p>来源：{row.source}</p>
            )}
            {row.raw_record != null && (
              <section aria-label="来源观察">
                <h4>来源观察</h4>
                <ScientificValue value={row.raw_record} />
              </section>
            )}
          </details>
        );
      })}
      {rows.length > 20 && (
        <div className="reference-member-pages">
          <button disabled={!page} onClick={() => setPage(page - 1)}>
            上一页
          </button>
          <span>
            {page + 1} / {Math.ceil(rows.length / 20)}
          </span>
          <button
            disabled={(page + 1) * 20 >= rows.length}
            onClick={() => setPage(page + 1)}
          >
            下一页
          </button>
        </div>
      )}
    </section>
  );
}

export function explorationReferenceForSnapshot(
  snapshot: ReferenceSnapshot,
  retained = true,
): Parameters<OpenExploration>[0] | undefined {
  if (snapshot.kind === "exploration")
    return retained ? { ...snapshot.request, query: snapshot.read_query } : snapshot.request;
  if (snapshot.kind === "material")
    return {
      kind: "exploration",
      query: {
        variables: [snapshot.value.id],
        input_materials: [snapshot.value],
        offset: 0,
        limit: 100,
      },
    };
}

export function ReferenceReading({
  snapshot,
  research,
  variableNames: providedNames = {},
  openSource,
  onExplore,
  onResearchChanged,
  measurementVersion,
  retained = true,
}: Props & { snapshot: ReferenceSnapshot; retained?: boolean }) {
  const explorationMaterials =
    snapshot.kind === "exploration" ? (snapshot.read_query.input_materials ?? []) : [];
  const explorationReference = explorationReferenceForSnapshot(
    snapshot,
    retained,
  );
  const processing = snapshot.kind === "processing_draft" ? snapshot : null;
  const draft = processing?.request.draft;
  const draftQuery = processing?.read_query;
  const draftMaterialName = (id: string) =>
    draftQuery?.input_materials?.find((item) => item.id === id)?.name ?? id;
  const pathNodes =
    snapshot.kind === "research_path"
      ? [
          ...(snapshot.value.node ? [snapshot.value.node] : []),
          ...snapshot.value.nodes,
        ]
      : [];
  const reader = useContext(ReplyReading);
  const original = snapshot.kind === "activity" ? snapshot.value.original_message : null;
  const activityData = original?.data;
  const openMessage = reader?.research === research ? reader.openMessage : undefined;
  const activityText = activityData && typeof activityData === "object" && "text" in activityData
    && typeof activityData.text === "string" ? activityData.text : "";
  const variableNames = {
    ...(snapshot.kind === "exploration" && snapshot.members
      ? Object.fromEntries(
          snapshot.members.variables.map((item) => [
            item.variable_id,
            item.measurement?.name ?? item.variable_id,
          ]),
        )
      : {}),
    ...providedNames,
    ...Object.fromEntries(
      explorationMaterials.map((item) => [item.id, item.name]),
    ),
  };
  const coverage = snapshot.kind === "exploration" && snapshot.members?.coverage;
  const bucket = coverage && coverageBucketLabel(
    { ...coverage, group: coverage.group_label }, coverage.selection, id => variableNames[id] ?? id,
  );
  const variable = (id: string | null) => {
    if (!id) return "未设置";
    const material = explorationMaterials.find(item => item.id === id);
    if (!material || snapshot.kind !== "exploration") return variableNames[id] ?? id;
    return <ReferencedDefinition research={research} label={material.name}
      basis={materialBasis(material, snapshot.measurement_readings?.[id])} />;
  };
  return (
    <div
      className={`reference-reading${snapshot.kind === "report" ? " reference-reading-report" : ""}`}
    >
      {snapshot.kind === "upload" && (snapshot.request.row_indices ? (
        <UploadRows research={research} source={snapshot.request} />
      ) : (
        <FileReferenceReading research={research} file={snapshot.value} sheet={snapshot.request.sheet ?? undefined} />
      ))}
      {onExplore && explorationReference && (
        <button type="button" onClick={() => onExplore(explorationReference)}>
          在工作区查看
        </button>
      )}
      {snapshot.kind === "activity" && (
        <section aria-label="讨论时的研究记录">
          {snapshot.value.activity?.title && <h4>{snapshot.value.activity.title}</h4>}
          {snapshot.request.excerpt && <blockquote>{snapshot.request.excerpt}</blockquote>}
          {activityText && (snapshot.request.excerpt ? (
            <details>
              <summary>查看整条原话</summary>
              <MarkdownReading text={activityText} />
            </details>
          ) : <MarkdownReading text={activityText} />)}
          {openMessage && original?.event_id != null && (
            <button type="button" className="text-button" onClick={() => openMessage(String(original.event_id))}>
              查看当时的讨论
            </button>
          )}
        </section>
      )}
      {snapshot.kind === "research_path" && (
        <section aria-label="讨论时的研究图">
          <p>以下保存了发送讨论时的研究内容与关系。</p>
          {snapshot.value.node && <h4>{snapshot.value.node.title}</h4>}
          {snapshot.value.node && <p>{snapshot.value.node.summary}</p>}
          {snapshot.value.edge && <h4>{snapshot.value.edge.label}</h4>}
          {snapshot.value.nodes.length > 0 && (
            <ul>
              {snapshot.value.nodes
                .filter((node) => node.id !== snapshot.value.node?.id)
                .map((node) => (
                  <li key={node.id}>
                    <strong>{node.title}</strong>
                    {node.summary && `：${node.summary}`}
                  </li>
                ))}
            </ul>
          )}
          {snapshot.value.edges.map((edge) => (
            <p key={edge.id}>
              {pathNodes.find((node) => node.id === edge.source)?.title ??
                "原工作"}
              {" → "}
              {pathNodes.find((node) => node.id === edge.target)?.title ??
                "相关工作"}
              {" · "}
              {edge.label}
              {edge.reason && `：${edge.reason}`}
            </p>
          ))}
          {!snapshot.value.nodes.length && !snapshot.value.edges.length && (
            <p>当时尚无研究工作或关系。</p>
          )}
        </section>
      )}
      {snapshot.kind === "visualization" && (
        <>
          {snapshot.request.selection_label && (
            <h3>{snapshot.request.selection_label}</h3>
          )}
          <DomainVisualizationReading
            research={research}
            id={snapshot.request.visualization_id}
            initialView={snapshot.request.reading}
            objectKeys={snapshot.request.object_keys ?? null}
            initialCoverage={snapshot.request.coverage}
            initialPattern={snapshot.request.missing_pattern}
            initialScope={snapshot.request.missing_scope}
            initialObservationMaterialId={
              snapshot.request.observation_material_id
            }
          />
        </>
      )}
      {snapshot.kind === "code" && <FocusedRows snapshot={snapshot}/>}
      {snapshot.kind === "code" && (
        "scope" in snapshot.value
          ? <OriginalSelectionRun research={research} snapshot={snapshot}
              onResearchChanged={onResearchChanged} measurementVersion={measurementVersion} />
          : <CodeRunReading run={snapshot.value} onSaved={onResearchChanged}
              measurementVersion={measurementVersion} artifactName={snapshot.request.artifact_name}
              rowIndices={snapshot.request.row_indices} selectionIds={snapshot.request.selection_ids}
              memberFocus={snapshot.request.member_focus} />
      )}
      {snapshot.kind === "code" && snapshot.visual_selection && (
        <details aria-label="讨论时所选图形对象">
          <summary>所选对象与原始记录来源</summary>
          <h3>{snapshot.visual_selection.title}</h3>
          {snapshot.visual_selection.items.map((item) => (
            <article key={item.id}>
              <h4>
                {item.label}（{item.unit}）
              </h4>
              {item.sources.map((source, index) => (
                <details key={index}>
                  <summary>
                    {source.member_role === "numerator" ? "计入这一档" : source.member_role === "denominator" ? "组内全部" :
                      source.member_role === "excluded" ? "未纳入" : source.sample_members ? "成员记录" : "原始记录"} {source.selection.row_indices.length} 条
                  </summary>
                  {source.reference.kind === "upload"
                    ? <OriginalUpload research={research} reference={source.reference} />
                    : <CodeSelectionSource researchId={research} reference={source.reference} />}
                  <SavedRows selection={source.selection} uploaded={source.reference.kind === "upload"} />
                </details>
              ))}
              {item.empty_members?.map((empty, i) => <p key={i}>
                {empty.member_role === "numerator" ? "分子" : empty.member_role === "denominator" ? "完整分母"
                  : empty.member_role === "excluded" ? "未纳入" : "成员记录"} 0 条　{empty.upload?.filename ?? empty.artifact_name}
              </p>)}
            </article>
          ))}
        </details>
      )}
      {draft && (
        <section aria-label="发送时的加工草稿">
          <h3>加工草稿与输入材料</h3>
          <p>发送时的草稿 · {draft.variables.length} 份材料</p>
          <ul>
            {draft.variables.map((item) => (
              <li key={item.id}>
                {item.name} · <ReferencedDefinition research={research}
                  label={variableLabel(item.measurement.id)}
                  basis={materialBasis(item, processing?.measurement_readings?.[item.id])} />
                {draft.focus.variable_ids.includes(item.id) &&
                  " · 发送时所选"}
                <Scope material={item} />
              </li>
            ))}
          </ul>
          {draft.transform_draft && (
            <p>
              加工草稿：{draft.transform_draft.name} ·{" "}
              {operationLabel[draft.transform_draft.method.kind]} ·{" "}
              {draft.transform_draft.estimation_basis ===
              "common_sample"
                ? "共同样本"
                : "变量自身可用样本"}
            </p>
          )}
          {retained && onExplore && draftQuery && (
            <button
              type="button"
              onClick={() =>
                onExplore({
                  kind: "exploration",
                  query: draftQuery,
                })
              }
            >
              查看发送时的数据（不执行加工）
            </button>
          )}
          {draftQuery && (
            <details>
              <summary>描述条件</summary>
              <p>
                描述材料：
                {draftQuery.variables.map(draftMaterialName).join("、")}
              </p>
              <p>
                共同样本：
                {(draftQuery.sample_variables ?? draftQuery.variables)
                  .map(draftMaterialName)
                  .join("、")}
              </p>
            </details>
          )}
        </section>
      )}
      {snapshot.kind === "report" && (
        <SavedReportReading research={research} snapshot={snapshot} />
      )}
      {snapshot.kind === "transform" && (
        <SavedTransformComparison
          key={JSON.stringify(snapshot.request)}
          research={research}
          variableId={snapshot.request.variable_id}
          initialInput={snapshot.request.input_variable_id}
          initialSelection={snapshot.request.object_keys}
        />
      )}
      {snapshot.kind === "reduction" &&
        snapshot.value.request.method.kind === "reduction" && (
          <ReductionResult
            key={JSON.stringify(snapshot.request)}
            fit={snapshot.value}
            initialComponent={snapshot.request.component_index ?? undefined}
            summary={{
              name:
                snapshot.value.request.name ??
                snapshot.value.request.method.algorithm.toUpperCase(),
              method: snapshot.value.request.method,
              estimation_scope: snapshot.value.request.scope ?? null,
            }}
          />
        )}
      {snapshot.kind === "literature" && (
        <>
          <h3>{snapshot.value.title}</h3>
          <p>{literatureAuthors(snapshot.value.authors)}</p>
          {snapshot.value.year && <p>{snapshot.value.year}</p>}
          {snapshot.value.doi && <p>DOI: {snapshot.value.doi}</p>}
          {snapshot.value.readings?.length && !snapshot.request.identity ? (
            <LiteratureLocations researchId={research} readings={snapshot.value.readings}
              readable={snapshot.value.readable} openSource={openSource} />
          ) : snapshot.value.origin === "web" ? (
            <>
              <p>
                {webReadingLabel(snapshot.value.reading_scope)}
              </p>
              {/^https?:\/\//i.test(snapshot.value.url ?? "") && (
                <a href={snapshot.value.url!} target="_blank" rel="noreferrer">
                  打开网页
                </a>
              )}
            </>
          ) : snapshot.value.readable ? (
            snapshot.value.document_id &&
            snapshot.value.release &&
            openSource && (
              <button
                type="button"
                onClick={() =>
                  openSource({
                    document_id: snapshot.request.document_id ?? snapshot.value.document_id!,
                    release: snapshot.value.release!,
                    ...(snapshot.request.identity && {identity:snapshot.request.identity}),
                  })
                }
              >
                {snapshot.request.identity ? "回到原文位置" : "阅读全文"}
              </button>
            )
          ) : (
            <p>仅书目信息，未提供可读全文。</p>
          )}
        </>
      )}
      {snapshot.kind === "variable" && (
        <>
          <p>{variableLabel(snapshot.request.measurement.id)}</p>
          <ReferencedDefinition research={research} basis={{ measurement: snapshot.request.measurement }} />
        </>
      )}
      {snapshot.kind === "material" && (
        <>
          <h3>{snapshot.value.name}</h3>
          <Scope material={snapshot.value} />
          <ReferencedDefinition research={research}
            basis={materialBasis(snapshot.value, snapshot.measurement_reading)} />
        </>
      )}
      {snapshot.kind === "exploration" && (
        <>
          <h3>{bucket || snapshot.request.selection_label || "探索变量与范围"}</h3>
          {(snapshot.request.reading || snapshot.members) && (
            <p>
              {snapshot.request.reading && explorationViews[snapshot.request.reading.view]}
              {snapshot.request.reading && (snapshot.request.reading.column_id ??
                snapshot.request.reading.variable_id) && (
                <>
                  {"／"}
                  {variable(
                    snapshot.request.reading.column_id ??
                      snapshot.request.reading.variable_id ??
                      null,
                  )}
                </>
              )}
              {snapshot.members && <>
                {snapshot.request.reading && "　"}
                {snapshot.request.selection_mode === "selected" ? "只统计选中的对象。"
                  : snapshot.request.selection_mode === "compare" ? "选中的对象与其余对象分别统计。"
                  : "所选对象只作高亮，统计范围不变。"}
                各变量的覆盖数按原查询范围计算。
              </>}
            </p>
          )}
          <div aria-label="讨论时的材料与范围">
            {explorationMaterials.map((material) => (
              <section key={material.id} aria-label={material.name}>
                <h4>{variable(material.id)}</h4>
                <Scope material={material} />
              </section>
            ))}
          </div>
          {snapshot.members && (
            <Members
              rows={snapshot.members.observations}
              names={variableNames}
              objectCount={snapshot.members.object_keys.length}
            />
          )}
        </>
      )}
    </div>
  );
}
