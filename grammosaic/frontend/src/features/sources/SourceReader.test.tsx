// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SourceReader } from "./SourceReader";
import { request } from "../../shared/api/client";
import type { Study } from "../../shared/study";
vi.mock("../../shared/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../shared/api/client")>()),
  request: vi.fn(),
}));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {} }));
vi.mock("pdfjs-dist/build/pdf.worker.min.mjs?url", () => ({
  default: "/mock-pdf-worker.mjs",
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const reader = {
  document_id: "doc/1",
  release: "fixed-release",
  identity: "unit:1",
  offset: 30,
  scroll: 28,
  mode: "text",
  page: 1,
  zoom: 1,
};
const source = {
  source: { title: "Source title" },
  content: { units: [{ id: "unit:1", text: "Original passage", page: 4 }] },
};
const makeStudy = (document_id = reader.document_id) =>
  ({
    server: { id: "owned" },
    context: {
      reader: { ...reader, document_id },
      reader_return: "candidates",
    },
    updateContext: vi.fn(),
  }) as unknown as Study;
it("keeps every requested prose neighbor across intervening notes, including its PDF page and discussion target", async () => {
  const hit = {
    id: reader.identity, pages: [9], text: "Main hit",
    previous_id: "note", next_id: "figure",
  };
  const previous = {id: "chunk:before", pages: [8,9], direction: "previous", text: "Earlier prose"};
  const next = {id: "chunk:after", pages: [10], direction: "next", text: "Later prose"};
  const related = {id: "unit:table", page: 29, text: "Related table"};
  const book = {title: "Paper", work_id: "work"};
  vi.mocked(request).mockResolvedValueOnce({
    source: book,
    content: {hit, adjacent_blocks: [next, previous], related_units: [related]},
  }).mockResolvedValueOnce({source: book, content: {hit: related}});
  const study = makeStudy();
  const onPassage = vi.fn();
  const view = render(<SourceReader study={study} onPassage={onPassage} />);
  await screen.findByText("Main hit");
  expect(screen.getByRole("button", {name: "原页图像与授权"})).toBeTruthy();
  expect(request).toHaveBeenCalledTimes(1);
  const articles = screen.getAllByRole("article");
  expect(articles.map(node => node.dataset.sourceUnit)).toEqual([
    previous.id, hit.id, next.id, related.id,
  ]);
  expect(articles.filter(node => node.classList.contains("focused"))).toEqual([articles[1]]);
  expect(within(articles[0]).getByText("第 8–9 页")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "PDF 原文"}));
  expect(study.updateContext).toHaveBeenLastCalledWith({
    reader: {...reader, mode: "pdf", page: 9},
  });
  fireEvent.click(within(articles[3]).getByRole("button", {name: "定位此处"}));
  const selected = {...reader, identity: related.id, scroll: 0, offset: 0, page: 29};
  expect(study.updateContext).toHaveBeenLastCalledWith({reader: selected});
  view.rerender(<SourceReader study={{
    ...study, context: {...study.context, reader: selected},
  } as Study} onPassage={onPassage} />);
  await waitFor(() => expect(onPassage).toHaveBeenLastCalledWith({
    kind: "literature", work_id: "work", document_id: reader.document_id,
    release: reader.release, identity: related.id,
  }));
  expect(vi.mocked(request).mock.calls[1][0]).toContain("identity=unit%3Atable");
  fireEvent.click(screen.getByRole("button", {name: "返回原定位段落"}));
  expect(study.updateContext).toHaveBeenLastCalledWith({reader});
});

it("keeps a single previous paragraph on the same page ahead of the hit", async () => {
  vi.mocked(request).mockResolvedValue({
    ...source,
    content: {
      hit: {id: reader.identity, text: "Primary", pages: [9]},
      adjacent_blocks: [{id: "a", direction: "previous", text: "Before", pages: [9]}],
    },
  });
  render(<SourceReader study={makeStudy()} />);
  await screen.findByText("Primary");
  expect(screen.getAllByRole("article").map(node => node.dataset.sourceUnit))
    .toEqual(["a", reader.identity]);
});

it("keeps volume browsing distinct from its introductory heading and locates an actual table", async () => {
  const chapter = {id: "s1", title: "Introduction", anchor: "intro"};
  const other = {id: "90", title: "Chapter 90", anchor: "chapter-90"};
  const book = {title: "Atlas", source_format: "html", work_id: "whole-work"};
  const heading = {id: "unit:title", text: "Heading", chapter, navigation: "chapter", role: "heading"};
  const table = {id: "unit:90B", text: "Actual table", chapter: other, native_anchor: "table-90B"};
  vi.mocked(request).mockResolvedValueOnce({
    source: {...book, chapter}, content: {units: [heading, table]},
  }).mockResolvedValueOnce({
    source: {...book, chapter: other, publication: {
      scope: "measurement", variable_ids: ["90B"], measurements: [
        {variable_id: "90B", name: "One"}, {variable_id: "90C", name: "Two"},
      ],
    }},
    content: {hit: table},
  });
  const initial = makeStudy();
  const study = {...initial, context: {
    ...initial.context, reader: {...reader, identity: null},
  }} as Study;
  const onPassage = vi.fn();
  const view = render(<SourceReader study={study} onPassage={onPassage} />);
  await screen.findByText("章节入口，仅作定位");
  expect(screen.queryByRole("button", {name: "原页图像与授权"})).toBeNull();
  expect(document.querySelector(".reader-header strong")?.textContent).toBe("Atlas");
  expect(onPassage).toHaveBeenLastCalledWith({
    kind: "literature", work_id: "whole-work", release: reader.release,
  });
  const row = within(screen.getByText("Actual table").closest("article")!);
  expect(row.queryByText(/仅作定位/)).toBeNull();
  fireEvent.click(row.getByRole("button", {name: "查看原章"}));
  expect(study.updateContext).toHaveBeenLastCalledWith({
    reader: {...reader, identity: table.id, scroll: 0, offset: 0, mode: "pdf"},
  });
  fireEvent.click(row.getByRole("button", {name: "定位此处"}));
  const selected = {...reader, identity: table.id, scroll: 0, offset: 0};
  expect(study.updateContext).toHaveBeenLastCalledWith({reader: selected});
  const original = (mode: string) => <SourceReader study={{
    ...study, context: {...study.context, reader: {...selected, mode}},
  } as Study} onPassage={onPassage} openMeasurement={vi.fn()} />;
  view.rerender(original("text"));
  fireEvent.click(await screen.findByRole("button", {name: "关联测量"}));
  expect(screen.getByText("本段说明 90B。")).toBeTruthy();
  expect(screen.getByText("90C").closest("button")?.className).toBe("");
  expect(onPassage).toHaveBeenLastCalledWith(expect.objectContaining({identity: table.id}));
  view.rerender(original("pdf"));
  expect(screen.getByTitle("Atlas HTML 原文").getAttribute("src")).toContain("#table-90B");
});
it("leaves return navigation to the definition window when embedded", async () => {
  vi.mocked(request).mockResolvedValue(source);
  render(<SourceReader study={makeStudy()} embedded />);
  expect(await screen.findByText("Original passage")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "← 返回候选测量" })).toBeNull();
  expect(screen.getByRole("button", { name: "PDF 原文" })).toBeTruthy();
});
it("returns from related text to the entry passage and its reading position", async () => {
  vi.mocked(request).mockResolvedValue({
    ...source,
    content: {
      ...source.content,
      deferred_neighbor_ids: ["block:next"],
    },
  });
  const study = makeStudy();
  const view = render(<SourceReader study={study} embedded />);
  await screen.findByText("Original passage");
  fireEvent.click(screen.getByRole("button", { name: "展开邻近正文" }));
  expect(study.updateContext).toHaveBeenLastCalledWith({
    reader: { ...reader, identity: "block:next", offset: 0, scroll: 0 },
  });
  const expanded = {
    ...study,
    context: {
      ...study.context,
      reader: { ...reader, identity: "block:next", offset: 0, scroll: 0 },
    },
  } as unknown as Study;
  view.rerender(<SourceReader study={expanded} embedded />);
  await screen.findByText("Original passage");
  fireEvent.click(screen.getByRole("button", { name: "返回原定位段落" }));
  expect(study.updateContext).toHaveBeenLastCalledWith({ reader });
  view.rerender(<SourceReader study={makeStudy("other-document")} embedded />);
  expect(screen.queryByRole("button", { name: "返回原定位段落" })).toBeNull();
});
it("states when the source has no text units", async () => {
  vi.mocked(request).mockResolvedValue({ ...source, content: { units: [] } });
  render(<SourceReader study={makeStudy()} embedded />);
  expect(await screen.findByText("该来源没有可展示的正文单元。")).toBeTruthy();
  expect(screen.queryByText("Original passage")).toBeNull();
});
it("retries the same owned source and restores position without a write", async () => {
  let finish!: (value: typeof source) => void;
  vi.mocked(request)
    .mockRejectedValueOnce(Error("offline"))
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
  const study = makeStudy();
  render(<SourceReader study={study} />);
  await screen.findByRole("alert");
  const retry = screen.getByRole("button", { name: "重试读取" });
  retry.focus();
  fireEvent.click(retry);
  fireEvent.click(retry);
  expect(request).toHaveBeenCalledTimes(2);
  expect(vi.mocked(request).mock.calls[1][0]).toBe(
    vi.mocked(request).mock.calls[0][0],
  );
  expect(document.activeElement).toBe(retry);
  finish(source);
  await screen.findByText("Original passage");
  expect(document.querySelector(".reader-text")?.scrollTop).toBe(28);
  fireEvent.click(screen.getByRole("button", { name: "← 返回候选测量" }));
  expect(study.updateContext).toHaveBeenCalledWith({
    center: "candidates",
  });
});
it("aborts the old source and ignores its delayed success after switching", async () => {
  let old!: (value: typeof source) => void;
  vi.mocked(request)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          old = resolve;
        }),
    )
    .mockResolvedValue(source);
  const view = render(<SourceReader study={makeStudy()} />);
  const signal = vi.mocked(request).mock.calls[0][1]!.signal!;
  view.rerender(<SourceReader study={makeStudy("doc/2")} />);
  await screen.findByText("Original passage");
  expect(signal.aborted).toBe(true);
  old({
    source: { title: "Old title" },
    content: { units: [{ id: "old", text: "Old wrong passage", page: 1 }] },
  });
  await waitFor(() =>
    expect(screen.queryByText("Old wrong passage")).toBeNull(),
  );
});
it.each(["unit:another", null])(
  "does not overwrite a citation when reading a different passage in the same work (%s)",
  async (identity) => {
    vi.mocked(request).mockResolvedValue(source);
    const study = makeStudy();
    const saveContinuity = vi.fn();
    render(<SourceReader study={{
      ...study,
      saveContinuity,
      context: {
        ...study.context,
        reader_return: "overview",
        reader: { ...reader, mode: "text", identity },
        continuity: {
          version: "research-continuity-v1",
          reading: {
            ...reader, mode: "text", kind: "source",
            task_id: "original-task", reference: "result:original",
          },
          return_to: { kind: "reference", task_id: "original-task", reference: "result:prior", scroll: 0 },
        },
      },
    }} />);
    await screen.findByText("Original passage");
    expect(screen.queryByText("保存原来源阅读位置")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "← 返回研究图" }));
    expect(study.updateContext).toHaveBeenCalledWith({center: "overview"});
    expect(saveContinuity).not.toHaveBeenCalled();
  },
);

