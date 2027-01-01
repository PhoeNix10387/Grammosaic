import { useId, useState } from "react";
import { runStatus } from "../features/code/runStatus";
import { roles } from "../features/research-history/inquiryLayout";
import { codeLocator, codePart } from "../features/evidence/codeLocator";
import { sampleTitle } from "../features/samples/sampleReadings";
import { ReadFeedback } from "../shared/ReadFeedback";
import { request } from "../shared/api/client";
import type { components } from "../shared/api/generated";
import { sourceNumber } from "../shared/materials";
import { useObjectRead } from "../shared/useObjectRead";
import type { TableActions } from "./TableBrowser";
import { describeSample, type SavedSample } from "./tableInputs";
import "./table-uses.css";

type S = components["schemas"];
type Links = S["SampleLinks"];
type Input = S["SampleInput"];
type Run = S["SampleRun"];
type Browse = TableActions["browse"];
type Props = {
  sample: SavedSample;
  samples?: SavedSample[];
  actions: TableActions;
};

// One lazy read per directory revision, shared by expanded rows. No study data
// survives after the directory is discarded. A failed read can be retried.
const directories = new WeakMap<
  SavedSample[],
  { revision: string; result: Promise<Links> }
>();

function uses(
  research: string,
  revision: string,
  tables: SavedSample[] | undefined,
  signal: AbortSignal,
) {
  const path = `/researches/${research}/materials/uses`;
  if (!tables) return request<Links>(path, { signal });
  const current = directories.get(tables);
  if (current?.revision === revision) return current.result;
  // Closing this row must not cancel another row's request.
  const result = request<Links>(path).catch((error) => {
    if (directories.get(tables)?.result === result) directories.delete(tables);
    throw error;
  });
  directories.set(tables, { revision, result });
  return result;
}

export function useSampleLinks(
  research: string,
  refresh: string,
  enabled: boolean,
  samples?: SavedSample[],
) {
  const revision = JSON.stringify([research, refresh]);
  return useObjectRead(
    revision,
    (signal) => uses(research, revision, samples, signal),
    undefined,
    { enabled, reuseCompleted: true },
  );
}

const exact = "/exact_glottocode";
const inputLabel = {
  original: "原表",
  exact: "仅精确匹配",
  artifact: "经中间表",
  value: "引用样本",
  pairing: "配对试算",
  eligible: "符合条件的预测对象",
  prediction: "共同样本的预测对象",
  phylogeny: "系统发育树",
  audit: "核查选区",
  cell: "交叉表选格",
  other: "关联输入",
};
function scope(input: Input): keyof typeof inputLabel {
  if (input.source) return "artifact";
  if (input.kind === "value") return "value";
  if (input.kind === "pairing_scenario") return "pairing";
  if (input.kind === "prediction_frame")
    return input.population === "eligible" ? "eligible" : "prediction";
  if (input.kind === "phylogeny") return "phylogeny";
  if (input.kind !== "common_sample") return "other";
  if (input.sample_reading?.audit) return "audit";
  if (input.sample_reading?.cell) return "cell";
  if (input.sample_ref.endsWith(exact)) return "exact";
  return "original";
}

export function sampleInputLabel(input: Input) {
  const route = scope(input);
  const exactSubset = input.sample_ref.endsWith(exact) && route !== "exact";
  return inputLabel[route] + (exactSubset ? "（仅精确匹配）" : "");
}

export function runOutput(runId: string, name: string) {
  return { kind: "run" as const, id: runId, ...(name === "stdout" ? {} : { artifact: name }) };
}

function weight(sample: SavedSample | undefined, mode: Input["weighting"]) {
  if (mode === "equal_language_within_group") return "组内语言条目等权";
  if (mode === "equal_language") return "按语言条目等权";
  if (mode === "members") return sample?.matching ? "每对等权" : "每条等权";
}

function file(browse: Browse, source: S["AnalysisReading"]) {
  const part = codePart(source);
  return (
    <button
      type="button"
      onClick={() =>
        browse({
          kind: "run",
          id: source.run_id,
          artifact: source.artifact_name,
          ...codeLocator(source),
        })
      }
    >
      {source.artifact_name}{part && "　" + part}
    </button>
  );
}

export function indexSampleInputs(links: Links) {
  const files = new Map<string, { run: Run; item: Input }>();
  for (const run of links.runs ?? []) {
    for (const item of run.inputs) {
      if (!item.source && item.kind !== "value") {
        files.set(JSON.stringify([run.run_id, item.name]), { run, item });
      }
    }
  }
  return (input: Input) =>
    (input.origins ?? []).flatMap(({ run_id, name }) => {
      const source = files.get(JSON.stringify([run_id, name]));
      return source?.item.sample_ref === input.sample_ref ? [source] : [];
    });
}

