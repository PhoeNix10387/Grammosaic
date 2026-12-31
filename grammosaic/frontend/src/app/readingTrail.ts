import type { Research, ViewState } from "../shared/api/client";
import { viewLabel } from "../features/samples/readingLabels";
import type { BrowserDrafts } from "../shared/browserDrafts";
import type { ProcessingPage } from "../shared/processingEdits";
import type { ReaderPlaces } from "../shared/readerPlace";
import type { ReadingPosition } from "../features/sources/evidenceNavigation";
import type { GraphLocation } from "../features/research-history/useResearchGraph";
import type { GraphStamp } from "../features/research-history/graphChanges";
import type { HistoryReadingPlace } from "../features/research-history/useHistoryWindow";
import type { HistorySelection } from "../features/research-history/researchHistoryProjection";
import type { ReadingPin } from "./ParallelReading";
import type { WorkspaceDestination } from "./workspaceNavigation";
import type { WorkPage } from "./WorkPageTabs";
import type { CodeRunSummary } from "../shared/api/code";
import type { FindingOriginal } from "../features/research-history/ResearchHistoryView";
import { codePart } from "../features/evidence/codeLocator";

type ReportPlace = NonNullable<ViewState["reading_place"]>["report"];
export type RecordLocation = {
  detail: boolean;
  selection: HistorySelection;
  place?: HistoryReadingPlace;
};
export type AnalysisPlace = Pick<
  ViewState,
  "analysis_section" | "code_reading" | "analysis_scroll"
>;
export type PageAddress =
  | { kind: "graph"; location: GraphLocation }
  | {
      kind: "exploration";
      page: NonNullable<ViewState["explorations"]>[number];
    }
  | { kind: "processing"; mode: ProcessingPage["mode"]; from?: string | null }
  | {
      kind: "analysis";
      reading: AnalysisPlace;
      visualization?: ReadingPosition;
      digest?: string;
      original?: string;
    }
  | {
      kind: "reading";
      position: ReadingPosition;
      digest?: string;
      original?: string;
    }
  | { kind: "coverage"; task: string }
  | { kind: "candidates"; position: ViewState["candidates"] }
  | {
      kind: "report";
      report?: string;
      place?: ReportPlace;
      citation?: { reportId: string; pin: ReadingPin; target: FindingOriginal };
    };
export type Stop = {
  id: string;
  title: string;
  page: PageAddress;
  via?: string;
  records?: RecordLocation;
  sample?: Extract<WorkspaceDestination, { kind: "common_sample" }> & {
    formation?: boolean;
  };
  source?: ViewState["reader"];
  pin?: ReadingPin;
  cursors?: ReaderPlaces;
};

export type WindowReading = {
  research: string;
  // Only open pages and their locators. No research contents or draft bodies.
  view: ViewState;
  active: string;
  pages: Stop[];
  previous: Stop[];
  next: Stop[];
  closed: Stop[];
  changes?: GraphStamp;
  // An editor with no changes has no server draft. Keep just its opening recipe.
  unedited?: ProcessingPage[];
};

export const snapshot = <T>(value: T): T => JSON.parse(JSON.stringify(value));
const maximumSteps = 32;
const maximumClosed = 10;

function figureTable(stop: Stop) {
  const page = stop.page;
  if (page.kind === "report") return page.citation?.pin.cursors?.figureTable;
  if (page.kind !== "reading" && page.kind !== "analysis") return;
  const file = fileAt(page);
  const table = stop.cursors?.figureTable;
  return table && file?.run_id === table.run && file.artifact_name === table.file
    ? table : undefined;
}

function addressKey(stop: Stop) {
  const { page, records, source, via } = stop;
  const table = figureTable(stop);
  return JSON.stringify([
    stop.id,
    via,
    table && [table.run, table.file, table.sha256],
    records?.selection,
    records?.detail,
    stop.sample,
    source,
    page.kind === "analysis"
      ? [
          page.reading.analysis_section,
          page.reading.code_reading,
          page.visualization,
        ]
      : page.kind === "graph"
        ? [
            page.location.question,
            page.location.reader.directory?.section,
            page.location.reader.graph?.detail,
          ]
        : page.kind === "report"
          ? [page.report, page.citation?.target, page.place?.anchor]
          : page.kind === "processing"
            ? page.mode
            : page,
  ]);
}

export function fileAt(page: PageAddress) {
  if (page.kind === "analysis" && !page.visualization)
    return page.reading.code_reading;
  if (page.kind === "reading" && page.position.kind === "code")
    return page.position;
}