it("checkpoints original source and return identity before leaving for an original reference", async () => {
  vi.mocked(request).mockResolvedValue(source);
  const saveContinuity = vi.fn(async () => ({}));
  const study = {
    ...makeStudy(),
    saveContinuity,
    context: {
      center: "source",
      reader,
      reader_return: "analysis",
      continuity: {
        version: "research-continuity-v1",
        reading: {
          kind: "source",
          task_id: "original-task",
          reference: "source:original",
          ...reader,
        },
        return_to: {
          kind:"reference",
          task_id: "original-task",
          reference:"read:original",
          scroll: 12,
        },
      },
    },
  } as unknown as Study;
  render(<SourceReader study={study} />);
  await screen.findByText("Original passage");
  fireEvent.click(screen.getByRole("button", { name: "← 返回原引用" }));
  expect(study.updateContext).not.toHaveBeenCalled();
  await waitFor(() =>
    expect(study.updateContext).toHaveBeenCalledWith({
      center: "analysis",
      inspector: "assistant",
      inspector_collapsed: false,
    }),
  );
  expect(saveContinuity).toHaveBeenCalledWith(
    expect.objectContaining({
      reading: expect.objectContaining({
        task_id: "original-task",
        reference: "source:original",
        document_id: "doc/1",
        scroll: 28,
      }),
      return_to: {
        kind:"reference",
        task_id: "original-task",
        reference:"read:original",
        scroll: 12,
      },
    }),
  );
});

