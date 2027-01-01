import { useEffect, useState } from "react";
import {
  workspaceApi,
  type InquiryContent,
  type InquiryItem,
  type InquiryOverview,
} from "../../shared/api/workspace";
import { Icon } from "../../shared/Icon";
import { runStatus } from "../code/runStatus";
import { codePart } from "../evidence/codeLocator";
import { ComparisonChoice } from "./ComparisonChoice";
import type { Visit } from "./inquiryLayout";
import "./research-comparisons.css";

type Comparison = Extract<InquiryContent, { kind: "comparison" }>;
type Plan = InquiryItem & { content: Comparison };
type Case = Comparison["baseline"];
type Source = NonNullable<Case["sources"]>[number];

const dimensions: Record<string, string> = {
  membership: "哪些对象入样",
  pairing: "如何配对",
  measurement: "如何测量",
  groups: "如何分组",
  contributions: "计入哪些贡献",
  weights: "权重",
  method: "计算方法",
  dependence: "观测之间的关系",
  other: "其他条件",
};
export function comparisonsFor(overview: InquiryOverview, question?: string) {
  return overview.items.filter(
    (it): it is Plan =>
      it.content.kind === "comparison" &&
      (!question || question === it.content.question_id),
  );
}

function SourceLink({
  source,
  overview,
  visit,
  index,
}: {
  source: Source;
  overview: InquiryOverview;
  visit: Visit;
  index: number;
}) {
  const run =
    source.kind === "code" &&
    overview.comparison_runs?.find((r) => r.id === source.id);
  const analysis =
    source.kind === "analysis" &&
    overview.analyses.find((a) => a.id === source.id);
  const title = analysis
    ? analysis.title
    : run
      ? run.title
      : source.kind === "common_sample"
        ? "共同样本"
        : source.kind === "code"
          ? "运行记录"
          : "原分析";
  const position = [codePart(source), source.column].filter(Boolean).join("　");
  const design = source.artifact_name?.endsWith(".sampling.json");
  const exact = source.kind === "code" && !!(source.pointer || source.column || source.version);
  return (
    <li>
      <button
        type="button"
        onClick={() =>
          visit(
            exact
              ? { kind: "evidence", id: source.id, location: source }
              : source,
            title,
          )
        }
      >
        <Icon
          name={
            source.artifact_name?.endsWith(".csv") ? "table" : "arrow-right"
          }
          size={16}
        />
        <span>
          {design && exact ? "查看这组的抽样依据" : title}
          {source.artifact_name && !design && (
            <small>
              {source.artifact_name}
              {position && "　" + position}
            </small>
          )}
          {source.kind === "common_sample" && <small>来源 {index + 1}</small>}
        </span>
      </button>
      {design && exact && (
        <button
          type="button"
          onClick={() =>
            visit(
              {
                kind: "code",
                id: source.id,
                artifact_name: source.artifact_name,
              },
              title,
            )
          }
        >
          对比各组分布
        </button>
      )}
      {run && (
        <span className="comparison-attempt" data-state={run.status}>
          {runStatus[run.status]}
          {!!run.sample_refs?.length && (
            <small>可读取 {run.sample_refs.length} 份样本</small>
          )}
        </span>
      )}
    </li>
  );
}

