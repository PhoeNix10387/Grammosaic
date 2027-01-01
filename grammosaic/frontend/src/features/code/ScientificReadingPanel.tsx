import { CheckGain, SourceCheck } from "./SourceCheck";
import { useEffect, useRef, useState } from "react";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import {
  codeApi,
  type CodeArtifact,
  type ResultSource,
  type ScientificReading,
} from "../../shared/api/code";
import {
  rangeScale,
  predictionAxis,
  PredictionComparison,
  ResultNumbers,
  ScientificDetail,
} from "./ScientificDetail";
import { TraceButton } from "../evidence/EvidenceReader";
import { CodeArtifactPreview } from "./CodeArtifactPreview";
import { CsvSessionNotice } from "./CsvSessionNotice";
import { CsvSourceDownload } from "./CsvSourceDownload";
import { SamplingResultView } from "./SamplingResultView";
import { AuxiliaryEvidence } from "./AuxiliaryEvidence";
import { CompletionEvidence, canShowCompletionEvidence } from "./CompletionEvidence";
import "./scientific-reading.css";
import {
  CompletionComparison,
  isCompletionComparison,
} from "./CompletionComparison";

type Item = ScientificReading["items"][number];

function matchesResult(item: Item, query: string) {
  const text = query.trim().toLowerCase();
  if (!text || [item.label, item.key, item.contrast].some((v) => v?.toLowerCase().includes(text)))
    return true;
  const { point, numerator, denominator } = item.values;
  if (numerator != null && denominator != null && text.replace(/\s/g, "") === numerator + "/" + denominator)
    return true;
  if (point == null || (item.point_status && item.point_status !== "reported")) return false;
  if (String(point) === text) return true;
  // Match a rounded percentage only for explicitly fractional quantities.
  const percent = text.match(/^-?\d+(?:\.(\d{1,8}))?[%％]$/);
  return !!percent && typeof point === "number" && (item.unit === "比例" || item.unit === "proportion") &&
    (100 * point).toFixed(percent[1]?.length ?? 0) === text.slice(0, -1);
}
type Reference = (reference: ResearchObjectReference | null) => void;
const roles: Record<string, string> = {
  original: "原始结果",
  members: "参与记录",
  eligible: "符合条件的记录",
  denominator: "完整分母",
  numerator: "计入分子的记录",
  contributions: "各项贡献",
  calculation: "程序记录的计算明细",
  predictions: "逐项预测",
  diagnostic: "核查依据",
  score: "预测评分",
  draws: "抽样结果",
  fixed_reference: "固定参照组的原记录",
  inclusion: "成员入样机会",
  calibration: "预测与实测的对照",
  training: "留出与训练范围",
  scenario: "样本与来源",
  excluded: "未进入检验的记录",
  holdouts: "遮盖检验",
  imputations: "补全情景",
  design: "计算设计",
  fit: "拟合结果",
  prior: "此前的结果",
  figure: "对应图形",
};

function samplingSource(item: Item, run: string, siblings?: CodeArtifact[]) {
  if (item.kind !== "resampling" || !siblings) return;
  const source = (role: string) => item.relations.find(r => r.role === role && r.run_id === run);
  const file = (link?: ResultSource) => {
    if (link && !link.row_indices)
      return siblings.find(a => a.name === link.artifact_name && a.sha256 === link.sha256);
  };
  const draws = source("draws");
  const artifact = file(draws), members = file(source("members")), design = file(source("design"));
  if (artifact && members && design && artifact.name.endsWith(".draws.csv"))
    return { draws, view: { artifact, members, design, scheme: item.key } };
}

