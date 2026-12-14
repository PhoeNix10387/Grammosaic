// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Study } from "../../shared/study";
import { workspaceApi } from "../../shared/api/workspace";
import { request } from "../../shared/api/client";
import { readResearchElementsDrop } from "../../shared/ResearchElement";
import { LiteratureShelf } from "./LiteratureShelf";
vi.mock("../../shared/api/workspace", () => ({
  workspaceApi: {
    addLiterature: vi.fn(async () => ({})),
    removeLiterature: vi.fn(async () => ({})),
  },
}));
vi.mock("../../shared/api/client", () => ({ request: vi.fn() }));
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
const setup = (count = 1) => {
  const study = {
    server: {
      id: "r",
      literature: Array.from({ length: count }, (_, index) => material(index)),
    },
    flush: vi.fn(async () => {}),
    refresh: vi.fn(async () => {}),
  } as unknown as Study;
  const openSource = vi.fn();
  render(<LiteratureShelf study={study} openSource={openSource} />);
  return { study, openSource };
};
it("searches and pages saved bibliography, reads available text, and removes through shared storage", async () => {
  const { study, openSource } = setup(7);
  fireEvent.click(screen.getByRole("button", { name: "阅读 文献 0" }));
  expect(openSource).toHaveBeenCalledWith({
    document_id: "doc",
    release: "release",
  });
  fireEvent.click(screen.getByRole("button", { name: "文献下一页" }));
  expect(screen.getByText("文献 6")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "阅读 文献 6" })).toBeNull();
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "文献 2" },
  });
  expect(screen.getByText("文献 2")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "移除 文献 2" }));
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
    screen.queryByRole("button", { name: "阅读 Only bibliography" }),
  ).toBeNull();
});
it("shows catalogue failures rather than an empty success", async () => {
  vi.mocked(request).mockRejectedValue(new Error("目录不可用"));
  setup();
  fireEvent.click(screen.getByRole("button", { name: "浏览文献目录" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "目录不可用",
  );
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
        name: "阅读 The World Atlas of Language Structures",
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
      name: "移除 The World Atlas of Language Structures",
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
      .getByRole("link", { name: "阅读 文集中所选的一篇" })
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
