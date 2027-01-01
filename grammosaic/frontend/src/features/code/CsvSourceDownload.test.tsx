// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi, type CodeArtifact, type CodeRun } from "../../shared/api/code";
import { SavedCodeArtifact } from "./CodeRunsPanel";
import { CsvSourceDownload, csvExportPath } from "./CsvSourceDownload";
import { NativeSourceTable } from "./NativeSourceTable";

const study = "项目 1";
const run = "files";
const name = "子目录/files/明细 50% #.CSV";
const original = codeApi.fileUrl(study, run, name);
const path =
  "/api/researches/%E9%A1%B9%E7%9B%AE%201/code-runs/files/export/%E5%AD%90%E7%9B%AE%E5%BD%95/files/%E6%98%8E%E7%BB%86%2050%25%20%23.CSV";
const file: CodeArtifact = {
  name,
  url: original,
  origin: "execution",
  media_type: "text/csv",
  size: 6,
  sha256: "hash",
};
const archive = () =>
  new Response(new Uint8Array([80, 75, 3, 4]), { headers: { "Content-Type": "application/zip" } });
const action = () => screen.getByRole("button", { name: "连同来源下载" });
function downloads() {
  const started: { url: string; name: string }[] = [];
  const createObjectURL = vi.fn(() => "blob:download");
  const revokeObjectURL = vi.fn();
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = createObjectURL;
      static revokeObjectURL = revokeObjectURL;
    },
  );
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    started.push({ url: this.href, name: this.download });
  });
  return { started, createObjectURL, revokeObjectURL };
}
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("changes only the files segment, preserving encoded names and nested directories verbatim", () => {
  expect("/api" + csvExportPath(file)).toBe(path);
  expect(
    csvExportPath({ ...file, url: "/api/researches/files/code-runs/files/files/files/a%2Fb.csv" }),
  ).toBe("/researches/files/code-runs/files/export/files/a%2Fb.csv");
  for (const invalid of [
    { ...file, name: "a.json" },
    { ...file, url: "/api/researches/r/code-runs/x/files/file.json" },
    { ...file, url: "/api/researches/r/uploads/file.csv" },
    { ...file, url: "/api/researches/r/code-runs/x/recovery/file.csv" },
    { ...file, url: "https://other.com" + original },
    { ...file, url: "blob:local" },
  ]) {
    expect(csvExportPath(invalid)).toBeUndefined();
    const shown = render(<CsvSourceDownload file={invalid} />);
    expect(shown.container.childElementCount).toBe(0);
    shown.unmount();
  }
});

it("uses the saved CSV metadata without interpreting cell text or retaining a stale notice", async () => {
  const read = vi.spyOn(codeApi, "text").mockResolvedValue("reference\nE2#/data/value/items");
  const show = (session_link_count?: number | null) => (
    <SavedCodeArtifact artifact={{ ...file, session_link_count }} />
  );
  const view = render(show());
  expect(await screen.findByText("E2#/data/value/items")).toBeTruthy();
  expect(screen.queryByRole("note")).toBeNull();
  view.rerender(show(16));
  expect(screen.getByRole("note").textContent).toContain("短引用仅在原对话中有效");
  expect(screen.getByText("E2#/data/value/items")).toBeTruthy();
  for (const count of [0, null, undefined]) {
    view.rerender(show(count));
    expect(screen.queryByRole("note")).toBeNull();
  }
  expect(read).toHaveBeenCalledOnce();
});

it("keeps the download available without suggesting a row selection for an empty CSV", async () => {
  vi.spyOn(codeApi, "text").mockResolvedValue("item,value\n");
  render(<SavedCodeArtifact artifact={file} researchId={study} runId={run} />);
  expect(await screen.findByText("这张表没有数据行。")).toBeTruthy();
  expect(screen.queryByText(/勾选原行/)).toBeNull();
  expect(screen.queryByRole("note")).toBeNull();
  expect(screen.getByRole("link").getAttribute("href")).toBe(original);
  expect(action()).toBeTruthy();
});

