import { useLayoutEffect, useRef } from "react";
import type { CodeRunSummary } from "../../shared/api/code";
import { Icon, type IconName } from "../../shared/Icon";
import type { PathNode, PathTarget, ReportDelivery, ResearchAnalysis } from "../../shared/api/workspace";
import { ResearchDelivery } from "../report/ResearchDelivery";
import { byWork, editionCaption } from "../report/reportEdition";
import { activityWork, savedWork, type Catalog } from "./activityWork";
import { analysisName, analysisQuestions, branchesOf } from "./inquiryLayout";
import { readingsByPurpose } from "./inquiryReadings";
import { InquiryActivities } from "./InquiryActivities";
import type { HistorySelection } from "./researchHistoryProjection";
import { ResearchQuestionPath } from "./ResearchQuestionPath";
import type { ReadingPosition } from "./readingPosition";

const sections = {
  analysis: ["分析", "chart"],
  purposes: ["按问题查阅", "link"],
  unassigned: ["未关联问题的分析", "chart"],
  figures: ["图表", "chart"],
  tables: ["原表", "table"],
  originals: ["答复引用的原件", "book"],
  results: ["方法与计算", "flask"],
  drafts: ["加工草稿", "flask"],
  reports: ["报告", "book"],
  findings: ["其他判断", "overview"],
  activities: ["研究活动", "history"],
} as const satisfies Record<string, readonly [string, IconName]>;
export type Section = keyof typeof sections;
export type DirectoryPlace = {
  section: Section;
  analysis?: string;
  query?: string;
  position?: ReadingPosition;
};

type Entry = { node: PathNode; caption?: string; key?: string; question?: {id: string; content: {text: string}} };

// A table belongs to its producing run. A repeated filename, a matching title
// or an activity assignment alone cannot identify either the table or its use.
export function graphDirectory(
  catalog?: Catalog,
  delivery?: ReportDelivery | null,
  analyses: ResearchAnalysis[] = [],
  draftCount = 0,
) {
  const { workByActivity, entries } = activityWork(catalog);
  const inquiry = catalog?.inquiry;
  const questions = inquiry ? branchesOf(inquiry) : [];
  const uses = inquiry && analysisQuestions(inquiry, questions);
  const origins = new Map<string, Set<string>>();
  const names = new Map<string, string>();
  const files = new Map<string, PathNode>();
  const figures = new Map<string, PathNode>();
  const groups: Partial<Record<Section, Entry[]>> = {};
  const add = (section: Section, node: PathNode, caption?: string) =>
    (groups[section] ??= []).push({ node, caption });

  if (inquiry) {
    const readings = [...questions, undefined].flatMap(q => readingsByPurpose(inquiry, q));
    if (readings.length) groups.purposes = readings;
  }

  for (const analysis of inquiry?.analyses ?? []) {
    const name = analysisName(analysis, inquiry!);
    names.set(analysis.id, name);
    for (const { run_id, artifact_name, title } of analysis.figures ?? []) {
      const figure = savedWork({ kind: "code", id: run_id, artifact_name }, title);
      figures.set(figure.id, figure);
    }
    for (const { run_id, artifact_name } of analysis.tables) {
      const table = savedWork({ kind: "code", id: run_id, artifact_name }, artifact_name);
      const titles = origins.get(table.id) ?? new Set<string>();
      titles.add(name);
      origins.set(table.id, titles);
      files.set(table.id, table);
    }
  }
  const seenAnalyses = new Set<string>();
  const reports = new Map<string, { id: string; title: string; edition?: PathNode["edition"] }>();
  for (const report of inquiry?.reports ?? []) reports.set(report.id, report);
  if (delivery) {
    reports.set(delivery.report_id, { ...delivery, id: delivery.report_id });
    const later = delivery.latest_report;
    if (later && !reports.has(later.id)) reports.set(later.id, later);
  }
  function addAnalysis(node: PathNode, id: string) {
    if (seenAnalyses.has(id)) return;
    seenAnalyses.add(id);
    const linked = uses?.get(id) ?? [];
    const title = names.get(id) ?? node.title;
    add(
      questions.length && !linked.length ? "unassigned" : "analysis",
      { ...node, title },
      linked.length > 1 ? linked.length + " 个问题共用" : linked[0]?.q.content.text,
    );
  }
  for (const node of entries) {
    const t = node.target;
    if (t?.kind === "analysis") addAnalysis(node, t.id);
    else if (t?.kind === "report") {
      if (!reports.has(t.id)) reports.set(t.id, { id: t.id, title: node.title, edition: node.edition });
    } else if (t?.kind === "code") {
      if (node.category === "table" || files.has(node.id)) files.set(node.id, node);
      else if (node.category === "figure" || figures.has(node.id)) figures.set(node.id, node);
      else add("results", node);
    } else if (t?.kind === "visualization") add("figures", node);
    else if (t?.kind === "evidence" && t.location) add("originals", node);
    else add("results", node, node.status === "saved" ? undefined : node.status);
  }
  const editions = byWork([...reports.values()]);
  for (const report of editions) {
    if (report.id === delivery?.report_id) continue;
    add("reports", {
      ...savedWork({ kind: "report", id: report.id }, report.title),
      role: "report", edition: report.edition,
    }, editionCaption(editions, report));
  }
  for (const analysis of inquiry?.analyses ?? []) {
    addAnalysis(savedWork({ kind: "analysis", id: analysis.id }, analysis.title), analysis.id);
  }
  // Closed pages are still saved analyses, even before the catalog refreshes.
  for (const analysis of analyses) {
    addAnalysis(savedWork({ kind: "analysis", id: analysis.id }, analysis.title), analysis.id);
  }
  for (const node of figures.values()) add("figures", node);
  for (const [id, node] of files) {
    const file = node.target?.artifact_name;
    add("tables", { ...node, title: file || node.title }, [...(origins.get(id) ?? [])].join("　"));
  }
  // Two different runs may attach the same saved filename under the same analysis.
  for (const section of ["tables", "figures", "originals", "analysis", "unassigned", "results"] as const) {
    const duplicates = new Map<string, Entry[]>();
    for (const entry of groups[section] ?? []) {
      const label = JSON.stringify([entry.node.title, entry.caption]);
      const same = duplicates.get(label) ?? [];
      same.push(entry);
      duplicates.set(label, same);
    }
    for (const same of duplicates.values()) {
      if (same.length < 2) continue;
      same.forEach((e, i) => {
        e.caption = [e.caption, "第 " + (i + 1) + " 份"].filter(Boolean).join("　");
      });
    }
  }
  const path = catalog?.research_path;
  const onGraph = new Set(
    inquiry?.findings
      ?.filter((f) =>
        questions.length
          ? f.positions.some((p) => questions.some((q) => q.id === p.question_id))
          : !f.positions.length,
      )
      .map((f) => f.id),
  );
  const findings = path?.findings.filter((f) => !onGraph.has(f.id)) ?? [];
  const pending = Object.entries(path?.pending_judgments ?? {}).filter(([id]) => !onGraph.has(id));
  const other = path && { ...path, findings, pending_judgments: Object.fromEntries(pending) };
  const counts = {
    ...Object.fromEntries(Object.entries(groups).map(([name, items]) => [name, items.length])),
    reports: (groups.reports?.length ?? 0) + Number(!!delivery),
    activities: catalog?.activities.length ?? 0,
    drafts: draftCount,
    findings: findings.length + pending.length,
  } as Partial<Record<Section, number>>;
  const available = (Object.keys(sections) as Section[]).filter((key) => counts[key]);
  return { available, counts, groups, workByActivity, other };
}