function sampleButton(browse: Browse, item: Input, sample?: SavedSample) {
  const reading = item.sample_reading;
  const audit = reading?.audit;
  const mode = item.weighting ?? reading?.weighting;
  const selection = reading?.cell || reading?.member_index != null;
  const showReading = audit || reading?.estimate || selection;
  const weightInTitle =
    reading?.estimate || (selection && reading?.weighting === "equal_language");
  const label = [
    showReading ? sampleTitle(reading) : sampleInputLabel(item),
    showReading && item.sample_ref.endsWith(exact) && "仅精确匹配",
    reading?.design && "方案「" + reading.design.use + "」",
    reading?.cell?.join(" × "),
    ...(audit?.codes ?? []).map((c) => {
      const col = sample?.columns.find((v) => v.id === c.column_id);
      const name = col && (sourceNumber(col.measurement_id) ?? col.name);
      return [name, c.codes.join("、")].filter(Boolean).join(" ");
    }),
    !audit && !weightInTitle && weight(sample, mode),
  ]
    .filter(Boolean)
    .join("，");
  return (
    <button
      type="button"
      onClick={() =>
        browse({
          kind: "sample",
          id: item.sample_ref,
          ...(reading
            ? { reading }
            : mode
              ? { reading: { weighting: mode } }
              : {}),
          ...(item.scenario_ref && { scenario: item.scenario_ref }),
        })
      }
    >
      {label}
    </button>
  );
}

export function InputUse({
  item,
  run,
  sample,
  browse,
  originals,
}: {
  item: Input;
  run: Run;
  sample?: SavedSample;
  browse: Browse;
  originals: ReturnType<typeof indexSampleInputs>;
}) {
  const selected = item.selected_rows;
  const source = item.source;
  const sibling = source && source.run_id === run.run_id;
  const origins = originals(item);
  return (
    <div className="table-use-input">
      <span>
        {sibling
          ? "本次中间表"
          : source
            ? "上游产物"
            : item.kind === "value"
              ? "引用"
              : "挂载"}
      </span>
      {source ? file(browse, source) : sampleButton(browse, item, sample)}
      {!sibling && item.kind !== "value" && <span>{item.name}</span>}
      {selected != null && <span>{selected.toLocaleString()} 行</span>}
      {!!item.pointer && <span>选取部分内容</span>}
      {item.outputs?.length ? (
        <>
          <span>注明用于</span>
          {item.outputs.map((output, index) => (
            <span key={index}>
              <button type="button" onClick={() => browse(runOutput(run.run_id, output.name))}>
                {output.name === "stdout" ? "标准输出" : output.name}
              </button>
              {output.selected_rows != null &&
                `取其中 ${output.selected_rows} 行`}
              {output.source_rows_column &&
                "按 " + output.source_rows_column + " 列回查原行"}
              {output.pairing_side &&
                { baseline: "原配对", scenario: "试算配对", both: "两种配对" }[
                  output.pairing_side
                ]}
            </span>
          ))}
        </>
      ) : (
        <span>未注明计算用途</span>
      )}
      {!!origins.length && (
        <details>
          <summary>回查原输入（{origins.length}）</summary>
          {origins.map(({ item: input, run: parent }) => (
            <div className="table-use-line" key={JSON.stringify([parent.run_id, input.name])}>
              <span>{parent.title}　{input.name}</span>
              {sampleButton(browse, input, sample)}
            </div>
          ))}
          <span>这里显示原输入的范围和权重。本次计算可能重新选样或计权，请核对脚本。</span>
        </details>
      )}
    </div>
  );
}

export function RunNotes({ run, browse }: { run: Run; browse: Browse }) {
  return (
    <div className="table-use-line">
      {run.sample_selection && <span>筛选说明　{run.sample_selection}</span>}
      {run.weighting && <span>计权说明　{run.weighting}</span>}
      <button
        type="button"
        onClick={() => browse({ kind: "run", id: run.run_id })}
      >
        核对运行与脚本
      </button>
    </div>
  );
}

