import { useCallback, useEffect, useRef, useState } from "react";
import { request, operationId, ApiError } from "./api/client";
import type { Research, ViewState } from "./api/client";
import { useProcessingEdits } from "./processingEdits";
import {
  continuityApi,
  type ContinuityOut,
  type ResearchContinuity,
  type SaveContinuity,
} from "./api/continuity";
export type Draft = Pick<Research, "title" | "question" | "notes" | "web_search_enabled">;
export const content = (r: Research): Draft => ({
  title: r.title,
  question: r.question,
  notes: r.notes,
  web_search_enabled: r.web_search_enabled,
});
const equal = (a: unknown, b: unknown) =>
  a === b || JSON.stringify(a) === JSON.stringify(b);
const position = (view: ViewState) => ({...view, continuity: undefined});
const samePosition = (a: ViewState, b: ViewState) =>
  a === b || equal(position(a), position(b));
// A refresh may advance a bookmark but cannot move the current reader.
const withBookmark = (local: ViewState, shared: ViewState) =>
  equal(local.continuity, shared.continuity)
    ? local : {...local, continuity: shared.continuity};
const latestContent = (incoming: Research, acknowledged: Research) =>
  incoming.version > acknowledged.version ||
  (incoming.version === acknowledged.version &&
    incoming.updated_at >= acknowledged.updated_at)
    ? incoming
    : acknowledged;