function Original({
  source,
  research,
  onReference,
  close,
}: {
  source: ResultSource;
  research: string;
  onReference?: Reference;
  close: () => void;
}) {
  const { artifact_name: name, run_id: id } = source;
  const csv = name.toLowerCase().endsWith(".csv");
  const [value, setValue] = useState<string>();
  const [error, setError] = useState(false);
  const url = codeApi.fileUrl(research, id, name);
  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    const task = name.toLowerCase().endsWith(".json")
        ? codeApi
            .part(research, id, name, source.pointer ?? "", signal)
            .then((part) => JSON.stringify(part.value, null, 2))
        : undefined;
    task?.then(
      (body) => {
        if (!signal.aborted) setValue(body);
      },
      () => {
        if (!signal.aborted) setError(true);
      },
    );
    return () => controller.abort();
  }, [name, url, id, csv, research, source.pointer]);
  return (
    <>
      <div className="scientific-toolbar">
        <button type="button" className="text-button" autoFocus onClick={close}>
          返回逐项结果
        </button>
        <span className="csv-download-pair">
          <a href={url} download={name}>
            下载 {name}
          </a>
          <CsvSourceDownload file={{url, name}} />
          <CsvSessionNotice research={research} run={id} name={name} />
        </span>
      </div>
      {error ? (
        <p role="alert">未能打开原件。</p>
      ) : csv ? (
        <CodeArtifactPreview
          name={name}
          mediaType="text/csv"
          url={url}
          paged
          sha256={source.sha256}
          researchId={research}
          runId={id}
          locateSelection
          visibleRowIndices={source.row_indices ?? undefined}
          onReference={onReference}
        />
      ) : value !== undefined ? (
        <pre>{value}</pre>
      ) : name.toLowerCase().endsWith(".json") ? (
        <p role="status">正在读取原件…</p>
      ) : (
        <p>可下载原件，使用生成它的软件打开。</p>
      )}
    </>
  );
}

function Detail({
  item,
  title,
  research,
  name,
  run,
  open,
  compare,
  draws,
}: {
  item: Item;
  title: string;
  research: string;
  name: string;
  run: string;
  open: (source: ResultSource) => void;
  compare: () => void;
  draws?: ResultSource;
}) {
  const drawSources = item.kind === "resampling"
    ? item.relations.filter(src => src.role === "draws") : [];
  const related = [item.source, ...item.relations.filter(src => !drawSources.includes(src))];
  const grouped = item.relations.length > 2 || item.kind === "validation";
  const sources = (
      <div className="scientific-sources">
        {related.map((src, i) => (
          <button
            type="button"
            key={i}
            onClick={() => open(src)}
            title={src.artifact_name}
          >
            {src.label ?? roles[src.role] ?? src.role}
            {src.role === "calculation" && item.calculation_count != null &&
              "（" + item.calculation_count + " 条贡献记录）"}
            {src.row_indices &&
              src.row_indices.length > 1 &&
              "（" + src.row_indices.length + " 条）"}
          </button>
        ))}
        <TraceButton
          research={research}
          target={{
            kind: "code",
            id: run,
            artifact_name: name,
            pointer: "/items/" + item.position,
          }}
        />
      </div>
  );
  return (
    <ScientificDetail item={item} title={title} open={open} sources={grouped ? sources : null}>
      {drawSources.map((src, i) => (
        <button type="button" className="text-button" key={i} onClick={() => open(src)} title={src.artifact_name}>
          {src === draws ? "查看抽样轮次与成员" : "查看抽样原表"}
          {drawSources.length > 1 && ` · ${src.label ?? src.artifact_name}`}
          {src.row_indices && src.row_indices.length > 1 && `（${src.row_indices.length} 条）`}
        </button>
      ))}
      {!grouped && sources}
      {canShowCompletionEvidence(item) && (
        <button type="button" className="text-button" onClick={compare}>
          {item.relations.some(r => r.role === "imputations") ? "对照原表与补全" : "查看实测与缺口"}
        </button>
      )}
      {item.kind === "source_check" && (
        <SourceCheck research={research} item={item} open={open} />
      )}
    </ScientificDetail>
  );
}