// Back reopens the citation. A separate shortcut to the report text is
// useful only when the current reader holds the original from that citation.
export function citedReport(previous: Stop | undefined, current: PageAddress) {
  if (previous?.page.kind !== "report" || !previous.page.citation) return;
  const { reportId, pin: { reference } } = previous.page.citation;
  if (reference.kind === "code") {
    if (current.kind === "analysis" && current.reading.analysis_section === "method") return;
    const file = fileAt(current);
    if (file?.run_id === reference.run_id && file.artifact_name === reference.artifact_name)
      return reportId;
  }
  if (reference.kind === "visualization") {
    const view = current.kind === "analysis" ? current.visualization
      : current.kind === "reading" ? current.position : undefined;
    if (view?.kind === "visualization" && view.visualization_id === reference.visualization_id)
      return reportId;
  }
}

/** A window may be restored before the list of saved files has arrived. */
export function savedDigest(
  page: PageAddress | undefined,
  reading: ViewState["code_reading"],
) {
  if (!page || !("digest" in page) || !reading?.artifact_name) return;
  const saved = fileAt(page);
  if (
    saved?.run_id === reading.run_id &&
    saved.artifact_name === reading.artifact_name
  )
    return page.digest;
}

// Older visits and files still loading may only have a storage name.
function artifactName(file: string, title?: string) {
  const internal = /\.(?:view|science)\.json$|[a-f0-9]{32}|[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}/i;
  if (title?.trim() && !internal.test(title)) return title.trim();
  if (!internal.test(file)) return file;
  if (file.endsWith(".view.json")) return "原图";
  return file.endsWith(".csv") ? "原表" : "计算结果";
}

export function stopName(stop: Stop) {
  if (stop.sample) return stop.sample.sample_reading?.estimate ? "两组比较" : "共同样本";
  if (stop.records)
    return stop.records.detail
      ? stop.records.selection.activity_id
        ? "研究活动"
        : "研究判断"
      : "研究记录";
  if (stop.source)
    return stop.source.page ? "文献第 " + stop.source.page + " 页" : "文献原文";
  const p = stop.page;
  const table = figureTable(stop);
  if (table) return table.source?.kind === "member" ? "成员名单"
    : table.source?.kind === "plot" ? "绘图原表" : "图表来源记录";
  if (p.kind === "graph") {
    if (p.location.reader.directory) return "成果目录";
    return p.location.reader.graph?.detail ? "节点详情" : "研究图";
  }
  if (p.kind === "report" && p.citation) {
    const { reference, label, artifactTitle } = p.citation.pin;
    const subject =
      reference.kind === "code" && reference.artifact_name
        ? [artifactName(reference.artifact_name, artifactTitle), codePart(reference)]
            .filter(Boolean)
            .join(" ")
        : label;
    return "报告引注「" + subject + "」";
  }
  if (p.kind === "analysis" && p.reading.analysis_section === "method")
    return "分析方法";
  if (p.kind === "analysis" && p.reading.analysis_section === "execution")
    return "计算记录";
  if (p.kind === "exploration") {
    const ref = p.page.reference;
    return [stop.title, viewLabel(ref)].join("，");
  }
  const ref = fileAt(p);
  if (ref?.artifact_name) {
    const title = "original" in p ? p.original : undefined;
    return [artifactName(ref.artifact_name, title), codePart(ref)]
      .filter(Boolean)
      .join(" ");
  }
  return stop.title;
}

// A location may have many readers. Check the actual run and file version,
// never another run with the same filename.
export function cannotReopen(
  stop: Stop,
  research: Research,
  runs: CodeRunSummary[],
  editorAvailable: boolean,
) {
  const p = stop.page;
  if (p.kind === "processing" && !editorAvailable)
    return "这份加工草稿已放弃，原材料仍可从全部材料查看。";
  if (p.kind === "analysis") {
    const analysis = research.analyses?.find((a) => a.id === stop.id);
    if (!analysis) return "这项分析已无法打开。";
    if (
      p.reading.code_reading &&
      !p.visualization &&
      !analysis.code_run_ids.includes(p.reading.code_reading.run_id)
    )
      return "这次计算已不在原分析中。";
    if (
      p.visualization?.kind === "visualization" &&
      !analysis.visualization_ids.includes(p.visualization.visualization_id)
    )
      return "原分析已不包含这张图。";
  }
  if (
    p.kind === "exploration" &&
    p.page.reference.query.variables.some(
      (id) =>
        !p.page.reference.query.input_materials?.some((m) => m.id === id) &&
        !research.materials.some((m) => m.id === id),
    )
  )
    return "原页采用的部分材料已不可用。";
  if (p.kind === "analysis" || p.kind === "reading") {
    const ref = fileAt(p);
    if (ref && ref.artifact_name) {
      const run = runs.find(
        (r) => r.id === ref.run_id && r.research_id === research.id,
      );
      const original = run?.artifacts?.find(
        (a) => a.name === ref.artifact_name,
      );
      if (!original || (p.digest && original.sha256 !== p.digest))
        return (
          "找不到该次计算的原件「" +
          ref.artifact_name +
          "」，已保留当前阅读位置。"
        );
    }
  }
}

