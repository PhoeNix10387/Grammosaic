import { SamplingResultView } from "./SamplingResultView";
import { memberFile, samplingTableTitle } from "../../shared/samplingArtifacts";
import { RunScripts } from "./RunScripts";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import {
  applicationDescription,
  estimationDescription,
} from "../analysis/derivedCoverage";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  codeApi,
  type CodeRun,
  type CodeRunSummary,
  type ObjectSelection,
  type CodeArtifact,
  type CodeMeasurementPreview,
} from "../../shared/api/code";
import { ResearchElement } from "../../shared/ResearchElement";
import type { components } from "../../shared/api/generated";
import { Modal } from "../../shared/Modal";
import { NativeChartEditor } from "./NativeChartEditor";
import { CodeArtifactPreview, csvRows } from "./CodeArtifactPreview";
import "./code.css";
import { FigureTitle, FigureTools } from "./FigureTools";
import { NativeChartPreview, NativeCodeView } from "./NativeCodeView";
import { Icon } from "../../shared/Icon";
import { CommonSampleDialog } from "../samples/CommonSampleDialog";
const statuses: Record<CodeRun["status"], string> = {
  queued: "等待计算",
  running: "运行中",
  succeeded: "已完成",
  failed: "失败",
  stopped: "已停止",
  timed_out: "已超时",
};

const inputKinds: Record<
  components["schemas"]["ResolvedCodeFile"]["kind"],
  string
> = {
  materials: "已保存材料",
  upload: "用户上传文件",
  observations: "公开测量的原观察",
  source_table: "公开数据库原表与目录",
  attributes: "原对象属性",
  context: "材料的领域属性",
  sample: "从材料生成的样本",
  common_sample: "已选共同样本",
  pairing_scenario: "配对对照样本",
  chart_members: "图中选区的成员",
  matching: "固定配对",
  phylogeny: "数值谱系参照",
  preparation: "已准备资料",
  artifact: "已有代码产物",
  model_input: "冻结模型输入",
  posterior: "保存的联合后验",
};

export function CodeSelectionSource({
  researchId,
  reference,
}: {
  researchId: string;
  reference: components["schemas"]["CodeReference"];
}) {
  const [opened, setOpened] = useState(false);
  const [run, setRun] = useState<CodeRun>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (!opened) return;
    const controller = new AbortController();
    setRun(undefined);
    setError("");
    codeApi
      .read(researchId, reference.run_id, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setRun(value);
      })
      .catch((cause) => {
        if (!controller.signal.aborted)
          setError(cause instanceof Error ? cause.message : "原产物读取失败");
      });
    return () => controller.abort();
  }, [opened, researchId, reference.run_id]);
  return (
    <>
      <ResearchElement
        researchId={researchId}
        reference={reference}
        label={reference.artifact_name ?? "原代码产物"}
        detail={
          reference.selection_ids?.length
            ? `原选择 · ${reference.selection_ids.length} 个对象`
            : reference.row_indices?.length
              ? `原选择 · ${reference.row_indices.length} 条记录`
              : "原产物"
        }
        onOpen={() => setOpened(true)}
      />
      {opened && (
        <Modal
          title="专业指导的原资料"
          layout="reading"
          discussionReference={reference}
          close={() => setOpened(false)}
        >
          {error ? (
            <p role="alert">{error}</p>
          ) : run ? (
            <CodeRunReading
              run={run}
              artifactName={reference.artifact_name}
              rowIndices={reference.row_indices}
              selectionIds={reference.selection_ids}
            />
          ) : (
            <p role="status">正在读取原产物…</p>
          )}
        </Modal>
      )}
    </>
  );
}

const figureTitle = (artifact: CodeArtifact) =>
    artifact.view?.title ??
    artifact.name.replace(/\.[^.]+$/, "").replace(/[_-]/g, " ");

