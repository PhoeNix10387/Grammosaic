import { isMessageCitation } from "../../shared/ResearchElement";
import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { SessionPaused } from "../../shared/session";
import { useBrowserDrafts } from "../../shared/browserDrafts";
import { ApiError, operationId, request } from "../../shared/api/client";

import type { Study } from "../../shared/study";
import type { components } from "../../shared/api/generated";
import { researchActionsApi } from "../../shared/api/researchActions";

import type { ResearchObjectReference } from "../../shared/api/workspace";
import { activeTask } from "./taskState";
import type { Event, Task } from "./taskState";
import { readingKey } from "./DraftReading";

type StartTask = components["schemas"]["StartTask"];
type Submission = { path: string; body: StartTask; destinationKey: string };
const working = (task: Task) => activeTask(task) && task.status !== "waiting_for_input";

export function useAssistant(
  study: Study,
  beforeSend?: (references: ResearchObjectReference[]) => Promise<void>,
) {
  const id = study.server.id;
  const paused = useContext(SessionPaused);
  const {book} = useBrowserDrafts();
  const [tasks, setTasks] = useState<Task[]>([]);
  const [error, setError] = useState("");
  const [connectionError, setConnectionError] = useState("");
  const [busy, setBusy] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [followedTaskId, setFollowedTaskId] = useState<string>();
  const [acceptedMessage, setAcceptedMessage] = useState<{
    operationId: string;
    destinationKey?: string;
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
  const synchronizing = useRef<{ id: string; state: string; promise: Promise<void> } | null>(
    null,
  );
  const [loadedTaskScope, setLoadedTaskScope] = useState<string>();
  const [pollTag, setPollTag] = useState<string>();
  const wakePolling = useRef<((delay?: number) => void) | undefined>(undefined);
  const productSettled = useCallback(() => wakePolling.current?.(0), []);
  const running = tasks.some(working);
  const requests = useRef(0);
  // Once the server has retired a visible task, a delayed POST cannot reinsert it.
  const listed = useRef(new Set<string>());
  const retired = useRef(new Set<string>());
  const pollSnapshot = useRef<{
    id: string;
    tag: string;
    tasks: Task[];
    checkedAt?: number;
  } | undefined>(undefined);
  const latestWorkbenchPoll = useCallback(() => {
    const snapshot = pollSnapshot.current;
    if (snapshot?.id === id && snapshot.checkedAt !== undefined)
      return { tag: snapshot.tag, checkedAt: snapshot.checkedAt };
  }, [id]);
  const lock = useRef(false);
  const commands = useRef(new Map<string, unknown>());
  const pending = useRef<Submission | null>(null);
  const [unconfirmed, setUnconfirmed] = useState<Submission>();
  const sending = useRef<
    | {
        operationId: string;
        destinationKey?: string;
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
      if (pending.current?.body.operation_id === message.operationId) {
        pending.current = null;
        book?.write("delivery",id,undefined);
        setUnconfirmed(undefined);
      }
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
    // A change can commit while this request or the study merge is in flight.
    const checkedAt = performance.now();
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
      return response.json();
    }).catch((error: unknown) => {
      // Only this study-scoped poll establishes loss of the study. A missing
      // task, report or artifact does not invalidate other work.
      if (live.current && ownerScope.current === id && error instanceof ApiError &&
          error.status === 404 && error.code === "not_found") book?.removeResearch(id);
      throw error;
    });
    if (
      live.current &&
      ownerScope.current === id &&
      sequence === requests.current
    ) {
      if (unchanged && cached) {
        cached.checkedAt = checkedAt;
        setConnectionError("");
        return values;
      }
      const visible = new Set(values.map(task => task.id));
      for (const previous of listed.current) {
        if (!visible.has(previous)) retired.current.add(previous);
      }
      listed.current = visible;
      setTasks(values.sort((a, b) => a.created_at.localeCompare(b.created_at)));
      setLoadedTaskScope(id);
      const state = tag ?? JSON.stringify(
        values.map(({ id, generation, version, status }) => [
          id,
          generation,
          version,
          status,
        ]),
      );
      // A product or a withdrawal can change the workbench without advancing
      // a task version. Refresh through the study merge to keep local edits.
      const delegations = latestStudy.current.server.delegations ?? [];
      const needsSync = tag
        ? tag !== synchronizedTasks.current
        : state !== synchronizedTasks.current || values.some(working) ||
          delegations.some(({ status }) => ["waiting", "delivering"].includes(status));
      if (needsSync && (values.length || delegations.length || pollSnapshot.current)) {
        if (synchronizing.current?.id !== id || synchronizing.current.state !== state) {
          const promise = latestStudy.current.refresh();
          synchronizing.current = { id, state, promise };
        }
        const pendingSync = synchronizing.current;
        try {
          await pendingSync.promise;
        } finally {
          if (synchronizing.current === pendingSync)
            synchronizing.current = null;
        }
        if (live.current && ownerScope.current === id && sequence === requests.current)
          synchronizedTasks.current = state;
      }
      if (sequence === requests.current && ownerScope.current === id) {
        pollSnapshot.current = tag ? { id, tag, tasks: values, checkedAt } : undefined;
        setPollTag(tag ?? undefined);
      }
      setConnectionError("");
    }
    return values;
  }, [id, book]);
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
    const old = book?.read<Omit<Submission,"path">>("delivery",id);
    const recover = old?.body?.operation_id && old.body.origin === "user" &&
      typeof old.body.question === "string" && Array.isArray(old.body.references) ? old : undefined;
    pending.current = recover ? { ...recover, path: `/researches/${id}/tasks` } : null;
    setUnconfirmed(pending.current ?? undefined);
    sending.current = recover && {
      operationId: recover.body.operation_id, question: recover.body.question,
      references: recover.body.references ?? [], destinationKey: recover.destinationKey,
      ...(recover.body.recommendation_index != null ? {recommendationIndex:recover.body.recommendation_index} : {}),
    };
    setAcceptedMessage(undefined);
    commands.current.clear();
    return () => {
      live.current = false;
    };
  }, [refresh]);
  // Reauthentication only restarts the timer. The task list, outstanding
  // submission and its operation ID still belong to this research.
  useEffect(() => {
    if (paused) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;
    // A command can start a task while the idle timer is parked or an
    // earlier poll is still in flight. Keep a single next wake-up.
    const schedule = (delay: number) => {
      clearTimeout(timer);
      timer = setTimeout(poll, delay);
    };
    let nextWake: number | undefined;
    const poll = async () => {
      timer = undefined;
      nextWake = undefined;
      let runningTasks = false;
      try {
        const values = await refresh(true);
        runningTasks = values.some(working);
        failures = 0;
      } catch (e) {
        failures++;
        if (!stopped && live.current) {
          // Keep the validator for reconnection, but suspend reuse by other readers.
          if (pollSnapshot.current) pollSnapshot.current.checkedAt = undefined;
          setConnectionError(
            e instanceof ApiError && e.status === 401
              ? "正在重新确认助手进度。"
              : "暂时无法读取工作台进度，正在重连。当前输入已保留。",
          );
        }
      }
      if (!stopped)
        schedule(
          failures
            ? Math.min(15000, 1500 * 2 ** failures)
            : document.hidden ? 10000 : nextWake ?? (runningTasks ? 1500 : 10000),
        );
    };
    wakePolling.current = (delay = 1500) => {
      if (document.hidden || (failures && delay > 0)) return;
      nextWake = Math.min(nextWake ?? delay, delay);
      if (timer !== undefined) schedule(nextWake);
    };
    const reconnect = () => {
      if (failures) wakePolling.current?.(0);
    };
    window.addEventListener("online", reconnect);
    void poll();
    return () => {
      stopped = true;
      wakePolling.current = undefined;
      window.removeEventListener("online", reconnect);
      clearTimeout(timer);
    };
  }, [refresh, paused]);
  useEffect(() => {
    if (running) wakePolling.current?.();
  }, [running, id]);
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
      if (e instanceof ApiError && e.status >= 400 && e.status < 500 && e.status !== 408) {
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
  const postSubmission = async (submission: Submission, reconcile = false) => {
    const { path, body } = submission;
    const message = {
      operationId: body.operation_id,
      question: body.question,
      references: body.references ?? [],
      destinationKey: submission.destinationKey,
      ...(body.recommendation_index != null ? { recommendationIndex: body.recommendation_index } : {}),
    };
    sending.current = message;
    operationInFlight.current = body.operation_id;
    book?.write("delivery",id,{body,destinationKey:submission.destinationKey});
    try {
      const result = await request<Task>(path, { method: "POST", body: JSON.stringify(body) });
      if (pending.current === submission && live.current && ownerScope.current === id) {
        pending.current = null;
        book?.write("delivery",id,undefined);
        sending.current = undefined;
        setUnconfirmed(undefined);
        if (reconcile) setAcceptedMessage({ ...message, taskId: result.id });
      }
      acceptTask(result);
      return result;
    } catch (error) {
      // A poll may already have identified the exact message while the POST timed out.
      if (pending.current === submission) {
        if (error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 408) {
          pending.current = null;
          book?.write("delivery",id,undefined);
          sending.current = undefined;
          setUnconfirmed(undefined);
        } else setUnconfirmed(submission);
      }
      throw error;
    }
  };
  const send = async (
    question: string,
    {
      references = [],
      parentTaskId = null,
      parentEventId,
      inquiry_id,
      recommendationIndex,
      requested_output,
      viewing,
      reading_cleared,
    }: Partial<Pick<StartTask, "references" | "viewing" | "requested_output" | "inquiry_id" | "reading_cleared">> & {
      parentTaskId?: string | null;
      parentEventId?: number;
      recommendationIndex?: number;
    } = {},
  ) =>
    perform(async () => {
      const destinationKey = readingKey({ parentTaskId, parentEventId, inquiry_id: inquiry_id ?? undefined, viewing: viewing ?? undefined, reading_cleared });
      if (
        pending.current &&
        (pending.current.body.question !== question ||
          pending.current.destinationKey !== destinationKey ||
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
          destinationKey,
          path: `/researches/${id}/tasks`,
          body: {
            operation_id: operationId(),
            expected_version: current.version,
            question,
            kind: "assistant",
            origin: "user",
            parent_id: parentTaskId,
            ...(parentEventId != null && { parent_message_event_id: parentEventId }),
            ...(inquiry_id ? { inquiry_id } : {}),
            recommendation_index: recommendationIndex,
            requested_output,
            viewing: reading_cleared || references.some(ref => !isMessageCitation(ref)) ? undefined : viewing,
            reading_cleared: !!reading_cleared,
            references,
          },
        };
      }
      return postSubmission(pending.current);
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
    pollTag,
    latestWorkbenchPoll,
    tasks: tasks.filter((task) => !task.worker),
    workerTasks: tasks.filter(
      (task) =>
        !!task.worker &&
        !tasks.some(
          (successor) => successor.worker && successor.parent_id === task.id,
        ),
    ),
    acceptedMessage,
    unconfirmed: unconfirmed && {
      question: unconfirmed.body.question,
      references: [
        ...(unconfirmed.body.references ?? []),
        ...(unconfirmed.body.viewing ? [unconfirmed.body.viewing] : []),
      ],
      reconcile: () => perform(async () => {
        if (pending.current === unconfirmed) await postSubmission(unconfirmed, true);
      }, true),
    },
    observeMessages,
    busy,
    submitting,
    error,
    connectionError,
    refresh,
    productSettled,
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
          const linked = state.choices.some(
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
export type Assistance = Omit<AssistantController, "replaceMessage" | "productSettled" | "latestWorkbenchPoll"> &
  Partial<Pick<AssistantController, "replaceMessage" | "productSettled">>;
