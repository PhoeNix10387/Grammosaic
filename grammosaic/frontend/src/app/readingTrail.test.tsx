// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { CodeArtifactPreview } from "../features/code/CodeArtifactPreview";
import type { Research, ViewState } from "../shared/api/client";
import type { CodeRunSummary } from "../shared/api/code";
import { BrowserDrafts } from "../shared/browserDrafts";
import { ProcessingEdits } from "../shared/processingEdits";
import { ReaderChanges, ReaderPlaceProvider, useReaderControls } from "../shared/readerPlace";
import { useReadingTrail } from "./useReadingTrail";
import { ReadingControls } from "./ReadingControls";
import {
  cannotReopen,
  citedReport,
  ReadingTrail,
  savedDigest,
  startReading,
  stopName,
  type Stop,
  type WindowReading,
} from "./readingTrail";

const graph: Stop = {
  id: "overview",
  title: "研究图",
  page: {
    kind: "graph",
    location: { explicit: true, question: "within", reader: {} },
  },
};
const reading = (n: number) => ({
  run_id: "earlier",
  artifact_name: "summary.csv",
  row_indices: [n - 1],
});
const row = (n: number): Stop => ({
  id: "analysis",
  title: "分语系比较",
  via: "within",
  page: {
    kind: "analysis",
    digest: "original",
    reading: { analysis_section: "results", code_reading: reading(n) },
  },
});
const view: ViewState = {
  center: "analysis",
  inspector: "assistant",
  active_analysis_id: "analysis",
  open_analysis_ids: ["analysis"],
  code_reading: reading(7),
};

it("selects the most recent open reader after reloading, with a sibling fallback for unvisited pages", () => {
  const pages = [
    { id: "analysis", group: "analyses" },
    { id: "earlier", group: "analyses" },
    { id: "candidates", group: "materials" },
    { id: "report", group: "reports" },
  ] as const;
  const book = new BrowserDrafts("visits");
  const trail = new ReadingTrail();
  expect(trail.afterClose("analysis", pages)).toBe("earlier");
  expect(trail.afterClose("candidates", pages)).toBe("overview");
  trail.remember(graph);
  trail.remember(row(3));
  trail.remember({ id: "candidates", title: "查找变量", page: { kind: "candidates", position: undefined } });
  trail.remember(row(7));
  trail.remember({ id: "report", title: "研究报告", page: { kind: "report" } });
  trail.save(book, "visit", view, "report", new Set(pages.map(page => page.id)), []);
  const restored = new ReadingTrail(book.read<WindowReading>("reader", "visit"));
  expect(restored.afterClose("candidates", pages.slice(0, 3))).toBe("analysis");
  expect(restored.afterClose("earlier", pages.slice(1, 3))).toBe("candidates");
  expect(restored.afterClose("analysis", pages)).toBe("report");
  restored.remember(graph);
  expect(restored.afterClose("candidates", pages.slice(2, 3))).toBe("overview");
  expect(restored.afterClose("analysis", pages.slice(0, 3))).toBe("candidates");
});
const research = {
  id: "study",
  view,
  materials: [],
  analyses: [{ id: "analysis", code_run_ids: ["earlier", "later"] }],
} as unknown as Research;

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
});

it("saves changes inside a sample reader without navigating or unloading the page", () => {
  vi.useFakeTimers();
  const book = new BrowserDrafts("linguist");
  const edits = new ProcessingEdits("study", [], vi.fn());
  function Group() {
    const [, choose] = useReaderControls("compare", { reference: "" });
    return <button onClick={() => choose({ reference: "89A-1" })}>选参照组</button>;
  }
  function Window() {
    const trail = useReadingTrail({
      book,
      research: "study",
      view: { ...view, center: "overview" },
      current: { ...graph, sample: { kind: "common_sample", id: "sample:87-89" } },
      processing: edits,
      opened: [],
      restore: vi.fn(),
      unavailable: () => undefined,
      captureRecords: () => undefined,
      warn: vi.fn(),
    });
    return (
      <ReaderChanges.Provider value={trail.saveSoon}>
        <ReaderPlaceProvider value={trail.cursors(graph.id)}>
          <Group />
        </ReaderPlaceProvider>
      </ReaderChanges.Provider>
    );
  }
  render(<Window />);
  vi.advanceTimersByTime(500);
  const write = vi.spyOn(book, "write");
  fireEvent.click(screen.getByText("选参照组"));
  fireEvent.click(screen.getByText("选参照组"));
  expect(write).not.toHaveBeenCalled();
  vi.advanceTimersByTime(500);
  expect(write).toHaveBeenCalledTimes(1);
  const { saved, resume } = startReading(research, book);
  expect(resume).toBeUndefined();
  expect(saved?.pages[0]).toMatchObject({
    sample: { id: "sample:87-89" },
    cursors: { compare: { reference: "89A-1" } },
  });
});

