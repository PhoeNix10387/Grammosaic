// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { navigationApi, type NavigationOut } from "../../shared/api/navigation";
import { workspaceApi } from "../../shared/api/workspace";
import { readResearchElementsDrop } from "../../shared/ResearchElement";
import type { Study } from "../../shared/study";
import { AssistantSources } from "./AssistantSources";
import type { Source } from "./taskState";

const study = { server: { id: "research" }, context: {} } as Study;
const original = {
  work_id: "work",
  document_id: "book",
  release: "original",
  title: "An example grammar",
  file_sha256: "original-digest",
  result_ref: "result:first",
  page: 8,
  identity: "passage-one",
} satisfies Source;

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("groups passages under the work edition and retains exact copies only once", () => {
  const second = {
    ...original,
    result_ref: "result:second",
    identity: "passage-two",
  };
  const newEdition = {
    ...original,
    document_id: "second-book",
    release: "new",
    title: "An example grammar, second edition",
    file_sha256: "second-digest",
    result_ref: "result:third",
  };
  const openSource = vi.fn();
  render(
    <AssistantSources
      study={study}
      task="prior-task"
      sources={[original, original, second, newEdition]}
      openSource={openSource}
    />,
  );
  const region = within(screen.getByRole("region", { name: "讨论文献" }));
  expect(region.getAllByRole("button", { name: "保存到文献材料" })).toHaveLength(2);
  expect(region.getAllByRole("button", { name: /第 8 页/ })).toHaveLength(3);
  fireEvent.click(region.getByRole("button", { name: original.title }));
  fireEvent.click(region.getByRole("button", { name: newEdition.title }));
  expect(openSource.mock.calls).toEqual([
    [{ document_id: original.document_id, release: original.release }],
    [{ document_id: newEdition.document_id, release: newEdition.release }],
  ]);
});

it("offers a chapter location once across reading tools without folding spans or unlocated items", () => {
  const chapter = {
    ...original, page: null, chapter: { id: "30", title: "Chapter 30" },
  };
  const region = (sources: Source[]) => (
    <AssistantSources study={study} task="follow" sources={sources} />
  );
  const view = render(region([chapter, { ...chapter, result_ref: "result:other-tool" }]));
  expect(screen.getByRole("button", { name: "第 30 章" })).toBeTruthy();
  view.rerender(region([
    chapter,
    { ...chapter, result_ref: "result:other-tool" },
    { ...chapter, result_ref: "result:wrapped#/data/value" },
    { ...chapter, result_ref: "result:first#/data/value/text/@2:16" },
    { ...chapter, result_ref: "result:other-tool#/data/value/text/@2:16" },
    { ...chapter, result_ref: "result:first#/data/value/text/@18:30" },
    { ...chapter, identity: null, result_ref: "result:missing-one" },
    { ...chapter, identity: null, result_ref: "result:missing-two" },
  ]));
  expect(screen.getAllByRole("button", { name: /第 30 章（引文/ })).toHaveLength(5);
});

