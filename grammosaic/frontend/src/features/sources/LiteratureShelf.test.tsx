// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Study } from "../../shared/study";
import { workspaceApi, type LiteratureMaterial } from "../../shared/api/workspace";
import { request } from "../../shared/api/client";
import { readResearchElementsDrop } from "../../shared/ResearchElement";
import { LiteratureShelf } from "./LiteratureShelf";
vi.mock("../../shared/api/workspace", () => ({
  workspaceApi: {
    addLiterature: vi.fn(async () => ({})),
    removeLiterature: vi.fn(async () => ({})),
  },
}));
vi.mock("../../shared/api/client", async (original) => ({
  ...(await original<typeof import("../../shared/api/client")>()),
  request: vi.fn(),
}));
beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.setAttribute("open", "");
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.removeAttribute("open");
    },
  });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});
const material = (index = 0) => ({
  work_id: `w${index}`,
  origin: "library" as const,
  release: "release",
  document_id: index ? null : "doc",
  title: `文献 ${index}`,
  authors: [{ family: "Li", given: "Mei" }],
  year: 2024,
  doi: null,
  file_sha256: null,
  readable: !index,
});
const setup = (count = 1, literature?: LiteratureMaterial[]) => {
  const study = {
    server: {
      id: "r",
      literature: literature ?? Array.from({ length: count }, (_, index) => material(index)),
    },
    flush: vi.fn(async () => {}),
    refresh: vi.fn(async () => {}),
  } as unknown as Study;
  const openSource = vi.fn();
  render(<LiteratureShelf study={study} openSource={openSource} />);
  return { study, openSource };
};
function catalogue(items: unknown[]) {
  vi.mocked(request).mockImplementation(async (path) =>
    path.endsWith("/release")
      ? { release: "release" }
      : { release: "release", total: items.length, items },
  );
  fireEvent.click(screen.getByRole("button", { name: "浏览文献目录" }));
}

const libraryReading = {
  origin: "library" as const,
  scope: "catalogue",
  library_work_id: "w0",
  source_id: "library:doc",
  document_id: "doc",
  release: "release",
  received: {
    readable: false,
    file_available: true,
    keyword_searchable: false,
    semantic_searchable: false,
  },
};

it("keeps an original available without a transcription on both the shelf and the catalogue", async () => {
  setup(1, [{...material(), readable: false, readings: [libraryReading]}]);
  const label = "可打开原件，暂无转录";
  expect(screen.getByText(label)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /阅读转录|回到原文位置/ })).toBeNull();
  fireEvent.click(screen.getByText("文献 0"));
  const detail = within(screen.getByRole("dialog", { name: "文献书目信息" }));
  expect(detail.getByText("原件可用，暂无转录，暂不支持正文检索")).toBeTruthy();
  expect(detail.getByRole("link", { name: "打开原件" }).getAttribute("href"))
    .toBe("/api/researches/r/sources/doc/file?release=release");
  expect(detail.queryByRole("button", { name: /阅读/ })).toBeNull();
  fireEvent.click(detail.getByRole("button", { name: "关闭窗口" }));
  catalogue([{
    work_id: "tafi", document_id: "doc:tafi", metadata: { title: "A Grammar of Tafi" },
    ...libraryReading.received,
  }]);
  const list = within(screen.getByRole("dialog", { name: "文献目录" }));
  expect((await list.findByRole("link", { name: "打开原件 A Grammar of Tafi" })).getAttribute("href"))
    .toBe("/api/researches/r/sources/doc%3Atafi/file?release=release");
  expect(list.getByText(label)).toBeTruthy();
  expect(list.queryByText(/仅书目/)).toBeNull();
  expect(list.queryByRole("button", { name: /阅读/ })).toBeNull();
});