it("returns to the original calculation table with one click and retries the original save", async () => {
  vi.mocked(request).mockResolvedValue(source);
  let finish!: () => void;
  const saveContinuity = vi
    .fn()
    .mockRejectedValueOnce(Error("network unknown"))
    .mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          finish = resolve;
        }),
    );
  const target = {
kind:"code",run_id:"original-run",artifact_name:"table.csv",row_indices:[50,51],scroll:360,
  };
  const study = {
    ...makeStudy(),
    saveContinuity,
    context: {
      center: "source",
      reader,
      reader_return: "analysis",
      continuity: {
        version: "research-continuity-v1",
        reading: {
          kind: "source",
          task_id: "original-task",
          reference: "source:original",
          ...reader,
        },
        return_to: target,
      },
    },
  } as unknown as Study;
  const onResume = vi.fn();
  render(<SourceReader study={study} onResume={onResume} />);
  await screen.findByText("Original passage");
  fireEvent.click(screen.getByRole("button", { name: "← 返回原图表与数表" }));
  await screen.findByRole("alert");
  expect(study.updateContext).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "重试保存" }));
  fireEvent.click(screen.getByRole("button", { name: "返回中…" }));
  expect(saveContinuity).toHaveBeenCalledTimes(2);
  expect(saveContinuity.mock.calls[1][0]).toEqual(
    saveContinuity.mock.calls[0][0],
  );
  expect(saveContinuity.mock.calls[1][0].return_to).toEqual(target);
  finish();
  await waitFor(() => expect(onResume).toHaveBeenCalledWith(target));
  expect(study.updateContext).not.toHaveBeenCalled();
});