export function ScientificReadingPanel({
  researchId,
  runId,
  artifact,
  siblings,
  onReference,
  onOpenArtifact,
}: {
  onOpenArtifact?: (name: string) => void;
  researchId: string;
  runId: string;
  artifact: CodeArtifact;
  siblings?: CodeArtifact[];
  onReference?: Reference;
}) {
  const [record, setRecord] = useState<ScientificReading>();
  const [error, setError] = useState(false);
  const [withIntervals, setWithIntervals] = useState(false);
  const [chosen, setChosen] = useState<string>();
  const [opened, setOpened] = useState<ResultSource | "completion">();
  const [query, setQuery] = useState("");
  const trigger = useRef<HTMLElement | null>(null);
  const inspect = (source: ResultSource | "completion") => {
    trigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setOpened(source);
  };
  useEffect(() => {
    const c = new AbortController();
    codeApi.results(researchId, runId, artifact.name, c.signal).then(
      (value) => {
        if (!c.signal.aborted) setRecord(value);
      },
      () => {
        if (!c.signal.aborted) setError(true);
      },
    );
    return () => c.abort();
  }, [researchId, runId, artifact.name]);
  if (error)
    return (
      <p role="alert">
        无法核对这份结果的来源。
        <a href={artifact.url} download>
          下载原始说明
        </a>
      </p>
    );
  if (!record) return <p role="status">正在核对逐项结果…</p>;
  const filtered = record.items.filter((item) => matchesResult(item, query));
  const item = filtered.find((row) => row.key === chosen) ?? filtered[0];
  const sampling = item && samplingSource(item, runId, siblings);
  function closeOriginal() {
    setOpened(undefined);
    requestAnimationFrame(() => trigger.current?.focus());
    onReference?.({ kind: "code", run_id: runId, artifact_name: artifact.name });
  }
  function originalReading() {
    if (!opened) return null;
    if (opened === "completion") {
      return item && <CompletionEvidence researchId={researchId} item={item}
        close={closeOriginal} onReference={onReference} />;
    }
    if (item?.kind === "auxiliary_prediction" &&
        ["members", "training", "scenario", "predictions", "calibration", "excluded"].includes(opened.role)) {
      return <AuxiliaryEvidence key={opened.role} researchId={researchId} item={item} source={opened}
        close={closeOriginal} onReference={onReference} />;
    }
    if (sampling && opened === sampling.draws) return (
      <>
        <div className="scientific-toolbar">
          <button type="button" className="text-button" autoFocus onClick={closeOriginal}>返回逐项结果</button>
        </div>
        <SamplingResultView researchId={researchId} runId={runId} {...sampling.view} onReference={onReference} />
      </>
    );
    return <Original source={opened} research={researchId} close={closeOriginal} onReference={onReference} />;
  }
  const scale = rangeScale(record.items);
  const axis = predictionAxis(record.items);
  return (
    <>
    {originalReading()}
    <section className="scientific-reading" aria-label="逐项结果" hidden={!!opened}>
      <header className="scientific-toolbar">
        <h3>{record.title}</h3>
        <a href={artifact.url} download>
          下载结果说明
        </a>
      </header>
      {record.unassigned.map((d, i) => (
        <p className={d.severity === "note" ? "scientific-note" : "scientific-limitation"} key={i}>
          <strong>尚未定位到具体项目的提示</strong> {d.message}
          {d.source && (
            <button
              className="text-button"
              onClick={() => inspect(d.source!)}
            >
              查看记录
            </button>
          )}
        </p>
      ))}
      {record.unreadable.map((s, i) => (
        <p role="status" key={i}>
          {s}
        </p>
      ))}
      <div className="scientific-columns">
        <div>
          {record.items.length > 5 && (
            <input
              type="search"
              aria-label="查找结果"
              placeholder={`查找 ${record.items.length} 项结果的名称、估计或分数`}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          )}
          {isCompletionComparison(record.items) ? (
            <CompletionComparison
              items={record.items}
              active={item}
              filtered={filtered}
              withIntervals={withIntervals}
              setWithIntervals={setWithIntervals}
              onSelect={setChosen}
            />
          ) : (
            <div className="scientific-list" data-comparison={axis ? "prediction" : undefined}>
              {axis && <div className="prediction-heading">
                <strong>{axis.unit}</strong>
                <small>零线右侧比参照更准，左侧误差更大。各行的可比对象可能不同。</small>
              </div>}
              {filtered.map((row) => (
                <button
                  key={row.key}
                  aria-pressed={row === item}
                  onClick={() => setChosen(row.key)}
                >
                  <span>
                    {row.label}
                    {!axis && row.unit && row.kind !== "source_check" && (
                      <small>{row.unit}</small>
                    )}
                  </span>
                  {axis ? <PredictionComparison item={row} limit={axis.limit}/> : row.kind === "source_check" ? (
                    <CheckGain item={row} />
                  ) : (
                    <ResultNumbers item={row} scale={scale} summary />
                  )}
                </button>
              ))}
            </div>
          )}
        </div>
        {item ? (
          <Detail
            key={item.key}
            title={record.title}
            item={item}
            research={researchId}
            name={record.name}
            run={runId}
            draws={sampling?.draws}
            compare={() => inspect("completion")}
            open={(src) => {
              if (
                src.role === "figure" &&
                src.run_id === runId &&
                onOpenArtifact
              ) {
                onOpenArtifact(src.artifact_name);
              } else inspect(src);
            }}
          />
        ) : (
          <p>没有找到对应的结果。</p>
        )}
      </div>
    </section>
    </>
  );
}
