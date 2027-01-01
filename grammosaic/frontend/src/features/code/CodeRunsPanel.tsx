import type { ShowReference } from "../../shared/ResearchElement";
import { SamplingResultView } from "./SamplingResultView";
import type { FigureReference } from "./chartMemberTables";
import { memberFile } from "../../shared/samplingArtifacts";
import { isTable, outputRoles, published, runReading, runResult } from "./runOutputs";
import { RunProducts } from "./RunProducts";
import { useObjectRead } from "../../shared/useObjectRead";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { ScientificReadingPanel } from "./ScientificReadingPanel";
import { ExecutionRecordPanel } from "./ExecutionRecordPanel";
import { RunScripts } from "./RunScripts";
import { StopCalculation } from "./StopCalculation";
import { CalculationPreview } from "./CalculationPreview";
import {
  applicationDescription,
  estimationDescription,
} from "../analysis/derivedCoverage";
import { useEffect, useLayoutEffect, useState, type ReactNode } from "react";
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
import { NativeChartEditor, type ChartSaved } from "./NativeChartEditor";
import { CodeArtifactPreview, csvRows } from "./CodeArtifactPreview";
import { pageTable } from "./readCodeTable";
import { CsvSessionNotice } from "./CsvSessionNotice";
import { CsvSourceDownload } from "./CsvSourceDownload";
import "./code.css";
import { FigureTitle, FigureTools } from "./FigureTools";
import { NativeChartPreview, NativeCodeView } from "./LazyNativeCodeView";
import { Icon } from "../../shared/Icon";
import { calculationProgress, calculationRecovery, calculationState, isCalculationActive } from "./runStatus";
import { CalculationInputs, CalculationChoices } from "./CalculationReading";

function elapsed(start?: string | null, end?: string | null) {
  if (!start || !end) return;
  const ms = Date.parse(end) - Date.parse(start);
  if (!Number.isFinite(ms) || ms < 0) return;
  if (ms < 1) return "不足 1 毫秒";
  if (ms < 1000) return `${ms} 毫秒`;
  return `${Number((ms / 1000).toFixed(1))} 秒`;
}

function RunTiming({ run }: { run: CodeRunSummary }) {
  const stages = [
    ["提交", run.created_at],
    ["进入队列", run.queued_at, elapsed(run.created_at, run.queued_at), "准备"],
    ["开始计算", run.started_at, elapsed(run.queued_at, run.started_at), "等待"],
    run.started_at
      ? ["结束", run.finished_at, elapsed(run.started_at, run.finished_at), "运行与保存"]
      : ["结束", run.finished_at, elapsed(run.queued_at, run.finished_at), "等待"],
  ];
  return (
    <dl className="run-timing" aria-label="计算时间">
      {stages.map(([label, at, duration, span]) =>
        at && Number.isFinite(Date.parse(at)) ? (
          <div key={label}>
            <dt>{label}</dt>
            <dd>
              <time dateTime={at} title={new Date(at).toLocaleString("zh-CN")}>
                {new Date(at).toLocaleTimeString("zh-CN", { hour12: false })}
              </time>
              {duration && <small>{span} {duration}</small>}
            </dd>
          </div>
        ) : null,
      )}
    </dl>
  );
}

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
              memberFocus={reference.member_focus}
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
  artifact.science?.title ??
  artifact.view?.title ??
  artifact.name.replace(/\.[^.]+$/, "").replace(/[_-]/g, " ");