it.each([false, true])("keeps the chapter itself and two explicit passages separately reachable (reversed %s)", async (reverse) => {
  const chapter = {
    ...original,
    chapter: { id: "31", title: "第 31 章的标题" },
    result_ref: "result:full#/data/items/0/source_details/document",
    identity: "unit:chapter",
    page: null,
  };
  const a = {...chapter, identity: "unit:a", section: "定义", result_ref: "result:definition"};
  const b = {...chapter, identity: "unit:b", section: "类型", result_ref: "result:types"};
  const sources = [chapter, a, b];
  const onNavigate = vi.fn();
  const openSource = vi.fn();
  vi.spyOn(navigationApi, "resolve").mockImplementation(async (research, { task_id, reference }) => {
    const cite = sources.find((s) => s.result_ref === reference)!;
    return {
      version: "owned-reference-navigation-v1", research_id: research,
      task_id, reference, status: "resolved",
      target: {
        kind: "source", task_id, reference, document_id: cite.document_id,
        release: cite.release, identity: cite.identity, mode: "text", zoom: 1, offset: 0, scroll: 0,
      },
    } as NavigationOut;
  });
  const active = { ...study, saveContinuity: vi.fn(async () => ({})) } as unknown as Study;
  render(<AssistantSources study={active} task="past-discussion"
    sources={reverse ? [...sources].reverse() : sources}
    openSource={openSource} onNavigate={onNavigate} />);
  const title = screen.getByText(chapter.chapter.title);
  expect(title.closest("button,[draggable=true]")).toBeNull();
  const locations = within(screen.getByRole("list", { name: chapter.chapter.title + "的引用位置" }));
  expect(locations.getAllByRole("button")).toHaveLength(3);
  for (const [label, citation] of [
    ["第 31 章", chapter],
    [/第 31 章\s+定义/, a],
    [/第 31 章\s+类型/, b],
  ] as const) {
    const button = locations.getByRole("button", { name: label });
    fireEvent.click(button);
    await waitFor(() => expect(onNavigate).toHaveBeenLastCalledWith(expect.objectContaining({
      task_id: "past-discussion", reference: citation.result_ref,
      target: expect.objectContaining({ identity: citation.identity, release: citation.release }),
    })));
    const values: Record<string, string> = {};
    const transfer = {
      setData(type: string, value: string) { values[type] = value; },
      getData(type: string) { return values[type]; },
      get types() { return Object.keys(values); },
    };
    fireEvent.dragStart(button, {dataTransfer: transfer});
    expect(readResearchElementsDrop(transfer)?.references).toEqual([
      {kind: "literature", source_ref: citation.result_ref},
    ]);
  }
  expect(openSource).not.toHaveBeenCalled();
});

it("opens a single chapter location directly while saving both receipts for it", async () => {
  const cite = {
    ...original, chapter: {id: "30", title: "第一处原文"}, section: "编码定义", page: null,
  };
  const repeated = {...cite, result_ref: "result:other-tool"};
  const openSource = vi.fn();
  const active = {...study, flush: vi.fn(), refresh: vi.fn()} as unknown as Study;
  const save = vi.spyOn(workspaceApi, "addLiterature").mockResolvedValue({} as never);
  render(<AssistantSources study={active} task="past" sources={[cite, repeated]} openSource={openSource} />);
  expect(screen.getAllByRole("button", {name: /编码定义/})).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", {name: "第一处原文"}));
  expect(openSource).toHaveBeenCalledExactlyOnceWith({
    document_id: cite.document_id, release: cite.release, identity: cite.identity,
  });
  fireEvent.click(screen.getByRole("button", {name: "保存到文献材料"}));
  await waitFor(() => expect(save).toHaveBeenCalledExactlyOnceWith(study.server.id, {
    source_ref: cite.result_ref, other_readings: [{source_ref: repeated.result_ref}],
  }));
});

it("opens each chapter at its passage with the contribution byline and no fake page", () => {
  const openSource = vi.fn();
  const source = (id: string) => ({
    ...original, authors: ["Volume editor"], page: null,
    result_ref: "result:" + id, identity: "unit:" + id,
    chapter: { id, title: "Chapter " + id, authors: "Author " + id },
  });
  render(
    <AssistantSources study={study} task="prior-task" sources={[source("12"), source("13")]}
      openSource={openSource} />,
  );
  const region = within(screen.getByRole("region", { name: "讨论文献" }));
  expect(region.queryByText("Volume editor")).toBeNull();
  expect(region.queryByText(/第 .* 页/)).toBeNull();
  for (const id of ["12", "13"]) {
    fireEvent.click(region.getByRole("button", { name: new RegExp(`^Chapter ${id} ?Author ${id}$`) }));
    expect(openSource).toHaveBeenLastCalledWith({
      document_id: original.document_id, release: original.release, identity: "unit:" + id,
    });
  }
});