it("reads consecutive blocks continuously with one original page action per page", async () => {
  vi.mocked(request).mockResolvedValue({
    ...source,
    content: {
      units: [
        { id: "a", text: "First paragraph", page: 1 },
        { id: "b", text: "Second paragraph", page: 1 },
        { id: "c", text: "Third paragraph", page: 2 },
      ],
    },
  });
  const study = makeStudy();
  const onReturn = vi.fn();
  render(
    <SourceReader study={study} returnLabel="文献目录" onReturn={onReturn} />,
  );
  await screen.findByText("Second paragraph");
  expect(screen.getAllByRole("button", { name: "查看原页" })).toHaveLength(2);
  expect(
    document.querySelector('[data-source-unit="b"]')?.textContent,
  ).toContain("Second paragraph");
  fireEvent.click(screen.getAllByRole("button", { name: "查看原页" })[1]);
  expect(study.updateContext).toHaveBeenLastCalledWith({
    reader: { ...reader, mode: "pdf", page: 2 },
  });
  fireEvent.click(screen.getByRole("button", { name: "← 返回文献目录" }));
  expect(onReturn).toHaveBeenCalledOnce();
});

it("uses chapter labels and a sandboxed native HTML original", async () => {
  vi.mocked(request).mockResolvedValue({
    source: { title: "Reference book", source_format: "html" },
    content: {
      units: [
        {
          id: "unit:1",
          text: "Chapter passage",
          page: 4,
          chapter: {
            page_idx: 4,
            title: "Chapter four",
            anchor: "chapter-four",
          },
        },
      ],
    },
  });
  const study = makeStudy();
  const view = render(<SourceReader study={study} embedded />);
  expect(await screen.findByText("Chapter four")).toBeTruthy();
  expect(screen.queryByText("第 4 页")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看原章" }));
  expect(study.updateContext).toHaveBeenLastCalledWith({
    reader: { ...reader, mode: "pdf", page: 4 },
  });
  view.rerender(
    <SourceReader
      study={
        {
          ...study,
          context: {
            ...study.context,
            reader: { ...reader, mode: "pdf", page: 4 },
          },
        } as unknown as Study
      }
      embedded
    />,
  );
  const iframe = await screen.findByTitle("Reference book HTML 原文");
  expect(iframe.getAttribute("sandbox")).toBe("");
  expect(iframe.getAttribute("src")).toBe(
    "/api/researches/owned/sources/doc%2F1/file?release=fixed-release#chapter-four",
  );
});

it("loads the directory on demand, pages it, and reads the selected source offset", async () => {
  const first = {
    view: "overview",
    structure: "source_headings",
    total: 31,
    total_units: 200,
    offset: 0,
    entries: [
      { unit_id: "title:1", title: "First heading", offset: 0, page: 1 },
    ],
    next_offset: 30,
  };
  const second = {
    ...first,
    offset: 30,
    entries: [
      { unit_id: "title:31", title: "Later heading", offset: 120, page: 18 },
    ],
    next_offset: null,
  };
  vi.mocked(request).mockImplementation(async (url) => {
    const query = new URL(String(url), "https://example.test").searchParams;
    if (query.get("view") === "overview")
      return {
        ...source,
        content: query.get("offset") === "30" ? second : first,
      };
    if (query.get("offset") === "120")
      return {
        ...source,
        content: {
          units: [
            {
              id: "title:31",
              text: "Selected passage",
              page: 18,
              kind: "paragraph_title",
              role: "body",
            },
          ],
        },
      };
    return source;
  });
  const study = makeStudy();
  const view = render(<SourceReader study={study} embedded />);
  await screen.findByText("Original passage");
  expect(request).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "标题目录" }));
  await screen.findByText("First heading");
  expect(screen.getByText("根据来源中的标题整理，可能不完整。")).toBeTruthy();
  expect(study.updateContext).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "下一页目录" }));
  await screen.findByText("Later heading");
  fireEvent.click(screen.getByRole("button", { name: "上一页目录" }));
  await screen.findByText("First heading");
  fireEvent.click(screen.getByRole("button", { name: "下一页目录" }));
  fireEvent.click(await screen.findByRole("button", { name: "Later heading" }));
  const selectedReader = {
    ...reader,
    identity: null,
    offset: 120,
    scroll: 0,
    mode: "text",
    page: 18,
  };
  expect(study.updateContext).toHaveBeenLastCalledWith({
    reader: selectedReader,
  });
  expect(screen.queryByRole("navigation", { name: "阅读目录" })).toBeNull();
  view.rerender(
    <SourceReader
      study={
        {
          ...study,
          context: { ...study.context, reader: selectedReader },
        } as unknown as Study
      }
      embedded
    />,
  );
  expect(
    await screen.findByRole("heading", { name: "Selected passage" }),
  ).toBeTruthy();
  expect(screen.getByRole("button", { name: "返回原定位段落" })).toBeTruthy();
});

