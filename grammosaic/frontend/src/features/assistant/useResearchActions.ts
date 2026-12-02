import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, operationId, request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { researchActionsApi } from "../../shared/api/researchActions";
import type {
  ResearchActionState,
  ResearchActionValue,
} from "../../shared/api/researchActions";
import { activeTask, type Task } from "./taskState";

type Schema = components["schemas"];
type Pending =
  | { kind: "reply"; body: Schema["UserChoice"] }
  | { kind: "stop"; body: Schema["StopResearchJob"] };
type Intent =
  | { kind: "reply"; body: Omit<Schema["UserChoice"], "operation_id"> }
  | { kind: "stop"; body: Omit<Schema["StopResearchJob"], "operation_id"> };

// This hook only consumes the coordinator's actions. It never applies a choice
// or starts numerical work in parallel with its continuation assistant.
export function useResearchActions(
  research: string,
  task?: Task,
  beforeReply?: () => Promise<void>,
  pollTag?: string,
) {
  const [state, setState] = useState<{
    key: string;
    value: ResearchActionState;
  }>();
  const [loading, setLoading] = useState(false);
  const [readError, setReadError] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [unknown, setUnknown] = useState(false);
  const [last, setLast] = useState<ResearchActionValue>();
  const pending = useRef<Pending | null>(null);
  const lock = useRef(false);
  const scope = useRef(research);
  scope.current = research;
  const alive = useRef(true);
  const observed = useRef(pollTag);
  observed.current = pollTag;
  const reads = useRef(0);
  const controller = useRef<AbortController | null>(null);
  const origins = useRef(new Map<string, Schema["ActionContext"]>());
  const checkedHistory = useRef(new Set<string>());
  if (
    task &&
    ["queued", "running", "waiting_for_input", "succeeded"].includes(
      task.status,
    ) &&
    Number.isInteger(task.generation)
  )
    origins.current.set(task.id, {
      task_id: task.id,
      generation: task.generation,
    });
  const context = task
    ? (origins.current.get(task.id) ?? {
        task_id: task.id,
        generation: task.generation,
      })
    : null;
  const key =
    task?.kind === "assistant" && Number.isInteger(task.generation)
      ? JSON.stringify([research, context])
      : "";
  const currentKey = useRef(key);
  currentKey.current = key;
  const refresh = useCallback(async () => {
    if (!key || !context) return;
    const sequence = ++reads.current;
    controller.current?.abort();
    const abort = new AbortController();
    controller.current = abort;
    try {
      let value = await researchActionsApi.context(
        research,
        context,
        abort.signal,
      );
      if (
        typeof value.applicable !== "boolean" ||
        ![value.questions, value.choices, value.receipts].every(Array.isArray)
      )
        throw new Error("原任务动作状态不完整；保留当前查看与回复草稿。");
      let valueKey = key;
      const ownRecord = (
        records: ResearchActionState,
        original: Schema["ActionContext"],
      ) =>
        [...records.questions, ...records.choices, ...records.receipts].some(
          (record) =>
            record.origin.task_id === original.task_id &&
            record.origin.generation === original.generation,
        );
      if (
        task &&
        !value.applicable &&
        !ownRecord(value, context) &&
        !checkedHistory.current.has(key)
      ) {
        // A stopped task increments generation. On reopen, recover only
        // generations actually recorded by its owned events, never N - 1.
        const generations = new Set<number>();
        let cursor = 0;
        while (!abort.signal.aborted) {
          const events = await request<Schema["TaskEvent"][]>(
            `/researches/${encodeURIComponent(research)}/tasks/${encodeURIComponent(context.task_id)}/events?after=${cursor}`,
            { signal: abort.signal },
          );
          for (const event of events)
            if (Number.isInteger(event.generation) && event.generation >= 1)
              generations.add(event.generation);
          if (events.length < 100) break;
          const next = events.at(-1)!.id;
          if (next <= cursor)
            throw new Error("原任务历史分页没有前进；保留当前记录待核对。");
          cursor = next;
        }
        for (const generation of [...generations].sort((a, b) => b - a)) {
          if (generation === context.generation || abort.signal.aborted)
            continue;
          const original = { task_id: context.task_id, generation };
          const historical = await researchActionsApi.context(
            research,
            original,
            abort.signal,
          );
          if (ownRecord(historical, original)) {
            if (
              abort.signal.aborted ||
              !alive.current ||
              scope.current !== research ||
              currentKey.current !== key
            )
              return;
            value = historical;
            valueKey = JSON.stringify([research, original]);
            origins.current.set(context.task_id, original);
            break;
          }
        }
        checkedHistory.current.add(key);
      }
      if (
        alive.current &&
        scope.current === research &&
        currentKey.current === key &&
        reads.current === sequence &&
        !abort.signal.aborted
      ) {
        setState({ key: valueKey, value });
        setReadError("");
      }
      return value;
    } catch (e) {
      if (
        alive.current &&
        currentKey.current === key &&
        reads.current === sequence &&
        !abort.signal.aborted
      )
        setReadError((e as Error).message);
    } finally {
      if (
        alive.current &&
        currentKey.current === key &&
        reads.current === sequence
      )
        setLoading(false);
    }
  }, [research, key]);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      controller.current?.abort();
    };
  }, []);
  useEffect(() => {
    pending.current = null;
    lock.current = false;
    setBusy(false);
    setUnknown(false);
    setError("");
    setLast(undefined);
  }, [research]);
  useEffect(() => {
    if (!key) {
      setLoading(false);
      return;
    }
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    setLoading(true);
    let lastSuccessfulTag: string | undefined;
    const poll = async () => {
      const tag = observed.current;
      if (tag && tag === lastSuccessfulTag) {
        timer = setTimeout(poll, document.hidden ? 10000 : 1500);
        return;
      }
      const value = await refresh();
      if (value) lastSuccessfulTag = tag;
      if (!stopped) {
        const delay = !value
          ? 5000
          : tag || (task && activeTask(task))
            ? document.hidden
              ? 10000
              : 1500
            : 30000;
        timer = setTimeout(poll, delay);
      }
    };
    void poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
      controller.current?.abort();
    };
  }, [refresh, task?.status, task?.updated_at]);

  const validate = (command: Pending, value: ResearchActionValue) => {
    if (!("research_id" in value) || value.research_id !== research)
      throw new Error("动作回执类型或研究归属不一致；保留原请求，等待核对。");
    if (command.kind === "reply") {
      if (
        !("version" in value) ||
        value.version !== "research-choice-v1" ||
        value.question_id !== command.body.question_id ||
        value.outcome !== command.body.outcome ||
        value.option_id !== (command.body.option_id ?? null) ||
        value.text !== command.body.text
      )
        throw new Error("回复回执与原请求不一致；不会替换原问题。");
    } else if (
      !("generation" in value) ||
      !("id" in value) ||
      value.id !== command.body.job_id
    )
      throw new Error("停止回执与原任务不一致。");
  };
  const post = (command: Pending) => {
    if (command.kind === "reply")
      return researchActionsApi.reply(research, command.body);
    return researchActionsApi.stop(research, command.body);
  };
  const perform = async (intent?: Intent) => {
    if (lock.current) throw new Error("动作正在提交，请稍候。");
    if (!intent && !pending.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    let command = pending.current;
    const recovering = !!command;
    try {
      if (!command && intent) {
        if (intent.kind === "reply" && beforeReply) {
          await beforeReply();
          if (!alive.current || scope.current !== research) return;
        }
        command = {
          ...intent,
          body: { ...intent.body, operation_id: operationId() },
        } as Pending;
        pending.current = command;
      }
      if (!command) return;
      let value: ResearchActionValue;
      if (recovering) {
        try {
          value = await researchActionsApi.operation(
            research,
            command.body.operation_id,
          );
        } catch (e) {
          if (!(e instanceof ApiError) || e.status !== 404) throw e;
          // The original operation has no receipt. Reuse its exact body and ID.
          value = await post(command);
        }
      } else value = await post(command);
      validate(command, value);
      if (!alive.current || scope.current !== research) return;
      pending.current = null;
      setUnknown(false);
      setLast(value);
      setState((old) => {
        if (!old || old.key !== currentKey.current) return old;
        if ("version" in value && value.version === "research-choice-v1")
          return {
            ...old,
            value: {
              ...old.value,
              choices: [
                ...old.value.choices.filter((choice) => choice.id !== value.id),
                value,
              ],
            },
          };
        return old;
      });
      void refresh();
      if (intent) {
        const { operation_id: _operation, ...original } = command.body;
        if (
          intent.kind !== command.kind ||
          JSON.stringify(original) !== JSON.stringify(intent.body)
        )
          throw new Error(
            "上一次提交已确认。本次编辑仍保留，请检查原回执后再提交。",
          );
      }
      return value;
    } catch (e) {
      if (alive.current && scope.current === research) {
        if (e instanceof ApiError && e.status >= 400 && e.status < 500) {
          pending.current = null;
          setUnknown(false);
          void refresh();
        } else setUnknown(!!pending.current);
        setError(
          e instanceof ApiError && e.status === 409
            ? `原背景或版本已变化（409）。编辑已保留，请刷新并重新审阅：${e.message}`
            : (e as Error).message,
        );
      }
      throw e;
    } finally {
      if (alive.current && scope.current === research) {
        lock.current = false;
        setBusy(false);
      }
    }
  };
  return {
    state: state?.key === key ? state.value : undefined,
    context,
    loading,
    readError,
    error,
    busy,
    unknown,
    last,
    refresh,
    retry: () => perform(),
    reply: (body: Omit<Schema["UserChoice"], "operation_id">) =>
      perform({ kind: "reply", body }),
    stop: (body: Omit<Schema["StopResearchJob"], "operation_id">) =>
      perform({ kind: "stop", body }),
  };
}

export type ResearchActions = ReturnType<typeof useResearchActions>;
