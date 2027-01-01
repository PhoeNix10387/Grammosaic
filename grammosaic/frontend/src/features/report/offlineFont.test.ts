// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { downloadDocument, loadExportFont } from "./offlineFont";
import { readingCopy } from "./readingCopy";

afterEach(() => vi.unstubAllGlobals());

it("carries only the locally packaged face and its license into both Chinese downloads", async () => {
  const fetchFont = vi.fn().mockResolvedValue(new Response("wOF2abc"));
  vi.stubGlobal("fetch", fetchFont);
  const face = await loadExportFont();
  expect(fetchFont.mock.calls[0][0]).toMatch(/noto-serif-sc-chinese-simplified-600-normal.*woff2/);
  const original = "<!doctype html><html><head><title>问句</title></head><body><h1>语言</h1><p>分布</p></body></html>";
  const copy = await readingCopy(original.replace("</head>", "<style>@font-face{src:url('private')}</style></head>"), "第 1 版");
  for (const page of [original, copy]) {
    const html = downloadDocument(page, face);
    const parsed = new DOMParser().parseFromString(html, "text/html");
    expect(parsed.head.textContent).toContain("data:font/woff2;base64,d09GMmFiYw==");
    expect(parsed.head.textContent).toContain("SIL Open Font License");
    expect(parsed.body.textContent).toBe(new DOMParser().parseFromString(page, "text/html").body.textContent);
    expect(html).not.toContain("private");
    expect(html).not.toContain("<script");
  }
  expect(copy).toContain("font-src data:");
  expect(downloadDocument(original, "")).toBe(original);
  const latin = original.replace(/[\u4e00-\u9fff]/g, "x");
  expect(downloadDocument(latin, face)).toBe(latin);
});

it("a missing or misrouted font never adds the server response to a report", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response("wOF2bad", {status: 404}))
    .mockResolvedValueOnce(new Response("<html>login</html>")));
  await expect(loadExportFont()).resolves.toBe("");
  await expect(loadExportFont()).resolves.toBe("");
});