function figureChoices(
  runs: CodeRunSummary[],
  current?: CodeRunSummary,
  original?: CodeArtifact,
) {
  const readable = (file: CodeArtifact) =>
    !file.view_error && file.size !== 0 &&
    (!!file.view || file.media_type.startsWith("image/"));
  if (!current || !published(current) || !original || !readable(original)) return [];
  const key = (id: string, name: string) => JSON.stringify([id, name]);
  const available = runs.flatMap((run) =>
    run.research_id === current.research_id &&
    (run.analysis_id ?? null) === (current.analysis_id ?? null) &&
    published(run)
      ? (run.artifacts ?? [])
          .filter(readable)
          .map((artifact) => ({ run, artifact, id: key(run.id, artifact.name) }))
      : [],
  );
  const native = available.filter(({ artifact }) => artifact.view);
  const successors = new Map<string, string[]>();
  for (const { artifact, id } of native) {
    const prior = artifact.view?.replaces;
    if (!prior) continue;
    const parent = key(prior.run_id, prior.artifact_name);
    const children = successors.get(parent) ?? [];
    children.push(id);
    successors.set(parent, children);
  }
  // Follow only branches descending from the open file. Keep every leaf
  // so the reader can choose between independent edits of the same chart.
  const revisions = new Set<string>();
  const pending = original.view ? [key(current.id, original.name)] : [];
  while (pending.length) {
    for (const id of successors.get(pending.pop()!) ?? []) {
      if (revisions.has(id)) continue;
      revisions.add(id);
      pending.push(id);
    }
  }
  return (native.length ? native : available)
    .filter(({ id }) => !successors.has(id))
    .map((item) => ({ ...item, revision: revisions.has(item.id) }));
}

