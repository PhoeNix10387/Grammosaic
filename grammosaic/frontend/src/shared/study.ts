import { useCallback, useEffect, useRef, useState } from "react";
import { request, operationId, ApiError } from "./api/client";
import type { Research, ViewState } from "./api/client";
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
  JSON.stringify(a) === JSON.stringify(b);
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
      throw new ApiError(0, "上次草稿或阅读位置保存结果未知，请先重试原内容。");
    const run = async () => {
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
          !equal(desiredView.current, base.current.view)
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
          const result = await request<Research>(item.path, {
            method: item.method,
            body: JSON.stringify(item.body),
          });
          const acknowledged = base.current;
          if (item.kind === "view") {
            const current =
              result.view_version >= acknowledged.view_version
                ? result
                : acknowledged;
            if (equal(desiredView.current, item.body.view)) {
              desiredView.current = current.view;
              if (alive.current) setContext(current.view);
            }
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
    setStatus(pending.current?.conflict ? "保存失败" : "待保存");
  }, []);
  const saveContext = useCallback((value: ViewState) => {
    if (!equal(desiredView.current, value)) {
      desiredView.current = value;
      setContext(value);
      if (pending.current?.conflict) return;
      setStatus(
        !equal(desired.current, content(base.current))
          ? "待保存"
          : "浏览状态待保存",
      );
    }
  }, []);
  useEffect(() => {
    if (status !== "待保存" && status !== "浏览状态待保存") return;
    const timer = setTimeout(() => void flush().catch(() => {}), 800);
    return () => clearTimeout(timer);
  }, [draft, context, status, flush]);
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (
        busy.current ||
        continuityPending.current ||
        pending.current ||
        !equal(desired.current, content(base.current)) ||
        !equal(desiredView.current, base.current.view)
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
      throw new ApiError(0, "上次草稿或阅读位置保存结果未知，请先重试原内容。");
    const current = await request<Research>(`/researches/${base.current.id}`);
    pending.current = null;
    publish(current);
    desiredView.current = current.view;
    setContext(current.view);
    if (!keepLocal) {
      desired.current = content(current);
      setDraft(desired.current);
      setStatus("已保存");
      setError(undefined);
    } else await flush();
  };
  const refresh = async () => {
    const id = base.current.id;
    const incoming = await request<Research>(`/researches/${id}`);
    if (incoming.id !== id)
      throw new ApiError(409, "研究更新回执不属于此研究。");
    const acknowledged = base.current;
    const data = latestContent(incoming, acknowledged);
    const viewing =
      incoming.view_version >= acknowledged.view_version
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
    const view = equal(desiredView.current, acknowledged.view)
      ? current.view
      : desiredView.current;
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
            : !equal(view, current.view)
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
    pending.current = null;
    await flush();
  };
  const saveContinuity = async (continuity: ResearchContinuity) => {
    if (busy.current) throw new Error("另一项保存尚未完成，请稍后重试。");
    const key = JSON.stringify(continuity);
    if (continuityPending.current && continuityPending.current.key !== key)
      throw new Error("上次草稿或阅读位置保存结果未知，请先重试原内容。");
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
      if (alive.current) {
        setStatus("草稿或阅读位置保存失败");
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
  };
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
    server,
    snapshot: () => base.current,
    commandBusy,
    viewPending:
      pending.current?.kind === "view" ||
      !equal(desiredView.current, base.current.view),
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
        : status === "草稿或阅读位置保存失败"
          ? ("continuity" as const)
          : ("edit" as const),
    edit,
    saveContext,
    updateContext,
    flush,
    saveContinuity,
    resolve,
    resolveView,
    refresh,
  };
}
export type Study = ReturnType<typeof useStudy>;