function RunUses({
  run,
  sample,
  browse,
  originals,
}: {
  run: Run;
  sample: SavedSample;
  browse: Browse;
  originals: ReturnType<typeof indexSampleInputs>;
}) {
  const declared = run.inputs.filter((item) => item.outputs?.length);
  const labels = new Set(
    declared.map((item) =>
      [
        sampleInputLabel(item),
        item.sample_reading?.estimate
          ? sampleTitle(item.sample_reading)
          : !item.sample_reading?.audit && weight(sample, item.weighting),
      ]
        .filter(Boolean)
        .join("，"),
    ),
  );
  return (
    <details className="table-use-run">
      <summary>
        {run.title}
        <span>
          {labels.size
            ? [...labels].join("、")
            : run.inputs.every((item) => item.kind === "value")
              ? "仅引用"
              : "仅挂载"}
          {run.status !== "succeeded" && "，" + runStatus[run.status]}
        </span>
      </summary>
      {run.inputs.map((item, i) => (
        <InputUse
          key={i}
          item={item}
          run={run}
          sample={sample}
          browse={browse}
          originals={originals}
        />
      ))}
      <RunNotes run={run} browse={browse} />
    </details>
  );
}

export function AnalysisUses({
  analysis,
  browse,
  compact,
  runId,
}: {
  analysis: S["SampleAnalysis"];
  browse: Browse;
  compact?: boolean;
  runId?: string;
}) {
  const id = analysis.analysis_id;
  const questions = new Set(analysis.questions.map((q) => q.question_id)).size;
  return (
    <>
      {!compact && (
        <div className="table-use-line">
          <button
            type="button"
            className="table-use-analysis"
            onClick={() => browse({ kind: "analysis", id })}
          >
            {analysis.title}
          </button>
          {questions > 1 && (
            <span>{questions} 个问题共用这项分析</span>
          )}
        </div>
      )}
      {analysis.questions.map(
        ({ question_id: questionId, text, purpose, role, table }) => (
          <div className="table-use-line" key={JSON.stringify([questionId, role, table])}>
            <button
              type="button"
              onClick={() => browse({ kind: "question", id: questionId })}
            >
              {text}
            </button>
            {role && Object.hasOwn(roles, role) && (
              <span>{roles[role as keyof typeof roles]}</span>
            )}
            <button
              type="button"
              title="查看本题中的分析"
              onClick={() => browse({ kind: "analysis", id, questionId })}
            >
              {purpose}
            </button>
            {table && (
              <span>
                本题指定{file(browse, table)}
                {runId && table.run_id !== runId && "（来自另一次运行）"}
              </span>
            )}
          </div>
        ),
      )}
    </>
  );
}

