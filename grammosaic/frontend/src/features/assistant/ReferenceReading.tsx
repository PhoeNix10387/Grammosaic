import { formatNumber } from "../../shared/formatNumber";
import { DomainVisualizationReading } from "../samples/DomainVisualization";
import { CodeRunReading, CodeSelectionSource } from "../code/CodeRunsPanel";
import { SavedReportPreview } from "../report/SavedReportPreview";
import { codeApi } from "../../shared/api/code";
import { relationshipApi, type RelationshipResult as OwnedResult } from "../../shared/api/relationships";
import { resultDiscussionPosition } from "./discussionPosition";
import { reportApi } from "../../shared/api/report";
import { ModelComparisonValue } from "../results/ModelComparison";
import { operationLabel } from "../analysis/TransformEditor";
import { ReductionResult } from "../analysis/ReductionResult";
import { SavedTransformComparison } from "../analysis/SavedTransformComparison";
import { useRelationshipRead } from "../analysis/useRelationships";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useEffect, useState } from "react";
import type { components } from "../../shared/api/generated";
import {
  workspaceApi,
  type ResearchObjectReference,
} from "../../shared/api/workspace";
import {
  RelationshipInputSummary,
  RelationshipResult,
} from "../results/RelationshipResult";
import { PredictiveCheckDetail } from "../results/PredictiveStatistics";
import { SavedPrediction } from "../results/PredictiveChecks";
import { savedPredictionGroupLabels } from "../results/PredictiveGroups";
import { availabilityLabel } from "../samples/sampleReasons";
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
  openCard?: (id: string) => void;
  openSource?: (source: { document_id: string; release: string }) => void;
  onExplore?: OpenExploration;
};

