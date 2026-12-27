import { useEffect, useState, useSyncExternalStore } from "react";
import { ApiError, operationId, request, type Research } from "./api/client";
import type { components } from "./api/generated";

export type ProcessingPage = components["schemas"]["ProcessingPage"];
type Change = components["schemas"]["SaveProcessingDraft"];
type Receipt = components["schemas"]["ProcessingDraftOut"];
type Entry = {
  editor: number;
  page: ProcessingPage;
  observedAt: number;
  // A save receipt or a view switch can replace the snapshot behind a modal
  // without changing the draft it showed. Never extend this across edits.
  equivalent?: WeakSet<ProcessingPage>;
  dirty?: boolean;
  writing?: Promise<void>;
  command?: Change;
  discard?: boolean;
  error?: Error;
};

const same = (a: unknown, b: unknown) =>
  JSON.stringify(a) === JSON.stringify(b);
export const processingId = () => "processing:" + operationId();

function replacePage(entry: Entry, page: ProcessingPage) {
  if (page.id === entry.page.id && page.draft === entry.page.draft) {
    (entry.equivalent ??= new WeakSet()).add(entry.page);
  } else {
    entry.equivalent = undefined;
  }
  entry.page = page;
}

export function unfinished(page: ProcessingPage) {
  const draft = page.draft;
  if (!draft) return false;
  if (draft.selected_components?.length) return true;
  if (
    draft.scopes &&
    (["language", "society"] as const).some(
      (side) =>
        draft.scopes?.[side] && !draft.saved_scope_sides?.includes(side),
    )
  )
    return true;
  return (
    !draft.output_material_id &&
    !draft.component_material_ids?.length &&
    !!(draft.transform || draft.editor || draft.layout || draft.reductionId)
  );
}

const copyTitle = (name: string) =>
  name.replace(/(?:（副本）)+$/u, "") + "（副本）";

export function editLabel(page: ProcessingPage) {
  const name = page.draft?.transform?.name?.trim() || page.title;
  return page.title.endsWith("（副本）") ? copyTitle(name) : name;
}

function difference(a: ProcessingPage, b: ProcessingPage) {
  const changes = [];
  if (
    !same(
      a.draft?.selected_components ?? [],
      b.draft?.selected_components ?? [],
    )
  )
    changes.push("所选成分");
  if (!same(a.draft?.scopes, b.draft?.scopes)) changes.push("范围");
  if (a.draft?.transform?.name !== b.draft?.transform?.name)
    changes.push("名称");
  const earlier = a.draft?.transform?.method;
  const local = b.draft?.transform?.method;
  if (
    earlier?.kind === "binary" &&
    local?.kind === "binary" &&
    !same(earlier.selected_codes, local.selected_codes)
  )
    changes.push("记为 1 的类别");
  else if (!same(earlier, local) || !same(a.draft?.layout, b.draft?.layout))
    changes.push("编码或计算规则");
  return changes.join("、") || "编辑内容";
}

type Conflict = { current: string; original?: string; message: string };

/** Each page has its own acknowledged version and in-flight operation. Merely
 * opening an editor, switching modes or closing its tab has no write authority. */