it("opens the matched measurement and keeps a saved chapter distinct from the volume", async () => {
  const {openSource} = setup(1, [{
    ...material(), work_id: "chapter:81", title: "Word order",
    readings: [{
      ...libraryReading, received: {}, scope: "located_quotation",
      location: {id: "unit:81A", chapter: {title: "Word order"}, publication: {variable_ids: ["81A"]}},
    }],
  }]);
  fireEvent.click(screen.getByRole("button", {name: "回到原文位置 Word order"}));
  expect(openSource).toHaveBeenLastCalledWith({
    document_id: "doc", release: "release", identity: "unit:81A",
  }, "已收藏文献");
  catalogue([{
    work_id: "w0", document_id: "doc", metadata: {title: "Atlas"},
    readable: true, file_available: true, keyword_searchable: true, semantic_searchable: false,
    matched_chapters: [{
      chapter_id: "81", unit_id: "unit:81B", chapter: {title: "Word order", authors: "Dryer"},
      variable_id: "81B", name: "Two orders",
    }],
  }]);
  const list = within(screen.getByRole("dialog", { name: "文献目录" }));
  expect(await list.findByRole("button", {name: "收藏 Atlas"})).toBeTruthy();
  expect(list.queryByText("已收藏")).toBeNull();
  expect(list.getByText("原件和转录均可读")).toBeTruthy();
  fireEvent.click(list.getByText("Atlas"));
  const detail = within(screen.getByRole("dialog", {name: "文献书目信息"}));
  expect(detail.getByText("原件可用，转录可读，支持关键词检索")).toBeTruthy();
  fireEvent.click(detail.getByRole("button", {name: "关闭窗口"}));
  const match = list.getByRole("button", {name: /第 81 章.*Dryer.*81B/});
  const data = new Map<string,string>();
  const transfer = {
    setData: (type: string, value: string) => data.set(type, value),
    getData: (type: string) => data.get(type) ?? "",
    get types() {return [...data.keys()]},
  };
  fireEvent.dragStart(match, {dataTransfer: transfer});
  expect(readResearchElementsDrop(transfer)?.references).toEqual([{
    kind: "literature", work_id: "w0", document_id: "doc", release: "release", identity: "unit:81B",
  }]);
  fireEvent.click(match);
  expect(openSource).toHaveBeenLastCalledWith({
    document_id: "doc", release: "release", identity: "unit:81B",
  }, "文献目录");
  expect(list.getByRole("button", {name: /第 81 章.*Dryer.*81B/})).toBe(match);
  expect(workspaceApi.removeLiterature).not.toHaveBeenCalled();
});

it("keeps the measurement code without repeating a matching chapter title", async () => {
  setup(0);
  expect(screen.queryByRole("navigation", { name: "文献分页" })).toBeNull();
  expect(screen.queryByRole("searchbox", { name: "查找本研究文献" })).toBeNull();
  catalogue([{
    work_id: "w0", document_id: "doc", metadata: { title: "Atlas" },
    readable: true, file_available: true, keyword_searchable: true, semantic_searchable: false,
    matched_chapters: [{
      chapter_id: "81", unit_id: "unit:81A", chapter: { title: "Word order" },
      variable_id: "81A", name: "Word order",
    }],
  }]);
  const entry = await screen.findByRole("button", { name: /第 81 章.*81A Word order/ });
  expect(entry.textContent?.match(/Word order/g)).toHaveLength(1);
  expect(screen.queryByRole("navigation", { name: "文献目录分页" })).toBeNull();
});

it("only offers the active replacement when it is on another catalogue page", async () => {
  const {openSource} = setup();
  const previous = {
    work_id: "old", metadata: {title: "Old edition"}, status: "suppressed",
    canonical_work_id: "active", document_id: null, readable: false,
    canonical_work: {
      work_id: "active", status: "active", metadata: {title: "Current edition"},
      document_id: "current-doc", readable: true,
    },
  };
  catalogue([previous, {...previous, work_id: "other", canonical_work_id: "another"}]);
  fireEvent.click(await screen.findByRole("button", {name: "查看现用版本"}));
  expect(screen.queryByRole("button", {name: "收藏 Old edition"})).toBeNull();
  const detail = within(screen.getByRole("dialog", {name: "文献书目信息"}));
  expect(detail.getByText("Current edition")).toBeTruthy();
  fireEvent.click(detail.getByRole("button", {name: "收藏文献"}));
  await waitFor(() => expect(workspaceApi.addLiterature).toHaveBeenCalledWith("r", {
    work_id: "active", release: "release",
  }));
  fireEvent.click(detail.getByRole("button", {name: "阅读转录"}));
  expect(openSource).toHaveBeenCalledWith({document_id: "current-doc", release: "release"}, "文献目录");
});

it("separates a title from a saved passage and reopens its own physical page", () => {
  const {openSource} = setup(1, [{
    ...material(), readings: [
      {...libraryReading, received: {}, source_ref: "title", scope: "citation_only", location: {id: "unit:heading"}},
      {...libraryReading, received: {file_available: true}, source_ref: "passage",
        scope: "selected_search_passage", location: {id: "chunk:exact", pages: [29,30]}},
    ],
  }]);
  expect(screen.getByText(/已读片段.*2 条记录/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "回到原文位置 文献 0"}));
  expect(openSource).toHaveBeenCalledWith({
    document_id: "doc", release: "release", identity: "chunk:exact", page: 29,
  }, "已收藏文献");
  fireEvent.click(screen.getByText("文献 0"));
  const positions = within(screen.getByRole("list", {name: "来源和阅读位置"}));
  expect(positions.getByText("仅定位，未读正文")).toBeTruthy();
  const exact = within(positions.getByText(/已读片段，文件第 29、30 页/).closest("li")!);
  expect(exact.getByRole("link", {name: "打开原件"}).getAttribute("href"))
    .toBe("/api/researches/r/sources/doc/file?release=release#page=29");
  fireEvent.click(exact.getByRole("button", {name: "回到原文位置"}));
  expect(openSource).toHaveBeenCalledWith({
    document_id: "doc", release: "release", identity: "chunk:exact", page: 29,
  }, "已收藏文献");
});

