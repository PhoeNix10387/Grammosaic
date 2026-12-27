import { beforeEach, expect, it, vi } from "vitest";
import { ApiError, request } from "./api/client";
import type { components } from "./api/generated";
import {
  editLabel,
  ProcessingEdits,
  unfinished,
  type ProcessingPage,
} from "./processingEdits";

vi.mock("./api/client", async () => ({
  ...(await vi.importActual<typeof import("./api/client")>("./api/client")),
  request: vi.fn(),
}));

const start: ProcessingPage = {
  id: "first",
  revision: 1,
  title: "语序",
  mode: "transform",
  material_ids: ["x"],
  draft: {
    editor: "尚未完成",
    transform: {
      name: "主宾动",
      estimation_basis: "variable",
      method: { kind: "binary", selected_codes: ["1"] },
    },
  },
};
const other = { ...start, id: "second" };
const edit = {
  editor: "修订",
  transform: {
    ...start.draft!.transform!,
    name: "其余",
    method: { kind: "binary" as const, selected_codes: ["0"] },
  },
};
const mock = vi.mocked(request);
const body = (i: number) =>
  JSON.parse(
    mock.mock.calls[i][1]!.body as string,
  ) as components["schemas"]["SaveProcessingDraft"];
function receipt(i: number) {
  const { page, discard } = body(i);
  return {
    research_id: "r",
    page: { ...page, revision: page.revision + 1 },
    discarded: discard,
  };
}
const conflict = () => new ApiError(409, "已修改", "processing_draft_conflict");
beforeEach(() => {
  mock.mockReset();
});

it("browses saved rules without writing and serializes newer edits to their own revisions", async () => {
  const store = new ProcessingEdits("r", [start, other], vi.fn());
  store.open({ ...start, mode: "scope" });
  await store.flush();
  expect(mock).not.toHaveBeenCalled();
  let reply!: (x: unknown) => void;
  mock
    .mockImplementationOnce(() => new Promise((resolve) => (reply = resolve)))
    .mockImplementationOnce(async () => receipt(1));
  store.update(start.id, edit);
  const saving = store.flush();
  store.update(start.id, { ...edit, editor: "还在编辑" });
  store.open({ ...start, mode: "transform" });
  reply(receipt(0));
  await saving;
  expect(body(1).page).toMatchObject({
    id: start.id,
    mode: "transform",
    revision: 2,
    draft: { editor: "还在编辑" },
  });
  expect(store.find(start.id)?.revision).toBe(3);
  expect(store.find(other.id)).toEqual(other);
  expect(mock).toHaveBeenCalledTimes(2);
  expect(store.pending).toBe(false);
});

it("retries a lost receipt unchanged while a different draft can finish saving", async () => {
  const store = new ProcessingEdits("r", [start, other], vi.fn());
  mock
    .mockRejectedValueOnce(new ApiError(0, "超时"))
    .mockImplementation(async () => receipt(mock.mock.calls.length - 1));
  store.update(start.id, edit);
  await expect(store.flush()).rejects.toThrow("超时");
  store.update(start.id, { ...edit, editor: "later" });
  store.update(other.id, { ...edit, editor: "另一页" });
  await store.flush(false);
  expect(body(1).page.id).toBe(other.id);
  await store.flush();
  expect(body(2)).toEqual(body(0));
  expect(body(3).page).toMatchObject({
    id: start.id,
    revision: 2,
    draft: { editor: "later" },
  });
  expect(store.pending).toBe(false);
});

it("keeps both complete rules on conflict without mixing their names, scopes or codes", async () => {
  const remap = vi.fn();
  const store = new ProcessingEdits("r", [start], remap);
  const remote = {
    ...start,
    revision: 2,
    draft: {
      ...start.draft,
      scopes: { language: { kind: "language", family_roots: ["remote"] } },
    },
  };
  mock
    .mockRejectedValueOnce(conflict())
    .mockResolvedValueOnce({ id: "r", processing_drafts: [remote] })
    .mockImplementationOnce(async () => receipt(2));
  store.update(start.id, edit);
  await store.flush();
  const fork = body(2).page;
  expect(fork.revision).toBe(0);
  expect(fork.id).not.toBe(start.id);
  expect(fork.draft).toEqual(edit);
  expect(store.find(start.id)).toEqual(remote);
  expect(remap).toHaveBeenCalledWith(start.id, fork.id);
  expect(store.conflicts[0].message).toContain("范围、名称、记为 1 的类别");
  expect(store.find(fork.id)?.revision).toBe(1);
});

