import type { InquiryOverview } from "../../shared/api/workspace";
import { judgmentScope, judgmentUseLabel } from "../../shared/judgmentScope";
import { comparisonsFor, ResearchComparison } from "./ResearchComparisons";
import { Icon } from "../../shared/Icon";
import { ComparisonDirectory } from "./InquiryMiniature";
import { QuestionJudgments } from "./QuestionJudgments";
import { QuestionHistory } from "./QuestionLink";
import { OriginalLinks } from "./InquirySources";
import { describe } from "../evidence/EvidenceReader";
import { AnalysisReadingLink } from "./AnalysisReadingLink";
import { codePart, codeTarget, fileReading, readingKey } from "../evidence/codeLocator";
import {
  analysisName,
  findingLabel,
  basis,
  position,
  roles,
  relations,
  type Analysis,
  type Branch,
  type Card,
  type Fact,
  type Usage,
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

function Purposes({ uses, work, visit }: { uses: Usage[]; work: Analysis; visit: Visit }) {
  return uses.map((usage, index) => (
    <div className="graph-reading-purpose" key={index}>
      <p>{usage.role && <strong>{roles[usage.role]}　</strong>}{usage.purpose}</p>
      {usage.table && <div className="graph-visits">
        <AnalysisReadingLink analysis={work} reading={usage.table} visit={visit} />
      </div>}
    </div>
  ));
}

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
  const reading = question && current?.uses.find(u => u.question === question);
  const usages = reading?.purposes ?? [];
  const other = reading?.other ?? [];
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
      combined.positions.filter(p => p.status === "current").flatMap((p) => [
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
        {question && <QuestionHistory id={question.id} />}
        {question && (overview.judgment_questions?.includes(question.id) || !!question.content.evidence_uses?.length) && (
          <button
            type="button"
            aria-pressed={!work && !selected}
            onClick={() => open({ question: question.id })}
          >
            <Icon name="overview" size={16} />
            {overview.judgment_questions?.includes(question.id) ? "判断与变化" : "本题资料"}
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
        {cards.map(({ analysis: a, all, reading, uses }) => {
          if (cited && !cited.has(a.id)) return null;
          if (!question && !cited && current?.all.length && a !== work)
            return null;
          const local = question && uses.find(u => u.question === question);
          if (question && !all.some((o) => o.q.id === question.id)) return null;
          const role = local?.usage?.role;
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
                {analysisName(a, overview, question ? local?.fact : reading.fact, question)}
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
              <h3 title={work.title}>{analysisName(work, overview, question ? reading?.fact : current?.reading.fact, question)}</h3>
              {!!other.length && !!usages.length && <h4>研究图中的用途</h4>}
              <Purposes uses={usages} work={work} visit={visit} />
              {!!other.length && (
                <section className="graph-other-uses" aria-label="本题的其他用途">
                  <h4>本题的其他用途</h4>
                  <p className="graph-note">{question?.clarification || "这里保留分析原先的用途。具体证据在本题中的作用见相应判断。"}</p>
                  <Purposes uses={other} work={work} visit={visit} />
                </section>
              )}
              {!question &&
                current?.all.map(({ q }) => {
                  const uses = relations(q, work.id);
                  return (
                    !!uses.length && (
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
                          {uses.length === 1 ? uses[0].purpose : `${uses.length} 处用途`}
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
              </div>
            </>
          ) : (
            <h3>{question?.content.evidence_uses?.length && !facts.length ? "直接引用的资料" : "判断依据"}</h3>
          )}
          {question?.clarification && !other.length && (
            <p className="graph-note">{question.clarification}</p>
          )}
          {!work && question && <OriginalLinks branch={question} visit={visit} />}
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
                    <span>
                      <strong>{q.content.text}</strong>
                      {judgmentUseLabel(p)}
                      {p.status === "pending" && `　${p.reason}`}
                    </span>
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
                <small>
                  {[findingLabel(f, position(f, question?.id)), judgmentScope(position(f, question?.id))]
                    .filter(Boolean).join("　")}
                </small>
                {f.judgment_kind === "hypothesis" && (
                  <strong>待检验的解释</strong>
                )}
                {f.title && <h4>{f.title}</h4>}
                {f.statement !== f.title && <p>{f.statement}</p>}
                {position(f, question?.id)?.scope_limit && (
                  <p className="graph-note">{position(f, question?.id)?.scope_limit}</p>
                )}
                {f.qualification && (
                  <p className="graph-note">{f.qualification}</p>
                )}
                <ComparisonDirectory fact={f} visit={visit} />
                {f.readings?.map((target, i) => {
                  const reading = fileReading(target);
                  if (reading && usages.some((use) => use.table && readingKey(use.table) === readingKey(reading)))
                    return null;
                  const name = target.kind === "code"
                    ? [target.artifact_name || "运行记录", codePart(target), target.column, target.pointer]
                        .filter(Boolean).join("　")
                    : target.kind === "passage" ? "查看引文 " + (i + 1) : describe(target);
                  return (
                    <button key={i} type="button" data-evidence={f.id + "/source/" + i} onClick={() =>
                      visit(reading ? codeTarget(reading) : { kind: "evidence", id: target.id, location: target }, name)
                    }>
                      {name}<Icon name="arrow-right" size={15} />
                    </button>
                  );
                })}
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
                  {work.figures?.some(other => other !== v && other.title === v.title) &&
                    "　运行 " + v.run_id.slice(-8)}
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