export function SavedCodeArtifact({
  artifact,
  researchId,
  runId,
  rowIndices,
  siblings,
  onChartSaved,
  onReference,
  figureNavigation,
  figureToolbar,
}: {
  figureNavigation?: ReactNode;
  figureToolbar?: HTMLElement | null;
  onChartSaved?: (artifact: CodeArtifact) => Promise<void> | void;
  onReference?: (reference: ResearchObjectReference | null) => void;
  artifact: CodeArtifact;
  siblings?: CodeArtifact[];
  researchId?: string;
  runId?: string;
  rowIndices?: number[] | null;
}) {
  const [chartEditor, setChartEditor] = useState(false);
  const [text, setText] = useState<string>();
  const [error, setError] = useState("");
  const sampleMembers = siblings?.find(item => item.name === memberFile(artifact.name));
  const sampling = sampleMembers && researchId && runId;
  const readable =
    (artifact.media_type.startsWith("text/") &&
      artifact.media_type !== "text/html") ||
    ["application/json", "image/svg+xml"].includes(artifact.media_type);
  useEffect(() => {
    setText(undefined);
    setError("");
    if (!readable || sampling) return;
    const controller = new AbortController();
    codeApi
      .text(artifact.url, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setText(value);
      })
      .catch((cause) => {
        if (!controller.signal.aborted)
          setError(cause instanceof Error ? cause.message : "产物读取失败");
      });
    return () => controller.abort();
  }, [artifact.url, artifact.sha256, readable, sampling]);
  if (sampleMembers && researchId && runId) return <SamplingResultView researchId={researchId} runId={runId}
    artifact={artifact} members={sampleMembers} rowIndices={rowIndices} onReference={onReference} />;
  return (
    <>
      {artifact.media_type.startsWith("image/") ? (
        <header className="native-code-heading">
          <FigureTitle title={figureTitle(artifact)} navigation={figureNavigation} />
          <FigureTools slot={figureToolbar}>
            <a className="icon-button" href={artifact.url} download={artifact.name}
              title="下载图形" aria-label={`下载 ${artifact.name}`}>
              <Icon name="download" size={16} />
            </a>
          </FigureTools>
        </header>
      ) : (
        <a href={artifact.url} download={artifact.name}>下载 {artifact.name}</a>
      )}
      {artifact.view_error && (
        <p role="status">{artifact.name.endsWith(".pairing.csv") ? "配对摘要不可用" : "图形声明未发布"}：{artifact.view_error}</p>
      )}
      {onChartSaved &&
        researchId &&
        runId &&
        artifact.media_type === "text/csv" &&
        text != null && (
          <>
            {!chartEditor && <button onClick={() => setChartEditor(true)}>从数表创建图形</button>}
            {chartEditor && (
              <NativeChartEditor
                researchId={researchId}
                runId={runId}
                columns={csvRows(text)[0] ?? []}
                rows={csvRows(text).slice(1)}
                initial={{
                  title: artifact.name,
                  description: "",
                  primary: false,
                  chart: {
                    show_legend: true,
                    kind: "bar",
                    source: { run_id: runId, artifact_name: artifact.name },
                    x: csvRows(text)[0]?.[0] ?? "",
                    y: csvRows(text)[0]?.[1] ?? "",
                  },
                  selections: csvRows(text)
                    .slice(1)
                    .map((row, index) => ({
                      id: `row-${index}`,
                      label: row[0] || `记录 ${index + 1}`,
                      unit: "CSV 记录",
                      sources: [
                        {
                          run_id: runId,
                          artifact_name: artifact.name,
                          row_indices: [index],
                        },
                      ],
                    })),
                }}
                onSaved={onChartSaved}
                close={() => setChartEditor(false)}
                renderPreview={(draft) => <NativeChartPreview draft={draft} />}
              />
            )}
          </>
        )}
      {error ? (
        <p role="alert">{error}</p>
      ) : readable && text == null ? (
        <p role="status">正在读取产物…</p>
      ) : (
        <CodeArtifactPreview
          name={artifact.name}
          pairingCounts={artifact.pairing_counts}
          mediaType={artifact.media_type}
          url={artifact.url}
          text={text}
          researchId={researchId}
          runId={runId}
          rowIndices={rowIndices}
          onReference={onReference}
        />
      )}
    </>
  );
}