function Uses({
  links,
  sample,
  samples,
  actions: { browse, locate },
}: Props & { links: Links }) {
  const ref = sample.sample_ref;
  const subset = ref + exact;
  const originals = indexSampleInputs(links);
  const matches = (id: string) => id === ref || id === subset;
  const runs = (links.runs ?? []).flatMap((run) => {
    const inputs = run.inputs.filter((input) => matches(input.sample_ref));
    return inputs.length ? [{ ...run, inputs }] : [];
  });
  const analyses = (links.analyses ?? []).filter(
    (a) =>
      a.attached_refs.some(matches) ||
      runs.some((r) => r.analysis_id === a.analysis_id),
  );
  const known = new Set(analyses.map((a) => a.analysis_id));
  const other = runs.filter((r) => !r.analysis_id || !known.has(r.analysis_id));
  const direct = runs.filter((r) =>
    r.inputs.some((i) => scope(i) === "original" && i.outputs?.length),
  ).length;
  const paths = (links.reuse ?? []).filter(
    (r) => r.from_ref === ref || r.sample_ref === ref,
  );
  const designs = (links.designs ?? []).filter(
    (d) => d.sample_ref === ref || d.joint_ref === ref,
  );
  const citations = (links.citations ?? []).filter((c) =>
    matches(c.sample_ref),
  );
  const lookup = (id: string) => {
    const table = samples?.find((s) => s.sample_ref === id);
    if (!table) return "查看样本";
    const title = table.columns
      .map((c) => sourceNumber(c.measurement_id) ?? c.name)
      .join(" × ");
    return title + "，" + describeSample(table);
  };
  const runUse = (run: Run) => (
    <RunUses key={run.run_id} run={run} sample={sample} browse={browse} originals={originals} />
  );
  return (
    <>
      <div className="table-use-line">
        <button
          type="button"
          onClick={() => browse({ kind: "sample", id: ref })}
        >
          原表，{describeSample(sample)}
        </button>
        {sample.exact_count != null && (
          <button
            type="button"
            onClick={() => browse({ kind: "sample", id: subset })}
          >
            仅精确匹配，{sample.exact_count.toLocaleString()} 对
            {sample.exact_language_count != null &&
              `，${sample.exact_language_count.toLocaleString()} 种语言`}
          </button>
        )}
        {locate && analyses.length > 0 && (
          <button type="button" onClick={() => locate(sample)}>在图中查看</button>
        )}
        {direct > 0 && <strong>{direct} 次计算注明直接使用原表</strong>}
      </div>
      {paths.map((p) => {
        const upstream = p.sample_ref === ref;
        const id = upstream ? p.from_ref : p.sample_ref;
        return (
          <div key={p.sample_ref} className="table-use-line">
            <span>{upstream ? "配对来自" : "沿用本表配对"}</span>
            <button
              type="button"
              onClick={() => browse({ kind: "sample", id })}
            >
              {lookup(id)}
            </button>
            {p.scenario_ref && (
              <button
                type="button"
                onClick={() =>
                  browse({
                    kind: "sample",
                    id: p.from_ref,
                    scenario: p.scenario_ref!,
                  })
                }
              >
                查看改配方案
              </button>
            )}
          </div>
        );
      })}
      {analyses.map((a) => {
        const own = runs.filter((r) => r.analysis_id === a.analysis_id);
        const attached = a.attached_refs.filter(matches);
        return (
          <div className="table-use-group" key={a.analysis_id}>
            <AnalysisUses analysis={a} browse={browse} />
            {attached.length > 0 && (
              <div className="table-use-note">
                分析关联了
                {attached
                  .map((id) => (id === ref ? "原表" : "仅精确匹配"))
                  .join("和")}
                {!own.length && "，没有查到相关运行"}
              </div>
            )}
            {own.map(runUse)}
          </div>
        );
      })}
      {other.map(runUse)}
      {!analyses.length && !runs.length && <p>尚未查到关联的分析或运行。</p>}
      {!!designs.length && (
        <details>
          <summary>样本方案中的用途（{designs.length}）</summary>
          {designs.map((d) => (
            <div
              key={JSON.stringify([d.design_ref, d.use])}
              className="table-use-line"
            >
              <span>
                {d.use}，
                {weight(
                  samples?.find((s) => s.sample_ref === d.sample_ref) ?? sample,
                  d.weighting,
                )}
              </span>
              {d.question_id && (
                <button
                  type="button"
                  onClick={() =>
                    browse({ kind: "question", id: d.question_id! })
                  }
                >
                  查看问题
                  {d.question_version != null &&
                    `（形成时第 ${d.question_version} 版）`}
                </button>
              )}
              {d.sample_ref !== d.joint_ref && (
                <button
                  type="button"
                  onClick={() =>
                    browse({
                      kind: "sample",
                      id: d.sample_ref === ref ? d.joint_ref : d.sample_ref,
                    })
                  }
                >
                  {d.sample_ref === ref ? "共同样本" : "单独使用"}，
                  {lookup(d.sample_ref === ref ? d.joint_ref : d.sample_ref)}
                </button>
              )}
            </div>
          ))}
        </details>
      )}
      {!!citations.length && (
        <details>
          <summary>研究记录中的引用（{citations.length}）</summary>
          {citations.map((c, i) => (
            <div className="table-use-line" key={i}>
              <span>
                {c.title || "研究记录"}，
                {c.role === "target" ? "判断对象" : "判断依据"}
              </span>
              <span>
                {
                  {
                    history: "历史",
                    pending: "待复核",
                    context: "背景",
                    current: "当前",
                    closure: "结项",
                  }[c.status]
                }
              </span>
              <button
                type="button"
                onClick={() =>
                  browse({
                    kind: "sample",
                    id: c.sample_ref,
                    reading: c.target_reading ?? undefined,
                  })
                }
              >
                {sampleTitle(
                  c.target_reading,
                  c.sample_ref === ref ? "原表" : "仅精确匹配",
                )}
              </button>
            </div>
          ))}
        </details>
      )}
    </>
  );
}

export function TableUses(props: Props) {
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const { research, refresh } = props.actions;
  const read = useSampleLinks(research, refresh, expanded, props.samples);
  return (
    <>
      <button
        type="button"
        className="table-uses-toggle"
        aria-expanded={expanded}
        aria-controls={id}
        onClick={() => setExpanded(!expanded)}
      >
        来源与用途
      </button>
      <section
        id={id}
        hidden={!expanded}
        className="table-uses"
        aria-label="这张表的来源与用途"
      >
        {expanded && (
          <>
            <ReadFeedback label="样本用途" {...read} />
            {read.value && <Uses {...props} links={read.value} />}
          </>
        )}
      </section>
    </>
  );
}