export class ProcessingEdits {
  private entries = new Map<string, Entry>();
  private nextEditor = 0;
  private sequence = 0;
  private latestList = 0;
  private removed = new Set<string>();
  private listeners = new Set<() => void>();
  private discardListeners = new Set<(id: string) => void>();
  private version = 0;
  conflicts: Conflict[] = [];
  constructor(
    private readonly research: string,
    initial: ProcessingPage[],
    private readonly onFork: (original: string, copy: string) => void,
  ) {
    for (const page of initial) this.add(page);
  }
  private add(page: ProcessingPage, observedAt = ++this.sequence) {
    this.entries.set(page.id, {
      editor: ++this.nextEditor,
      page: { ...page },
      observedAt,
    });
  }
  // A conflict can change the page ID while a calculation is running. Keep
  // its mounted editor and even an already captured callback on the local copy.
  editorKey(id: string) {
    return this.entries.get(id)?.editor;
  }
  writer(id: string) {
    const entry = this.entries.get(id);
    return (draft: ProcessingPage["draft"]) => {
      if (entry && this.entries.get(entry.page.id) === entry)
        this.update(entry.page.id, draft);
    };
  }
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  onDiscard(listener: (id: string) => void) {
    this.discardListeners.add(listener);
    return () => {
      this.discardListeners.delete(listener);
    };
  }
  private finishDiscard(id: string) {
    this.removed.add(id);
    this.entries.delete(id);
    for (const listener of this.discardListeners) listener(id);
  }
  snapshot = () => this.version;
  private change() {
    this.version++;
    this.listeners.forEach((notify) => notify());
  }
  get pages() {
    return [...this.entries.values()].map((e) => e.page);
  }
  get failures() {
    return [...this.entries.values()].filter((e) => e.error);
  }
  get pending() {
    return [...this.entries.values()].some(
      (e) => e.dirty || e.command || e.writing,
    );
  }
  get queued() {
    return [...this.entries.values()].some(
      (e) => e.dirty && !e.writing && !e.error,
    );
  }
  find(id: string) {
    return this.entries.get(id)?.page;
  }
  edited(id: string) {
    const entry = this.entries.get(id);
    return !!(
      entry &&
      (entry.page.revision || entry.dirty || entry.writing || entry.command)
    );
  }
  state(id: string) {
    const entry = this.entries.get(id);
    if (entry?.discard) return entry.error ? "尚未放弃草稿" : "正在放弃草稿";
    if (entry?.error) return "草稿未保存";
    if (entry?.writing || entry?.dirty) return "正在保存草稿";
    return entry?.page.revision ? "草稿已保存" : "";
  }
  removing(id: string) {
    return !!this.entries.get(id)?.discard;
  }
  // Viewer-only options can change without committing the editor contents.
  open(page: ProcessingPage) {
    const e = this.entries.get(page.id);
    if (e?.discard) return;
    if (e) {
      replacePage(e, {
        ...e.page,
        mode: page.mode,
        source_exploration_id: page.source_exploration_id,
      });
    } else if (!this.removed.has(page.id)) this.add(page);
    this.change();
  }
  // Drafts do not advance the research version. Order full reads by request,
  // not arrival, and protect local receipts newer than the start of the read.
  beforeRead() {
    return ++this.sequence;
  }
  sync(pages: ProcessingPage[] | undefined, open: string[], reading: number) {
    if (!pages || reading <= this.latestList) return;
    this.latestList = reading;
    let changed = false;
    const kept = new Set(pages.map((p) => p.id));
    for (const [id, e] of this.entries) {
      if (
        kept.has(id) ||
        open.includes(id) ||
        !e.page.revision ||
        e.observedAt > reading ||
        e.dirty ||
        e.command ||
        e.writing
      )
        continue;
      this.finishDiscard(id);
      changed = true;
    }
    for (const page of pages) {
      const e = this.entries.get(page.id);
      if (
        this.removed.has(page.id) ||
        (e &&
          (open.includes(page.id) ||
            e.dirty ||
            e.command ||
            e.writing ||
            e.page.revision >= page.revision))
      )
        continue;
      this.add(page, reading);
      changed = true;
    }
    if (changed) this.change();
  }
  update(id: string, draft: ProcessingPage["draft"]) {
    const e = this.entries.get(id);
    if (!e || e.discard || same(e.page.draft, draft)) return;
    replacePage(e, { ...e.page, draft });
    e.dirty = true;
    if (!e.command) e.error = undefined;
    this.change();
  }
  async discard(page: ProcessingPage) {
    const e = this.entries.get(page.id);
    if (!e && this.removed.has(page.id)) return;
    if (!e || (e.page !== page && !e.equivalent?.has(page)))
      throw new Error("这份草稿已发生变化，请重新查看后再确认是否放弃。");
    e.discard = true;
    e.dirty = true;
    if (e.writing) this.change();
    await this.save(e);
  }
  dismiss(c: Conflict) {
    this.conflicts = this.conflicts.filter((item) => item !== c);
    this.change();
  }
  private async conflict(e: Entry) {
    const result = await request<Research>("/researches/" + this.research);
    if (result.id !== this.research)
      throw new Error("无法核对这份草稿的所属研究。");
    const id = e.page.id;
    const other = result.processing_drafts?.find((p) => p.id === id);
    e.command = undefined;
    if (other) this.add(other);
    else if (e.discard) this.finishDiscard(id);
    else {
      this.entries.delete(id);
      this.removed.add(id);
    }
    if (e.discard) {
      if (other)
        this.conflicts.push({
          current: id,
          message: "这份草稿已在另一窗口更新。已保留更新后的版本。",
        });
      this.change();
      return;
    }
    const copy = processingId();
    this.conflicts.push({
      current: copy,
      original: other?.id,
      message: other
        ? "两个窗口的" +
          difference(other, e.page) +
          "不同。此处的修改已分开保留，另一版仍在原草稿中。"
        : "另一窗口已放弃原草稿。本窗口的修改会另存一份。",
    });
    replacePage(e, {
      ...e.page,
      id: copy,
      revision: 0,
      title: copyTitle(e.page.title),
    });
    e.dirty = true;
    this.entries.set(copy, e);
    this.onFork(id, copy);
    this.change();
  }
  private async drain(e: Entry) {
    while (e.command || e.dirty) {
      if (!e.command) {
        e.command = {
          operation_id: operationId(),
          page: e.page,
          discard: !!e.discard,
        };
        e.dirty = false;
      }
      const command = e.command;
      let receipt: Receipt;
      try {
        receipt = await request<Receipt>(
          "/researches/" + this.research + "/processing-drafts",
          {
            method: "PUT",
            body: JSON.stringify(command),
          },
        );
      } catch (cause) {
        if (
          cause instanceof ApiError &&
          cause.status === 409 &&
          cause.code === "processing_draft_conflict"
        ) {
          await this.conflict(e);
          if (e.discard) return;
          continue;
        }
        // Only known rejections can be superseded. A lost receipt must be
        // reclaimed with the original ID before later changes are submitted.
        if (
          cause instanceof ApiError &&
          [400, 404, 409, 422].includes(cause.status)
        ) {
          e.command = undefined;
          e.dirty = true;
        }
        throw cause;
      }
      if (
        receipt.research_id !== this.research ||
        receipt.page.id !== command.page.id ||
        receipt.discarded !== command.discard ||
        receipt.page.revision < command.page.revision
      )
        throw new Error("草稿保存回执与这次编辑不符，请重试。");
      e.command = undefined;
      if (receipt.discarded) {
        this.finishDiscard(e.page.id);
        return;
      }
      // A later keystroke or local mode change always wins over the echoed form.
      replacePage(e, { ...e.page, revision: receipt.page.revision });
      e.observedAt = ++this.sequence;
    }
  }
  private save(e: Entry) {
    if (e.writing) return e.writing;
    e.error = undefined;
    e.writing = this.drain(e)
      .catch((cause) => {
        e.error = cause instanceof Error ? cause : new Error(String(cause));
        throw e.error;
      })
      .finally(() => {
        e.writing = undefined;
        this.change();
      });
    this.change();
    return e.writing;
  }
  async flush(retry = true) {
    const waiting = [...this.entries.values()].filter(
      (e) => (e.dirty || e.command || e.writing) && (retry || !e.error),
    );
    await Promise.all(waiting.map((e) => this.save(e)));
  }
}

export function useProcessingEdits(
  research: Research,
  onFork: (id: string, copy: string) => void,
) {
  const [store] = useState(
    () =>
      new ProcessingEdits(
        research.id,
        research.processing_drafts ?? [],
        onFork,
      ),
  );
  const version = useSyncExternalStore(store.subscribe, store.snapshot);
  useEffect(() => {
    if (!store.queued) return;
    const timer = window.setTimeout(
      () => void store.flush(false).catch(() => {}),
      500,
    );
    return () => window.clearTimeout(timer);
  }, [store, version]);
  return store;
}
