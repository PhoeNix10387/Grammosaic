import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, operationId, request } from "../../shared/api/client";

import type { Study } from "../../shared/study";
import type { components } from "../../shared/api/generated";
import { researchActionsApi } from "../../shared/api/researchActions";

export type { DiscussionRequest } from "../../shared/api/workspace";
import type { ResearchObjectReference } from "../../shared/api/workspace";
type StartTask = components["schemas"]["StartTask"];
import { activeTask } from "./taskState";
import type { Event, Task } from "./taskState";
import { discussionBranch } from "./discussionBranches";

export function useAssistant(
  study: Study,
  beforeSend?: (references: ResearchObjectReference[]) => Promise<void>,
) {
  const id = study.server.id;
  const [tasks, setTasks] = useState<Task[]>([]);
  const storageKey = "grammosaic:discussion-branch:" + id;
  const [selection, setSelection] = useState(() => ({ id, branch: sessionStorage.getItem(storageKey) }));
  const branchId = selection.id === id ? selection.branch : sessionStorage.getItem(storageKey);
  const selectBranch = useCallback((branch: string | null) => {
    if (ownerScope.current !== id || !live.current) return;
    if (branch) sessionStorage.setItem(storageKey, branch);
    else sessionStorage.removeItem(storageKey);
    setSelection({ id, branch });
  }, [id, storageKey]);
  const showTaskBranch = (taskId: string) => {
    const target = tasks.find(task => task.id === taskId && task.research_id === id);
    if (target) selectBranch(target.branch_id ?? null);
  };
  const [pausedResearch, setPausedResearch] = useState<string>();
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
    editOfTaskId?: string;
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
  const requests = useRef(0);
  const lock = useRef(false);
  const commands = useRef(new Map<string, unknown>());
  const pending = useRef<{ path: string; body: StartTask } | null>(null);
  const sending = useRef<
    | {
        operationId: string;
        question: string;
        references: ResearchObjectReference[];
        taskId?: string;
        editOfTaskId?: string;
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
      if (message.editOfTaskId) selectBranch(task.branch_id ?? task.id);
      setAcceptedMessage({ ...message, taskId: task.id });
    },
    [id, selectBranch],
  );
  const refresh = useCallback(async () => {
    const sequence = ++requests.current;
    let paused = false;
    const values = await request<Task[]>(`/researches/${id}/tasks`, undefined, async response => {
      paused = response.headers.get("X-Grammosaic-Assistant-Paused") === "usage-limit";
      return response.json();
    });
    if (
      live.current &&
      ownerScope.current === id &&
      sequence === requests.current
    ) {
      setPausedResearch(paused ? id : undefined);
      const storedBranch = sessionStorage.getItem(storageKey);
      if (storedBranch && !values.some(task => task.id === storedBranch && task.branch_id === storedBranch)) {
        sessionStorage.removeItem(storageKey);
        setSelection({ id, branch: null });
      }
      setTasks(values.sort((a, b) => a.created_at.localeCompare(b.created_at)));
      // A lost POST response leaves an accepted edit outside the selected timeline.
      // Confirm it by its operation ID before switching branches or unlocking another send.
      const unconfirmed = pending.current?.body;
      if (unconfirmed?.edit_of_task_id && errorOperation.current === unconfirmed.operation_id) {
        for (const candidate of values.filter(task =>
          task.edit_of_task_id === unconfirmed.edit_of_task_id &&
          (unconfirmed.edit_of_event_id == null || task.edit_of_event_id === unconfirmed.edit_of_event_id))) {
          const events = await request<Event[]>(
            `/researches/${encodeURIComponent(id)}/tasks/${encodeURIComponent(candidate.id)}/events?after=0`,
          );
          if (!live.current || ownerScope.current !== id || pending.current?.body !== unconfirmed) break;
          observeMessages(candidate, events);
          if (!pending.current) break;
        }
      }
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
      setConnectionError("");
    }
    return values;
  }, [id, observeMessages, storageKey]);
  const acceptTask = (value: Task) => {
    if (!live.current || ownerScope.current !== id) return;
    ++requests.current;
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
    setConnectionError("");
    setFollowedTaskId(undefined);
    synchronizedTasks.current = "";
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
        const values = await refresh();
        runningTasks = values.some(
          (task) => activeTask(task) && task.status !== "waiting_for_input",
        );
        failures = 0;
      } catch (e) {
        failures++;
        if (!stopped && live.current)
          setConnectionError(
            e instanceof ApiError && e.status === 401
              ? "登录已失效，请重新登录。"
              : "暂时无法连接助手服务，正在重连；当前输入已保留。",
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
    const key = JSON.stringify([id, task.id, action, reply, references]);
    if (!commands.current.has(key)) {
      if (action === "reply") {
        await beforeSend?.(references);
        await study.flush();
      }
      const current = await request<Task>(`/researches/${id}/tasks/${task.id}`);
      if (action === "stop" && !activeTask(current)) return current;
      if (
        action === "reply" &&
        (current.generation !== task.generation ||
          current.status !== "waiting_for_input")
      )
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
      if (e instanceof ApiError && e.code === "research_token_limit" && ownerScope.current === id)
        setPausedResearch(id);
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
      editOfTaskId,
      editOfEventId,
      recommendationIndex,
      viewing,
    }: Partial<Pick<StartTask, "references" | "viewing">> & {
      parentTaskId?: string | null;
      editOfTaskId?: string;
      editOfEventId?: number;
      recommendationIndex?: number;
    } = {},
  ) =>
    perform(async () => {
      if (
        pending.current &&
        (pending.current.body.question !== question ||
          (pending.current.body.parent_id ?? null) !== parentTaskId ||
          (pending.current.body.branch_id ?? null) !== branchId ||
          pending.current.body.edit_of_task_id !== editOfTaskId ||
          pending.current.body.edit_of_event_id !== editOfEventId ||
          pending.current.body.recommendation_index !== recommendationIndex ||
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
            ...(editOfTaskId
              ? { edit_of_task_id: editOfTaskId, edit_of_event_id: editOfEventId }
              : { parent_id: parentTaskId }),
            ...(branchId ? { branch_id: branchId } : {}),
            recommendation_index: recommendationIndex,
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
          editOfTaskId,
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
        if (editOfTaskId) selectBranch(result.branch_id ?? result.id);
        return result;
      } catch (e) {
        if (e instanceof ApiError && e.status >= 400 && e.status < 500) {
          pending.current = null;
          sending.current = undefined;
        }
        throw e;
      }
    }, true);
  const allTasks = useMemo(() => tasks.filter(task => !task.worker), [tasks]);
  const timeline = useMemo(() => discussionBranch(allTasks, branchId), [allTasks, branchId]);
  return {
    usagePaused: pausedResearch === id,
    tasks: timeline.tasks,
    eventCutoffs: timeline.eventCutoffs,
    allTasks,
    branchId,
    showTaskBranch,
    workerTasks: tasks.filter(
      (task) =>
        !!task.worker && (task.branch_id ?? null) === branchId &&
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
      setFollowedTaskId(value.id);
      setTasks((old) =>
        [...old.filter((task) => task.id !== value.id), value].sort((a, b) =>
          a.created_at.localeCompare(b.created_at),
        ),
      );
      return value.id;
    },
    send,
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

export type Assistance = ReturnType<typeof useAssistant>;