it("retries a directory error without replacing or moving the current passage", async () => {
  vi.mocked(request)
    .mockResolvedValueOnce(source)
    .mockRejectedValueOnce(Error("目录读取失败"))
    .mockResolvedValueOnce({
      ...source,
      content: {
        view: "overview",
        structure: "unavailable",
        total: 0,
        entries: [],
        next_offset: null,
      },
    });
  const study = makeStudy();
  render(<SourceReader study={study} embedded />);
  await screen.findByText("Original passage");
  fireEvent.click(screen.getByRole("button", { name: "标题目录" }));
  await screen.findByRole("alert");
  fireEvent.click(screen.getByRole("button", { name: "重试读取" }));
  await screen.findByText("该来源暂无可用目录，可继续浏览正文。");
  expect(vi.mocked(request).mock.calls[2][0]).toBe(
    vi.mocked(request).mock.calls[1][0],
  );
  expect(screen.getByText("Original passage")).toBeTruthy();
  expect(study.updateContext).not.toHaveBeenCalled();
});

it("opens the current HTML chapter after text pagination leaves the selected page behind", async () => {
  vi.mocked(request).mockResolvedValue({
    source: { title: "Reference book", source_format: "html" },
    content: {
      units: [
        {
          id: "later",
          text: "Later chapter passage",
          page: 9,
          chapter: {
            page_idx: 8,
            title: "Later chapter",
            anchor: "chapter-nine",
          },
        },
      ],
    },
  });
  const study = {
    ...makeStudy(),
    context: {
      ...makeStudy().context,
      reader: { ...reader, identity: null, offset: 60, mode: "pdf", page: 1 },
    },
  } as unknown as Study;
  render(<SourceReader study={study} embedded />);
  const iframe = await screen.findByTitle("Reference book HTML 原文");
  expect(iframe.getAttribute("src")).toBe(
    "/api/researches/owned/sources/doc%2F1/file?release=fixed-release#chapter-nine",
  );
});