export function CodeRunReading({
  run,
  artifactName,
  runOverview = false,
  rowIndices,
  selectionIds,
  selectionRequest,
  onOpenArtifact,
  onSaved,
  measurementVersion,
  figureNavigation,
  figureToolbar,
  executionHistory,
  figureFindings,
  emphasizedIds,
  showSelectionHint,
  onInspectExecution,
  linkedSelection,
  onObjects,
  onReference,
}: {
  run: CodeRunSummary;
  linkedSelection?: ObjectSelection;
  onObjects?: (members: ObjectSelection[]) => void;
  onReference?: (reference: ResearchObjectReference | null) => void;
  figureNavigation?: ReactNode;
  figureToolbar?: HTMLElement | null;
  executionHistory?: ReactNode;
  figureFindings?: ReactNode;
  emphasizedIds?: readonly string[];
  showSelectionHint?: boolean;
  onInspectExecution?: () => void;
  artifactName?: string | null;
  runOverview?: boolean;
  rowIndices?: number[] | null;
  selectionIds?: string[] | null;
  selectionRequest?: object;
  onOpenArtifact?: (name: string) => void;
  onSaved?: () => Promise<void> | void;
  measurementVersion?: string;
}) {
  const artifacts = run.artifacts ?? [];
  const replaced = new Set(
    artifacts.flatMap((item) =>
      item.view?.replaces?.run_id === run.id
        ? [item.view.replaces.artifact_name]
        : [],
    ),
  );
  const currentViews = artifacts.filter((item) => !replaced.has(item.name));
  const requested = artifactName
    ? artifacts.find((item) => item.name === artifactName)
    : runOverview ? null : (currentViews.find((item) => item.view?.primary) ??
      currentViews.find((item) => item.view) ??
      currentViews.find(item => artifacts.some(other => other.name === memberFile(item.name))) ?? null);
  const figureReading = !!requested?.view || !!requested?.media_type.startsWith("image/");
  const readingExecution = !artifactName && !requested;
  const readingMeasurements = readingExecution || !!requested?.name.endsWith(".measurement.json");
  const [inspectExecution, setInspectExecution] = useState(false);
  const [originalSample, setOriginalSample] = useState<{ ref: string; paired: boolean }>();
  const [execution, setExecution] = useState<CodeRun>();
  const [executionError, setExecutionError] = useState("");
  useEffect(() => {
    setExecution(undefined);
    setExecutionError("");
    if (!inspectExecution || !readingExecution) return;
    const controller = new AbortController();
    codeApi
      .read(run.research_id, run.id, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setExecution(value);
      })
      .catch((cause) => {
        if (!controller.signal.aborted)
          setExecutionError(
            cause instanceof Error ? cause.message : "运行记录读取失败",
          );
      });
    return () => controller.abort();
  }, [inspectExecution, readingExecution, run.research_id, run.id, run.status]);
  const [measurements, setMeasurements] = useState<CodeMeasurementPreview[]>(
    [],
  );
  const [measurementError, setMeasurementError] = useState("");
  const [saving, setSaving] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    setMeasurements([]);
    setMeasurementError("");
    if (
      !readingMeasurements || !run.artifacts?.some((artifact) =>
        artifact.name.endsWith(".measurement.json"),
      )
    )
      return;
    codeApi
      .measurements(run.research_id, run.id, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setMeasurements(value);
      })
      .catch((cause) => {
        if (!controller.signal.aborted)
          setMeasurementError(
            cause instanceof Error ? cause.message : "测量读取失败",
          );
      });
    return () => controller.abort();
  }, [run, measurementVersion, readingMeasurements]);
  async function saveMeasurement(name: string) {
    setSaving(name);
    setMeasurementError("");
    try {
      await codeApi.saveMeasurement(run.research_id, run.id, name);
      setMeasurements(await codeApi.measurements(run.research_id, run.id));
      await onSaved?.();
    } catch (cause) {
      setMeasurementError(
        cause instanceof Error ? cause.message : "保存材料失败",
      );
    } finally {
      setSaving(null);
    }
  }
  const [selected, setSelected] = useState<CodeArtifact | null>(null);
  const provenance = (
    <>
      {execution?.source_refs
        ?.filter(
          (source) =>
            (source.tool === "workspace.requirement.read" ||
              source.tool === "workspace.requirement.save") && source.guidance,
        )
        .map((source, index) => {
          const guidance = source.guidance as {
            text: string;
            references?: components["schemas"]["CodeReference"][];
          };
          return (
            <details key={index} className="code-guidance">
              <summary>按专业指导更新</summary>
              <p>{guidance.text}</p>
              {guidance.references?.map((reference, index) => (
                <CodeSelectionSource
                  key={index}
                  researchId={run.research_id}
                  reference={reference}
                />
              ))}
            </details>
          );
        })}

      <ResearchElement
        researchId={run.research_id}
        reference={{ kind: "code", run_id: run.id, artifact_name: null }}
        label={run.title}
        detail="代码执行"
      />
    </>
  );
  return (
    <section className={requested && figureFindings ? "code-reading-with-findings" : undefined} aria-label="代码执行与原产物">
      {!figureReading && artifactName && onOpenArtifact && artifacts.length > 1 && (
        <select aria-label="选择本次产物" value={artifactName} onChange={e => onOpenArtifact(e.target.value)}>
          {artifacts.map(item => <option key={item.name} value={item.name}>{item.view?.title ?? samplingTableTitle(item.name, artifacts) ?? item.name}</option>)}
        </select>
      )}
      {measurementError && <p role="alert">{measurementError}</p>}
      {readingMeasurements && !!measurements.length && (
        <div className="code-measurement-list" aria-label="可保存的测量材料">
          {measurements.filter(item => readingExecution || item.artifact_name === artifactName).map((measurement) => (
            <article
              key={measurement.artifact_name}
              className="code-measurement-card"
            >
              <strong>{measurement.name ?? measurement.artifact_name}</strong>
              <p>
                {measurement.declared_type
                  ? {
                      continuous: "连续量",
                      nominal: "无序类别",
                      ordinal: "有序类别",
                    }[measurement.declared_type]
                  : "待确认类型"}
                {measurement.unit && ` · ${measurement.unit}`} ·{" "}
                {measurement.usable_count} / {measurement.object_count} 对象可用
                · {measurement.missing_count} 缺失
                {measurement.coverage === "subset" && " · 仅覆盖所列对象"}
              </p>
              {measurement.description && <p>{measurement.description}</p>}
              {!!measurement.categories?.length && (
                <p>
                  {measurement.categories
                    .map((category) => `${category.code}：${category.label}`)
                    .join("；")}
                </p>
              )}
              {!!measurement.category_order?.length && (
                <p>类别顺序：{measurement.category_order.join(" → ")}</p>
              )}
              <details>
                <summary>测量的加工声明</summary>
                <p>
                  {estimationDescription(measurement)}；
                  {applicationDescription(measurement.application_members)}
                </p>
                <p>这些加工事实来自代码作者声明。</p>
              </details>
              <button
                type="button"
                onClick={() => {
                  const original = artifacts.find(
                    (artifact) => artifact.name === measurement.artifact_name,
                  );
                  if (original) setSelected(original);
                }}
              >
                查看原测量文件
              </button>
              {measurement.error ? (
                <p role="alert">{measurement.error}</p>
              ) : (
                <button
                  type="button"
                  disabled={!!saving || measurement.in_bag}
                  onClick={() =>
                    void saveMeasurement(measurement.artifact_name)
                  }
                >
                  {measurement.in_bag
                    ? "已在材料架"
                    : saving === measurement.artifact_name
                      ? "正在保存…"
                      : measurement.material_id
                        ? "重新加入材料架"
                        : "保存到材料架"}
                </button>
              )}
            </article>
          ))}
        </div>
      )}
      {artifactName && !requested && <p role="status">原引用的文件 {artifactName} 已无法在本次运行中找到。</p>}
      {runOverview && <h4>{run.title}</h4>}
      {!artifacts.length && <p>这次执行尚无保存产物。</p>}
      {!requested?.view && !figureReading && figureNavigation && (
        <div className="figure-return">{figureNavigation}</div>
      )}
      <div className="code-artifact-viewport">
      {requested?.view ? (
        <NativeCodeView
          key={`${run.id}:${requested.name}`}
          run={run}
          artifact={requested}
          navigation={figureNavigation}
          figureToolbar={figureToolbar}
          showSelectionHint={showSelectionHint}
          emphasizedIds={emphasizedIds}
          selectionIds={selectionIds}
          selectionRequest={selectionRequest}
          linkedSelection={linkedSelection}
          onObjects={onObjects}
          onReference={onReference}
          onSaved={async (artifact) => {
            await onSaved?.();
            onOpenArtifact?.(artifact.name);
          }}
        />
      ) : (
        requested &&
        !requested.name.endsWith(".measurement.json") && (
          <SavedCodeArtifact
            key={`${run.id}:${requested.name}:${requested.sha256}`}
            figureNavigation={figureNavigation}
            figureToolbar={figureToolbar}
            artifact={requested}
            siblings={artifacts}
            onReference={onReference}
            researchId={run.research_id}
            runId={run.id}
            rowIndices={rowIndices}
            onChartSaved={async (artifact) => {
              await onSaved?.();
              onOpenArtifact?.(artifact.name);
            }}
          />
        )
      )}
      </div>
      {requested && figureFindings}
      {!readingExecution && run.error && <p role="alert">{run.error}</p>}
      {readingExecution && <details
        className="code-run-details"
        onToggle={(event) => setInspectExecution(event.currentTarget.open)}
      >
        <summary onClick={onInspectExecution}>文件、代码与运行记录</summary>
        {executionHistory}
        <p>
          {run.title} · {run.language} · {statuses[run.status]}
        </p>
        {run.error && <p role="alert">{run.error}</p>}
        {executionError && <p role="alert">{executionError}</p>}
        {inspectExecution && !execution && !executionError && (
          <p role="status">正在读取运行记录…</p>
        )}
        {provenance}
        <h4>原始文件与下载</h4>
        <div className="code-artifact-list">
          {artifacts.map((artifact) => (
            <ResearchElement
              key={artifact.name}
              researchId={run.research_id}
              reference={{
                kind: "code",
                run_id: run.id,
                artifact_name: artifact.name,
              }}
              label={artifact.name}
              selected={artifact.name === artifactName}
              detail={
                artifact.view_error
                  ? `${artifact.name.endsWith(".pairing.csv") ? "配对摘要不可用" : "图形声明未发布"}：${artifact.view_error}`
                  : `${artifact.media_type} · ${artifact.size} 字节`
              }
              onOpen={() =>
                onOpenArtifact
                  ? onOpenArtifact(artifact.name)
                  : artifact.name.endsWith(".measurement.json")
                    ? undefined
                    : setSelected(artifact)
              }
            />
          ))}
        </div>

        <p>
          执行 ID：{run.id} · 创建于 {run.created_at}
          {run.finished_at && ` · 结束于 ${run.finished_at}`}
        </p>
        {execution && (
          <>
            <h4>原代码</h4>
            <RunScripts run={execution} />
            <h4>输入与来源</h4>
            {!!execution.resolved_files?.length && (
              <ul aria-label="执行使用的文件输入">
                {execution.resolved_files.map((file) => {
                  const materials = file.provenance.materials;
                  const names = Array.isArray(materials)
                    ? materials.flatMap((material) =>
                        material &&
                        typeof material === "object" &&
                        typeof material.name === "string"
                          ? [material.name]
                          : [],
                      )
                    : [];
                  const artifact = file.provenance.artifact;
                  const artifactName =
                    artifact &&
                    typeof artifact === "object" &&
                    "name" in artifact &&
                    typeof artifact.name === "string"
                      ? artifact.name
                      : undefined;
                  return (
                    <li key={file.name}>
                      <strong>{file.name}</strong> · {file.format}
                      {file.rows != null &&
                        ` · ${file.rows}${file.kind === "materials" || file.kind === "observations" ? " 行观察" : " 项"}`}
                      {` · ${file.size} 字节`}
                      <p>
                        {file.kind === "common_sample" && typeof file.provenance.sample_ref === "string" ? (
                          <button className="text-button" onClick={() => setOriginalSample({
                            ref: String(file.provenance.sample_ref), paired: file.provenance.unit === "language_society_pair",
                          })}>查看本次使用的共同样本</button>
                        ) : inputKinds[file.kind]}
                        {names.length ? `：${names.join("、")}` : ""}
                        {artifactName ? `：${artifactName}` : ""}
                      </p>
                    </li>
                  );
                })}
              </ul>
            )}
            <details>
              <summary>完整输入、文件身份与来源</summary>
              <pre>
                {JSON.stringify(
                  {
                    inputs: execution.inputs,
                    source_refs: execution.source_refs,
                    files: execution.files,
                    resolved_files: execution.resolved_files,
                  },
                  null,
                  2,
                )}
              </pre>
            </details>
            <h4>标准输出</h4>
            <pre>{execution.stdout || "无标准输出"}</pre>
            <h4>错误输出</h4>
            <pre>{execution.stderr || "无错误输出"}</pre>
            <h4>运行环境</h4>
            <pre>{JSON.stringify(execution.environment, null, 2)}</pre>
            <p>
              退出码：{run.exit_code ?? "尚无"} · 时限{" "}
              {execution.timeout_seconds} 秒
            </p>
          </>
        )}
      </details>}
      {originalSample && <CommonSampleDialog research={run.research_id} sampleRef={originalSample.ref}
        paired={originalSample.paired} close={() => setOriginalSample(undefined)} />}
      {selected && (
        <Modal
          title={selected.name}
          layout="reading"
          className="code-artifact-reading"
          discussionReference={{
            kind: "code",
            run_id: run.id,
            artifact_name: selected.name,
          }}
          close={() => setSelected(null)}
        >
          {selected.view ? (
            <NativeCodeView
              run={run}
              artifact={selected}
              onSaved={async (artifact) => {
                await onSaved?.();
                setSelected(null);
                onOpenArtifact?.(artifact.name);
              }}
            />
          ) : (
            <SavedCodeArtifact
              key={`${run.id}:${selected.name}:${selected.sha256}`}
              artifact={selected}
              siblings={artifacts}
              researchId={run.research_id}
              runId={run.id}
              onChartSaved={async (artifact) => {
                await onSaved?.();
                setSelected(null);
                onOpenArtifact?.(artifact.name);
              }}
            />
          )}
        </Modal>
      )}
    </section>
  );
}