it("keeps the same CSV's row, scroll, and sort as they were before child layout effects changed them", () => {
  const edits = new ProcessingEdits("study", [], vi.fn());
  function Reader() {
    const [stop, set] = useState(row(7));
    const trail = useReadingTrail({
      research: "study",
      view,
      processing: edits,
      current: stop,
      opened: ["analysis"],
      restore: set,
      unavailable: () => undefined,
      captureRecords: () => undefined,
      warn: vi.fn(),
    });
    return (
      <>
        <button
          onClick={() => {
            trail.begin();
            set(row(8));
          }}
        >
          第八行
        </button>
        <button onClick={() => trail.move("previous")} disabled={!trail.back}>
          上一步
        </button>
        <button onClick={() => trail.move("next")} disabled={!trail.forward}>
          下一步
        </button>
        <ReaderPlaceProvider value={trail.cursors(stop.id)}>
          <CodeArtifactPreview
            key={trail.version(stop.id)}
            name="summary.csv"
            url="/summary"
            sha256="original"
            runId="earlier"
            researchId="study"
            mediaType="text/csv"
            text={
              "score\n" +
              Array.from({ length: 90 }, (_, i) => 90 - i).join("\n")
            }
            rowIndices={
              stop.page.kind === "analysis"
                ? stop.page.reading.code_reading?.row_indices
                : undefined
            }
          />
        </ReaderPlaceProvider>
      </>
    );
  }
  render(<Reader />);
  const click = (name: string) =>
    fireEvent.click(screen.getByRole("button", { name }));
  const frame = () => screen.getByRole("table").parentElement!;
  const chosen = (n: number) =>
    screen.getByRole("checkbox", {
      name: "选择第 " + n + " 条记录",
    }) as HTMLInputElement;
  const first = () =>
    screen
      .getByRole("table")
      .querySelector("tbody tr")
      ?.getAttribute("data-row-index");
  click("score");
  fireEvent.scroll(frame(), { target: { scrollTop: 337, scrollLeft: 166 } });
  expect(first()).toBe("89");
  expect(chosen(7).checked).toBe(true);
  click("第八行");
  expect(chosen(8).checked).toBe(true);
  expect(first()).toBe("0");
  fireEvent.scroll(frame(), { target: { scrollTop: 42, scrollLeft: 9 } });
  click("上一步");
  expect(chosen(7).checked).toBe(true);
  expect(first()).toBe("89");
  expect([frame().scrollTop, frame().scrollLeft]).toEqual([337, 166]);
  expect(screen.getByText("上一步")).toHaveProperty("disabled", true);
  click("下一步");
  expect(chosen(8).checked).toBe(true);
  expect(first()).toBe("0");
  expect([frame().scrollTop, frame().scrollLeft]).toEqual([42, 9]);
});

it("distinguishes shared results by question, original run, member role and complete reference group", () => {
  const trail = new ReadingTrail();
  const mark = (
    n: number,
    role: "numerator" | "remainder" = "numerator",
  ): Stop => ({
    ...row(7),
    page: {
      kind: "analysis",
      reading: {
        code_reading: {
          run_id: "earlier",
          artifact_name: "figure.view.json",
          selection_ids: ["postnominal"],
          member_focus: {
            role,
            run_id: "earlier",
            artifact_name: "languages.csv",
            row_indices: Array.from({ length: 58 }, (_, i) => i),
            reference_rows: Array.from({ length: n }, (_, i) => i),
          },
        },
      },
      original: "都在名词后",
    },
  });
  const small = mark(93);
  const all = mark(510);
  expect(trail.visit(small, all)).toBe(true);
  expect(stopName(trail.previous[0])).toBe(
    "都在名词后 这一档 58 行，参照 93 行",
  );
  expect(stopName(all)).toContain("参照 510 行");
  expect(stopName(mark(510, "remainder"))).toContain("组内其余");
  expect(trail.visit(all, { ...all, via: "overall" })).toBe(true);
  expect(trail.visit(all, { ...all, cursors: { zoom: { level: 2 } } })).toBe(
    false,
  );
  const run = (id: string, sha256 = "original") =>
    ({
      id,
      research_id: "study",
      artifacts: [{ name: "summary.csv", sha256 }],
    }) as CodeRunSummary;
  expect(cannotReopen(row(7), research, [run("later")], false)).toContain(
    "找不到",
  );
  expect(
    cannotReopen(
      row(7),
      research,
      [run("earlier", "changed"), run("later")],
      false,
    ),
  ).toContain("找不到");
  expect(
    cannotReopen(row(7), research, [run("later"), run("earlier")], false),
  ).toBeUndefined();
});