export function PendingReferenceReading({
  reference,
  ...props
}: Props & { reference: ResearchObjectReference }) {
  const [snapshot, setSnapshot] = useState<ReferenceSnapshot>();
  const [error, setError] = useState("");
  const identity = JSON.stringify(reference);
  useEffect(() => {
    if (reference.kind === "variable") return;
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
  if (reference.kind === "variable")
    return (
      <button
        type="button"
        onClick={() => props.openCard?.(reference.measurement.id)}
      >
        查看变量定义
      </button>
    );
  if (error) return <p role="alert">无法读取原对象：{error}</p>;
  return snapshot ? (
    <ReferenceReading {...props} snapshot={snapshot} retained={false} />
  ) : (
    <p role="status">正在读取原对象…</p>
  );
}

type ResultSnapshot = Extract<ReferenceSnapshot, { kind: "result" }>;

function FrozenResultReading({
  research,
  snapshot,
  result,
}: {
  research: string;
  snapshot: ResultSnapshot;
  result: OwnedResult;
}) {
  const selected =
    snapshot.request.contrast_index != null ||
    snapshot.request.family_comparison != null ||
    snapshot.request.category_difference_selection != null;
  return (
    <RelationshipResult
      research={research}
      result={result}
      requestedPosition={
        selected ? resultDiscussionPosition(snapshot) : undefined
      }
    />
  );
}

function OriginalSelectionResult({
  research,
  snapshot,
}: {
  research: string;
  snapshot: ResultSnapshot;
}) {
  const { result_handle, input_id, content_result_id } = snapshot.request;
  const read = useRelationshipRead(
    JSON.stringify([research, result_handle, input_id, content_result_id]),
    (signal) =>
      relationshipApi.result(
        research,
        result_handle,
        input_id,
        content_result_id,
        signal,
      ),
  );
  return (
    <>
      <ReadFeedback label="原拟合结果" {...read} />
      {read.value && (
        <FrozenResultReading
          research={research}
          snapshot={snapshot}
          result={read.value}
        />
      )}
    </>
  );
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
  const read = useRelationshipRead(
    JSON.stringify([research, run_id]),
    (signal) => codeApi.read(research, run_id, signal),
  );
  return (
    <>
      <ReadFeedback label="所选图表与数表" {...read} />
      {read.value && (
        <CodeRunReading
          run={read.value}
          onSaved={onResearchChanged}
          measurementVersion={measurementVersion}
          artifactName={artifact_name}
          rowIndices={row_indices}
          selectionIds={selection_ids}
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
  const read = useRelationshipRead(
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

function Scope({ value }: { value: object }) {
  const scope = value as Record<string, unknown>;
  const labels: Record<string, string> = {
    family_roots: "语系",
    excluded_family_roots: "排除语系",
    glottocodes: "指定语言",
    society_areas: "社会 Area",
    excluded_society_areas: "排除社会 Area",
    language_areas: "语言 Area",
    sample_variables: "共同可用变量",
  };
  const entries = Object.entries(labels).filter(
    ([key]) =>
      Array.isArray(scope[key]) &&
      (!key.startsWith("excluded_") || (scope[key] as unknown[]).length > 0),
  );
  return (
    <div className="reference-scope">
      <strong>范围</strong>
      {entries.length ? (
        entries.map(([key, label]) => (
          <p key={key}>
            {label}：{(scope[key] as string[]).join("、") || "空范围"}
          </p>
        ))
      ) : (
        <p>未限定额外范围</p>
      )}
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
  total,
  names = {},
  kind,
}: {
  kind: "exploration" | "wide" | "inclusion";
  rows: object[];
  total: number;
  names?: Record<string, string>;
}) {
  const [page, setPage] = useState(0);
  return (
    <section aria-label="原成员">
      <p>
        保存的原成员 {rows.length} 条 · 匹配 {total} 条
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
          <details key={index}>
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
            {kind === "wide" && (
              <dl>
                {Object.keys(row)
                  .filter((key) => key.endsWith("__status"))
                  .map((key) => {
                    const id = key.slice(0, -"__status".length);
                    return (
                      <div key={id}>
                        <dt>{names[id] ?? id}</dt>
                        <dd>
                          <ScientificValue value={row[id]} />
                          <span>
                            {" "}
                            ·{" "}
                            {availabilityLabel[
                              row[key] as keyof typeof availabilityLabel
                            ] ?? String(row[key])}
                          </span>
                          {row[id + "__transform_reason"] != null && (
                            <p>{String(row[id + "__transform_reason"])}</p>
                          )}
                        </dd>
                      </div>
                    );
                  })}
              </dl>
            )}
            {kind === "inclusion" && row.probability != null && (
              <section aria-label="纳入概率">
                <h4>纳入概率</h4>
                <dl>
                  {Object.entries(
                    row.probability as Record<string, number>,
                  ).map(([key, value]) => (
                    <div key={key}>
                      <dt>
                        {(
                          {
                            mean: "均值",
                            median: "中位数",
                            q025: "2.5%分位数",
                            q975: "97.5%分位数",
                          } as Record<string, string>
                        )[key] ?? key}
                      </dt>
                      <dd>{formatNumber(value)}</dd>
                    </div>
                  ))}
                </dl>
              </section>
            )}
            {kind === "exploration" && typeof row.source === "string" && (
              <p>来源：{row.source}</p>
            )}
            {kind === "exploration" && row.raw_record != null && (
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
  const explorationMaterials =
    snapshot.kind === "exploration" ? (snapshot.materials ?? []) : [];
  const retainedColumn = (id: string) =>
    snapshot.kind === "exploration"
      ? (snapshot.column_bindings?.[id] ?? id)
      : id;
  return snapshot.kind === "exploration"
    ? retained &&
      (explorationMaterials.length > 0 ||
        Object.keys(snapshot.column_bindings ?? {}).length > 0)
      ? {
          ...snapshot.request,
          query: snapshot.read_query ?? snapshot.request.query,
          ...(snapshot.request.reading?.column_id
            ? {
                reading: {
                  ...snapshot.request.reading,
                  column_id: retainedColumn(snapshot.request.reading.column_id),
                },
              }
            : {}),
          ...(snapshot.request.coverage?.column_id
            ? {
                coverage: {
                  ...snapshot.request.coverage,
                  column_id: retainedColumn(
                    snapshot.request.coverage.column_id,
                  ),
                },
              }
            : {}),
        }
      : snapshot.request
    : snapshot.kind === "material"
      ? {
          kind: "exploration" as const,
          query: {
            variables: [snapshot.request.material_id],
            input_materials: [snapshot.value],
            offset: 0,
            limit: 100,
          },
        }
      : undefined;
}

export function ReferenceReading({
  snapshot,
  research,
  variableNames: providedNames = {},
  openCard,
  openSource,
  onExplore,
  onResearchChanged,
  measurementVersion,
  retained = true,
}: Props & { snapshot: ReferenceSnapshot; retained?: boolean }) {
  const explorationMaterials =
    snapshot.kind === "exploration" ? (snapshot.materials ?? []) : [];
  const explorationReference = explorationReferenceForSnapshot(
    snapshot,
    retained,
  );
  const predictionLabels =
    snapshot.kind === "predictive"
      ? savedPredictionGroupLabels(snapshot.value.value?.contributions ?? [])
      : {};
  const pathNodes =
    snapshot.kind === "research_path"
      ? [
          ...(snapshot.value.node ? [snapshot.value.node] : []),
          ...snapshot.value.nodes,
        ]
      : [];
  const activityData = snapshot.kind === "activity" ? snapshot.value.original_message?.data : null;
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
    ...(snapshot.kind === "exploration"
      ? Object.fromEntries(
          Object.entries(snapshot.column_bindings ?? {}).flatMap(
            ([original, retained]) => {
              const material = explorationMaterials.find(
                (item) => item.id === retained,
              );
              return material ? [[original, material.name]] : [];
            },
          ),
        )
      : {}),
  };
  const definitionId = (id: string) =>
    explorationMaterials.find(
      (item) =>
        item.id ===
        (snapshot.kind === "exploration"
          ? (snapshot.column_bindings?.[id] ?? id)
          : id),
    )?.measurement.id ?? id;
  const variable = (id: string | null) =>
    id ? (
      <button type="button" onClick={() => openCard?.(definitionId(id))}>
        {variableNames[id] ?? id}
      </button>
    ) : (
      "未设置"
    );
  return (
    <div
      className={`reference-reading${snapshot.kind === "report" ? " reference-reading-report" : ""}`}
    >
      {onExplore && explorationReference && (
        <button type="button" onClick={() => onExplore(explorationReference)}>
          在工作区查看
        </button>
      )}
      {snapshot.kind === "activity" && (
        <section aria-label="讨论时的研究记录">
          {snapshot.value.activity?.title && <h4>{snapshot.value.activity.title}</h4>}
          {activityText && <MarkdownReading text={activityText} />}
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
            initialObservationMaterialId={
              snapshot.request.observation_material_id
            }
          />
        </>
      )}
      {snapshot.kind === "code" && (
        "scope" in snapshot.value
          ? <OriginalSelectionRun research={research} snapshot={snapshot}
              onResearchChanged={onResearchChanged} measurementVersion={measurementVersion} />
          : <CodeRunReading run={snapshot.value} onSaved={onResearchChanged}
              measurementVersion={measurementVersion} artifactName={snapshot.request.artifact_name}
              rowIndices={snapshot.request.row_indices} selectionIds={snapshot.request.selection_ids} />
      )}
      {snapshot.kind === "code" && snapshot.visual_selection && (
        <details aria-label="讨论时所选图形对象">
          <summary>所选对象与原始记录来源</summary>
          <h3>{snapshot.visual_selection.title}</h3>
          {snapshot.visual_selection.items.map((item) => (
            <article key={item.id}>
              <h4>
                {item.label} · {item.unit}
              </h4>
              {item.sources.map((source, index) => (
                <details key={index}>
                  <summary>
                    原始记录 · {source.selection.row_indices.length} 条
                  </summary>
                  <CodeSelectionSource
                    researchId={research}
                    reference={source.reference}
                  />
                  <div className="code-artifact-table">
                    <table>
                      <thead>
                        <tr>
                          {source.selection.columns.map((column, index) => (
                            <th key={index}>{column}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {source.selection.rows.map((row, index) => (
                          <tr key={index}>
                            {row.map((value, index) => (
                              <td key={index}>{value}</td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </details>
              ))}
            </article>
          ))}
        </details>
      )}
      {snapshot.kind === "trial" && (
        <section aria-label="发送时的试验">
          <h3>试验材料与加工草稿</h3>
          <p>发送时的草稿 · {snapshot.value.variables.length} 份材料</p>
          <ul>
            {snapshot.value.variables.map((item) => (
              <li key={item.id}>
                {item.name} · {variable(item.measurement.id)}
                {snapshot.value.focus.variable_ids.includes(item.id) &&
                  " · 发送时所选"}
                <Scope value={item.scope} />
              </li>
            ))}
          </ul>
          {snapshot.value.transform_draft && (
            <p>
              加工草稿：{snapshot.value.transform_draft.name} ·{" "}
              {operationLabel[snapshot.value.transform_draft.method.kind]} ·{" "}
              {snapshot.value.transform_draft.estimation_basis ===
              "common_sample"
                ? "共同样本"
                : "变量自身可用样本"}
            </p>
          )}
          {snapshot.read_query && (
            <details>
              <summary>描述条件</summary>
              <p>
                描述材料：
                {snapshot.read_query.variables
                  .map(
                    (id) =>
                      snapshot.value.variables.find((item) => item.id === id)
                        ?.name ?? id,
                  )
                  .join("、")}
              </p>
              <p>
                共同样本：
                {(
                  snapshot.read_query.sample_variables ??
                  snapshot.read_query.variables
                )
                  .map(
                    (id) =>
                      snapshot.value.variables.find((item) => item.id === id)
                        ?.name ?? id,
                  )
                  .join("、")}
              </p>
            </details>
          )}
        </section>
      )}
      {snapshot.kind === "report" && (
        <SavedReportReading research={research} snapshot={snapshot} />
      )}
      {snapshot.kind === "comparison" && (
        <ModelComparisonValue value={snapshot.value} />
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
          {snapshot.value.readings?.length ? (
            <LiteratureLocations researchId={research} readings={snapshot.value.readings} openSource={openSource} />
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
                    document_id: snapshot.value.document_id!,
                    release: snapshot.value.release!,
                  })
                }
              >
                阅读全文
              </button>
            )
          ) : (
            <p>仅书目信息，未提供可读全文。</p>
          )}
        </>
      )}
      {snapshot.kind === "variable" && (
        <>
          <p>{variableNames[snapshot.value.id] ?? snapshot.value.id}</p>
          <button type="button" onClick={() => openCard?.(snapshot.value.id)}>
            查看变量定义
          </button>
        </>
      )}
      {snapshot.kind === "material" && (
        <>
          <h3>{snapshot.value.name}</h3>
          <Scope value={snapshot.value.scope} />
          <button
            type="button"
            onClick={() => openCard?.(snapshot.value.measurement.id)}
          >
            查看变量定义
          </button>
        </>
      )}
      {snapshot.kind === "plan" && (
        <>
          <h3>{snapshot.value.title}</h3>
          <p>{snapshot.value.question}</p>
          <p>Y：{variable(snapshot.value.definition.y_id)}</p>
          <p>
            X：
            {snapshot.value.definition.terms.map((term) => (
              <span key={term.variable_id}>{variable(term.variable_id)} </span>
            ))}
          </p>
          {snapshot.value.scope && <Scope value={snapshot.value.scope} />}
          <details>
            <summary>方法与编码</summary>
            <p>
              方法：二元事件的加性关系模型；每语言一次观察，语言内社会贡献先平均线性预测值，再转换为概率。
            </p>
            <p>
              Y 编码：
              {Object.entries(snapshot.value.definition.y_codes)
                .map(
                  ([code, event]) =>
                    `${code} → ${event === 1 ? "事件" : "补集"}`,
                )
                .join("；") || "未设置"}
            </p>
            <p>
              X 表示：
              {snapshot.value.definition.terms
                .map(
                  (term) =>
                    `${variableNames[term.variable_id] ?? term.variable_id}（${term.kind === "nominal" ? "类别" : term.kind === "ordinal" ? "有序类别" : "连续"}）`,
                )
                .join("、") || "未设置"}
            </p>
          </details>
          <details>
            <summary>保存的方法参数</summary>
            <dl>
              {Object.entries(snapshot.value.definition.parameters).map(
                ([key, value]) => (
                  <div key={key}>
                    <dt>{key === "phylogeny" ? "谱系 BM" : "社会空间 SPDE"}</dt>
                    <dd>
                      {value
                        ? Object.entries(value)
                            .map(
                              ([parameter, amount]) =>
                                `${({ sigma: "标准差阈值", probability: "超越概率", range_km: "空间范围阈值（km）", range_probability: "范围下侧概率", sigma_probability: "标准差超越概率", mesh_globe: "全球网格参数" } as Record<string, string>)[parameter] ?? parameter} = ${typeof amount === "number" ? formatNumber(amount) : (amount ?? "未设置")}`,
                            )
                            .join("；")
                        : "未启用"}
                    </dd>
                  </div>
                ),
              )}
            </dl>
          </details>
        </>
      )}
      {snapshot.kind === "exploration" && (
        <>
          <h3>{snapshot.request.selection_label || "探索变量与范围"}</h3>
          {snapshot.request.reading && (
            <p>
              阅读内容：
              {
                {
                  distribution: "分布",
                  missing: "缺失",
                  map: "地图",
                  table: "原观察表",
                  phylogeny: "谱系",
                }[snapshot.request.reading.view]
              }
              {(snapshot.request.reading.column_id ??
                snapshot.request.reading.variable_id) && (
                <>
                  {" "}
                  ·{" "}
                  {variable(
                    snapshot.request.reading.column_id ??
                      snapshot.request.reading.variable_id ??
                      null,
                  )}
                </>
              )}
            </p>
          )}
          {explorationMaterials.length ? (
            <div aria-label="讨论时的材料与范围">
              {explorationMaterials.map((material) => (
                <section key={material.id} aria-label={material.name}>
                  <h4>{variable(material.id)}</h4>
                  <Scope value={material.scope} />
                </section>
              ))}
            </div>
          ) : (
            <>
              <p>
                {snapshot.value.variables.map((id) => (
                  <span key={id}>{variable(id)} </span>
                ))}
              </p>
              <Scope value={snapshot.value} />
            </>
          )}
          {snapshot.members && (
            <>
              {snapshot.members.coverage && (
                <p>
                  {snapshot.members.coverage.group_label} ·{" "}
                  {(snapshot.members.coverage.selection.column_id ??
                  snapshot.members.coverage.selection.variable_id)
                    ? variable(
                        snapshot.members.coverage.selection.column_id ??
                          snapshot.members.coverage.selection.variable_id ??
                          null,
                      )
                    : "共同样本"}{" "}
                  ·{" "}
                  {
                    {
                      candidate: "候选",
                      usable: "可用",
                      unavailable: "未可用",
                      unresolved: "未确定",
                      not_common: "未共同可用",
                      excluded_by_selection: "未纳入",
                    }[snapshot.members.coverage.selection.status]
                  }{" "}
                  {snapshot.members.coverage.count}{" "}
                  {snapshot.members.coverage.unit === "language"
                    ? "种语言"
                    : "个社会"}
                </p>
              )}
              <p>
                所选原对象 {snapshot.members.object_keys.length}{" "}
                个；下列观察仅属于这些对象。变量覆盖统计对应完整查询。
              </p>
              <Members
                kind="exploration"
                rows={snapshot.members.observations}
                names={variableNames}
                total={snapshot.members.observations.length}
              />
            </>
          )}
        </>
      )}
      {snapshot.kind === "result" && (
        "plan" in snapshot.value
          ? <FrozenResultReading research={research} snapshot={snapshot} result={snapshot.value} />
          : <OriginalSelectionResult research={research} snapshot={snapshot} />
      )}
      {snapshot.kind === "input" && (
        <RelationshipInputSummary input={snapshot.value.value} />
      )}
      {snapshot.kind === "wide" && (
        <>
          <h3>原资料视图</h3>
          {snapshot.request.row_ids && (
            <p>
              所选原记录 {snapshot.request.row_ids.length}{" "}
              条；成员仅列出所选记录，资料汇总仍对应完整查询。
            </p>
          )}
          <Scope value={snapshot.request.read.query?.scope ?? {}} />
          <Members
            kind="wide"
            rows={snapshot.members.value.rows}
            names={variableNames}
            total={snapshot.members.value.total}
          />
        </>
      )}
      {snapshot.kind === "inclusion" && (
        <>
          <h3>原纳入分析</h3>
          <p>
            纳入率：{formatNumber(snapshot.value.value.inclusion_rate * 100)}%
          </p>
          <Members
            kind="inclusion"
            rows={snapshot.members.value.members}
            total={snapshot.members.value.filtered_languages}
          />
        </>
      )}
      {snapshot.kind === "predictive" && (
        <>
          <h3>
            {snapshot.request.prediction_kind === "prior" ? "先验" : "后验"}
            预测检查
          </h3>
          {snapshot.value.status === "not_performed" ? (
            <p>当时这项检查尚未执行。</p>
          ) : snapshot.selected_check_id ? (
            snapshot.value.value?.checks?.find(
              (check) => check.check_id === snapshot.selected_check_id,
            ) ? (
              <PredictiveCheckDetail
                check={
                  snapshot.value.value.checks.find(
                    (check) => check.check_id === snapshot.selected_check_id,
                  )!
                }
              />
            ) : (
              <p role="alert">原选中检查未保存在此快照中。</p>
            )
          ) : (
            snapshot.value.value &&
            (snapshot.selected_group_index != null
              ? snapshot.value.value.groups.filter(
                  (_, index) => index === snapshot.selected_group_index,
                )
              : snapshot.value.value.groups.filter(
                  (group) => group.dimension === "overall",
                )
            ).map((group, index) => (
              <SavedPrediction
                key={index}
                group={group}
                label={
                  group.dimension === "overall"
                    ? "总体"
                    : (predictionLabels[
                        `${group.dimension}:${String(group.value)}`
                      ] ?? String(group.value ?? "原分组"))
                }
              />
            ))
          )}
        </>
      )}
    </div>
  );
}