type PendingSave = { path: string; conflict?: ApiError } & (
  | {
      method: "PATCH";
      kind: "edit";
      body: Draft & { operation_id: string; expected_version: number };
    }
  | {
      method: "PUT";
      kind: "view";
      body: { operation_id: string; expected_version: number; view: ViewState };
    }
);
export function useStudy(initial: Research) {
  const [server, setServer] = useState(initial);
  const base = useRef(initial);
  const [draft, setDraft] = useState<Draft>(content(initial));
  const desired = useRef(draft);
  const [context, setContext] = useState<ViewState>(initial.view);
  const desiredView = useRef(initial.view);
  // A newer shared /view can belong to a different window. Only compare
  // gestures to a position acknowledged for this window.
  const acknowledgedPosition = useRef(initial.view);
  const [status, setStatus] = useState("已保存");
  const [error, setError] = useState<ApiError>();
  const [commandBusy, setCommandBusy] = useState(false);
  const running = useRef<Promise<void> | null>(null);
  const continuityPending = useRef<{
    key: string;
    command: SaveContinuity;
  } | null>(null);
  const pending = useRef<PendingSave | null>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const publish = (r: Research) => {
    base.current = r;
    if (alive.current) setServer(r);
  };
  const flush = useCallback(async () => {
    if (running.current) return running.current;
    // A rejected version cannot succeed by replaying the same operation.
    // Retry uncertain network receipts with the original operation ID.
    if (pending.current?.conflict) throw pending.current.conflict;
    if (continuityPending.current)
      throw new ApiError(0, "上次阅读位置是否保存成功还不确定，请先重试保存。");
    const run = async () => {
      let retriedPosition = false;
      try {
        setStatus(
          !equal(desired.current, content(base.current))
            ? "保存中"
            : "保存浏览状态",
        );
        setError(undefined);
        while (
          pending.current ||
          !equal(desired.current, content(base.current)) ||
          !samePosition(desiredView.current, acknowledgedPosition.current)
        ) {
          if (!pending.current) {
            const r = base.current;
            pending.current = !equal(desired.current, content(r))
              ? {
                  path: `/researches/${r.id}`,
                  method: "PATCH",
                  kind: "edit",
                  body: {
                    operation_id: operationId(),
                    expected_version: r.version,
                    ...desired.current,
                  },
                }
              : {
                  path: `/researches/${r.id}/view`,
                  method: "PUT",
                  kind: "view",
                  body: {
                    operation_id: operationId(),
                    expected_version: r.view_version,
                    view: desiredView.current,
                  },
                };
          }
          const item = pending.current;
          let result: Research;
          try {
            result = await request<Research>(item.path, {
              method: item.method,
              body: JSON.stringify(item.kind === "view"
                ? {...item.body, view: position(item.body.view)}
                : item.body),
            });
          } catch (cause) {
            // A different reader moved. Only rebase the passive position. An
            // explicit bookmark, study edit or uncertain operation is never replayed here.
            if (retriedPosition || item.kind !== "view" || !(cause instanceof ApiError) ||
                cause.status !== 409 || cause.code !== "view_position_changed") throw cause;
            retriedPosition = true;
            const latest = await request<Research>("/researches/" + base.current.id);
            if (latest.id !== base.current.id || latest.view_version <= item.body.expected_version) throw cause;
            if (latest.view_version >= base.current.view_version)
              publish({...base.current, view_version: latest.view_version, view: latest.view});
            acknowledgedPosition.current = base.current.view;
            const local = withBookmark(desiredView.current, base.current.view);
            desiredView.current = local;
            if (alive.current) setContext(local);
            pending.current = null;
            continue;
          }
          const acknowledged = base.current;
          if (item.kind === "view") {
            const current =
              result.view_version >= acknowledged.view_version
                ? result
                : acknowledged;
            acknowledgedPosition.current = result.view;
            const local = samePosition(desiredView.current, item.body.view)
              ? result.view : desiredView.current;
            desiredView.current = withBookmark(local, current.view);
            if (alive.current) setContext(desiredView.current);
            publish({
              ...acknowledged,
              view: current.view,
              view_version: current.view_version,
            });
          } else {
            const current = latestContent(result, acknowledged);
            // A late receipt clears the submitted edits. Only fields edited
            // again during the request stay queued against the newer version.
            const next = { ...desired.current };
            for (const key of Object.keys(next) as (keyof Draft)[]) {
              if (equal(next[key], item.body[key])) Object.assign(next, { [key]: current[key] });
            }
            desired.current = next;
            if (alive.current) setDraft(next);
            publish({
              ...current,
              view: acknowledged.view,
              view_version: acknowledged.view_version,
            });
          }
          pending.current = null;
        }
        if (alive.current) setStatus("已保存");
      } catch (e) {
        const failedKind = pending.current?.kind;
        const onlyView =
          failedKind === "view" &&
          equal(desired.current, content(base.current));
        if (pending.current && e instanceof ApiError && e.status === 409) {
          pending.current.conflict = new ApiError(
            409,
            onlyView ? "浏览位置有冲突，请确认要使用的位置。" : "保存有冲突，请先核对服务器版本。",
            e.code,
          );
        }
        if (e instanceof ApiError && e.status === 422) pending.current = null;
        const failure = pending.current?.conflict ?? e;
        if (alive.current) {
          setStatus(onlyView ? "浏览状态保存失败" : "保存失败");
          setError(
            failure instanceof ApiError
              ? failure
              : new ApiError(
                  0,
                  onlyView
                    ? "网络连接失败，浏览位置与选择仍保留在当前窗口"
                    : "网络连接失败，编辑仍保留在当前窗口",
                ),
          );
        }
        throw failure;
      }
    };
    running.current = run();
    try {
      await running.current;
    } finally {
      running.current = null;
    }
  }, []);
  const edit = useCallback((patch: Partial<Draft>) => {
    desired.current = { ...desired.current, ...patch };
    setDraft(desired.current);
    if (continuityPending.current) return;
    setStatus(pending.current?.conflict ? "保存失败" : "待保存");
  }, []);
  const saveContext = useCallback((value: ViewState) => {
    if (!equal(desiredView.current, value)) {
      desiredView.current = value;
      setContext(value);
      if (pending.current?.conflict || continuityPending.current) return;
      setStatus(
        !equal(desired.current, content(base.current))
          ? "待保存"
          : "浏览状态待保存",
      );
    }
  }, []);
  const processing = useProcessingEdits(initial, (id, copy) => {
    const view = desiredView.current;
    if (!view.open_processing_ids?.includes(id)) return;
    saveContext({
      ...view,
      open_processing_ids: view.open_processing_ids.map(item => item === id ? copy : item),
      active_processing_id: view.active_processing_id === id ? copy : view.active_processing_id,
    });
  });
  useEffect(() => {
    if (continuityPending.current || (status !== "待保存" && status !== "浏览状态待保存")) return;
    const timer = setTimeout(() => void flush().catch(() => {}), 800);
    return () => clearTimeout(timer);
  }, [draft, context, status, flush]);
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (
        busy.current ||
        processing.pending ||
        continuityPending.current ||
        pending.current ||
        !equal(desired.current, content(base.current)) ||
        !samePosition(desiredView.current, acknowledgedPosition.current)
      ) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);
  const resolve = async (keepLocal: boolean) => {
    if (continuityPending.current)
      throw new ApiError(0, "上次阅读位置是否保存成功还不确定，请先重试保存。");
    const current = await request<Research>(`/researches/${base.current.id}`);
    const before = content(base.current);
    pending.current = null;
    publish(current);
    desiredView.current = withBookmark(desiredView.current, current.view);
    setContext(desiredView.current);
    if (!keepLocal) {
      desired.current = content(current);
      setDraft(desired.current);
      setStatus("已保存");
      setError(undefined);
    } else {
      const next = content(current);
      for (const key of Object.keys(next) as (keyof Draft)[]) {
        if (!equal(desired.current[key], before[key]))
          Object.assign(next, { [key]: desired.current[key] });
      }
      desired.current = next;
      setDraft(next);
      await flush();
    }
  };
  const refresh = async () => {
    const id = base.current.id;
    const draftsBeforeRead = processing.beforeRead();
    const incoming = await request<Research>(`/researches/${id}`);
    if (incoming.id !== id)
      throw new ApiError(409, "研究更新回执不属于此研究。");
    processing.sync(incoming.processing_drafts, desiredView.current.open_processing_ids ?? [], draftsBeforeRead);
    const acknowledged = base.current;
    const data = latestContent(incoming, acknowledged);
    // Track the server version separately from the local reading position.
    const viewing =
      incoming.view_version > acknowledged.view_version
        ? incoming
        : acknowledged;
    const current = {
      ...data,
      view: viewing.view,
      view_version: viewing.view_version,
    };
    const next = { ...desired.current };
    for (const key of Object.keys(next) as (keyof Draft)[]) {
      if (equal(desired.current[key], acknowledged[key]))
        Object.assign(next, { [key]: current[key] });
    }
    // A view retry must preserve the latest local gesture, even a return to
    // the original rows. Only the dedicated continuity command owns this field.
    const view = withBookmark(desiredView.current, current.view);
    publish(current);
    desired.current = next;
    desiredView.current = view;
    if (alive.current) {
      setDraft(next);
      setContext(view);
      setStatus((previous) =>
        previous.endsWith("保存失败")
          ? previous
          : !equal(next, content(current))
            ? "待保存"
            : !samePosition(view, acknowledgedPosition.current)
              ? "浏览状态待保存"
              : "已保存",
      );
    }
  };
  const busy = useRef(false);
  const resolveView = async () => {
    if (pending.current?.kind !== "view" || error?.status !== 409)
      throw new ApiError(0, "浏览位置保存结果尚未确认，请先重试。");
    await refresh();
    // The rejected view operation has no write; retry the latest local position
    // against the refreshed view version, without resolving any content edits.
    acknowledgedPosition.current = base.current.view;
    pending.current = null;
    await flush();
  };
  const saveContinuity = useCallback(async (continuity: ResearchContinuity) => {
    if (busy.current) throw new Error("另一项保存尚未完成，请稍后重试。");
    const key = JSON.stringify(continuity);
    if (continuityPending.current && continuityPending.current.key !== key)
      throw new Error("上次阅读位置是否保存成功还不确定，请先重试保存。");
    busy.current = true;
    setCommandBusy(true);
    let result: ContinuityOut | undefined;
    let submitted = false;
    try {
      // Recover an uncertain receipt before sending gestures with an old
      // view version. Normal autosaves stay queued while this is pending.
      if (!continuityPending.current) await flush();
      if (!continuityPending.current)
        continuityPending.current = {
          key,
          command: {
            operation_id: operationId(),
            expected_view_version: base.current.view_version,
            continuity,
          },
        };
      const command = continuityPending.current.command;
      const saving = async () => {
        submitted = true;
        const saved = await continuityApi.save(base.current.id, command);
        if (saved.research_id !== base.current.id)
          throw new ApiError(409, "保存回执不属于此研究。");
        result = saved;
        continuityPending.current = null;
        // An idempotent receipt can precede a later acknowledged view. Never
        // move the local version backwards or replace those newer positions.
        if (saved.view_version >= base.current.view_version) {
          const view = { ...base.current.view, continuity: saved.value };
          publish({ ...base.current, view, view_version: saved.view_version });
          desiredView.current = {
            ...desiredView.current,
            continuity: saved.value,
          };
          if (alive.current) setContext(desiredView.current);
        }
      };
      running.current = saving();
      try {
        await running.current;
      } finally {
        running.current = null;
      }
      // Gestures made during this command stay queued and use its new version.
      void flush().catch(() => {});
      return result!;
    } catch (error) {
      if (
        submitted &&
        error instanceof ApiError &&
        error.status >= 400 &&
        error.status < 500
      )
        continuityPending.current = null;
      if (submitted && alive.current) {
        setStatus("阅读位置保存失败");
        setError(
          error instanceof ApiError
            ? error
            : new ApiError(0, (error as Error).message),
        );
      }
      throw error;
    } finally {
      busy.current = false;
      if (alive.current) setCommandBusy(false);
    }
  }, [flush]);
  // A component can go away while its receipt is missing. Explicit retry and
  // leave-study commands must be able to reclaim the original operation here.
  const flushAll = useCallback(async () => {
    const receipt=continuityPending.current;
    if(receipt && !busy.current) await saveContinuity(receipt.command.continuity);
    await flush();
  },[saveContinuity,flush]);
  const updateContext = useCallback(
    (patch: Partial<ViewState>) => {
      const current = desiredView.current;
      // The canvas and the discussion can move in the same event. Neither
      // consumer has to round-trip the other reader's last acknowledged place.
      const next = { ...current, ...patch };
      if (patch.reading_place) {
        next.reading_place = { ...current.reading_place, ...patch.reading_place };
      }
      saveContext(next);
    },
    [saveContext],
  );
  return {
    processing,
    server,
    snapshot: () => base.current,
    // A report link records the clicked passage and leaves the document in
    // the same event. The rendered context still describes the previous frame.
    readingPlace: () => desiredView.current.reading_place,
    commandBusy,
    viewPending:
      pending.current?.kind === "view" ||
      !samePosition(desiredView.current, acknowledgedPosition.current),
    draft,
    context,
    status: ["浏览状态待保存", "保存浏览状态"].includes(status)
      ? "已保存"
      : status,
    error,
    errorKind: !error
      ? undefined
      : status === "浏览状态保存失败"
        ? ("view" as const)
        : status === "阅读位置保存失败"
          ? ("continuity" as const)
          : ("edit" as const),
    edit,
    saveContext,
    updateContext,
    flush:flushAll,
    saveContinuity,
    resolve,
    resolveView,
    refresh,
  };
}
export type Study = ReturnType<typeof useStudy>;