it("keeps a file's identity across row changes, but never borrows it for a different run or table", () => {
  const original = row(7).page;
  const standalone: Stop["page"] = {
    kind: "reading",
    position: { kind: "code", ...reading(7), scroll: 0 },
    digest: "original",
  };
  for (const page of [original, standalone]) {
    expect(savedDigest(page, reading(8))).toBe("original");
    expect(
      savedDigest(page, { ...reading(7), run_id: "later" }),
    ).toBeUndefined();
    expect(
      savedDigest(page, { ...reading(7), artifact_name: "counts.csv" }),
    ).toBeUndefined();
    expect(savedDigest(page, null)).toBeUndefined();
  }
});

it("captures the clicked passage in the same event, before the rendered bookmark catches up", () => {
  const passage = {report_id: "first", scroll: 1289, anchor: 64, top: 302};
  let latest = { ...passage, scroll: 0, anchor: -1 };
  const restore = vi.fn();
  const edits = new ProcessingEdits("study", [], vi.fn());
  function Reader() {
    const [stop, set] = useState<Stop>({
      id: "report", title: "旧版",
      page: { kind: "report", report: "first", place: latest },
    });
    const trail = useReadingTrail({
      research: "study", view, processing: edits, current: stop,
      opened: ["report", "analysis"], restore, unavailable: () => undefined,
      captureRecords: () => undefined, captureReport: () => latest, warn: vi.fn(),
    });
    return <>
      <button onClick={() => { latest = passage; trail.begin(); set(row(1)); }}>查看所引原件</button>
      <button onClick={() => trail.move("previous")}>返回所引段落</button>
    </>;
  }
  render(<Reader />);
  fireEvent.click(screen.getByText("查看所引原件"));
  fireEvent.click(screen.getByText("返回所引段落"));
  expect(restore.mock.calls[0][0].page).toEqual({kind:"report", report:"first", place:passage});
});

it("returns through a figure's member list without discarding another report edition", () => {
  const edition = (report: string): Stop => ({id:"report", title:"研究报告", page:{kind:"report",report}});
  const chart = (table = false): Stop => ({
    id: "report", title:"初稿", page: {
      kind: "report", report:"first", citation: {
        reportId:"first", target:{kind:"code", id:"run", artifact_name:"plot.view.json"},
        pin: {research:"study", label:"图表", reference:{kind:"code", run_id:"run", artifact_name:"plot.view.json"},
          cursors: table ? {figureTable:{run:"run", file:"plot.view.json", sha256:"v",
            source:{basis:"group",kind:"member"}}} : {}},
      },
    },
  });
  const trail = new ReadingTrail();
  const first = edition("first"), second = edition("second");
  trail.visit(second, first);
  trail.visit(first, chart());
  trail.visit(chart(), chart(true));
  expect(stopName(chart(true))).toBe("成员名单");
  trail.leaveDetail("citation", chart(true));
  expect(trail.previous).toEqual([second]);
  expect(trail.move("next", first)).toEqual(chart());
  expect(trail.move("next", chart())).toEqual(chart(true));
  trail.leaveDetail("table", chart(true));
  expect(trail.previous).toEqual([second, first]);
  trail.leaveDetail("citation", chart());
  expect(trail.previous).toEqual([second]);
  trail.leaveDetail("citation", chart());
  expect(trail.previous).toEqual([second]);
});

it("an explicit return from a table consumes just its own chart even if the reader changed the subset", () => {
  const trail = new ReadingTrail();
  const table: Stop = {...row(3), cursors: {figureTable: {run:"earlier", file:"summary.csv", sha256:"original"}}};
  trail.visit(graph, row(7));
  trail.visit(row(7), table);
  trail.leaveDetail("table", {...table, cursors:{figureTable:{...table.cursors!.figureTable!, sha256:"other"}}});
  expect(trail.previous.at(-1)).toEqual(row(7));
  trail.leaveDetail("table", table);
  expect(trail.previous).toEqual([graph]);
  expect(trail.move("next", row(3))).toEqual(table);
});