it("opens a saved volume independently of the introduction used to find it", () => {
  const {openSource} = setup(1, [{
    ...material(), title: "Atlas", readings: [
      {...libraryReading, received: {}, scope: "citation_only",
        location: {id: "unit:intro", navigation: "work"}},
    ],
  }]);
  expect(screen.getByText(/整书入口，未读正文/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "阅读转录 Atlas"}));
  expect(openSource).toHaveBeenCalledExactlyOnceWith({document_id: "doc", release: "release"}, "已收藏文献");
});

it("retains the page of text units when the saved selection has no single unit", () => {
  const {openSource} = setup(1, [{
    ...material(), readings: [
      {...libraryReading, received: {}, scope: "selected_source_units", location: {offset: 60, count: 12}},
    ],
  }]);
  fireEvent.click(screen.getByRole("button", {name: "阅读转录 文献 0"}));
  expect(openSource).toHaveBeenCalledExactlyOnceWith({
    document_id: "doc", release: "release", offset: 60,
  }, "已收藏文献");
});

it("warns on the catalogue's DOI conflict without treating the other work as saved", async () => {
  const doi = "10.1353/lan.2019.0069";
  setup(1, [{
    ...material(), doi, readings: [
      {...libraryReading, received: {doi, doi_conflict: true}},
    ],
  }]);
  expect(screen.getByText(/相同 DOI 登记在多项作品中/)).toBeTruthy();
  catalogue([{
    work_id: "conference", document_id: "paper", status: "active", readable: true,
    metadata: {title: "Conference paper", doi}, doi_conflict: true,
  }]);
  const list = within(screen.getByRole("dialog", {name: "文献目录"}));
  expect(await list.findByText(/相同 DOI 登记在多项作品中/)).toBeTruthy();
  expect(list.getByRole("button", {name: "收藏 Conference paper"})).toBeTruthy();
  fireEvent.click(list.getByText("Conference paper"));
  expect(screen.getByText(/馆藏中另有作品登记了相同 DOI/)).toBeTruthy();
});
it("searches and pages saved bibliography, reads available text, and removes through shared storage", async () => {
  const { study, openSource } = setup(7);
  fireEvent.click(screen.getByRole("button", { name: "阅读转录 文献 0" }));
  expect(openSource).toHaveBeenCalledWith({
    document_id: "doc",
    release: "release",
  }, "已收藏文献");
  fireEvent.click(screen.getByRole("button", { name: "文献下一页" }));
  expect(screen.getByText("文献 6")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "阅读转录 文献 6" })).toBeNull();
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "文献 2" },
  });
  expect(screen.getByText("文献 2")).toBeTruthy();
  const remove = screen.getByRole("button", { name: "取消收藏 文献 2" });
  expect(remove.title).toBe("取消收藏");
  fireEvent.click(remove);
  await waitFor(() => expect(study.refresh).toHaveBeenCalled());
  expect(study.flush).toHaveBeenCalled();
  expect(workspaceApi.removeLiterature).toHaveBeenCalledWith("r", "w2");
});
it("drags the saved work and release identities into discussion", () => {
  setup();
  const values: Record<string, string> = {};
  const dataTransfer = {
    setData: (type: string, value: string) => {
      values[type] = value;
    },
    getData: (type: string) => values[type],
    get types() {
      return Object.keys(values);
    },
  };
  fireEvent.dragStart(screen.getByText("文献 0").closest("li")!, {
    dataTransfer,
  });
  expect(readResearchElementsDrop(dataTransfer)?.references).toEqual([
    { kind: "literature", work_id: "w0", release: "release" },
  ]);
});
it("browses the explicit catalogue and saves a work without readable full text", async () => {
  vi.mocked(request).mockImplementation(async (path) =>
    path.endsWith("/release")
      ? { release: "current" }
      : {
          release: "current",
          total: 1,
          items: [
            {
              work_id: "other",
              document_id: null,
              readable: false,
              metadata: {
                title: "Only bibliography",
                authors: ["Author"],
                year: 2001,
              },
            },
          ],
        },
  );
  const { study } = setup();
  fireEvent.click(screen.getByRole("button", { name: "浏览文献目录" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "收藏 Only bibliography" }),
  );
  await waitFor(() => expect(study.refresh).toHaveBeenCalled());
  expect(workspaceApi.addLiterature).toHaveBeenCalledWith("r", {
    work_id: "other",
    release: "current",
  });
  expect(
    screen.queryByRole("button", { name: "阅读转录 Only bibliography" }),
  ).toBeNull();
});
it("shows catalogue failures rather than an empty success", async () => {
  vi.mocked(request).mockRejectedValue(new Error("目录不可用"));
  setup();
  fireEvent.click(screen.getByRole("button", { name: "浏览文献目录" }));
  expect((await screen.findByRole("alert")).textContent).toContain("目录不可用");
  fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByText("文献 0")).toBeTruthy();
});