it("keeps the ordinary download and checked rows unchanged and downloads the whole table only on user action", async () => {
  const { started, createObjectURL, revokeObjectURL } = downloads();
  const fetch = vi.fn().mockResolvedValue(archive());
  vi.stubGlobal("fetch", fetch);
  vi.spyOn(codeApi, "text").mockResolvedValue("item,value\nA,1\nB,2\nC,3");
  const select = vi.fn();
  render(
    <SavedCodeArtifact
      artifact={{ ...file, session_link_count: 16 }}
      researchId={study}
      runId={run}
      visibleRowIndices={[0, 2]}
      onSelectReading={select}
    />,
  );
  const checkbox = await screen.findByRole("checkbox", { name: "选择第 3 条记录" });
  const ordinary = screen.getByRole("link", { name: /下载完整原表/ });
  expect(screen.getByRole("note").textContent).toContain("下载后");
  expect(ordinary.getAttribute("href")).toBe(original);
  expect(ordinary.getAttribute("download")).toBe(name);
  const link = action();
  expect(link.title).toContain("完整 CSV");
  fireEvent.click(checkbox);
  expect(action()).toBe(link);
  expect(fetch).not.toHaveBeenCalled();
  const count = select.mock.calls.length;
  vi.useFakeTimers();
  await act(async () => {
    fireEvent.click(link);
    fireEvent.click(link);
  });
  expect(fetch).toHaveBeenCalledOnce();
  expect(fetch).toHaveBeenCalledWith(
    path,
    expect.objectContaining({
      credentials: "same-origin",
      headers: expect.objectContaining({ Accept: "application/zip" }),
    }),
  );
  expect(started).toEqual([{ url: "blob:download", name: "明细 50% #-含来源.zip" }]);
  expect(createObjectURL).toHaveBeenCalledOnce();
  expect((checkbox as HTMLInputElement).checked).toBe(true);
  expect(select).toHaveBeenCalledTimes(count);
  await vi.advanceTimersByTimeAsync(1000);
  expect(revokeObjectURL).toHaveBeenCalledWith("blob:download");
});

it("never saves an error response as a ZIP and allows retry in place", async () => {
  const { started } = downloads();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(
      new Response('{"detail":"Saved code artifact changed"}', { status: 409 }),
    )
    .mockResolvedValueOnce(new Response("<html/>", { headers: { "content-type": "text/html" } }))
    .mockResolvedValueOnce(archive());
  vi.stubGlobal("fetch", fetch);
  render(<CsvSourceDownload file={file} />);
  fireEvent.click(action());
  expect((await screen.findByRole("alert")).textContent).toContain("与保存时不一致");
  expect(started).toEqual([]);
  fireEvent.click(action());
  expect(await screen.findByText(/无法确认压缩包/)).toBeTruthy();
  expect(started).toEqual([]);
  fireEvent.click(action());
  await waitFor(() => expect(started).toHaveLength(1));
  expect(screen.queryByRole("alert")).toBeNull();
});

it("uses the member table's own upstream run, including when only a subset is visible", async () => {
  const { started } = downloads();
  const fetch = vi.fn().mockResolvedValue(archive());
  vi.stubGlobal("fetch", fetch);
  vi.spyOn(codeApi, "read").mockResolvedValue({ artifacts: [{ ...file, session_link_count: 1 }] } as CodeRun);
  vi.spyOn(codeApi, "text").mockResolvedValue("label,value\nX,1\nY,2");
  render(
    <NativeSourceTable
      researchId={study}
      runId="plot"
      name="plot.csv"
      rowIndices={[0]}
      member={{ key: "members", runId: run, name, rows: [1] }}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "查看所选成员（1 条）" }));
  fireEvent.click(await screen.findByRole("button", { name: "整表连同来源下载" }));
  await waitFor(() => expect(started).toHaveLength(1));
  expect(fetch).toHaveBeenCalledWith(path, expect.anything());
  expect(screen.getByRole("note").textContent).toContain("短引用仅在原对话中有效");
  expect(screen.getByRole("checkbox", { name: "选择第 2 条记录" })).toBeTruthy();
  expect(screen.queryByRole("checkbox", { name: "选择第 1 条记录" })).toBeNull();
});