it("names the destination of a report citation even when the section and file are unchanged", () => {
  function citation(n: number): Stop {
    const { run_id, ...locator } = reading(n);
    return {
      id: "report",
      title: "研究报告",
      page: {
        kind: "report",
        report: "edition",
        citation: {
          reportId: "edition",
          pin: {
            research: "study",
            label: "表中 1 行",
            reference: { kind: "code", run_id, ...locator },
          },
          target: { kind: "code", id: run_id, ...locator },
        },
      },
    };
  }
  const trail = new ReadingTrail();
  expect(trail.visit(citation(7), citation(8))).toBe(true);
  expect(stopName(trail.previous[0])).toBe("报告引注「summary.csv 第 7 行」");
  trail.move("previous", citation(8));
  expect(stopName(trail.next[0])).toBe("报告引注「summary.csv 第 8 行」");
  expect(citedReport(citation(7), row(7).page)).toBe("edition");
  expect(citedReport(citation(7), graph.page)).toBeUndefined();
  expect(citedReport(citation(7), {
    kind: "analysis", reading: { code_reading: { ...reading(7), run_id: "other" } },
  })).toBeUndefined();
  expect(citedReport(citation(7), {
    kind: "analysis", reading: { code_reading: { ...reading(7), artifact_name: "other.csv" } },
  })).toBeUndefined();
  expect(citedReport(citation(7), {
    kind: "analysis", reading: { code_reading: reading(7), analysis_section: "method" },
  })).toBeUndefined();
});

it("keeps pins and both reading paths independent, and only forgets a deliberately discarded editor", () => {
  const trail = new ReadingTrail();
  const pinned: Stop = {
    ...row(7),
    pin: {
      research: "study",
      label: "表中 1 行",
      reference: { kind: "code", ...reading(2), artifact_name: "counts.csv" },
      cursors: { table: { top: 80 } },
    },
  };
  const editor: Stop = {
    id: "edit",
    title: "语序草稿",
    page: { kind: "processing", mode: "transform" },
  };
  trail.visit(graph, editor);
  trail.visit(editor, pinned);
  trail.close(pinned);
  pinned.pin!.cursors!.table = { top: 0 };
  expect(trail.closed[0].pin?.cursors?.table).toEqual({ top: 80 });
  expect(trail.move("previous", pinned)).toEqual(editor);
  trail.close(editor);
  trail.discard("edit");
  expect(trail.closed.map((x) => x.id)).toEqual(["analysis"]);
  expect(trail.previous).toEqual([graph]);
  expect(trail.next).toEqual([pinned]);
  trail.visit(graph, row(8));
  expect(trail.next).toEqual([]);
  trail.atDestination(graph);
  expect(trail.previous).toEqual([graph]);
});

it("skips the page already displayed after closing a tab reached by going back", () => {
  const trail = new ReadingTrail();
  const editor: Stop = {
    id: "edit",
    title: "语序草稿",
    page: { kind: "processing", mode: "transform" },
  };
  trail.visit(graph, editor);
  trail.visit(editor, row(7));
  trail.visit(row(7), row(8));
  trail.move("previous", row(8));
  trail.move("previous", row(7));
  trail.close(editor);
  trail.atDestination(row(7));
  expect(trail.next).toEqual([row(8)]);
  expect(trail.previous).toEqual([graph]);
  expect(trail.closed).toEqual([editor]);
});

it("restores this window's question and row with the current shared bookmark, independently of the last server position", () => {
  const one = new BrowserDrafts("one");
  const trail = new ReadingTrail();
  trail.visit(graph, row(7));
  trail.pages.set("analysis", row(7));
  trail.save(
    one,
    "study",
    { ...view, continuity: { version: "research-continuity-v1" } },
    "analysis",
    new Set(["analysis"]),
    [],
  );
  const remote = {
    ...research,
    view: {
      ...view,
      code_reading: reading(8),
      continuity: { version: "research-continuity-v1" as const, reading: null },
    },
  };
  const own = startReading(remote, new BrowserDrafts("one"));
  expect(own.view.code_reading).toEqual(reading(7));
  expect(own.view.continuity).toEqual(remote.view.continuity);
  expect(own.saved?.previous).toEqual([graph]);
  expect(own.saved?.view).not.toHaveProperty("continuity");
  expect(one.hasDrafts()).toBe(false);
  sessionStorage.clear();
  const second = startReading(remote, new BrowserDrafts("one"));
  expect(second.view.center).toBe("overview");
  expect(second.saved).toBeUndefined();
  expect(second.resume?.page).toMatchObject({
    kind: "analysis",
    reading: { code_reading: reading(8) },
  });
  expect(startReading(remote, undefined, true).resume).toBeUndefined();
  expect(startReading(remote, new BrowserDrafts("two")).saved).toBeUndefined();
  one.removeResearch("study");
  trail.save(one, "study", view, "analysis", new Set(["analysis"]), []);
  expect(one.read("reader", "study")).toBeUndefined();
});

