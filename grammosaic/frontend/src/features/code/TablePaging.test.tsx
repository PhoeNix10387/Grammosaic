// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { codeApi, type CodeArtifact, type CodeTablePage, type ReadTablePage } from "../../shared/api/code";
import { filesApi, type ResearchFile } from "../../shared/api/files";
import { FileReader } from "../files/FileShelf";
import { SavedCodeArtifact } from "./CodeRunsPanel";
import * as downloads from "./CsvSourceDownload";

const artifact: CodeArtifact = {
  name: "detail.csv", url: "/api/source", media_type: "text/csv", size: 512000,
  sha256: "a".repeat(64), origin: "execution",
};
const input = { researchId: "study", runId: "result", artifact };
const raw = "多行\n引文".repeat(2000) + "末尾";
const rows = Array.from({length: 125}, (_, i) => i);
function read(query: ReadTablePage): CodeTablePage {
  const matches = query.search ? [1, 61, 122] : undefined;
  const scope = query.row_indices ?? matches ?? rows;
  const order = query.order ? [...scope].reverse() : scope;
  const indices = order.slice(query.offset, query.offset + query.limit);
  return {
    columns: ["id", "note"], rows: indices.map(i =>
      [String(i), i === 61 ? query.exact ? raw : "多行" : "记录" + i]),
    row_indices: indices, count: scope.length, total_rows: 125, matches,
    offset: query.offset, sha256: query.sha256,
    deferred: indices.includes(61) && !query.exact ? [{row_index:61, column:1, characters:raw.length}] : [],
  };
}

beforeEach(() => {
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: { configurable: true, value() { this.setAttribute("open", ""); } },
    close: { configurable: true, value() { this.removeAttribute("open"); } },
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("uses original positions across page, sort, search, citations and the projected CSV", async () => {
  const text = vi.spyOn(codeApi, "text");
  const pages = vi.spyOn(codeApi, "table").mockImplementation(async (_s,_r,_n,q) => read(q));
  const download = vi.spyOn(downloads,"saveCsvDownload").mockImplementation(() => {});
  const columns = vi.spyOn(codeApi, "columns").mockResolvedValue(new Blob(["CSV"]));
  const cite = vi.fn(), select = vi.fn();
  render(<SavedCodeArtifact {...input} onReference={cite} onSelectReading={select} />);
  fireEvent.click(await screen.findByLabelText("选择第 2 条记录"));
  fireEvent.click(screen.getByText("下一页"));
  fireEvent.click(await screen.findByLabelText("选择第 62 条记录"));
  expect(pages.mock.calls.map(call => call[3].offset)).toEqual([0, 60]);
  expect(screen.queryByDisplayValue(raw)).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:"id"}));
  await screen.findByLabelText("选择第 125 条记录");
  const q = screen.getByRole("searchbox");
  fireEvent.change(q, {target: {value:"引文"}});
  fireEvent.submit(q.closest("form")!);
  await screen.findByText("共 3 条");
  expect(pages.mock.lastCall?.[3]).toMatchObject({
    offset:0, search:"引文", order:{column:0, direction:"ascending"}, sha256:artifact.sha256,
  });
  fireEvent.click(screen.getByLabelText("选择第 123 条记录"));
  for (const publish of [cite, select])
    expect(publish.mock.lastCall?.[0]).toMatchObject({kind:"code", run_id:"result", row_indices:[1,61,122]});
  fireEvent.click(screen.getByText("按列导出"));
  const dialog = within(screen.getByRole("dialog",{name:"按列导出"}));
  fireEvent.click(dialog.getByLabelText("note"));
  fireEvent.click(dialog.getByLabelText("id"));
  fireEvent.click(dialog.getByText("下载 CSV"));
  await waitFor(() => expect(download).toHaveBeenCalledOnce());
  expect(columns.mock.calls[0].slice(0,4)).toEqual(["study","result","detail.csv",{
    columns:[1,0], row_indices:[1,61,122], sha256:artifact.sha256,
  }]);
  expect(text).not.toHaveBeenCalled();
  expect(pages).toHaveBeenCalledTimes(4);
  fireEvent.click(screen.getByRole("button",{name:/查看完整原值/}));
  expect((await screen.findByLabelText("完整原值") as HTMLTextAreaElement).value).toEqual(raw);
  expect(pages.mock.lastCall?.[3]).toMatchObject({
    offset:0, exact:true, limit:1, row_indices:[61], sha256:artifact.sha256,
  });
});

it("withdraws the old reading while loading a search and restores only the current focus", async () => {
  const cite = vi.fn();
  let finish!: () => void;
  vi.spyOn(codeApi,"table").mockImplementation(async (_s,_r,_n,q) => {
    if (q.search) await new Promise<void>(resolve => { finish = resolve; });
    return read(q);
  });
  render(<><button>别处</button><SavedCodeArtifact {...input} onReference={cite} /></>);
  const q = await screen.findByRole("searchbox");
  q.focus();
  fireEvent.change(q, {target:{value:"记录"}});
  fireEvent.submit(q.closest("form")!);
  expect(cite.mock.lastCall?.[0]).toBeNull();
  finish();
  await screen.findByText("共 3 条");
  expect(document.activeElement).toBe(screen.getByRole("searchbox"));
  expect(cite.mock.lastCall?.[0].row_indices).toEqual([1,61,122]);
  fireEvent.change(screen.getByRole("searchbox"), {target:{value:"引文"}});
  fireEvent.submit(screen.getByRole("search"));
  const elsewhere = screen.getByText("别处");
  elsewhere.focus();
  finish();
  await screen.findByText("共 3 条");
  expect(document.activeElement).toBe(elsewhere);
});

it("locates the cited page and rejects a different row returned as an exact cell", async () => {
  const pages = vi.spyOn(codeApi,"table").mockImplementation(async (_s,_r,_n,q) =>
    q.exact ? {...read(q), row_indices:[60]} : read(q));
  render(<SavedCodeArtifact {...input} rowIndices={[61]} />);
  await screen.findByLabelText("选择第 62 条记录");
  expect(pages.mock.calls[0][3].offset).toBe(60);
  fireEvent.click(screen.getByRole("button",{name:/查看完整原值/}));
  await screen.findByText(/无法确认完整原值/);
  expect(screen.queryByLabelText("完整原值")).toBeNull();
});

it("preserves upload row labels and identity even if the import preview could not parse a long cell", async () => {
  const file = {id:"upload", filename:"detail.csv", media_type:"text/csv", readable:false,
    sha256:artifact.sha256, size:artifact.size} as ResearchFile;
  const pages = vi.spyOn(filesApi,"table").mockImplementation(async (_s,_f,q) => read(q));
  const preview = vi.spyOn(filesApi,"preview");
  render(<FileReader research="study" reading={file} close={() => {}} />);
  fireEvent.click(screen.getByText("尝试按行读取"));
  await screen.findByLabelText("选择原表第 2 行");
  expect(pages.mock.calls[0].slice(0,2)).toEqual(["study","upload"]);
  expect(pages.mock.calls[0][2].sha256).toBe(file.sha256);
  expect(preview).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("下一页"));
  await screen.findByLabelText("选择原表第 63 行");
  fireEvent.click(screen.getByRole("button",{name:/查看完整原值/}));
  expect((await screen.findByLabelText("完整原值") as HTMLTextAreaElement).value).toBe(raw);
  expect(pages.mock.lastCall?.[2]).toMatchObject({exact:true,row_indices:[61]});
});