export class ReadingTrail {
  previous: Stop[];
  next: Stop[];
  closed: Stop[];
  pages: Map<string, Stop>;
  constructor(saved?: WindowReading) {
    this.previous = saved?.previous ?? [];
    this.next = saved?.next ?? [];
    this.closed = saved?.closed ?? [];
    this.pages = new Map(saved?.pages.map((p) => [p.id, p]));
  }
  // The last reader in the map was visited most recently. Keep that order
  // in the window bookmark, independently of the Back and Forward stacks.
  remember(place: Stop) {
    this.pages.delete(place.id);
    this.pages.set(place.id, place);
  }
  afterClose(id: string, pages: readonly Pick<WorkPage, "id" | "group">[]) {
    const remaining = pages.filter(page => page.id !== id);
    const open = new Set(remaining.map(page => page.id));
    const recent = [...this.pages.keys()].reverse().find(key => open.has(key));
    if (recent) return recent;
    const group = pages.find(page => page.id === id)?.group;
    return remaining.find(page => page.group === group)?.id ?? "overview";
  }
  // Only an intentional navigation creates a step. Scrolling and selecting
  // are updates to the current stop until the next such navigation.
  visit(from: Stop, to: Stop) {
    if (addressKey(from) === addressKey(to)) return false;
    this.previous = [...this.previous.slice(1 - maximumSteps), snapshot(from)];
    this.next = [];
    return true;
  }
  move(direction: "previous" | "next", current: Stop) {
    const target = this[direction].pop();
    if (!target) return;
    this[direction === "previous" ? "next" : "previous"].push(
      snapshot(current),
    );
    return snapshot(target);
  }
  // An explicit return may cross both the member table and its chart. Keep
  // Forward usable and never skip a different edition, object or visit.
  leaveDetail(kind: "table" | "citation", current: Stop) {
    const previous = this.previous.at(-1);
    if (!previous || previous.id !== current.id || previous.records || previous.source ||
        previous.sample || previous.via !== current.via || figureTable(previous)) return;
    const from = current.page;
    const to = previous.page;
    if (kind === "table") {
      const table = figureTable(current);
      if (!table || from.kind !== to.kind) return;
      if (from.kind === "report" && to.kind === "report") {
        if (!from.citation || from.report !== to.report ||
            JSON.stringify(from.citation.target) !== JSON.stringify(to.citation?.target)) return;
      } else {
        const file = fileAt(to);
        if (file?.run_id !== table.run || file.artifact_name !== table.file ||
            ("digest" in to && to.digest && to.digest !== table.sha256)) return;
      }
      this.move("previous", current);
      return;
    }
    if (from.kind !== "report" || !from.citation || to.kind !== "report" || from.report !== to.report) return;
    if (to.citation) {
      if (!figureTable(current) || JSON.stringify(to.citation.target) !== JSON.stringify(from.citation.target)) return;
      this.move("previous", current);
      this.leaveDetail("citation", previous);
    } else this.move("previous", current);
  }
  close(stop: Stop) {
    const saved = snapshot({ ...stop, records: undefined, source: undefined, sample: undefined });
    this.closed = [
      saved,
      ...this.closed.filter((item) => item.id !== stop.id),
    ].slice(0, maximumClosed);
    this.pages.delete(stop.id);
    return saved;
  }
  opened(id: string) {
    if (this.closed.some((item) => item.id === id))
      this.closed = this.closed.filter((item) => item.id !== id);
  }
  discard(id: string) {
    this.pages.delete(id);
    this.closed = this.closed.filter((p) => p.id !== id);
    this.previous = this.previous.filter((p) => p.id !== id);
    this.next = this.next.filter((p) => p.id !== id);
  }
  atDestination(current: Stop) {
    // Closing the active tab selects the most recent open page, which
    // can be ahead of us if we reached the closed tab by going back.
    const address = addressKey(current);
    for (const path of [this.previous, this.next]) {
      const adjacent = path.at(-1);
      if (adjacent && addressKey(adjacent) === address) path.pop();
    }
  }
  save(
    book: BrowserDrafts,
    research: string,
    view: ViewState,
    active: string,
    opened: Set<string>,
    unedited: ProcessingPage[],
    changes?: GraphStamp,
  ) {
    const { continuity: _shared, ...local } = view;
    const pages = [...this.pages.values()].filter(
      (p) => p.id === "overview" || opened.has(p.id),
    );
    const state: WindowReading = {
      research,
      view: local,
      active,
      pages,
      previous: this.previous,
      next: this.next,
      closed: this.closed,
      unedited,
      changes,
    };
    // Retain the active reader first when the browser is short of space.
    // Never truncate a selection to fit as that would change its meaning.
    if (book.write("reader", research, state) === false) {
      const current = pages.filter(
        (p) => p.id === active || p.id === "overview",
      );
      book.write("reader", research, {
        ...state,
        pages: current,
        previous: [],
        next: [],
        closed: [],
      });
    }
  }
}