it("restores a message's selection and original adoption after the same material is edited", () => {
  const input = {
    id: "material:GB059", name: "语法特征",
    measurement: { id: "grambank:GB059", sha256: "original" },
    scope: { kind: "language" as const },
    adoption: { id: "material:GB059", digest: "a".repeat(64) },
  };
  const page = {
    id: "exploration:one", title: "消息中所选",
    reference: {
      kind: "exploration" as const, object_keys: ["language:one"],
      query: { variables: [input.id], input_materials: [input], offset: 0, limit: 100 },
    },
  };
  const stop: Stop = { id: page.id, title: page.title, page: { kind: "exploration", page } };
  const saved: ViewState = {
    center: "exploration", inspector: "assistant",
    active_exploration_id: page.id, explorations: [page],
  };
  const trail = new ReadingTrail();
  trail.pages.set(page.id, stop);
  trail.save(new BrowserDrafts("one"), research.id, saved, page.id, new Set([page.id]), []);
  const current = {
    ...research, view: saved,
    materials: [{ ...input, included_codes: ["GB059-1"],
      adoption: { id: input.id, digest: "b".repeat(64) } }],
  };
  const local = startReading(current, new BrowserDrafts("one"));
  expect(local.view.explorations).toEqual([page]);
  expect(local.saved?.pages).toEqual([stop]);
  expect(startReading(current).resume).toEqual(stop);
  expect(cannotReopen(stop, current, [], false)).toBeUndefined();
  expect(current.materials[0].included_codes).toEqual(["GB059-1"]);
});

it("relinquishes old stops before compromising a selection or an unsent message on a full disk", () => {
  const book = new BrowserDrafts("a");
  const trail = new ReadingTrail();
  trail.visit(
    { ...row(8), cursors: { query: { search: "very large history" } } },
    row(7),
  );
  trail.pages.set("analysis", row(7));
  const put = Storage.prototype.setItem;
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (
    this: Storage,
    k,
    v,
  ) {
    if (
      v.includes("very large history") ||
      (k.includes('"question"') &&
        Object.keys(localStorage).some((key) => key.includes('"reader"')))
    )
      throw new DOMException("full", "QuotaExceededError");
    put.call(this, k, v);
  });
  trail.save(book, "study", view, "analysis", new Set(["analysis"]), []);
  const local = book.read<WindowReading>("reader", "study");
  expect(local?.previous).toEqual([]);
  expect(local?.view.code_reading).toEqual(reading(7));
  book.write("question", "study", { text: "未发送" });
  expect(book.status()).toBe("enabled");
  expect(book.read("question", "study")).toEqual({ text: "未发送" });
});

it("offers only the accessible original on another device, never an entire prior desktop", () => {
  const elsewhere = {
    ...research,
    view: {
      ...view,
      open_analysis_ids: ["analysis", "another"],
      open_processing_ids: ["other-editor"],
      candidates: { task_id: "previous", query: "另一窗口的检索词" },
      reading_place: { discussion: { task_id: "old" } },
    },
  } as unknown as Research;
  const start = startReading(elsewhere);
  expect(start.view.center).toBe("overview");
  expect(JSON.stringify(start)).not.toMatch(
    /另一窗口|other-editor|another|old/,
  );
  expect(start.resume?.page).toMatchObject({
    kind: "analysis",
    reading: { code_reading: reading(7) },
  });
  expect(startReading({ ...elsewhere, analyses: [] }).resume).toBeUndefined();
  expect(
    startReading({
      ...elsewhere,
      view: { ...view, center: "processing", active_processing_id: "orphan" },
    }).resume,
  ).toBeUndefined();
  const book = new BrowserDrafts("first");
  const trail = new ReadingTrail();
  const changes = {
    research: "study",
    questions: {},
    judgments: {},
    analyses: {},
    reports: ["published"],
  };
  trail.pages.set("overview", graph);
  trail.save(book, "study", start.view, "overview", new Set(), [], changes);
  const reloaded = startReading(elsewhere, book);
  expect(reloaded.resume?.page).toEqual(start.resume?.page);
  expect(reloaded.saved?.changes).toEqual(changes);
  expect(
    startReading(elsewhere, new BrowserDrafts("second")).saved,
  ).toBeUndefined();
});

