import { TraceButton } from "../features/evidence/EvidenceReader";
import { AdoptionDetails } from "../features/measurements/AdoptionDetails";
import { runStatus } from "../features/code/runStatus";
import type { components } from "../shared/api/generated";
import { sourceNumber } from "../shared/materials";
import { ReadFeedback } from "../shared/ReadFeedback";
import { useObjectRead } from "../shared/useObjectRead";
import type { TableActions } from "./TableBrowser";
import { describeSample, loadTables, type SavedSample } from "./tableInputs";
import {
  AnalysisUses,
  InputUse,
  RunNotes,
  indexSampleInputs,
  runOutput,
  useSampleLinks,
} from "./TableUses";
import "./analysis-inputs.css";

type S = components["schemas"];
type Run = S["SampleRun"];
type Props = {
  research: string;
  actions: TableActions;
  analysisId?: string;
  questionId?: string;
  runId?: string;
  links?: S["SampleLinks"];
  showQuestions?: boolean;
};

function Original({
  sample,
  reference,
  actions,
}: {
  sample?: SavedSample;
  reference: string;
  actions: TableActions;
}) {
  const root = reference.split("/")[0];
  const title = sample?.columns
    .map((c) => sourceNumber(c.measurement_id) ?? c.name)
    .join(" × ");
  return (
    <div className="table-use-line">
      <button
        type="button"
        className="analysis-input-title"
        onClick={() => actions.browse({ kind: "sample", id: root })}
      >
        原表{title && " " + title}
      </button>
      {sample && <span>{describeSample(sample)}</span>}
      {sample?.matching && (
        <button type="button" onClick={() => actions.open(sample, true)}>
          核对配对
        </button>
      )}
      {reference !== root && (
        <button
          type="button"
          onClick={() => actions.browse({ kind: "sample", id: reference })}
        >
          仅精确匹配
          {sample?.exact_count != null &&
            " " + sample.exact_count.toLocaleString() + " 对"}
        </button>
      )}
      {sample?.counterfactual && <span>另作试算</span>}
    </div>
  );
}

function RunInputs({
  run,
  actions,
  samples,
  open,
  designated,
  originals,
}: {
  run: Run;
  actions: TableActions;
  samples: Map<string, SavedSample>;
  open: boolean;
  designated?: boolean;
  originals: ReturnType<typeof indexSampleInputs>;
}) {
  const groups = new Map<string, S["SampleInput"][]>();
  const outputs = new Set<string>();
  for (const input of run.inputs) {
    const rows = groups.get(input.sample_ref) ?? [];
    rows.push(input);
    groups.set(input.sample_ref, rows);
    for (const output of input.outputs ?? []) outputs.add(output.name);
  }
  const mounts = [...(run.materials ?? []), ...(run.originals ?? [])];
  for (const mount of mounts)
    for (const output of mount.outputs ?? []) outputs.add(output.name);
  const message = outputs.size
    ? `注明用于 ${outputs.size} 项输出`
    : !mounts.length &&
        run.inputs.length &&
        run.inputs.every((item) => item.kind === "value")
      ? "仅引用"
      : "仅挂载，未注明计算用途";
  return (
    <details open={open} className="analysis-input-run">
      <summary>
        {run.title}
        <span>
          {message}
          {run.status !== "succeeded" && " " + runStatus[run.status]}
        </span>
        {designated && <strong>本题指定运行</strong>}
      </summary>
      {[...groups].map(([reference, inputs]) => {
        const sample = samples.get(reference.split("/")[0]);
        return (
          <div className="analysis-input-table" key={reference}>
            <Original sample={sample} reference={reference} actions={actions} />
            {inputs.map((item, i) => (
              <InputUse
                key={i}
                item={item}
                sample={sample}
                run={run}
                browse={actions.browse}
                originals={originals}
              />
            ))}
          </div>
        );
      })}
      {mounts.map((mount) => {
        const { title, name, source, outputs } = mount;
        const identity = "target" in mount ? mount.target : mount.adoption;
        return (
          <div
            className="analysis-input-table"
            key={JSON.stringify([name, source, identity])}
          >
            <div className="table-use-line">
              {"target" in mount ? (
                <TraceButton
                  research={actions.research}
                  target={mount.target}
                  label={
                    (mount.target.kind === "knowledge"
                      ? "编码表　"
                      : "上传原件　") + title
                  }
                />
              ) : (
                <strong>{title}</strong>
              )}
              {source ? (
                <button
                  type="button"
                  onClick={() =>
                    actions.browse({
                      kind: "run",
                      id: source.run_id,
                      artifact: source.artifact_name,
                    })
                  }
                >
                  经中间表 {source.artifact_name}
                </button>
              ) : (
                name !== title && <span>{name}</span>
              )}
              {outputs?.length ? (
                outputs.map((output) => (
                  <button
                    type="button"
                    key={output.name}
                    onClick={() =>
                      actions.browse(runOutput(run.run_id, output.name))
                    }
                  >
                    注明用于{" "}
                    {output.name === "stdout" ? "标准输出" : output.name}
                  </button>
                ))
              ) : (
                <span>仅挂载，未注明计算用途</span>
              )}
            </div>
            {"adoption" in mount && (
              <AdoptionDetails
                research={actions.research}
                items={[{ adoption: mount.adoption }]}
                label="查看当时的判读与范围"
              />
            )}
          </div>
        );
      })}
      <RunNotes run={run} browse={actions.browse} />
    </details>
  );
}