// Opening a shared reading address should not import another window's open
// pages, candidate searches, current discussion, or unsent selections.
function sharedAddress(research: Research): Stop | undefined {
  const view = research.view;
  const place = view.reading_place?.report;
  if (place)
    return {
      id: "report",
      title: "研究报告",
      page: { kind: "report", report: place.report_id, place },
    };
  switch (view.center) {
    case "analysis": {
      const analysis = research.analyses?.find(
        (a) => a.id === view.active_analysis_id,
      );
      const { analysis_section, code_reading, analysis_scroll } = view;
      if (analysis) {
        if (
          code_reading &&
          !analysis.code_run_ids.includes(code_reading.run_id)
        )
          return;
        return {
          id: analysis.id,
          title: analysis.title,
          page: {
            kind: "analysis",
            reading: { analysis_section, code_reading, analysis_scroll },
          },
        };
      }
      if (!view.active_analysis_id && code_reading?.artifact_name)
        return {
          id: "reading",
          title: code_reading.artifact_name,
          page: {
            kind: "reading",
            position: {
              kind: "code",
              ...code_reading,
              scroll: analysis_scroll ?? 0,
            },
          },
        };
      break;
    }
    case "processing": {
      const draft = research.processing_drafts?.find(
        (d) => d.id === view.active_processing_id,
      );
      if (draft?.revision)
        return {
          id: draft.id,
          title: draft.title,
          page: { kind: "processing", mode: draft.mode, from: null },
        };
      break;
    }
    case "exploration": {
      const page = view.explorations?.find(
        (p) => p.id === view.active_exploration_id,
      );
      if (page)
        return {
          id: page.id,
          title: page.title,
          page: { kind: "exploration", page },
        };
      break;
    }
    case "source":
      if (view.reader)
        return {
          id: "overview",
          title: "研究图",
          source: view.reader,
          page: { kind: "graph", location: { explicit: false, reader: {} } },
        };
  }
}

export function startReading(
  research: Research,
  book?: BrowserDrafts,
  explicit = false,
) {
  const record = book?.read<WindowReading>("reader", research.id);
  const shared = research.view;
  const ready =
    record?.research === research.id &&
    record.view &&
    Array.isArray(record.pages) &&
    Array.isArray(record.previous) &&
    Array.isArray(record.next) &&
    Array.isArray(record.closed);
  const saved = ready ? record : undefined;
  const empty =
    !saved ||
    (saved.active === "overview" &&
      !saved.pages.some((p) => p.sample) &&
      !saved.previous.length &&
      !saved.next.length &&
      !saved.closed.length &&
      !saved.pages.some((p) => p.id !== "overview"));
  const resume = !explicit && empty ? sharedAddress(research) : undefined;
  // A shared bookmark is not a local navigation stack. Restore the research's
  // latest bookmark even when the local reader has an older place open.
  const first: ViewState = saved?.view ?? {
    center: "overview",
    inspector: "assistant",
    reading_place: { reviewed_changes: shared.reading_place?.reviewed_changes },
  };
  const view: ViewState = { ...first, continuity: shared.continuity };
  const drafts = research.processing_drafts ?? [];
  const editors = [
    ...drafts,
    ...(saved?.unedited ?? []).filter(
      (page) => !page.revision && !drafts.some((other) => other.id === page.id),
    ),
  ].map((page) => {
    const at = saved?.pages.find((stop) => stop.id === page.id)?.page;
    if (at?.kind !== "processing") return page;
    return { ...page, mode: at.mode, source_exploration_id: at.from };
  });
  let notice = "";
  if (view.open_processing_ids) {
    view.open_processing_ids = view.open_processing_ids.filter((id) =>
      editors.some((page) => page.id === id),
    );
    if (
      view.active_processing_id &&
      !view.open_processing_ids.includes(view.active_processing_id)
    ) {
      view.active_processing_id = null;
      if (view.center === "processing") {
        view.center = "overview";
        notice = "上次编辑的草稿已放弃。已保存的材料仍可从全部材料查看。";
      }
      if (view.reader_return === "processing") view.reader_return = "overview";
    }
  }
  return { saved, resume, view, editors, notice };
}