it("restores the local scope tab over the latest saved coding without reviving a discarded editor", () => {
  const book = new BrowserDrafts("account");
  const trail = new ReadingTrail();
  const editor: Stop = {
    id: "one",
    title: "语序",
    page: { kind: "processing", mode: "scope", from: "exploration" },
  };
  trail.pages.set("one", editor);
  const opened: ViewState = {
    center: "processing",
    inspector: "assistant",
    open_processing_ids: ["one"],
    active_processing_id: "one",
  };
  trail.save(book, "study", opened, "one", new Set(["one"]), []);
  const current = startReading(
    {
      ...research,
      processing_drafts: [
        {
          id: "one",
          revision: 3,
          title: "语序",
          material_ids: ["wals-81a"],
          mode: "transform",
          draft: { editor: "新编码" },
          source_exploration_id: "other",
        },
      ],
    },
    book,
  );
  expect(current.editors).toEqual([
    expect.objectContaining({
      id: "one",
      revision: 3,
      mode: "scope",
      draft: { editor: "新编码" },
      source_exploration_id: "exploration",
    }),
  ]);
  expect(JSON.stringify(book.read("reader", "study"))).not.toContain("新编码");
  const discarded = startReading({ ...research, processing_drafts: [] }, book);
  expect(discarded.view).toMatchObject({
    center: "overview",
    open_processing_ids: [],
    active_processing_id: null,
  });
  expect(discarded.notice).toContain("已放弃");
  expect(discarded.editors).toEqual([]);
});

it("keeps generated chart names and opaque identifiers out of navigation labels", () => {
  const run_id = "050fc9d426334e85b50fb48be7fe8a0e";
  const chart = "chart-f4084921082e479d9b5c0387bc280022.view.json";
  const title = "形容词和基数词在名词的哪一边？";
  const citation = (artifact_name: string, artifactTitle?: string): Stop => ({
    id: "report",
    title: "研究报告",
    page: {
      kind: "report",
      citation: {
        reportId: "edition",
        pin: {
          research: "study",
          label: "图表",
          artifactTitle,
          reference: { kind: "code", run_id, artifact_name },
        },
        target: { kind: "code", id: run_id, artifact_name },
      },
    },
  });
  const back = citation(chart, title);
  const restore = vi.fn();
  function Navigation() {
    const trail = useReadingTrail({
      research: "study",
      view,
      current: graph,
      processing: new ProcessingEdits("study", [], vi.fn()),
      opened: [],
      initial: {
        research: "study", view, active: graph.id, pages: [graph],
        previous: [back], next: [row(7)], closed: [],
      },
      restore,
      unavailable: () => undefined,
      captureRecords: () => undefined,
      warn: vi.fn(),
    });
    return <ReadingControls trail={trail} />;
  }
  render(<Navigation />);
  const name = "返回报告引注「" + title + "」";
  const button = screen.getByRole("button", { name });
  expect(button.title).toBe(name);
  expect(screen.getByRole("button", { name: "前进到summary.csv 第 7 行" }).title).toBe("前进到summary.csv 第 7 行");
  fireEvent.click(button);
  expect(restore).toHaveBeenCalledWith(back, false);
  expect(stopName(citation(chart))).toBe("报告引注「原图」");
  expect(stopName(citation(chart, run_id))).toBe("报告引注「原图」");
  expect(stopName(citation(chart, "49b44b9b-3c2c-551c-af32-69ece9281672"))).toBe("报告引注「原图」");
  expect(stopName(citation(run_id + ".science.json"))).toBe("报告引注「计算结果」");
  const page: Stop["page"] = {
    kind: "analysis",
    reading: { code_reading: { run_id, artifact_name: chart, selection_ids: ["bar"] } },
  };
  expect(stopName({ ...row(7), page })).toBe("原图 图中选区（1 项）");
  expect(stopName({ ...row(7), page: { ...page, original: title } })).toBe(title + " 图中选区（1 项）");
  expect(stopName(row(7))).toBe("summary.csv 第 7 行");
});