function Inputs({
  actions,
  analysisId,
  questionId,
  runId,
  links,
  tables,
  showQuestions = true,
}: Props & {
  links: S["SampleLinks"];
  tables: SavedSample[];
}) {
  const samples = new Map(tables.map((s) => [s.sample_ref, s]));
  const originals = indexSampleInputs(links);
  // Never fall back from a missing run to its analysis's other calculations.
  const runs = (links.runs ?? []).filter(
    (run) =>
      (!runId || run.run_id === runId) &&
      (!analysisId || run.analysis_id === analysisId),
  );
  const owner = runId ? runs[0]?.analysis_id : analysisId;
  const analysis = links.analyses?.find((a) => a.analysis_id === owner);
  const selected = analysis?.questions.filter((q) => q.question_id === questionId) ?? [];
  const questionCount = new Set(analysis?.questions.map((q) => q.question_id)).size;
  const represented = new Set(
    runs.flatMap((run) => run.inputs.map((input) => input.sample_ref)),
  );
  const unused = runId
    ? []
    : (analysis?.attached_refs.filter((ref) => !represented.has(ref)) ?? []);
  if (!runs.length && !unused.length)
    return (
      <p>
        {runId
          ? "本次运行没有可回查的样本输入。"
          : "这项分析还没有可回查的样本。"}
      </p>
    );

  return (
    <>
      {showQuestions && analysis &&
        (selected.length ? (
          <AnalysisUses
            compact
            analysis={{ ...analysis, questions: selected }}
            browse={actions.browse}
            runId={runId}
          />
        ) : questionId ? (
          <p>当前问题没有注明这项分析的用途。</p>
        ) : (
          analysis.questions.length > 0 && (
            <details className="analysis-input-questions">
              <summary>
                {questionCount === 1
                  ? "查看问题中的用途"
                  : questionCount + " 个问题共用这项分析"}
              </summary>
              <AnalysisUses
                compact
                analysis={analysis}
                browse={actions.browse}
                runId={runId}
              />
            </details>
          )
        ))}
      {runs.map((run) => {
        const designated = selected.some((q) => q.table?.run_id === run.run_id);
        return (
          <RunInputs
            key={run.run_id}
            run={run}
            actions={actions}
            samples={samples}
            originals={originals}
            open={runs.length === 1 || designated}
            designated={runs.length > 1 && designated}
          />
        );
      })}
      {unused.length > 0 && (
        <div className="analysis-input-attached">
          <span>分析关联了以下样本，未查到相关运行</span>
          {unused.map((ref) => (
            <Original
              sample={samples.get(ref.split("/")[0])}
              reference={ref}
              actions={actions}
              key={ref}
            />
          ))}
        </div>
      )}
    </>
  );
}

function ReadInputs(props: Props) {
  const { research, actions } = props;
  const links = useSampleLinks(research, actions.refresh, !props.links);
  const data = props.links ?? links.value;
  const directory = useObjectRead(
    JSON.stringify([research, actions.refresh]),
    (signal) => loadTables(research, signal),
  );
  return (
    <>
      {!props.links && <ReadFeedback label="样本用途" {...links} />}
      <ReadFeedback label="原表目录" {...directory} />
      {data && !directory.pending && (
        <Inputs
          {...props}
          links={data}
          tables={directory.value?.samples ?? []}
        />
      )}
    </>
  );
}

export function AnalysisInputs(props: Props) {
  const { actions, analysisId, runId } = props;
  if (!analysisId && !runId) return null;
  return (
    <section
      className="analysis-inputs"
      data-desk-reader={JSON.stringify([analysisId, runId, props.questionId])}
      aria-label={runId ? "本次运行的样本与去向" : "分析所用的样本与去向"}
    >
      {actions.inputs
        ? <Inputs {...props} {...actions.inputs} />
        : <ReadInputs {...props} />}
    </section>
  );
}
