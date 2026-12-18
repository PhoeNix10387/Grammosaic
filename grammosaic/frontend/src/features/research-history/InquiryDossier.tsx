import type { InquiryOverview } from "../../shared/api/workspace";
import { comparisonsFor, ResearchComparison } from "./ResearchComparisons";
import { Icon } from "../../shared/Icon";
import { ComparisonDirectory } from "./InquiryMiniature";
import { QuestionJudgments } from "./QuestionJudgments";
import {
  analysisName,
  basis,
  position,
  relation,
  roles,
  sameTable,
  type Branch,
  type Card,
  type Fact,
  type Visit,
} from "./inquiryLayout";

export type Dossier = {
  question?: string;
  record?: string;
  comparison?: string;
  combined?: string;
  analysis?: string;
  mode?: "current" | "changes" | "history";
};

export function InquiryDossier({
  question,
  overview,
  cards,
  detail,
  research,
  version,
  visit,
  open,
  back,
  saved,
}: {
  question?: Branch;
  overview: InquiryOverview;
  cards: Card[];
  detail: Dossier;
  research?: string;
  version?: string;
  visit: Visit;
  open: (detail: Dossier) => void;
  back: () => void;
  saved?: () => void;
}) {
  const comparisons = question ? comparisonsFor(overview, question.id) : [];
  const selected = comparisons.find((c) => c.id === detail.comparison);
  const current = cards.find((c) => c.analysis.id === detail.analysis);
  const work = current?.analysis;
  const usage = question && work && relation(question, work.id);
  const combined = overview.findings?.find((f) => f.id === detail.combined);
  const entries = combined
    ? [combined]
    : (overview.findings ?? []).filter((f) => {
        if (question) return position(f, question.id);
        if (current?.all.length)
          return current.all.every(
            ({ q }) => position(f, q.id)?.status === "current",
          );
        return !f.positions.length;
      });
  const cited =
    combined &&
    new Set(
      combined.positions.flatMap((p) => [
        ...basis(
          combined,
          (overview.findings ?? []).filter(
            (f) => position(f, p.question_id)?.status === "current",
          ),
        ),
      ]),
    );
  const facts = work
    ? entries.filter(
        (f) => f.analysis_ids.length === 1 && f.analysis_ids.includes(work.id),
      )
    : detail.record ? entries.filter(f => f.id === detail.record) : entries;
  const original = (f: Fact) =>
    visit(
      { kind: "evidence", id: f.id, location: { kind: "record", id: f.id } },
      f.title || f.statement,
    );
  const header = combined
    ? "共同依据"
    : (question?.content.text ??
      (work ? "分析与用途" : (overview.title ?? overview.interest?.text)));
  return (
    <div className="graph-dossier">
      <nav>
        <button type="button" className="graph-back" onClick={back}>
          <Icon name="arrow-left" size={16} />
          返回研究图
        </button>
        <h3>{header}</h3>
        {question && overview.judgment_questions?.includes(question.id) && (
          <button
            type="button"
            aria-pressed={!work && !selected}
            onClick={() => open({ question: question.id })}
          >
            <Icon name="overview" size={16} />
            判断与变化
          </button>
        )}
        {combined && (
          <button
            type="button"
            aria-pressed={!work}
            onClick={() => open({ combined: combined.id })}
          >
            <Icon name="overview" size={16} />
            共同判断
          </button>
        )}
        {comparisons.map((item) => (
          <button
            type="button"
            key={item.id}
            aria-pressed={item.id === selected?.id}
            onClick={() =>
              open({ question: item.content.question_id, comparison: item.id })
            }
          >
            <span>
              <small>比较方案</small>
              {item.content.name}
            </span>
            <Icon name="chevron-right" size={15} />
          </button>
        ))}
        {cards.map(({ analysis: a, all, reading }) => {
          if (cited && !cited.has(a.id)) return null;
          if (!question && !cited && current?.all.length && a !== work)
            return null;
          const use = question && relation(question, a.id);
          if (question && !all.some((o) => o.q.id === question.id)) return null;
          const role = use?.role;
          return (
            <button
              type="button"
              key={a.id}
              aria-pressed={a.id === work?.id}
              onClick={() =>
                open({
                  question: question?.id,
                  analysis: a.id,
                  combined: combined?.id,
                })
              }
            >
              <span>
                <small>{role ? roles[role] : "分析"}</small>
                {analysisName(a, overview, reading.fact)}
              </span>
              <Icon name="chevron-right" size={15} />
            </button>
          );
        })}
      </nav>
      {selected ? (
        <ResearchComparison
          key={selected.id}
          item={selected}
          overview={overview}
          research={research}
          visit={visit}
        />
      ) : (
        <section aria-label="分析与判断依据" key={work?.id ?? question?.id}>
          {work ? (
            <>
              <h3 title={work.title}>{analysisName(work, overview, current?.reading.fact)}</h3>
              {usage && <p>{usage.purpose}</p>}
              {!question &&
                current?.all.map(({ q }) => {
                  const use = relation(q, work.id);
                  return (
                    use && (
                      <button
                        type="button"
                        className="graph-use"
                        key={q.id}
                        onClick={() =>
                          open({ question: q.id, analysis: work.id })
                        }
                      >
                        <span>
                          <strong>{q.content.text}</strong>
                          {use.purpose}
                        </span>
                        <Icon name="chevron-right" size={15} />
                      </button>
                    )
                  );
                })}
              <div className="graph-visits">
                <button
                  type="button"
                  data-evidence={work.id}
                  onClick={() =>
                    visit({ kind: "analysis", id: work.id }, work.title)
                  }
                >
                  <Icon name="undock" size={15} />
                  打开完整分析
                </button>
                {usage?.table &&
                  (work.tables.some((t) => sameTable(t, usage.table!)) ? (
                    <button
                      type="button"
                      data-evidence={JSON.stringify(usage.table)}
                      onClick={() =>
                        visit(
                          {
                            kind: "code",
                            id: usage.table!.run_id,
                            artifact_name: usage.table!.artifact_name,
                          },
                          usage.table!.artifact_name,
                        )
                      }
                    >
                      <Icon name="table" size={15} />
                      打开原表　{usage.table.artifact_name}
                    </button>
                  ) : (
                    <span>这项用途对应的原表暂不可用</span>
                  ))}
              </div>
            </>
          ) : (
            <h3>判断依据</h3>
          )}
          {question?.clarification && (
            <p className="graph-note">{question.clarification}</p>
          )}
          {!work &&
            combined &&
            combined.positions.map((p) => {
              const q = overview.items.find((i) => i.id === p.question_id);
              return (
                q?.content.kind === "question" && (
                  <button
                    type="button"
                    className="graph-use"
                    key={p.question_id}
                    onClick={() => open({ question: p.question_id, record: combined.id })}
                  >
                    <span>{q.content.text}</span>
                    <Icon name="chevron-right" size={15} />
                  </button>
                )
              );
            })}
          {!work &&
          question &&
          research &&
          overview.judgment_questions?.includes(question.id) ? (
            <QuestionJudgments
              question={question.id}
              record={detail.record}
              research={research}
              version={version}
              initialMode={detail.mode}
              onMode={(mode) => open({ ...detail, mode })}
              onSaved={saved}
            />
          ) : (
            facts.map((f) => (
              <article key={f.id}>
                {position(f, question?.id)?.status === "pending" && (
                  <strong>需复核</strong>
                )}
                {f.judgment_kind === "hypothesis" && (
                  <strong>待检验的解释</strong>
                )}
                {f.title && <h4>{f.title}</h4>}
                {f.statement !== f.title && <p>{f.statement}</p>}
                {f.qualification && (
                  <p className="graph-note">{f.qualification}</p>
                )}
                <ComparisonDirectory fact={f} visit={visit} />
                <button
                  type="button"
                  data-evidence={f.id}
                  onClick={() => original(f)}
                >
                  依据与引用 <Icon name="arrow-right" size={15} />
                </button>
              </article>
            ))
          )}
          {work &&
            entries
              .filter(
                (f) => !facts.includes(f) && basis(f, entries).has(work.id),
              )
              .map((f) => (
                <button
                  type="button"
                  key={f.id}
                  data-evidence={f.id}
                  onClick={() => original(f)}
                >
                  被引用于　{f.title || f.statement}
                </button>
              ))}
          {!!work?.figures?.length && (
            <div className="graph-originals">
              <h4>分析中的图</h4>
              {work.figures.map((v) => (
                <button
                  key={JSON.stringify(v)}
                  data-evidence={JSON.stringify(v)}
                  type="button"
                  onClick={() =>
                    visit(
                      {
                        kind: "code",
                        id: v.run_id,
                        artifact_name: v.artifact_name,
                      },
                      v.title,
                    )
                  }
                >
                  <Icon name="chart" size={16} />
                  {v.title}
                  <Icon name="arrow-right" size={15} />
                </button>
              ))}
            </div>
          )}
          {!!work?.tables.length && (
            <div className="graph-originals">
              <h4>分析中的表</h4>
              {work.tables.map((t) => (
                <button
                  key={JSON.stringify(t)}
                  data-evidence={JSON.stringify(t)}
                  type="button"
                  onClick={() =>
                    visit(
                      {
                        kind: "code",
                        id: t.run_id,
                        artifact_name: t.artifact_name,
                      },
                      t.artifact_name,
                    )
                  }
                >
                  <Icon name="table" size={16} />
                  {t.artifact_name}
                  {work.tables.filter(
                    (v) => v.artifact_name === t.artifact_name,
                  ).length > 1 && "　运行 " + t.run_id.slice(-8)}
                  <Icon name="arrow-right" size={15} />
                </button>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
