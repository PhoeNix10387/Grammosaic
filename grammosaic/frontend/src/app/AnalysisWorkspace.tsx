import type { ShowReference } from "../shared/ResearchElement";
import { type ComponentProps, type ReactNode, useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { ResearchResults } from "../features/analysis/ResearchResults";
import { RunDirectory } from "../features/code/CodeRunsPanel";
import { ProjectSoftware } from "../features/code/ProjectSoftware";
import { RunScripts } from "../features/code/RunScripts";
import { calculationState } from "../features/code/runStatus";
import {
  CalculationChoices,
  CalculationInputs,
} from "../features/code/CalculationReading";
import type {
  ResearchAnalysis,
} from "../shared/api/workspace";
import type { Study } from "../shared/study";
import type { ReadingPosition } from "../features/sources/evidenceNavigation";
import { Icon } from "../shared/Icon";
import { ReadFeedback } from "../shared/ReadFeedback";
import { codeApi, type CodeRunSummary } from "../shared/api/code";
import { useObjectRead } from "../shared/useObjectRead";
import { AnalysisInputs } from "./AnalysisInputs";
import type { TableActions } from "./TableBrowser";
import { useSampleLinks } from "./TableUses";

type Results = ComponentProps<typeof ResearchResults>;

function AnalysisOverview({
  analysis, runs, active, tableActions, purposes, onOpenCode, readingTitle, titleInBar,
}: Pick<ComponentProps<typeof AnalysisWorkspace>,
  "analysis" | "active" | "tableActions" | "purposes" | "onOpenCode" | "readingTitle"
> & { runs: CodeRunSummary[]; titleInBar: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const read = useSampleLinks(
    tableActions?.research ?? "",
    tableActions?.refresh ?? "",
    !!tableActions && !tableActions.inputs && active,
  );
  const links = tableActions?.inputs?.links ?? read.value;
  return (
    <div className="analysis-inventory">
      <h2 className={titleInBar ? "sr-only" : undefined}>{readingTitle || analysis.title}</h2>
      {purposes}
      {tableActions && (
        <details className="analysis-materials"
          onToggle={(event) => setExpanded(event.currentTarget.open)}>
          <summary>材料、样本与来源</summary>
          {expanded && !links && <ReadFeedback label="样本用途" {...read} />}
          {expanded && links && (
            <AnalysisInputs research={tableActions.research} actions={tableActions}
              analysisId={analysis.id} links={links} showQuestions={!purposes} />
          )}
        </details>
      )}
      {!!runs.length && (
        <RunDirectory runs={runs} links={links} onOpen={onOpenCode} />
      )}
      {!analysis.code_run_ids.length && !analysis.visualization_ids.length && (
        <p>这项分析还没有计算记录或图表。</p>
      )}
    </div>
  );
}

function RunMethod({ run, active, initial }: { run: CodeRunSummary; active: boolean; initial: boolean }) {
  const [expanded, setExpanded] = useState(initial);
  const { value, error, retry } = useObjectRead(
    expanded && active ? JSON.stringify([run.research_id, run.id]) : null,
    (signal) => codeApi.read(run.research_id, run.id, signal),
    run.status,
  );
  return (
    <details
      className="analysis-run-method"
      open={expanded}
      onToggle={(event) => setExpanded(event.currentTarget.open)}
    >
      <summary>
        {run.title} <small>{calculationState(run)}</small>
      </summary>
      {expanded &&
        (error ? (
          <p role="alert">
            {error} <button onClick={retry}>重试</button>
          </p>
        ) : value ? (
          <>
            {value.science_choices ? (
              <CalculationChoices run={value} />
            ) : (
              <p>这次计算没有单独保存方法说明。可核对下方的输入和{value.project ? "项目命令" : "脚本"}。</p>
            )}
            {!!value.resolved_files?.length && (
              <details>
                <summary>使用的材料与样本</summary>
                <CalculationInputs run={value} />
              </details>
            )}
            <details>
              <summary>{value.project ? "查看项目命令与访问范围" : "查看实际执行的脚本"}</summary>
              <RunScripts run={value} />
            </details>
            {value.project && <ProjectSoftware run={value} />}
          </>
        ) : (
          <p role="status">正在读取本次计算…</p>
        ))}
    </details>
  );
}

export function AnalysisWorkspace({
  analysis,
  readingTitle,
  study,
  active,
  results,
  requestedPosition,
  onOpenCode,
  onOpenChoices,
  onReference,
  tableActions,
  purposes,
}: {
  analysis: ResearchAnalysis;
  readingTitle?: string;
  onReference?: ShowReference;
  study: Study;
  active: boolean;
  results: Omit<
    Results,
    "question" | "analysisId" | "visualizationIds" | "active"
  >;
  requestedPosition?: ReadingPosition;
  onOpenCode: (id: string, artifact?: string | null) => void;
  onOpenChoices?: () => void;
  tableActions?: TableActions;
  purposes?: ReactNode;
}) {
  const runs = results.runs.filter((r) => analysis.code_run_ids.includes(r.id));
  const section = study.context.analysis_section ?? "results";
  const currentRun = results.reading?.run_id ?? (runs.length === 1 ? runs[0].id : undefined);
  useEffect(() => {
    if (active && section !== "results") onReference?.(null);
  }, [active, section]);
  const noRuns = analysis.code_run_ids.length ? (
    <ReadFeedback label="计算记录" pending={results.busy} retry={results.refresh}
      error={results.error || (!results.busy ? "暂时无法取得这项分析的记录。" : undefined)} />
  ) : (
    <div className="analysis-start">
      <h3>还没有计算记录</h3>
      <p>可在研究助手中说明希望比较哪些材料、如何选取样本。</p>
    </div>
  );
  const detailActions = (
    <nav className="analysis-detail-actions" aria-label="分析详情">
      {tableActions && (results.reading || results.domainPosition) && (
        <button
          className="analysis-detail-link"
          aria-label="完整分析"
          title="完整分析"
          onClick={() => tableActions.browse({ kind: "analysis", id: analysis.id })}
        >
          <Icon name="overview" />
          <span>完整分析</span>
        </button>
      )}
      {section !== "results" && (
        <button
          onClick={() => study.updateContext({ analysis_section: "results" })}
        >
          <Icon name="arrow-left" />
          主要发现
        </button>
      )}
      {section === "method" && onOpenChoices && (
        <button
          className="icon-button"
          title="研究目标、指导与建议"
          aria-label="研究目标、指导与建议"
          onClick={onOpenChoices}
        >
          <Icon name="chat" />
        </button>
      )}
      {(
        [
          ["method", "查看方法", "book"],
          ["execution", "运行记录", "history"],
        ] as const
      ).map(([id, label, icon]) => id === "execution" && !analysis.code_run_ids.length ? null : (
        <button
          key={id}
          className="analysis-detail-link"
          aria-label={label}
          title={label}
          aria-pressed={section === id}
          disabled={section === id}
          onClick={() =>
            study.updateContext({
              center: "analysis",
              analysis_section: id,
            })
          }
        >
          <Icon name={icon} />
          <span>{label}</span>
        </button>
      ))}
    </nav>
  );
  return (
    <section
      className="workspace-page analysis-workspace"
      hidden={!active}
      role="tabpanel"
      id={`workspace-panel-${analysis.id}`}
      aria-labelledby={`workspace-tab-${analysis.id}`}
    >
      {section !== "results" && active && (results.toolbarHome
        ? createPortal(detailActions, results.toolbarHome)
        : <header className="analysis-local-navigation">{detailActions}</header>
      )}
      <div className="analysis-section" hidden={section !== "method"}>
        <div className="analysis-code-method">
          <h2 className={results.toolbarHome ? "sr-only" : undefined}>{readingTitle || analysis.title}</h2>
          {analysis.question && analysis.question !== analysis.title && (
            <p>{analysis.question}</p>
          )}
          {runs.map((run) => (
            <RunMethod
              key={run.id + ":" + currentRun}
              initial={currentRun === run.id}
              run={run}
              active={active && section === "method"}
            />
          ))}
          {!runs.length && noRuns}
        </div>
      </div>
      <div className="analysis-section" hidden={section !== "execution"}>
        <div className="analysis-executions">
          {!!runs.length && <RunDirectory runs={runs} onOpen={onOpenCode} recordsOnly />}
          {!runs.length && noRuns}
        </div>
      </div>
      <div className="analysis-section" hidden={section !== "results"}>
        <ResearchResults
          {...results}
          actions={section === "results" ? detailActions : undefined}
          onReference={onReference}
          requestedReading={requestedPosition}
          active={active && section === "results"}
          runs={runs}
          analysisId={analysis.id}
          overview={
            <AnalysisOverview analysis={analysis} runs={runs}
              active={active && section === "results"}
              onOpenCode={onOpenCode} tableActions={tableActions}
              purposes={purposes} readingTitle={readingTitle} titleInBar={!!results.toolbarHome} />
          }
          visualizationIds={analysis.visualization_ids}
          title={readingTitle || analysis.title}
          titleInTab
          question={analysis.question || readingTitle || analysis.title}
        />
      </div>
    </section>
  );
}
