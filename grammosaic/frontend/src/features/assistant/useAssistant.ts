import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, operationId, request } from "../../shared/api/client";

import type { Study } from "../../shared/study";
import type { components } from "../../shared/api/generated";
import { researchActionsApi } from "../../shared/api/researchActions";

export type { DiscussionRequest } from "../../shared/api/workspace";
import type { ResearchObjectReference } from "../../shared/api/workspace";
type StartTask = components["schemas"]["StartTask"];
import { activeTask } from "./taskState";
import type { Event, Task } from "./taskState";

export function useAssistant(
  study: Study,
  beforeSend?: (references: ResearchObjectReference[]) => Promise<void>,
) {
  const id = study.server.id;
  const [tasks, setTasks] = useState<Task[]>([]);
  const [pausedResearch, setPausedResearch] = useState<{ id: string; reason: string }>();
  const [error, setError] = useState("");
  const [connectionError, setConnectionError] = useState("");
  const [busy, setBusy] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [followedTaskId, setFollowedTaskId] = useState<string>();
  const [acceptedMessage, setAcceptedMessage] = useState<{
    operationId: string;
    question: string;
    references: ResearchObjectReference[];
    taskId: string;
    recommendationIndex?: number;
  }>();
  const live = useRef(true);
  const ownerScope = useRef(id);
  ownerScope.current = id;
  const latestStudy = useRef(study);
  latestStudy.current = study;
  const synchronizedTasks = useRef("");
  const synchronizing = useRef<{ id: string; promise: Promise<void> } | null>(
    null,
  );
  const [loadedTaskScope, setLoadedTaskScope] = useState<string>();
  const [pollTag, setPollTag] = useState<string>();
  const requests = useRef(0);
  // Once the server has retired a visible task, a delayed POST cannot reinsert it.
  const listed = useRef(new Set<string>());
  const retired = useRef(new Set<string>());
  const pollSnapshot = useRef<{ id: string; tag: string; tasks: Task[] } | undefined>(undefined);
  const lock = useRef(false);
  const commands = useRef(new Map<string, unknown>());
  const pending = useRef<{ path: string; body: StartTask } | null>(null);
  const sending = useRef<
    | {
        operationId: string;
        question: string;
        references: ResearchObjectReference[];
        taskId?: string;
        recommendationIndex?: number;
      }
    | undefined
  >(undefined);
  const operationInFlight = useRef<string | undefined>(undefined);
  const errorOperation = useRef<string | undefined>(undefined);
  const confirmedDuringRequest = useRef<string | undefined>(undefined);
  const observeMessages = useCallback(
    (task: Task, events: Event[]) => {
      const message = sending.current;
      if (
        !message ||
        ownerScope.current !== id ||
        task.research_id !== id ||
        (message.taskId && message.taskId !== task.id)
      )
        return;
      const received = events.some(
        (event) =>
          event.kind === "message" &&
          event.data.role === "user" &&
          event.data.source === "user_request" &&
          event.data.operation_id === message.operationId &&
          event.data.text === message.question,
      );
      if (!received) return;
      sending.current = undefined;
      confirmedDuringRequest.current = message.operationId;
      if (pending.current?.body.operation_id === message.operationId)
        pending.current = null;
      for (const [key, body] of commands.current) {
        if (
          (body as { operation_id: string }).operation_id ===
          message.operationId
        )
          commands.current.delete(key);
      }
      if (errorOperation.current === message.operationId) setError("");
      setAcceptedMessage({ ...message, taskId: task.id });
    },
    [id],
  );
  const refresh = useCallback(async (conditional = false) => {
    const sequence = ++requests.current;
    let pauseReason: string | null = null;
    const cached = conditional && pollSnapshot.current?.id === id ? pollSnapshot.current : undefined;
    let tag: string | null = null;
    let unchanged = false;
    const values = await request<Task[]>(`/researches/${id}/tasks?view=workbench`,
      cached ? { headers: { "If-None-Match": cached.tag } } : undefined, async response => {
      if (response.status === 304 && cached) {
        unchanged = true;
        return cached.tasks;
      }
      tag = response.headers.get("ETag");
      pauseReason = response.headers.get("X-Grammosaic-Assistant-Paused");
      return response.json();
    });
    if (
      live.current &&
      ownerScope.current === id &&
      sequence === requests.current
    ) {
      if (unchanged) {
        setConnectionError("");
        return values;
      }
      setPausedResearch(pauseReason ? { id, reason: pauseReason } : undefined);
      const visible = new Set(values.map(task => task.id));
      for (const previous of listed.current) {
        if (!visible.has(previous)) retired.current.add(previous);
      }
      listed.current = visible;
      setTasks(values.sort((a, b) => a.created_at.localeCompare(b.created_at)));
      setLoadedTaskScope(id);
      const state = JSON.stringify(
        values.map(({ id, generation, version, status }) => [
          id,
          generation,
          version,
          status,
        ]),
      );
      // Tools can save research objects while their task is still running.
      // Reuse the study merge so local notes and viewing gestures stay intact.
      if (
        (values.length || latestStudy.current.server.delegations?.length) &&
        (state !== synchronizedTasks.current ||
          latestStudy.current.server.delegations?.some((delegation) =>
            ["waiting", "delivering"].includes(delegation.status),
          ) ||
          values.some(
            (task) => activeTask(task) && task.status !== "waiting_for_input",
          ))
      ) {
        if (synchronizing.current?.id !== id) {
          const promise = latestStudy.current.refresh();
          synchronizing.current = { id, promise };
        }
        const pendingSync = synchronizing.current;
        try {
          await pendingSync.promise;
        } finally {
          if (synchronizing.current === pendingSync)
            synchronizing.current = null;
        }
        if (live.current && ownerScope.current === id)
          synchronizedTasks.current = state;
      }
      if (sequence === requests.current && ownerScope.current === id) {
        pollSnapshot.current = tag ? { id, tag, tasks: values } : undefined;
        setPollTag(tag ?? undefined);
      }
      setConnectionError("");
    }
    return values;
  }, [id]);
  const acceptTask = (value: Task) => {
    if (!live.current || ownerScope.current !== id || retired.current.has(value.id)) return;
    listed.current.add(value.id);
    setTasks((old) => {
      const current = old.find((item) => item.id === value.id);
      if (
        current &&
        (current.generation > value.generation ||
          (current.generation === value.generation &&
            current.version > value.version))
      )
        return old;
      return [...old.filter((item) => item.id !== value.id), value].sort(
        (a, b) => a.created_at.localeCompare(b.created_at),
      );
    });
  };
  useEffect(() => {
    live.current = true;
    setTasks([]);
    listed.current.clear();
    retired.current.clear();
    setLoadedTaskScope(undefined);
    setConnectionError("");
    setFollowedTaskId(undefined);
    synchronizedTasks.current = "";
    pollSnapshot.current = undefined;
    setPollTag(undefined);
    pending.current = null;
    sending.current = undefined;
    setAcceptedMessage(undefined);
    commands.current.clear();
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    let failures = 0;
    const poll = async () => {
      let runningTasks = false;
      try {
        const values = await refresh(true);
        runningTasks = values.some(
          (task) => activeTask(task) && task.status !== "waiting_for_input",
        );
        failures = 0;
      } catch (e) {
        failures++;
        if (!stopped && live.current)
          setConnectionError(
            e instanceof ApiError && e.status === 401
              ? "正在重新确认助手进度。"
              : "暂时无法连接助手服务，正在重连。当前输入已保留。",
          );
      }
      if (!stopped)
        timer = setTimeout(
          poll,
          failures
            ? Math.min(15000, 1500 * 2 ** failures)
            : document.hidden || !runningTasks
              ? 10000
              : 1500,
        );
    };
    void poll();
    return () => {
      stopped = true;
      live.current = false;
      clearTimeout(timer);
    };
  }, [refresh]);
  const command = async (
    task: Task,
    action: "stop" | "continue" | "reply",
    reply = "",
    references: ResearchObjectReference[] = [],
    viewing?: ResearchObjectReference,
  ) => {
    const key = JSON.stringify([
      id, task.id, task.generation, action, reply, references,
    ]);
    const alreadyResumed = (current: Task) =>
      action === "continue" && !reply && current.research_id === id &&
      current.id === task.id && current.generation === task.generation + 1 &&
      current.question === task.question && ["queued", "running", "succeeded"].includes(current.status);
    if (!commands.current.has(key)) {
      if (action === "reply") {
        await beforeSend?.(references);
        await study.flush();
      }
      const current = await request<Task>(`/researches/${id}/tasks/${task.id}`);
      if (action === "stop" && !activeTask(current)) return current;
      if (alreadyResumed(current)) return current;
      if (
        current.generation !== task.generation ||
        (action === "continue" && current.status !== task.status)
      )
        throw new Error("原讨论已变化，请核对最新状态后重试。");
      if (action === "reply" && current.status !== "waiting_for_input")
        throw new Error("原讨论已变化，请核对后重新发送。");
      commands.current.set(key, {
        operation_id: operationId(),
        expected_version: current.version,
        reply,
        ...(action === "reply" ? { references, viewing } : {}),
      });
    }
    try {
      operationInFlight.current = (
        commands.current.get(key) as { operation_id: string }
      ).operation_id;
      if (action === "reply") {
        const body = commands.current.get(key) as { operation_id: string };
        sending.current = {
          operationId: body.operation_id,
          question: reply,
          references,
          taskId: task.id,
        };
      }
      const value = await request<Task>(
        `/researches/${id}/tasks/${task.id}/${action}`,
        { method: "POST", body: JSON.stringify(commands.current.get(key)) },
      );
      commands.current.delete(key);
      if (action === "reply") sending.current = undefined;
      acceptTask(value);
      return value;
    } catch (e) {
      if (e instanceof ApiError && e.status >= 400 && e.status < 500) {
        commands.current.delete(key);
        if (action === "reply") sending.current = undefined;
        if (action === "continue" && e.status === 409) {
          const current = await request<Task>(`/researches/${id}/tasks/${task.id}`);
          if (alreadyResumed(current)) return current;
        }
      }
      throw e;
    }
  };
  const stopAll = async () => {
    const values = await refresh();
    for (const task of values.filter(
      (item) => !item.worker && activeTask(item),
    ))
      await command(task, "stop");
    // Parent stops can already have cancelled children and advanced their generation.
    const remaining = await refresh();
    for (const task of remaining.filter(
      (item) => item.worker && activeTask(item),
    ))
      await command(task, "stop");
    for (const delegation of latestStudy.current.server.delegations ?? []) {
      if (["waiting", "delivering", "needs_input"].includes(delegation.status))
        await request(`/researches/${id}/delegations/${delegation.id}/stop`, {
          method: "POST",
          body: JSON.stringify({ operation_id: operationId() }),
        });
    }
    await latestStudy.current.refresh();
    await refresh();
  };
  const perform = async <T>(
    fn: () => Promise<T>,
    isMessage = false,
  ): Promise<T> => {
    if (lock.current) throw new Error("操作正在提交");
    lock.current = true;
    confirmedDuringRequest.current = undefined;
    operationInFlight.current = undefined;
    setBusy(true);
    setSubmitting(isMessage);
    setError("");
    try {
      return await fn();
    } catch (e) {
      if (e instanceof ApiError && ownerScope.current === id) {
        if (e.code === "research_token_limit") setPausedResearch({ id, reason: "usage-limit" });
        if (e.code === "research_usage_unavailable") setPausedResearch({ id, reason: "usage-unavailable" });
      }
      if (
        !operationInFlight.current ||
        confirmedDuringRequest.current !== operationInFlight.current
      ) {
        errorOperation.current = operationInFlight.current;
        setError((e as Error).message);
      }
      throw e;
    } finally {
      lock.current = false;
      if (live.current) {
        setBusy(false);
        setSubmitting(false);
        void refresh().catch(() => {});
      }
    }
  };
  const send = async (
    question: string,
    {
      references = [],
      parentTaskId = null,
      inquiry_id,
      recommendationIndex,
      requested_output,
      viewing,
    }: Partial<Pick<StartTask, "references" | "viewing" | "requested_output" | "inquiry_id">> & {
      parentTaskId?: string | null;
      recommendationIndex?: number;
    } = {},
  ) =>
    perform(async () => {
      if (
        pending.current &&
        (pending.current.body.question !== question ||
          pending.current.body.parent_id !== parentTaskId ||
          pending.current.body.inquiry_id !== inquiry_id ||
          pending.current.body.recommendation_index !== recommendationIndex ||
          pending.current.body.requested_output !== requested_output ||
          JSON.stringify(pending.current.body.references) !==
            JSON.stringify(references))
      ) {
        operationInFlight.current = pending.current.body.operation_id;
        throw new Error(
          "前一次发送结果尚未确认；当前草稿已保留，收到原消息后可继续发送。",
        );
      }
      if (!pending.current) {
        await beforeSend?.(references);
        await study.flush();
        const current = study.snapshot();
        pending.current = {
          path: `/researches/${id}/tasks`,
          body: {
            operation_id: operationId(),
            expected_version: current.version,
            question,
            kind: "assistant",
            origin: "user",
            parent_id: parentTaskId,
            ...(inquiry_id ? { inquiry_id } : {}),
            recommendation_index: recommendationIndex,
            requested_output,
            viewing,
            references,
          },
        };
      }
      try {
        sending.current = {
          operationId: pending.current.body.operation_id,
          question: pending.current.body.question,
          references: pending.current.body.references ?? [],
          ...(recommendationIndex !== undefined ? { recommendationIndex } : {}),
        };
        operationInFlight.current = pending.current.body.operation_id;
        const result = await request<Task>(pending.current.path, {
          method: "POST",
          body: JSON.stringify(pending.current.body),
        });
        pending.current = null;
        sending.current = undefined;
        acceptTask(result);
        return result;
      } catch (e) {
        if (e instanceof ApiError && e.status >= 400 && e.status < 500) {
          pending.current = null;
          sending.current = undefined;
        }
        throw e;
      }
    }, true);
  const replaceMessage = (
    eventId: number,
    text: string,
    references: ResearchObjectReference[],
  ) => perform(async () => {
    const key = JSON.stringify([id, "replace-message", eventId, text, references]);
    if (!commands.current.has(key)) {
      await beforeSend?.(references);
      await study.flush();
      commands.current.set(key, {
        operation_id: operationId(), event_id: eventId, text, references,
      });
    }
    const value = await request<Task>(`/researches/${id}/messages/replace`, {
      method: "POST",
      body: JSON.stringify(commands.current.get(key)),
    });
    commands.current.delete(key);
    acceptTask(value);
    return value;
  }, true);
  return {
    loadingTasks: loadedTaskScope !== id,
    usagePaused: pausedResearch?.id === id,
    usagePauseReason: pausedResearch?.id === id ? pausedResearch.reason : undefined,
    pollTag,
    tasks: tasks.filter((task) => !task.worker),
    workerTasks: tasks.filter(
      (task) =>
        !!task.worker &&
        !tasks.some(
          (successor) => successor.worker && successor.parent_id === task.id,
        ),
    ),
    acceptedMessage,
    observeMessages,
    busy,
    submitting,
    error,
    connectionError,
    refresh,
    followedTaskId,
    clearFollow: () => setFollowedTaskId(undefined),
    followContinuation: async (taskId: string) => {
      let value = await request<Task>(
        `/researches/${id}/tasks/${encodeURIComponent(taskId)}`,
      );
      if (
        value.id !== taskId ||
        value.research_id !== id ||
        value.kind !== "assistant" ||
        value.worker
      )
        throw new Error("接续任务身份不一致；不会打开其他任务。");
      const visited = new Set<string>();
      while (value.status === "stopped") {
        if (visited.has(value.id))
          throw new Error("接续回执形成重复返回；保留原任务待核对。");
        visited.add(value.id);
        const values = await refresh();
        let next: Task | undefined;
        for (const candidate of values.filter(
          (task) =>
            task.parent_id === value.id &&
            !task.worker &&
            task.research_id === id &&
            task.kind === "assistant",
        )) {
          const state = await researchActionsApi.context(id, {
            task_id: candidate.id,
            generation: candidate.generation,
          });
          const linked = [...state.receipts, ...state.choices].some(
            (receipt) =>
              receipt.origin.task_id === value.id &&
              receipt.continuation_task_id === candidate.id,
          );
          if (linked) {
            next = candidate;
            break;
          }
        }
        if (!next) break;
        value = next;
      }
      if (!live.current || ownerScope.current !== id) return;
      if (retired.current.has(value.id)) return;
      setFollowedTaskId(value.id);
      acceptTask(value);
      return value.id;
    },
    send,
    replaceMessage,
    stopAll,
    command: (
      task: Task,
      action: "stop" | "continue" | "reply",
      reply = "",
      references: ResearchObjectReference[] = [],
      viewing?: ResearchObjectReference,
    ) =>
      perform(
        () => command(task, action, reply, references, viewing),
        action === "reply",
      ),
  };
}

type AssistantController = ReturnType<typeof useAssistant>;
export type Assistance = Omit<AssistantController, "replaceMessage"> &
  Partial<Pick<AssistantController, "replaceMessage">>;