it("keeps earlier callbacks on the editing window's copy and detaches them on discard", async () => {
  const store = new ProcessingEdits("r", [start], vi.fn());
  const key = store.editorKey(start.id);
  const write = store.writer(start.id);
  const remote = {
    ...start,
    revision: 2,
    draft: { ...start.draft, selected_components: [] },
  };
  mock
    .mockRejectedValueOnce(conflict())
    .mockResolvedValueOnce({ id: "r", processing_drafts: [remote] })
    .mockImplementation(async () => receipt(mock.mock.calls.length - 1));
  write(edit);
  await store.flush();
  const copy = store.conflicts[0].current;
  expect(store.editorKey(start.id)).not.toBe(key);
  expect(store.editorKey(copy)).toBe(key);
  expect(store.conflicts[0].message).not.toContain("成分");
  const result = { ...edit, output_material_id: "local-only" };
  write(result);
  await store.flush();
  expect(store.find(start.id)).toEqual(remote);
  expect(store.find(copy)?.draft).toEqual(result);
  await store.discard(store.find(copy)!);
  write(edit);
  expect(store.pages).toEqual([remote]);
  expect(store.pending).toBe(false);
});

it("a stale discard cannot delete another window's update and a late refresh cannot undo a discard", async () => {
  const store = new ProcessingEdits("r", [start, other], vi.fn());
  const removed = vi.fn();
  store.onDiscard(removed);
  const remote = { ...start, revision: 2, draft: edit };
  const before = store.beforeRead();
  mock
    .mockRejectedValueOnce(conflict())
    .mockResolvedValueOnce({ id: "r", processing_drafts: [remote] })
    .mockImplementationOnce(async () => receipt(2));
  await store.discard(store.find(start.id)!);
  expect(store.find(start.id)).toEqual(remote);
  expect(removed).not.toHaveBeenCalled();
  await store.discard(store.find(other.id)!);
  expect(removed).toHaveBeenCalledExactlyOnceWith(other.id);
  store.sync([start, other], [], before);
  expect(store.pages).toEqual([remote]);
  store.sync([], [], before);
  expect(store.pages).toEqual([remote]);
  store.sync([], [], store.beforeRead());
  expect(store.pages).toEqual([]);
  expect(removed.mock.calls).toEqual([[other.id], [start.id]]);
});

it("binds discard confirmation to the displayed version and editor, even across studies", async () => {
  const store = new ProcessingEdits("r", [start], vi.fn());
  const seen = store.find(start.id)!;
  const second = new ProcessingEdits("another", [start], vi.fn());
  await expect(second.discard(seen)).rejects.toThrow("重新查看");
  const remote = { ...start, revision: 2 };
  store.sync([remote], [], store.beforeRead());
  await expect(store.discard(seen)).rejects.toThrow("重新查看");
  const replaced = store.find(start.id)!;
  store.update(start.id, edit);
  await expect(store.discard(replaced)).rejects.toThrow("重新查看");
  expect(store.removing(start.id)).toBe(false);
  expect(store.find(start.id)?.draft).toEqual(edit);
  expect(mock).not.toHaveBeenCalled();
});

it.each([false, true])(
  "keeps an unseen remote draft discarded across overlapping full reads (older reply last: %s)",
  (olderLast) => {
    const store = new ProcessingEdits("r", [], vi.fn());
    const created = store.beforeRead();
    const deleted = store.beforeRead();
    if (!olderLast) store.sync([start], [], created);
    store.sync([], [], deleted);
    if (olderLast) store.sync([start], [], created);
    expect(store.pages).toEqual([]);
    expect(mock).not.toHaveBeenCalled();
  },
);

it("does not treat an omitted list as a deletion or let it supersede an earlier full read", () => {
  const store = new ProcessingEdits("r", [start], vi.fn());
  const full = store.beforeRead();
  const partial = store.beforeRead();
  store.sync(undefined, [], partial);
  expect(store.pages).toEqual([start]);
  store.sync([start, other], [], full);
  expect(store.pages).toEqual([start, other]);
});

it("retains both a local save acknowledged during a read and an untouched temporary editor", async () => {
  const store = new ProcessingEdits("r", [start], vi.fn());
  const reading = store.beforeRead();
  store.open({ ...other, revision: 0 });
  store.update(start.id, edit);
  mock.mockImplementationOnce(async () => receipt(0));
  await store.flush();
  store.sync([], [], reading);
  expect(store.find(start.id)).toMatchObject({ revision: 2, draft: edit });
  expect(store.find(other.id)).toMatchObject({ revision: 0 });
  expect(mock).toHaveBeenCalledTimes(1);
});

it("does not discard the remote original if the local copy forked under a confirmation", async () => {
  const original = { ...start, title: "语序（副本）" };
  const store = new ProcessingEdits("r", [original], vi.fn());
  const remote = { ...original, revision: 2 };
  mock
    .mockRejectedValueOnce(conflict())
    .mockResolvedValueOnce({ id: "r", processing_drafts: [remote] })
    .mockImplementationOnce(async () => receipt(2));
  store.update(start.id, edit);
  const seen = store.find(start.id)!;
  await store.flush();
  await expect(store.discard(seen)).rejects.toThrow("重新查看");
  expect(mock).toHaveBeenCalledTimes(3);
  expect(store.find(start.id)).toEqual(remote);
  const copy = store.find(store.conflicts[0].current)!;
  expect(copy.title).toBe("语序（副本）");
  expect(editLabel(copy)).toBe("其余（副本）");
  expect(copy.draft?.transform?.name).toBe("其余");
});