export function CodeRunsPanel({
  research,
  active = true,
  runs,
  busy,
  error,
  refresh,
  emptyAction,
  reading,
  runOverview = false,
  onOpen,
  onSaved,
  measurementVersion,
  discussionRecords,
  figureFindings,
  emphasizedIds,
  figureToolbar,
  selectionRequest,
  linkedSelection,
  onObjects,
  onReference,
}: {
  research: string;
  linkedSelection?: ObjectSelection;
  onObjects?: (members: ObjectSelection[]) => void;
  onReference?: (reference: ResearchObjectReference | null) => void;
  active?: boolean;
  runs: CodeRunSummary[];
  busy: boolean;
  error: string;
  refresh: () => void;
  emptyAction?: ReactNode;
  runOverview?: boolean;
  reading?: {
    run_id: string;
    artifact_name?: string | null;
    row_indices?: number[] | null;
    selection_ids?: string[] | null;
  } | null;
  onOpen: (runId: string, artifactName: string | null) => void;
  onSaved?: () => Promise<void> | void;
  measurementVersion?: string;
  discussionRecords?: ReactNode;
  figureFindings?: ReactNode;
  emphasizedIds?: readonly string[];
  figureToolbar?: HTMLElement | null;
  selectionRequest?: object;
}) {
  // Once opened, preserve local figure selection while another reading is visible.
  // Inactive readers still never initialize or follow workspace navigation.
  const [openedResearch, setOpenedResearch] = useState(
    active ? research : undefined,
  );
  useEffect(() => {
    if (active) setOpenedResearch(research);
  }, [active, research]);
  const [stopError, setStopError] = useState("");
  const availableFigures = runs.flatMap((candidate) =>
    candidate.status === "succeeded"
      ? (candidate.artifacts ?? [])
          .filter(
            (artifact) =>
              artifact.view || artifact.media_type.startsWith("image/"),
          )
          .map((artifact) => ({ run: candidate, artifact }))
      : [],
  );
  const nativeFigures = availableFigures.filter((item) => item.artifact.view);
  const replaced = new Set(
    nativeFigures.flatMap(({ artifact }) =>
      artifact.view?.replaces
        ? [
            `${artifact.view.replaces.run_id}:${artifact.view.replaces.artifact_name}`,
          ]
        : [],
    ),
  );
  const figures = nativeFigures.length
    ? nativeFigures.filter(
        ({ run, artifact }) => !replaced.has(`${run.id}:${artifact.name}`),
      )
    : availableFigures;
  const defaultFigure = [...figures].sort((left, right) =>
    (right.run.created_at ?? "").localeCompare(left.run.created_at ?? ""),
  )[0];
  const run =
    runs.find((item) => item.id === reading?.run_id) ??
    (!reading
      ? (defaultFigure?.run ??
        runs.find(
          (item) => item.status === "succeeded" && item.artifacts?.length,
        ) ??
        runs[0])
      : undefined);
  const artifactName = runOverview ? null :
    reading?.artifact_name ??
    (!reading && defaultFigure && defaultFigure.run.id === run?.id
      ? (figures.find(
          (item) => item.run.id === run?.id && item.artifact.view?.primary,
        )?.artifact.name ?? defaultFigure.artifact.name)
      : undefined) ??
    run?.artifacts?.find((item) => item.view?.primary)?.name ??
    run?.artifacts?.find((item) => item.view)?.name ??
    figures.find((item) => item.run.id === run?.id)?.artifact.name ??
    run?.artifacts?.find(item => run.artifacts?.some(other => other.name === memberFile(item.name)))?.name ??
    run?.artifacts?.[0]?.name;
  const figureIndex = figures.findIndex(
    (item) => item.run.id === run?.id && item.artifact.name === artifactName,
  );
  const openFigure = (index: number) => {
    const item = figures[index];
    if (item) onOpen(item.run.id, item.artifact.name);
  };
  // The workspace owns following. A reader only initializes its own selection;
  // new figures must not override a user who has paused the shared navigation.
  useEffect(() => {
    if (active && run && (!reading || (!reading.artifact_name && artifactName)))
      onOpen(run.id, artifactName ?? null);
  }, [active, run?.id, artifactName, reading]);
  useEffect(() => {
    if (
      !active ||
      run?.artifacts?.some((item) => item.name === artifactName && item.view)
    )
      return;
    onReference?.(
      run
        ? {
            kind: "code",
            run_id: run.id,
            artifact_name: artifactName ?? null,
            row_indices: reading?.row_indices,
            selection_ids: reading?.selection_ids,
          }
        : null,
    );
  }, [active, run?.id, artifactName, JSON.stringify(reading)]);
  async function stop(runId: string) {
    setStopError("");
    try {
      await codeApi.stop(research, runId);
      refresh();
    } catch (cause) {
      setStopError(cause instanceof Error ? cause.message : "停止失败");
    }
  }
  const figureNavigation = (figures.length > 1 ||
    (figures.length === 1 &&
      (figures[0].run.id !== run?.id ||
        figures[0].artifact.name !== artifactName))) && (
    figures.length <= 4 ? (
      <nav className="code-figure-index" aria-label="研究图形">
        {figures.map(({ run: owner, artifact }, index) => (
          <button key={owner.id + ":" + artifact.name} type="button"
            aria-current={index === figureIndex ? "page" : undefined}
            aria-label={`图 ${index + 1} ${figureTitle(artifact)}`}
            title={figureTitle(artifact)} onClick={() => openFigure(index)}>
            <strong>图 {index + 1}</strong><span>{figureTitle(artifact)}</span>
          </button>
        ))}
      </nav>
    ) :
    <nav className="code-figure-navigation" aria-label="研究图形">
      <div className="code-figure-picker">
        <span aria-hidden="true">
          {figureIndex < 0 ? "图表" : `${figureIndex + 1} / ${figures.length}`}
        </span>
        <Icon name="chevron-down" size={12} />
        <select
          aria-label="选择研究图形"
          value={figureIndex}
          onChange={(event) => openFigure(Number(event.target.value))}
        >
          {figureIndex < 0 && (
            <option value={-1} disabled>
              {run?.artifacts?.find((item) => item.name === artifactName)?.view
                ?.title ?? "正在查看原产物"}
            </option>
          )}
          {figures.map(({ run: owner, artifact }, index) => (
            <option key={`${owner.id}:${artifact.name}`} value={index}>
              {figureTitle(artifact)}
            </option>
          ))}
        </select>
      </div>
      <button
        className="icon-button"
        title="上一张图"
        aria-label="上一张图"
        disabled={figureIndex <= 0}
        onClick={() => openFigure(figureIndex - 1)}
      >
        <Icon name="chevron-left" />
      </button>
      <button
        className="icon-button"
        title="下一张图"
        aria-label="下一张图"
        disabled={figureIndex < 0 || figureIndex === figures.length - 1}
        onClick={() => openFigure(figureIndex + 1)}
      >
        <Icon name="chevron-right" />
      </button>
    </nav>
  );
  return (
    <section className="code-runs-panel" aria-label="图表与数表">
      {runs
        .filter((item) => item.status === "running" || item.status === "queued")
        .map((item) => (
          <div className="code-running-status" key={item.id}>
            <span role="status">
              {item.title} · {statuses[item.status]}
            </span>
            <button onClick={() => void stop(item.id)}>停止代码执行</button>
          </div>
        ))}
      {(error || stopError) && <p role="alert">{error || stopError}</p>}
      {busy && !runs.length && <p role="status">正在读取研究产物…</p>}
      {run && (active || openedResearch === research) ? (
        <CodeRunReading
          key={run.id}
          run={run}
          executionHistory={
            <div className="code-execution-history">
              <label>
                代码执行记录
                <select
                  aria-label="代码执行记录"
                  value={run.id}
                  onChange={(event) => onOpen(event.target.value, null)}
                >
                  {runs.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.title} · {statuses[item.status]}
                    </option>
                  ))}
                </select>
              </label>
              <button disabled={busy} onClick={refresh}>
                刷新产物
              </button>
              {discussionRecords}
            </div>
          }
          onSaved={onSaved}
          measurementVersion={measurementVersion}
          figureNavigation={figureNavigation}
          emphasizedIds={emphasizedIds}
          figureFindings={figureFindings}
          showSelectionHint={active}
          figureToolbar={figureToolbar}
          runOverview={runOverview}
          artifactName={artifactName}
          rowIndices={reading?.row_indices}
          selectionIds={reading?.selection_ids}
          selectionRequest={selectionRequest}
          linkedSelection={linkedSelection}
          onObjects={onObjects}
          onReference={onReference}
          onOpenArtifact={(name) => onOpen(run.id, name)}
        />
      ) : (
        active &&
        !busy &&
        !error && (
          <div className="analysis-start">
            {reading ? (
              <p>这份研究产物尚未载入，请刷新。</p>
            ) : (
              <>
                <h3>尚无图表与数表</h3>
                <p>可在研究助手中说明想核对的分组和读数，例如「按语系列出各组有效语言数，并保留原始记录」。</p>
                {emptyAction}
              </>
            )}
            <button className="text-button" onClick={refresh}>刷新产物</button>
          </div>
        )
      )}
    </section>
  );
}
