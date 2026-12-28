// @vitest-environment jsdom
import type { ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { request } from "../../shared/api/client";
import { readingUrl } from "../../shared/literature";
import { WebReadings } from "./WebReadings";

vi.mock("../../shared/Modal", () => ({
  Modal: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));
vi.mock("../../shared/api/client", () => ({
  request: vi.fn(),
  ApiError: class extends Error {},
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const url = "https://example.org/file?lang=es";
const first = "result:one#/data/value/passages/1";
const second = "result:one#/data/value/passages/4/@12:30";
const doc = {
  url,
  title: "A grammar",
  positions: [
    { reference: first, page: 4, hit: true, line: 3 },
    { reference: second, page: 45, hit: false, line: 59 },
  ],
};
const excerpt = {
  original: {
    text: "EXACT " + "abc ".repeat(72),
    web_excerpt: { url, before: "Context", location: { page: 45 } },
  },
};

it("follows a reply page, keeps original wording on demand and highlights literal search", async () => {
  vi.mocked(request)
    .mockResolvedValueOnce([doc])
    .mockResolvedValueOnce(excerpt);
  render(
    <WebReadings research="r" task="turn" text={`[Grammar](${url}#page=45)`} />,
  );
  const page = await screen.findByRole("button", { name: "第 45 页" });
  expect(request).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("引用原文")).toBeNull();
  fireEvent.click(page);
  const search = await screen.findByRole("searchbox");
  expect(request).toHaveBeenLastCalledWith(
    "/researches/r/evidence/trace",
    expect.objectContaining({
      body: JSON.stringify({
        kind: "passage",
        id: "result:one",
        pointer: second.split("#")[1],
      }),
    }),
  );
  expect(screen.getByRole("link").getAttribute("href")).toBe(url + "#page=45");
  fireEvent.change(search, { target: { value: "exact" } });
  expect(screen.getByText("EXACT").tagName).toBe("MARK");
  fireEvent.change(search, { target: { value: ".*" } });
  expect(screen.getByText("0 处")).toBeTruthy();
});

it("offers a saved PDF page separately from the external web link without loading it on text search", async () => {
  const source = {kind:"web",id:"paper"};
  vi.mocked(request).mockResolvedValueOnce([doc]).mockResolvedValueOnce({
    original: {...excerpt.original, page_image:{
      source, version:"frozen",title:"Article",page:45,total_pages:70,
    }},
  });
  render(<WebReadings research="r" task="turn" citations={[second]} />);
  fireEvent.click(await screen.findByRole("button", { name: "第 45 页" }));
  expect(await screen.findByRole("button", {name:"查看原页"})).toBeTruthy();
  expect(screen.getByRole("link", {name:/打开原网站/}).getAttribute("href")).toBe(url + "#page=45");
  fireEvent.change(screen.getByRole("searchbox"), {target:{value:"exact"}});
  expect(screen.getByText("EXACT").tagName).toBe("MARK");
  expect(request).toHaveBeenCalledTimes(2);
});

it("opens multiple cited passages from a single control while preserving both page positions", async () => {
  vi.mocked(request).mockResolvedValueOnce([doc]).mockResolvedValue(excerpt);
  render(<WebReadings research="r" task="turn" citations={[first, second]} />);
  const open = await screen.findByRole("button", { name: "引用原文（2 处）" });
  expect(screen.queryByText("第 45 页")).toBeNull();
  fireEvent.click(open);
  const links = screen.getByRole("navigation", { name: "已查阅的来源和位置" });
  const positions = links.querySelectorAll("button[aria-current]");
  expect(positions).toHaveLength(1);
  const other = [...links.querySelectorAll("button")].find((button) =>
    button.textContent?.includes("45"),
  )!;
  fireEvent.click(other);
  await screen.findByRole("searchbox");
  expect(request).toHaveBeenLastCalledWith(
    "/researches/r/evidence/trace",
    expect.objectContaining({
      body: JSON.stringify({
        kind: "passage",
        id: "result:one",
        pointer: second.split("#")[1],
      }),
    }),
  );
});

it("uses an explicit reference and recovers from a failed original read", async () => {
  vi.mocked(request)
    .mockResolvedValueOnce([doc])
    .mockRejectedValueOnce(new Error("读件不可用"))
    .mockResolvedValueOnce(excerpt);
  render(<WebReadings research="r" task="turn" citations={[second]} />);
  fireEvent.click(await screen.findByText("第 45 页"));
  expect((await screen.findByRole("alert")).textContent).toContain(
    "读件不可用",
  );
  fireEvent.click(screen.getByText("重试读取"));
  expect(await screen.findByText("Context")).toBeTruthy();
});

it("only links to public web URL forms and keeps named fragments", () => {
  for (const address of [
    "javascript:abc",
    "https://user@example.org/",
    "file:///test",
  ])
    expect(readingUrl({ origin: "web", url: address })).toBeUndefined();
  expect(
    readingUrl({ origin: "web", url: url + "#name", location: { page: 4 } }),
  ).toBe(url + "#name");
});

it("directs readers to the original PDF page when its text layer leaves out visible content", async () => {
  vi.mocked(request)
    .mockResolvedValueOnce([doc])
    .mockResolvedValueOnce({
      original: {
        text: "Text below the figure",
        web_excerpt: { url, location: { page: 45, visual_gap: true } },
      },
    });
  render(<WebReadings research="r" task="turn" text={`[Grammar](${url}#page=45)`} />);
  fireEvent.click(await screen.findByRole("button", { name: "第 45 页" }));
  expect(await screen.findByText(/本页有部分内容未转成文字/)).toBeTruthy();
  expect(screen.getByRole("link", { name: /查看原页/ }).getAttribute("href")).toBe(url + "#page=45");
  expect(screen.getByText("Text below the figure")).toBeTruthy();
});

it("loads surrounding page text on request and keeps the addressed quote separate", async () => {
  const brief = {
    text: "Exact quotation",
    web_excerpt: { url, more_on_page: true, location: { page: 45 } },
  };
  const whole = {
    ...brief,
    web_excerpt: {
      ...brief.web_excerpt,
      before: "Earlier line",
      after: "Later line\nE 1 0 7\n𐌀 é (b)\nE 1 07",
    },
  };
  vi.mocked(request)
    .mockResolvedValueOnce([doc])
    .mockResolvedValueOnce({ original: brief })
    .mockResolvedValueOnce({ original: whole });
  render(
    <WebReadings research="r" task="turn" text={`[Grammar](${url}#page=45)`} />,
  );
  fireEvent.click(await screen.findByRole("button", { name: "第 45 页" }));
  const toggle = await screen.findByRole("button", { name: "展开本页" });
  expect(request).toHaveBeenCalledTimes(2);
  expect(screen.queryByText("Earlier line")).toBeNull();
  fireEvent.click(toggle);
  expect(await screen.findByText("Earlier line")).toBeTruthy();
  expect(request).toHaveBeenLastCalledWith(
    "/researches/r/evidence/trace?include_page=true",
    expect.objectContaining({
      body: JSON.stringify({
        kind: "passage",
        id: "result:one",
        pointer: second.split("#")[1],
      }),
    }),
  );
  expect(screen.getByRole("blockquote").textContent).toBe("Exact quotation");
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "line" },
  });
  expect(screen.getByText("2 处")).toBeTruthy();
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "e107" },
  });
  expect(screen.getByText("忽略空白后 2 处")).toBeTruthy();
  expect([...document.querySelectorAll("mark")].map((m) => m.textContent))
    .toEqual(["E 1 0 7", "E 1 07"]);
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "𐌀é(b)" },
  });
  expect(document.querySelector("mark")?.textContent).toBe("𐌀 é (b)");
  expect(screen.getByRole("blockquote").textContent).toBe("Exact quotation");
  fireEvent.click(screen.getByRole("button", { name: "只看摘录" }));
  expect(screen.queryByText("Earlier line")).toBeNull();
  expect(screen.getByRole("blockquote").textContent).toBe("Exact quotation");
});