export function SavedCodeArtifact({
  artifact,
  researchId,
  runId,
  rowIndices,
  visibleRowIndices,
  siblings,
  onOpenArtifact,
  onChartSaved,
  onSelectReading,
  onReference,
  figureNavigation,
  figureToolbar,
}: {
  figureNavigation?: ReactNode;
  figureToolbar?: HTMLElement | null;
  onChartSaved?: ChartSaved;
  onSelectReading?: (position: FigureReference) => void;
  onReference?: ShowReference;
  artifact: CodeArtifact;
  siblings?: CodeArtifact[];
  visibleRowIndices?: number[];
  onOpenArtifact?: (name: string) => void;
  researchId?: string;
  runId?: string;
  rowIndices?: number[] | null;
}) {
  const [chartEditor, setChartEditor] = useState(false);
  const [text, setText] = useState<string>();
  const [error, setError] = useState("");
  const draws = artifact.name.endsWith(".sampling.json")
    ? siblings?.find(
        (item) =>
          item.name ===
          artifact.name.replace(/\.sampling\.json$/, ".draws.csv"),
      )
    : artifact;
  const sampleMembers =
    draws && siblings?.find((item) => item.name === memberFile(draws.name));
  const sampling = sampleMembers && researchId && runId;
  const paged = !!researchId && !!runId && pageTable(artifact);
  // Editing is an explicit whole-table operation. A plot must never be made
  // from a page, shortened values or the current display order.
  const chartRows = useObjectRead(paged && chartEditor ? artifact.url + artifact.sha256 : null,
    async signal => csvRows(await codeApi.text(artifact.url, signal)).slice(1));
  const readable =
    !artifact.science && !paged &&
    ((artifact.media_type.startsWith("text/") &&
      artifact.media_type !== "text/html") ||
      artifact.media_type === "application/json");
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
  if (artifact.science && researchId && runId)
    return (
      <ScientificReadingPanel
        key={runId + "/" + artifact.name}
        artifact={artifact}
        siblings={siblings}
        researchId={researchId}
        runId={runId}
        onReference={onReference}
        onOpenArtifact={onOpenArtifact}
      />
    );
  if (draws && sampleMembers && researchId && runId)
    return (
      <SamplingResultView
        researchId={researchId}
        runId={runId}
        artifact={draws}
        members={sampleMembers}
        design={siblings?.find(
          (item) =>
            item.name === draws.name.replace(/\.draws\.csv$/, ".sampling.json"),
        )}
        rowIndices={rowIndices}
        onReference={onReference}
      />
    );
  return (
    <>
      {artifact.media_type.startsWith("image/") ? (
        <header className="native-code-heading">
          <FigureTitle
            title={figureTitle(artifact)}
            navigation={figureNavigation}
          />
          <FigureTools slot={figureToolbar}>
            <a
              className="icon-button"
              href={artifact.url}
              download={artifact.name}
              title="下载图形"
              aria-label={`下载 ${artifact.name}`}
            >
              <Icon name="download" size={16} />
            </a>
          </FigureTools>
        </header>
      ) : (
        <>
          <CsvSessionNotice file={artifact} />
          <a className="code-source-download" href={artifact.url} download={artifact.name}>
            {visibleRowIndices ? "下载完整原表" : "下载"} {artifact.name}
          </a>
          <CsvSourceDownload file={artifact} />
        </>
      )}
      {artifact.view_error && (
        <p role="status">
          {artifact.name.endsWith(".pairing.csv")
            ? "配对摘要不可用"
            : artifact.name.endsWith(".science.json")
              ? "结果说明不可用"
              : "图形声明未发布"}
          ：{artifact.view_error}
        </p>
      )}
      {error ? (
        <p role="alert">{error}</p>
      ) : readable && text == null ? (
        <p role="status">正在读取产物…</p>
      ) : (
        <CodeArtifactPreview
          name={artifact.name}
          paged={paged}
          sha256={artifact.sha256}
          renderTableActions={
            onChartSaved && researchId && runId
              ? (columns, pageRows) => {
                const rows = paged ? chartRows.value : pageRows;
                return (
                  <>
                    {!chartEditor && (
                      <button onClick={() => setChartEditor(true)}>
                        从数表创建图形
                      </button>
                    )}
                    {chartEditor && !rows && <>
                      <ReadFeedback label="制图原表" {...chartRows} />
                      <button type="button" onClick={() => setChartEditor(false)}>取消制图</button>
                    </>}
                    {chartEditor && rows && (
                      <NativeChartEditor
                        researchId={researchId}
                        runId={runId}
                        columns={columns}
                        rows={rows}
                        initial={{
                          title: artifact.name,
                          description: "",
                          primary: false,
                          chart: {
                            show_legend: true,
                            kind: "bar",
                            source: {
                              run_id: runId,
                              artifact_name: artifact.name,
                            },
                            x: columns[0] ?? "",
                            y: columns[1] ?? "",
                          },
                          selections: rows.map((row, index) => ({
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
                        renderPreview={(draft) => (
                          <NativeChartPreview draft={draft} />
                        )}
                      />
                    )}
                  </>
                );
              }
              : undefined
          }
          pairingCounts={artifact.pairing_counts}
          mediaType={artifact.media_type}
          url={artifact.url}
          text={text}
          researchId={researchId}
          runId={runId}
          rowIndices={rowIndices}
          visibleRowIndices={visibleRowIndices}
          onSelectReading={onSelectReading}
          onReference={onReference}
        />
      )}
    </>
  );
}

function RunRecord({
  run,
  runs,
  inDirectory,
  executionHistory,
  onInspectExecution,
  onOpenArtifact,
}: {
  run: CodeRunSummary;
  runs: CodeRunSummary[];
  inDirectory?: boolean;
  executionHistory?: ReactNode;
  onInspectExecution?: () => void;
  onOpenArtifact: (name: string) => void;
}) {
  const artifacts = run.artifacts ?? [];
  const [inspectExecution, setInspectExecution] = useState(false);
  const read = useObjectRead(
    JSON.stringify([run.research_id, run.id, run.status]),
    (signal) => codeApi.read(run.research_id, run.id, signal),
    undefined,
    { enabled: inspectExecution, reuseCompleted: true },
  );
  const execution = inspectExecution ? read.value : undefined;
  const recovery = run.interrupted_at && run.error ? undefined : calculationRecovery(run);
  const executionError = inspectExecution && read.error;
  const role = inspectExecution && outputRoles(run, runs);
  const provenance = (
    <>
      {execution?.source_refs
        ?.filter(
          (source) =>
            (source.tool === "workspace.requirement.read" ||
              source.tool === "workspace.requirement.save") &&
            source.guidance,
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
    <details
      className="code-run-details"
      onToggle={(event) => setInspectExecution(event.currentTarget.open)}
    >
      <summary onClick={onInspectExecution}>文件、代码与运行记录</summary>
      {(!inDirectory || inspectExecution) && <RunTiming run={run} />}
      {inspectExecution && (
        <>
          {executionHistory}
          <p>
            {run.title}（{run.language === "python" ? "Python" : "R"}，{calculationState(run)}）
          </p>
          {execution?.cases?.length ? (
            <details className="calculation-cases">
              <summary>查看 {execution.cases.length} 组计算的参数和结果</summary>
              <ol>
                {execution.cases.map((item) => {
                  const result = run.case_results?.find((entry) => entry.key === item.key);
                  return <li key={item.key}>
                    <strong>{item.key}</strong>
                    {result ? {succeeded: "已完成", failed: "失败", interrupted: "未完成", not_run: "未开始"}[result.status] : calculationState(run)}
                    {result?.elapsed_ms != null && `，用时 ${(result.elapsed_ms / 1000).toFixed(1)} 秒`}
                    {item.seed != null && `，随机种子 ${item.seed}`}
                    <code>{item.parameters_json}</code>
                  </li>;
                })}
              </ol>
            </details>
          ) : null}
          {run.error && (inDirectory || !run.interrupted_at) && <p role="alert">{run.error}</p>}
          {recovery && (inDirectory || artifacts.length > 0) && <p>{recovery}</p>}
          {execution?.recovery_files?.length ? (
            <details>
              <summary>{run.recovery_state === "checkpoint"
                ? "查看保存的检查点" : `有 ${execution.recovery_files.length} 个文件可供核验`}</summary>
              {run.recovery_state !== "checkpoint" &&
                <p>这些文件来自未完成的计算。助手可以先检查内容是否完整，再决定哪些步骤需要重算。</p>}
              <ul>
                {execution.recovery_files.map((file) => <li key={file.name}>{file.name}</li>)}
              </ul>
            </details>
          ) : null}
          {executionError && <p role="alert">{executionError} <button onClick={read.retry}>重试</button></p>}
          {!execution && !executionError && (
            <p role="status">正在读取运行记录…</p>
          )}
          {provenance}
          {artifacts.length > 0 && <h4>原始文件与下载</h4>}
          <div className="code-artifact-list">
            {role && artifacts.map((artifact) => (
              <div key={artifact.name}>
                <ResearchElement
                  researchId={run.research_id}
                  reference={{
                    kind: "code",
                    run_id: run.id,
                    artifact_name: artifact.name,
                  }}
                  label={artifact.view?.title ?? artifact.science?.title ?? artifact.name}
                  detail={
                    artifact.view_error
                      ? `${artifact.name.endsWith(".pairing.csv") ? "配对摘要不可用" : artifact.name.endsWith(".science.json") ? "结果说明不可用" : "图形声明未发布"}：${artifact.view_error}`
                      : [role(artifact), (artifact.view || artifact.science) && artifact.name, artifact.size + " 字节"].filter(Boolean).join(" · ")
                  }
                  onOpen={() => onOpenArtifact(artifact.name)}
                />
                <a className="icon-button" href={artifact.url} download={artifact.name}
                  aria-label={`下载原文件 ${artifact.name}`} title={`下载原文件 ${artifact.name}`}>
                  <Icon name="download" size={15} />
                </a>
              </div>
            ))}
          </div>

          <small>执行 ID {run.id}</small>
          {execution && (
            <>
              <CalculationChoices run={execution} />
              <ExecutionRecordPanel key={execution.id} run={execution} />
              <h4>{execution.project ? "项目命令与访问范围" : "原代码"}</h4>
              <RunScripts run={execution} />
              <h4>冻结输入与来源</h4>
              <CalculationInputs run={execution} />
              <details>
                <summary>完整输入、文件身份与来源</summary>
                <pre>
                  {JSON.stringify(
                    {
                      inputs: execution.inputs,
                      input_manifest: execution.input_manifest,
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
              <p>
                退出码：{run.exit_code ?? "尚无"}
                {execution.timeout_seconds != null && `，时限 ${execution.timeout_seconds} 秒`}
              </p>
            </>
          )}
        </>
      )}
    </details>
  );
}

export function RunDirectory({
  runs,
  links,
  onOpen,
  recordsOnly,
}: {
  runs: CodeRunSummary[];
  links?: components["schemas"]["SampleLinks"];
  onOpen: (id: string, name?: string) => void;
  recordsOnly?: boolean;
}) {
  const sources = new Map(links?.runs?.map((item) => [item.run_id, item]));
  return (
    <section className="run-directory" aria-label={recordsOnly ? "运行记录" : "按计算查看成果"}>
      {runs.map((run) => (
        <article key={run.id}>
          <h3>
            <button type="button" onClick={() => onOpen(run.id)}>
              <span>{run.title}</span>
              <small>{calculationState(run)}</small>
              <Icon name="arrow-right" size={15} />
            </button>
          </h3>
          {!recordsOnly && <RunProducts run={run} runs={runs} linked={sources.get(run.id)}
            onOpen={(name) => onOpen(run.id, name)} />}
          <RunRecord run={run} runs={runs} inDirectory
            onOpenArtifact={(name) => onOpen(run.id, name)} />
        </article>
      ))}
    </section>
  );
}

export function CodeRunReading({
  run,
  runs = [run],
  standalone,
  artifactName,
  rowIndices,
  selectionIds,
  memberFocus,
  selectionRequest,
  onOpenArtifact,
  onSaved,
  measurementVersion,
  figureNavigation,
  figureToolbar,
  executionHistory,
  figureFindings,
  emphasizedIds,
  activeReader,
  onInspectExecution,
  onSelectReading,
  linkedSelection,
  onObjects,
  onReference,
}: {
  run: CodeRunSummary;
  runs?: CodeRunSummary[];
  standalone?: boolean;
  linkedSelection?: ObjectSelection;
  onObjects?: (members: ObjectSelection[]) => void;
  onReference?: ShowReference;
  figureNavigation?: ReactNode;
  figureToolbar?: HTMLElement | null;
  executionHistory?: ReactNode;
  figureFindings?: ReactNode;
  emphasizedIds?: readonly string[];
  activeReader?: boolean;
  onInspectExecution?: () => void;
  onSelectReading?: (position: FigureReference) => void;
  artifactName?: string | null;
  rowIndices?: number[] | null;
  selectionIds?: string[] | null;
  memberFocus?: FigureReference["member_focus"];
  selectionRequest?: object;
  onOpenArtifact?: (name: string) => void;
  onSaved?: (artifact?: CodeArtifact) => Promise<void> | void;
  measurementVersion?: string;
}) {
  const artifacts = run.artifacts ?? [];
  const role = outputRoles(run, runs);
  const requested = artifactName
    ? artifacts.find((item) => item.name === artifactName)
    : !onOpenArtifact ? runResult(run) : undefined;
  const figureReading =
    !!requested?.view || !!requested?.media_type.startsWith("image/");
  const chooseFile = !figureReading && artifactName && onOpenArtifact &&
    artifacts.length > (requested ? 1 : 0);
  const tableRole = !chooseFile && requested && isTable(requested) ? role(requested) : undefined;
  const readingExecution = !artifactName && (!requested || isTable(requested));
  const readingMeasurements =
    readingExecution || !!requested?.name.endsWith(".measurement.json");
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
      !readingMeasurements ||
      !run.artifacts?.some((artifact) =>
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
  // A discussion opens its cited result in place. Related readings use
  // their own dialog so closing them restores the original item and filter.
  const otherResults = requested?.science && !onOpenArtifact
    ? artifacts.filter((item) => item.science && item.name !== requested.name)
    : [];
  return (
    <section
      className={
        requested && figureFindings ? "code-reading-with-findings" : undefined
      }
      aria-label="代码执行与原产物"
    >
      {!!otherResults.length && (
        <nav className="scientific-sources" aria-label="同次计算的其他结果">
          <small>同次计算的其他结果</small>
          {otherResults.map((item) => {
            const title = item.science!.title;
            const repeated = artifacts.some((a) => a.name !== item.name && a.science?.title === title);
            return (
              <button type="button" className="text-button" key={item.name}
                onClick={() => setSelected(item)}>
                {title}{repeated && "（" + item.name + "）"}
              </button>
            );
          })}
        </nav>
      )}
      {readingExecution && !requested && (
        <div className="run-choices">
          {!standalone && <h3>{run.title}</h3>}
          <RunProducts run={run} runs={runs}
            onOpen={(name) => onOpenArtifact ? onOpenArtifact(name)
              : setSelected(artifacts.find((file) => file.name === name) ?? null)} />
        </div>
      )}
      {!standalone && requested && isTable(requested) && (
        <h3 className="run-output-title">{run.title}</h3>
      )}
      {chooseFile && (
        <div className="artifact-picker">
          <select
            aria-label="选择本次产物"
            value={requested ? artifactName : ""}
            onChange={(e) => onOpenArtifact(e.target.value)}
          >
            {!requested && <option disabled value="">另选本次运行的文件</option>}
            {artifacts.map((item) => {
              const label = item.science?.title ?? item.view?.title;
              const kind = role(item);
              const duplicate = label && artifacts.some(other =>
                other.name !== item.name && (item.science ? other.science?.title : other.view?.title) === label);
              return <option key={item.name} value={item.name}>
                {label
                  ? (item.name === artifactName ? kind : kind + "　" + label) + (duplicate ? "（" + item.name + "）" : "")
                  : kind + "　" + item.name}
              </option>;
            })}
          </select>
        </div>
      )}
      {measurementError && <p role="alert">{measurementError}</p>}
      {readingMeasurements && !!measurements.length && (
        <div className="code-measurement-list" aria-label="可保存的测量材料">
          {measurements
            .filter(
              (item) => readingExecution || item.artifact_name === requested?.name,
            )
            .map((measurement) => (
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
                  {measurement.usable_count} / {measurement.object_count}{" "}
                  对象可用 · {measurement.missing_count} 缺失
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
                      ? "已固定"
                      : saving === measurement.artifact_name
                        ? "正在保存…"
                        : measurement.material_id
                          ? "重新固定"
                          : "保存到研究"}
                  </button>
                )}
              </article>
            ))}
        </div>
      )}
      {artifactName && !requested && (
        <p role="status">
          原引用的文件 {artifactName} 已无法在本次运行中找到。
        </p>
      )}
      {!artifacts.length && !isCalculationActive(run.status) && !(run.interrupted_at && run.error) && (
        <p>{calculationRecovery(run) ?? (run.recovery_file_count
          ? "未完成的计算留下了文件，可在运行记录中核验。"
          : "这次执行尚无保存产物。")}</p>
      )}
      <div className="code-artifact-viewport">
        {tableRole && tableRole !== "数表" && <small className="run-table-role">{tableRole}</small>}
        {requested?.view ? (
          <NativeCodeView
            key={`${run.id}:${requested.name}`}
            run={run}
            artifact={requested}
            navigation={figureNavigation}
            relatedResults={
              onOpenArtifact &&
              artifacts
                .filter((a) => a.science?.figures?.includes(requested.name))
                .map((item) => (
                  <button
                    key={item.name}
                    type="button"
                    title={item.science?.title}
                    onClick={() => onOpenArtifact(item.name)}
                  >
                    {item.science?.restricted
                      ? "查看结果与诊断"
                      : "查看逐项结果"}
                  </button>
                ))
            }
            figureToolbar={figureToolbar}
            activeReader={activeReader}
            showSelectionHint={activeReader}
            onSelectReading={onSelectReading}
            emphasizedIds={emphasizedIds}
            selectionIds={selectionIds}
            memberFocus={memberFocus}
            selectionRequest={selectionRequest}
            linkedSelection={linkedSelection}
            onObjects={onObjects}
            onReference={onReference}
            onSaved={async (artifact) => {
              await onSaved?.(artifact);
              return () => onOpenArtifact?.(artifact.name);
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
              onSelectReading={onSelectReading}
              onOpenArtifact={onOpenArtifact}
              onReference={onReference}
              researchId={run.research_id}
              runId={run.id}
              rowIndices={rowIndices}
              onChartSaved={async (artifact) => {
                await onSaved?.(artifact);
                return () => onOpenArtifact?.(artifact.name);
              }}
            />
          )
        )}
      </div>
      {requested && figureFindings}
      {(!readingExecution || run.interrupted_at) && run.error && <p role="alert">{run.error}</p>}
      {(readingExecution || standalone) && (
        <RunRecord
          run={run}
          runs={runs}
          executionHistory={executionHistory}
          onInspectExecution={onInspectExecution}
          onOpenArtifact={(name) => {
            if (onOpenArtifact) onOpenArtifact(name);
            else setSelected(artifacts.find((file) => file.name === name) ?? null);
          }}
        />
      )}
      {selected && (
        <Modal
          title={selected.science?.title ?? selected.name}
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
                await onSaved?.(artifact);
                return () => {
                  setSelected(null);
                  onOpenArtifact?.(artifact.name);
                };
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
                await onSaved?.(artifact);
                return () => {
                  setSelected(null);
                  onOpenArtifact?.(artifact.name);
                };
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
  expectedDigest,
  overview,
  standalone,
  onSelectReading,
  onOpen,
  onSaved,
  onArtifactSaved,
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
  onReference?: ShowReference;
  active?: boolean;
  runs: CodeRunSummary[];
  busy: boolean;
  error: string;
  refresh: () => void;
  emptyAction?: ReactNode;
  overview?: ReactNode;
  /** An independent result has its own heading and no analysis-level run directory. */
  standalone?: boolean;
  expectedDigest?: string;
  reading?: {
    run_id: string;
    artifact_name?: string | null;
    row_indices?: number[] | null;
    selection_ids?: string[] | null;
    member_focus?: FigureReference["member_focus"];
  } | null;
  onOpen: (runId: string, artifactName: string | null) => void;
  onArtifactSaved?: (runId: string, artifact: CodeArtifact) => void;
  onSelectReading?: (position: FigureReference) => void;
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
  const { run, artifactName, artifact } = runReading(runs, reading, !!overview);
  const figures = figureChoices(runs, run, artifact);
  const changed = !!(
    expectedDigest &&
    artifact &&
    artifact.sha256 !== expectedDigest
  );
  const unavailable = changed || (!!artifactName && !artifact);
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
    if (active && run && !unavailable && (!reading || (!reading.artifact_name && artifactName)))
      onOpen(run.id, artifactName ?? null);
  }, [active, run?.id, artifactName, unavailable, reading]);
  useLayoutEffect(() => {
    if (!active || (artifact?.view && !unavailable)) return;
    onReference?.(
      run && !unavailable
        ? {
            kind: "code",
            run_id: run.id,
            artifact_name: artifactName ?? null,
            row_indices: reading?.row_indices,
            selection_ids: reading?.selection_ids,
            member_focus: reading?.member_focus,
          }
        : null,
    );
  }, [
    active,
    run?.id,
    artifactName,
    unavailable,
    !!artifact?.view,
    JSON.stringify(reading),
  ]);
  const hasRevisions = figures.some((item) => item.revision);
  const olderVersion = hasRevisions && (
    <span className="code-figure-version" role="status">当前为旧版</span>
  );
  const figureLabel = (index: number) => {
    const { revision } = figures[index];
    if (figures.length === 1) return revision ? "查看新版" : "返回图表";
    return `图 ${index + 1}${revision ? " · 新版" : ""}`;
  };
  const figureNavigation =
    (figures.length > 1 || (figures.length === 1 && figureIndex < 0)) &&
    (figures.length <= 4 ? (
      <nav className="code-figure-index" aria-label="研究图形">
        {olderVersion}
        {figures.map(({ id, artifact, revision }, index) => (
          <button
            key={id}
            type="button"
            aria-current={index === figureIndex ? "page" : undefined}
            disabled={index === figureIndex}
            aria-label={`${figureLabel(index)} ${figureTitle(artifact)}`}
            data-revision={revision || undefined}
            title={figureTitle(artifact)}
            onClick={() => openFigure(index)}
          >
            <strong>{figureLabel(index)}</strong>
            {figures.length > 1 && <span>{figureTitle(artifact)}</span>}
          </button>
        ))}
      </nav>
    ) : (
      <nav className="code-figure-navigation" aria-label="研究图形">
        {olderVersion}
        <div className="code-figure-picker">
          <span aria-hidden="true">
            {figureIndex < 0
              ? "选择图表"
              : `${figureIndex + 1} / ${figures.length}`}
          </span>
          <Icon name="chevron-down" size={12} />
          <select
            aria-label="选择研究图形"
            value={figureIndex}
            onChange={(event) => openFigure(Number(event.target.value))}
          >
            {figureIndex < 0 && (
              <option value={-1} disabled>
                {hasRevisions && "旧版 "}{artifact?.view?.title ?? "正在查看原产物"}
              </option>
            )}
            {figures.map(({ id, artifact }, index) => (
              <option key={id} value={index}>
                {figureLabel(index)} {figureTitle(artifact)}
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
    ));
  return (
    <section className="code-runs-panel" aria-label="图表与数表">
      {runs
        .filter((item) => isCalculationActive(item.status))
        .map((item) => (
          <div className="code-running-status" key={item.id}>
            <span role="status">
              <strong>{item.title}</strong>
              <span>{calculationProgress(item)}</span>
              {item.progress?.program?.total != null &&
                item.progress.program.completed != null && (
                  <progress
                    aria-label={item.title}
                    value={item.progress.program.completed}
                    max={item.progress.program.total}
                  />
                )}
            </span>
            <StopCalculation
              research={research}
              id={item.id}
              refresh={refresh}
            />
            <CalculationPreview run={item} />
          </div>
        ))}
      {error && <p role="alert">{error}</p>}
      {busy && !runs.length && <p role="status">正在读取研究产物…</p>}
      {!reading && (overview || runs.length > 1) ? (
        overview || <RunDirectory runs={runs} onOpen={(id, name) => onOpen(id, name ?? null)} />
      ) : changed ? (
        <div role="alert" className="analysis-start">
          <p>
            当前文件「{artifactName}
            」与上次阅读的版本不一致。请刷新核对，或返回上一页。
          </p>
          <button className="text-button" disabled={busy} onClick={refresh}>
            刷新产物
          </button>
        </div>
      ) : run && (active || openedResearch === research) ? (
        <CodeRunReading
          key={run.id}
          run={run}
          standalone={standalone}
          executionHistory={
            <div className="code-execution-history">
              {runs.length > 1 && <label>
                代码执行记录
                <select
                  aria-label="代码执行记录"
                  value={run.id}
                  onChange={(event) => onOpen(event.target.value, null)}
                >
                  {runs.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.title}（{calculationState(item)}）
                    </option>
                  ))}
                </select>
              </label>}
              <button disabled={busy} onClick={refresh}>
                刷新产物
              </button>
              {discussionRecords}
            </div>
          }
          onSaved={(artifact) => {
            if (artifact) onArtifactSaved?.(run.id, artifact);
            return onSaved?.();
          }}
          measurementVersion={measurementVersion}
          figureNavigation={figureNavigation}
          emphasizedIds={emphasizedIds}
          figureFindings={figureFindings}
          activeReader={active}
          onSelectReading={active ? onSelectReading : undefined}
          figureToolbar={figureToolbar}
          runs={runs}
          artifactName={artifactName}
          rowIndices={reading?.row_indices}
          selectionIds={reading?.selection_ids}
          memberFocus={reading?.member_focus}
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
                <p>
                  可在研究助手中说明想核对的分组和读数，例如「按语系列出各组有效语言数，并保留原始记录」。
                </p>
                {emptyAction}
              </>
            )}
            <button className="text-button" onClick={refresh}>
              刷新产物
            </button>
          </div>
        )
      )}
    </section>
  );
}