it("allows confirmation after a pure save acknowledgement and uses its exact revision", async () => {
  const store = new ProcessingEdits("r", [start], vi.fn());
  mock.mockImplementation(async () => receipt(mock.mock.calls.length - 1));
  store.update(start.id, edit);
  const seen = store.find(start.id)!;
  await store.flush();
  expect(store.find(start.id)?.revision).toBe(2);
  await store.discard(seen);
  expect(body(1)).toMatchObject({
    discard: true,
    page: { revision: 2, draft: edit },
  });
  expect(store.pages).toEqual([]);
});

it("announces removal immediately during a save and cleans up exactly once on lost-receipt retry", async () => {
  const store = new ProcessingEdits("r", [start], vi.fn());
  const removed = vi.fn();
  const stop = store.onDiscard(removed);
  const write = store.writer(start.id);
  const stale = store.beforeRead();
  let reply!: (x: unknown) => void;
  mock
    .mockImplementationOnce(() => new Promise((resolve) => (reply = resolve)))
    .mockRejectedValueOnce(new ApiError(0, "未收到回执"))
    .mockImplementationOnce(async () => receipt(2));
  write(edit);
  const saving = store.flush();
  const seen = store.find(start.id)!;
  const version = store.snapshot();
  const discarding = store.discard(seen);
  expect(store.snapshot()).toBeGreaterThan(version);
  expect(store.removing(start.id)).toBe(true);
  expect(store.state(start.id)).toBe("正在放弃草稿");
  reply(receipt(0));
  const results = await Promise.allSettled([saving, discarding]);
  expect(results.map((r) => r.status)).toEqual(["rejected", "rejected"]);
  expect(removed).not.toHaveBeenCalled();
  expect(store.state(start.id)).toBe("尚未放弃草稿");
  expect(store.removing(start.id)).toBe(true);
  write({ ...edit, output_material_id: "late" });
  store.open({ ...start, mode: "scope" });
  expect(store.find(start.id)).toMatchObject({
    draft: edit,
    mode: "transform",
  });
  expect(body(1)).toMatchObject({ discard: true, page: { revision: 2 } });
  await store.flush();
  expect(body(2)).toEqual(body(1));
  await store.discard(seen);
  store.sync([start], [], stale);
  expect(removed).toHaveBeenCalledExactlyOnceWith(start.id);
  expect(store.pages).toEqual([]);
  expect(store.pending).toBe(false);
  stop();
});

it("clears the reading place once when another window has already discarded the draft", async () => {
  const store = new ProcessingEdits("r", [start], vi.fn());
  const removed = vi.fn();
  const closed = vi.fn();
  store.onDiscard(removed);
  const stop = store.onDiscard(closed);
  stop();
  mock
    .mockRejectedValueOnce(conflict())
    .mockResolvedValueOnce({ id: "r", processing_drafts: [] });
  await store.discard(store.find(start.id)!);
  expect(removed).toHaveBeenCalledExactlyOnceWith(start.id);
  expect(closed).not.toHaveBeenCalled();
  expect(store.pages).toEqual([]);
  expect(store.conflicts).toEqual([]);
});

it("does not fork a draft on unrelated errors or count a saved product as unfinished work", async () => {
  const store = new ProcessingEdits("r", [start], vi.fn());
  mock.mockRejectedValueOnce(new ApiError(409, "材料改变", "material_changed"));
  store.update(start.id, edit);
  await expect(store.flush()).rejects.toThrow("材料改变");
  expect(store.conflicts).toEqual([]);
  expect(store.find(start.id)?.draft).toEqual(edit);
  expect(unfinished(start)).toBe(true);
  expect(
    unfinished({ ...start, draft: { ...edit, output_material_id: "done" } }),
  ).toBe(false);
  expect(
    unfinished({ ...start, draft: { ...edit, component_material_ids: ["c"] } }),
  ).toBe(false);
  expect(
    unfinished({
      ...start,
      draft: {
        ...edit,
        component_material_ids: ["c"],
        reductionId: "fit",
        selected_components: [2],
      },
    }),
  ).toBe(true);
  const scoped: ProcessingPage = {
    ...start,
    draft: { scopes: { language: { kind: "language" } } },
  };
  expect(unfinished(scoped)).toBe(true);
  expect(
    unfinished({
      ...scoped,
      draft: { ...scoped.draft, saved_scope_sides: ["language"] },
    }),
  ).toBe(false);
});