function entriesByRun(rows: Entry[], runs: CodeRunSummary[]) {
  const byRun = new Map<string, Entry[]>();
  const sources = new Map(runs.map((run) => [run.id, run]));
  for (const row of rows) {
    const id = row.node.target!.id;
    const group = byRun.get(id) ?? [];
    group.push(row);
    byRun.set(id, group);
  }
  return Array.from(byRun, ([id, entries]) => ({ id, entries, run: sources.get(id) }));
}

export function GraphDirectory({
  directory,
  drafts,
  place,
  research,
  catalog,
  runs,
  delivery,
  back,
  navigate,
  onOpen,
  onEvidence,
  onHistory,
  onResume,
  onDiscussion,
  onDelivery,
}: {
  directory: ReturnType<typeof graphDirectory>;
  drafts?: React.ReactNode;
  place: DirectoryPlace;
  research?: string;
  runs?: CodeRunSummary[];
  catalog?: Catalog;
  delivery?: ReportDelivery | null;
  back?: () => void;
  navigate: (next: DirectoryPlace) => void;
  onOpen: (target: PathTarget) => void;
  onEvidence: (node: PathNode, questionId?: string) => void;
  onHistory: (place: HistorySelection) => void;
  onResume?: () => void;
  onDiscussion?: () => void;
  onDelivery?: () => void;
}) {
  const { available, counts, groups, other, workByActivity } = directory;
  const section = available.includes(place.section) ? place.section : available[0];
  const heading = useRef<HTMLHeadingElement>(null);
  const target = useRef<HTMLButtonElement>(null);
  const entries = groups[section] ?? [];
  const term = place.query?.trim().toLocaleLowerCase();
  const byRun =
    section === "tables" ? entriesByRun(entries, runs ?? []) : [{ id: section, entries, run: undefined }];
  const shown = byRun
    .map((group) => ({
      ...group,
      entries: !term
        ? group.entries
        : group.entries.filter(({ node, caption, question }) =>
            [node.title, question?.content.text, group.run?.title, caption, node.target?.artifact_name].some((text) =>
              text?.toLocaleLowerCase().includes(term),
            ),
          ),
    }))
    .filter((group) => group.entries.length);
  useLayoutEffect(() => {
    if (place.position) return;
    if (target.current) {
      target.current.scrollIntoView?.({ block: "nearest" });
      target.current.focus({ preventScroll: true });
    } else if (back) heading.current?.focus({ preventScroll: true });
  }, [section, place.analysis]);
  const activity = (id: string) => onHistory({ activity_id: id });
  return (
    <section
      className="graph-directory"
      aria-label="成果目录"
      onKeyDown={(e) => {
        if (e.key !== "Escape" || e.nativeEvent.isComposing || !back) return;
        e.preventDefault();
        if (place.query) navigate({ section });
        else back();
      }}
    >
      <nav aria-label="按内容查阅">
        {back && (
          <button type="button" className="directory-back" onClick={back}>
            <Icon name="arrow-left" size={16} />
            返回研究图
          </button>
        )}
        {available.map((key) => (
          <button
            key={key}
            type="button"
            aria-pressed={key === section}
            onClick={() => navigate({ section: key })}
          >
            <Icon name={sections[key][1]} size={17} />
            {sections[key][0]}
            <span>{counts[key]}</span>
          </button>
        ))}
        {(onResume || onDiscussion || onDelivery) && (
          <div className="directory-recent">
            {onDelivery && (
              <button type="button" onClick={onDelivery}>
                <Icon name="chat" size={16} />
                阅读委托答复
              </button>
            )}
            {onResume && (
              <button type="button" onClick={onResume}>
                <Icon name="undock" size={16} />
                打开最近成果
              </button>
            )}
            {onDiscussion && (
              <button type="button" onClick={onDiscussion}>
                <Icon name="chat" size={16} />
                阅读助手回复
              </button>
            )}
          </div>
        )}
      </nav>
      <div className="directory-content">
        <header>
          <h2 ref={heading} tabIndex={-1}>
            {section ? sections[section][0] : "成果目录"}
          </h2>
          {(entries.length > 6 || place.query) && (
            <label>
              <Icon name="search" size={16} />
              <input
                type="search"
                aria-label="在本组查找"
                placeholder="在本组查找"
                value={place.query ?? ""}
                onChange={(e) => navigate({ section, query: e.target.value })}
              />
            </label>
          )}
        </header>
        {section === "drafts" && drafts}
        {section === "activities" && catalog && research && (
          <InquiryActivities
            research={research}
            activities={catalog.activities}
            work={workByActivity}
            titles={catalog.finding_titles}
            select={activity}
            read={(id, record) => onHistory({ activity_id: id, source: { kind: "record", id: record } })}
            open={onEvidence}
          />
        )}
        {section === "findings" && other && (
          <ResearchQuestionPath
            path={other}
            onRead={(id) => onHistory({ source: { kind: "record", id } })}
            onOpen={onEvidence}
            activities={catalog?.activities}
            onActivity={activity}
          />
        )}
        {section === "reports" && delivery && <ResearchDelivery value={delivery} onOpen={onOpen} />}
        {shown.map(({ id, run, entries }) => (
          <div key={id} className={run || section === "purposes" ? "directory-files" : "directory-list"}>
            {run && (
              <div className="directory-source">
                <h3>{run.title}</h3>
                <time dateTime={run.created_at}>
                  {new Date(run.created_at).toLocaleString("zh-CN", {
                    month: "numeric",
                    day: "numeric",
                    hour: "2-digit",
                    minute: "2-digit",
                    second: "2-digit",
                  })}
                </time>
              </div>
            )}
            {entries.map(({ node, caption, key, question }, index) => {
              const title = (
                <>
                  {run && <Icon name="table" size={16} />}
                  <span>
                    <strong>{node.title}</strong>
                    {!run && caption && <small title={caption}>{caption}</small>}
                  </span>
                </>
              );
              if (section === "purposes") {
                const start = !index || question?.id !== entries[index - 1].question?.id;
                return <div className="directory-purpose" key={key}>
                  {start && <div className="directory-source"><h3>{question?.content.text || "尚未归题的资料"}</h3></div>}
                  <button className="directory-row" type="button" data-evidence={key}
                    onClick={() => onEvidence(node, question?.id)}>
                    {title}
                    <Icon name="arrow-right" size={17} />
                  </button>
                </div>;
              }
              return node.target ? (
                <button
                  className="directory-row"
                  type="button"
                  key={node.id}
                  ref={node.target.id === place.analysis ? target : undefined}
                  data-progress={node.target.id === place.analysis ? "analysis" : undefined}
                  data-evidence={node.id}
                  onClick={() => onEvidence(node)}
                >
                  {title}
                  <Icon name="arrow-right" size={17} />
                </button>
              ) : (
                <div className="directory-row" key={node.id}>
                  {title}
                </div>
              );
            })}
          </div>
        ))}
        {term && !shown.length && <p role="status">这一组中没有匹配的结果。</p>}
      </div>
    </section>
  );
}