it("keeps an adopted web receipt linked and drags its exact saved reference", async () => {
  const source_ref = "web:native-web-20261115:result:1";
  const url = "https://wals.info/";
  const study = {
    server: {
      id: "r",
      literature: [
        {
          ...material(),
          work_id: "web-receipt",
          origin: "web",
          release: null,
          document_id: null,
          readable: false,
          title: "The World Atlas of Language Structures",
          source_ref,
          url,
          reading_scope: "page_read",
        },
      ],
    },
    flush: vi.fn(async () => {}),
    refresh: vi.fn(async () => {}),
  } as unknown as Study;
  const openSource = vi.fn();
  render(<LiteratureShelf study={study} openSource={openSource} />);
  expect(
    screen
      .getByRole("link", {
        name: "打开网页 The World Atlas of Language Structures",
      })
      .getAttribute("href"),
  ).toBe(url);
  expect(screen.getByText(/已读取网页/)).toBeTruthy();
  expect(screen.queryByText(/仅书目/)).toBeNull();
  const values: Record<string, string> = {};
  const dataTransfer = {
    setData: (type: string, value: string) => {
      values[type] = value;
    },
    getData: (type: string) => values[type],
    get types() {
      return Object.keys(values);
    },
  };
  fireEvent.dragStart(
    screen.getByText("The World Atlas of Language Structures").closest("li")!,
    { dataTransfer },
  );
  expect(readResearchElementsDrop(dataTransfer)?.references).toEqual([
    { kind: "literature", source_ref },
  ]);
  fireEvent.click(
    screen.getByRole("button", {
      name: /^The World Atlas of Language Structures/,
    }),
  );
  expect(
    screen.getByRole("link", { name: "打开网页" }).getAttribute("href"),
  ).toBe(url);
  expect(openSource).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", {
      name: "取消收藏 The World Atlas of Language Structures",
    }),
  );
  await waitFor(() =>
    expect(workspaceApi.removeLiterature).toHaveBeenCalledWith(
      "r",
      "web-receipt",
    ),
  );
});

it("shows the article's distinct reading positions and drags the chosen upload block", () => {
  const upload = "result:upload#/data/value/items/3";
  const url = "/api/researches/r/files/abstracts/original";
  const study = {
    server: {
      id: "r",
      literature: [
        {
          ...material(),
          title: "文集中所选的一篇",
          origin: "upload",
          document_id: null,
          readable: false,
          source_ref: upload,
          url,
          readings: [
            {
              source_id: "file",
              source_ref: upload,
              origin: "upload",
              scope: "uploaded_passage",
              location: { page_start: 18 },
              locator: { page_label: "324", table: "3" },
              url,
            },
            {
              source_id: "public",
              source_ref: "web-result:other",
              origin: "web",
              url: "https://example.org/paper",
              scope: "search_snippet",
            },
          ],
        },
      ],
    },
  } as unknown as Study;
  render(<LiteratureShelf study={study} />);
  expect(
    screen
      .getByRole("link", { name: "打开原件 文集中所选的一篇" })
      .getAttribute("href"),
  ).toBe(url + "#page=18");
  fireEvent.click(screen.getByText("文集中所选的一篇"));
  const selected = screen
    .getByText("上传文献，文件第 18 页，印刷页 324，表 3")
    .closest("li")!;
  expect(screen.queryByText(/仅书目/)).toBeNull();
  expect(
    screen.getByRole("link", { name: "打开原件" }).getAttribute("href"),
  ).toBe(url + "#page=18");
  expect(screen.getByText("已读取搜索摘要")).toBeTruthy();
  expect(
    screen.getByRole("link", { name: "打开网页" }).getAttribute("href"),
  ).toBe("https://example.org/paper");
  const values: Record<string, string> = {};
  const dataTransfer = {
    setData: (type: string, value: string) => {
      values[type] = value;
    },
    getData: (type: string) => values[type],
    get types() {
      return Object.keys(values);
    },
  };
  fireEvent.dragStart(selected, { dataTransfer });
  expect(readResearchElementsDrop(dataTransfer)?.references).toEqual([
    { kind: "literature", source_ref: upload },
  ]);
  fireEvent.dragStart(screen.getByText("已读取搜索摘要").closest("li")!, {
    dataTransfer,
  });
  expect(readResearchElementsDrop(dataTransfer)?.references).toEqual([
    { kind: "literature", source_ref: "web-result:other" },
  ]);
});
