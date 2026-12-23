// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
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

afterEach(cleanup);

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
    { ...chapter, result_ref: "result:first#/data/value/text/@2:16" },
    { ...chapter, result_ref: "result:first#/data/value/text/@18:30" },
    { ...chapter, identity: null, result_ref: "result:missing-one" },
    { ...chapter, identity: null, result_ref: "result:missing-two" },
  ]));
  expect(screen.getAllByRole("button", { name: /第 30 章（引文/ })).toHaveLength(5);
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
    fireEvent.click(region.getByRole("button", { name: "Chapter " + id + " Author " + id }));
    expect(openSource).toHaveBeenLastCalledWith({
      document_id: original.document_id, release: original.release, identity: "unit:" + id,
    });
  }
});