it("closes the old document directory and aborts its request when switching documents", async () => {
  vi.mocked(request).mockImplementation(async (url) => {
    if (String(url).includes("view=overview")) return new Promise(() => {});
    return source;
  });
  const view = render(<SourceReader study={makeStudy()} embedded />);
  await screen.findByText("Original passage");
  fireEvent.click(screen.getByRole("button", { name: "标题目录" }));
  const signal = vi.mocked(request).mock.calls[1][1]!.signal!;
  expect(screen.getByRole("navigation", { name: "阅读目录" })).toBeTruthy();
  view.rerender(<SourceReader study={makeStudy("other-book")} embedded />);
  await screen.findByText("Original passage");
  expect(signal.aborted).toBe(true);
  expect(screen.queryByRole("navigation", { name: "阅读目录" })).toBeNull();
  expect(
    screen
      .getByRole("button", { name: "标题目录" })
      .getAttribute("aria-expanded"),
  ).toBe("false");
});

it("restores the entry paragraph on return from the HTML original without requesting the source again", async () => {
  vi.mocked(request).mockResolvedValue({
    ...source,
    source: { ...source.source, source_format: "html" },
  });
  const study = makeStudy();
  const view = render(<SourceReader study={study} />);
  await screen.findByText("Original passage");
  const original = { ...study, context: { ...study.context, reader: { ...reader, mode: "pdf" } } } as unknown as Study;
  view.rerender(<SourceReader study={original} />);
  expect(screen.getByTitle("Source title HTML 原文")).toBeTruthy();
  view.rerender(<SourceReader study={study} />);
  expect(document.querySelector(".reader-text")?.scrollTop).toBe(28);
  expect(request).toHaveBeenCalledTimes(1);
  expect(study.updateContext).not.toHaveBeenCalled();
});