function CaseReading({
  item,
  reference,
  overview,
  visit,
}: {
  item: Case;
  reference: boolean;
  overview: InquiryOverview;
  visit: Visit;
}) {
  const changes = Object.entries(item.changes ?? {}).filter(([,value])=>value);
  return (
    <article
      className="comparison-case"
      data-target={
        reference ? "base" : item.different_target ? "other" : "same"
      }
    >
      <div className="comparison-case-title">
        <small>
          {reference
            ? "参照"
            : item.different_target
              ? "另一个目标"
              : "同一目标"}
        </small>
        <h4>{item.label}</h4>
      </div>
      <div>
        {item.different_target && <p>{item.different_target}</p>}
        {!!changes.length && (
          <dl>
            {changes.map(([key, value]) => (
              <div key={key}>
                <dt>{dimensions[key] ?? key}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        )}
        {!reference && !item.different_target && changes.length>1 && (
          <p className="comparison-caution">这几项条件同时变化，单靠这次对照无法拆开各自的影响。</p>
        )}
        {item.limitation && (
          <p className="comparison-caution">{item.limitation}</p>
        )}
        {item.sources?.length ? (
          <ul>
            {item.sources.map((source, i) => (
              <SourceLink
                key={i}
                source={source}
                index={i}
                overview={overview}
                visit={visit}
              />
            ))}
          </ul>
        ) : (
          <p className="comparison-unlinked">尚未关联分析或结果</p>
        )}
      </div>
    </article>
  );
}

function ComparisonHistory({
  research,
  item,
  visit,
}: {
  research: string;
  item: Plan;
  visit: Visit;
}) {
  const [history, setHistory] = useState<InquiryItem[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    workspaceApi
      .inquiryVersions(research, item.id, controller.signal, true)
      .then(
        (versions) => {
          if (!controller.signal.aborted) setHistory(versions);
        },
        (err) => {
          if (!controller.signal.aborted) setError(err.message);
        },
      );
    return () => controller.abort();
  }, [research, item.id, item.version]);
  const versions = history
    ?.filter((h): h is Plan =>
      h.id === item.id && h.version <= item.version && h.content.kind === "comparison",
    )
    .sort((a, b) => b.version - a.version);
  const current = versions?.find((h) => h.version === item.version);
  return (
    <div className="comparison-versions">
      {error ? (
        <p role="alert">{error}</p>
      ) : !history ? (
        "正在读取历次比较"
      ) : !current ? (
        <p role="alert">未能核对当前版本的记录，请刷新后重试。</p>
      ) : null}
      {versions?.some((h) => h.content.selection) && (
        <p className="comparison-caution">
          各版只统计保存前确认送达模型的内容。送达不能证明已经理解或采用，缺少记录也不能证明从未见过。修改后的选择和判别条件从新版起算。
        </p>
      )}
      <ComparisonChoice item={current ?? item} visit={visit} history={!!current} />
      {versions?.map((h) => h.version < item.version && (
        <div key={h.version}>
          <button
            type="button"
            onClick={() =>
              visit(
                {
                  kind: "evidence",
                  id: h.id,
                  location: { kind: "inquiry", id: h.id, version: String(h.version) },
                },
                h.content.name,
              )
            }
          >
            第 {h.version} 版　{h.content.name}　
            {h.content.alternatives.length + 1} 种方案
          </button>
          <ComparisonChoice item={h} visit={visit} history />
        </div>
      ))}
    </div>
  );
}

export function ResearchComparison({
  item,
  overview,
  research,
  visit,
}: {
  item: Plan;
  overview: InquiryOverview;
  research?: string;
  visit: Visit;
}) {
  const [past, showPast] = useState(false);
  const { content } = item;
  const question = overview.items.find((q) => q.id === content.question_id);
  const current = question?.version === item.compared_question_version;
  return (
    <section className="research-comparison" aria-label="比较方案">
      <h3>{content.name}</h3>
      <p>{content.reason}</p>
      <div className="comparison-originals">
        {content.record_id && (
          <button
            type="button"
            onClick={() =>
              visit(
                {
                  kind: "evidence",
                  id: content.record_id!,
                  location: { kind: "record", id: content.record_id! },
                },
                "原判断",
              )
            }
          >
            查看原判断
            <Icon name="arrow-right" size={15} />
          </button>
        )}
        {!current && (
          <button
            type="button"
            onClick={() =>
              visit(
                {
                  kind: "evidence",
                  id: content.question_id,
                  location: {
                    kind: "inquiry",
                    id: content.question_id,
                    version: String(item.compared_question_version),
                  },
                },
                "比较提出时的问题",
              )
            }
          >
            查看比较依据的第 {item.compared_question_version} 版问题
          </button>
        )}
        {research && (item.version > 1 || content.selection) && (
          <button
            type="button"
            aria-expanded={past}
            onClick={() => showPast(!past)}
          >
            <Icon name="history" size={15} />
            {content.selection ? "核对历次选择与送达记录" : "历次方案"}
          </button>
        )}
      </div>
      {past && research ? (
        <ComparisonHistory
          key={JSON.stringify([research, item.id, item.version])}
          research={research}
          item={item}
          visit={visit}
        />
      ) : (
        <ComparisonChoice item={item} visit={visit} />
      )}
      <div className="comparison-goal">
        <small>要估计的量</small>
        <span>{content.target}</span>
      </div>
      {[content.baseline, ...content.alternatives].map((entry, i) => (
        <CaseReading
          key={entry.label}
          item={entry}
          reference={!i}
          overview={overview}
          visit={visit}
        />
      ))}
      {content.alternatives.some((a) => a.different_target) && (
        <p className="comparison-caution">
          目标不同的方案回答不同的问题，数值之差不能单独归因于某个步骤。
        </p>
      )}
    </section>
  );
}
