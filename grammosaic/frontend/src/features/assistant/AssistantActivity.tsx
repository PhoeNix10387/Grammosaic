import { useEffect, useRef, useState } from "react";
import { request } from "../../shared/api/client";
import { ResearchMarkdown } from "./ResearchMarkdown";
import { AssistantMessageActions } from "./AssistantMessageActions";
import { labels, type Event, type Task } from "./taskState";

const pollingStatuses = new Set<Task["status"]>([
  "queued",
  "running",
  "stopping",
]);

export type AssistantEventState = {
  events: Event[];
  error: boolean;
  lastUpdatedAt?: string;
  retry: () => void;
};
export type SharedAssistantActivity = AssistantEventState & {
  researchId: string;
  taskId: string;
  generation: number;
};

export function useAssistantEvents(
  research: string,
  task?: Task,
  enabled = true,
): AssistantEventState {
  const key = JSON.stringify([research, task?.id, task?.generation]);
  const scope = JSON.stringify([research, task?.id]);
  const [attempt, setAttempt] = useState(0);
  const [history, setHistory] = useState<{
    key: string;
    scope: string;
    generation?: number;
    events: Event[];
    error: boolean;
    lastUpdatedAt?: string;
  }>();
  const received = useRef<
    | {
        key: string;
        scope: string;
        generation?: number;
        events: Event[];
        lastUpdatedAt?: string;
      }
    | undefined
  >(undefined);
  const stoppedHistory = (value?: { scope: string; generation?: number }) =>
    task?.status === "stopped" &&
    value?.scope === scope &&
    Number.isInteger(value.generation) &&
    value.generation! <= task.generation;
  useEffect(() => {
    if (!task || !enabled) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const previousRead =
      received.current?.key === key || stoppedHistory(received.current)
        ? received.current
        : undefined;
    const previous = previousRead?.events ?? [];
    let lastUpdatedAt = previousRead?.lastUpdatedAt;
    const events = new Map<number, Event>(
      previous.map((event) => [event.id, event]),
    );
    // Stop invalidates the worker by incrementing generation; its earlier normal
    // work remains task history. Reopen from page one to recover that history too.
    let cursor =
      task.status === "stopped"
        ? 0
        : previous.reduce((max, event) => Math.max(max, event.id), 0);
    function publish(error: boolean) {
      if (!error) lastUpdatedAt = new Date().toISOString();
      const value = {
        key,
        scope,
        generation: task?.generation,
        events: [...events.values()].sort((a, b) => a.id - b.id),
        lastUpdatedAt,
      };
      received.current = value;
      setHistory({ ...value, error });
    }
    async function poll() {
      try {
        let next: Event[];
        do {
          next = await request<Event[]>(
            `/researches/${encodeURIComponent(research)}/tasks/${encodeURIComponent(task!.id)}/events?after=${cursor}`,
            { signal: controller.signal },
          );
          if (controller.signal.aborted) return;
          const previous = cursor;
          for (const event of next) {
            cursor = Math.max(cursor, event.id);
            if (
              !event.kind.startsWith("late_") &&
              (event.generation === task!.generation ||
                (task!.status === "stopped" &&
                  event.generation <= task!.generation))
            )
              events.set(event.id, event);
          }
          publish(false);
          if (next.length >= 100 && cursor <= previous)
            throw new Error("Task event page did not advance");
        } while (next.length >= 100);
      } catch {
        if (controller.signal.aborted) return;
        publish(true);
      }
      if (!controller.signal.aborted && pollingStatuses.has(task!.status))
        timer = setTimeout(poll, 1500);
    }
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [key, task?.status, attempt, enabled]);
  return {
    ...(history?.key === key || stoppedHistory(history)
      ? history!
      : { events: [], error: false }),
    retry: () => setAttempt((value) => value + 1),
  };
}

const toolLabels: Record<string, string> = {
  "web.search": "正在查找公开网页",
  "web.fetch": "正在核对网页来源",
  "variables.keyword": "正在查找变量",
  "variables.semantic": "正在查找变量",
  "variables.read": "核查测量定义",
  "literature.catalogue": "正在查找文献",
  "literature.keyword": "正在查找文献",
  "literature.hybrid": "正在查找文献",
  "literature.contents": "查看文献目录",
  "literature.read": "阅读文献",
  "literature.quote": "核对文献原文",
  "code.execute": "运行分析",
  "code.read": "查看分析进展",
  "code.artifact": "读取分析产物",
  "code.measurements": "核查新测量",
  "code.save_measurement": "保存新测量",
  "code.stop": "停止分析",
  "chart.save": "编辑研究图表",
  "materials.transform": "加工材料",
  "materials.scope": "调整材料范围",
  "materials.categories": "选择材料纳入类别",
  "materials.reduction.select": "保存选定成分",
  "research.record.save": "记录研究发现",
  "research.files": "读取研究者上传的资料",
  "research.review.request": "发起独立审阅",
  "research.review.resolve": "记录审阅处理",
  "research.worker.read": "查看分项研究进展",
  "evidence.result": "读取保存的研究依据",
  "workspace.activity.update": "整理研究历程",
  "workspace.visualize": "生成工作台图表",
  "workspace.visualization.read": "读取图表与所选对象",
  "workspace.report.generate": "撰写研究报告",
  "workspace.report.progress": "保存研究进展报告",
  "workspace.report.read": "阅读研究报告",
  "workspace.plan.start": "提交分析任务",
  "workspace.plan.compare_start": "提交模型对照任务",
  "analysis.start": "提交分析任务",
  "workspace.plan.prepare": "准备分析资料",
  "workspace.plan.read": "阅读分析设置",
  "workspace.plan.save": "保存分析设置",
  "workspace.trial.transform": "加工研究资料",
  "workspace.trial.save_materials": "保存加工后的材料",
  "workspace.reduction.read": "读取降维结果",
  "workspace.transform.read": "核查加工前后资料",
  "exploration.read": "探索资料分布",
  "data.assets": "读取原始资料",
  "data.wide_schema": "核查资料结构",
  "data.wide_summary": "核查资料概况",
  "data.wide_page": "读取资料记录",
  "data.availability": "核查资料可用性",
  "analysis.result": "阅读分析结果",
  "analysis.input": "核查分析输入",
  "analysis.plan": "阅读分析设置",
  "analysis.support": "核查分析支持条件",
  "analysis.model_comparison": "比较模型结果",
  "analysis.family_comparison": "比较语系结果",
  "analysis.predictive": "检查模型预测",
  "analysis.measurement": "核查分析测量",
  "analysis.contributions": "核查原观察贡献",
  "analysis.location": "核查原观察位置",
  "inclusion.result": "阅读纳入分析",
  "inclusion.members": "核查纳入成员",
  "inclusion.source": "核查成员来源",
  "inclusion.predictive": "检查纳入模型预测",
  "research.ask": "提出研究问题",
};
const recordOnly = new Set([
  "workspace.read",
  "research.context",
  "research.memory",
  "research.history",
  "research.actions",
  "analysis.binary_defaults",
  "code.list",
  "analysis.job",
  "workspace.delegation.start",
  "workspace.goal.save",
  "workspace.analysis.save",
  "workspace.requirement.save",
  "workspace.requirement.read",
  "workspace.requirement.remove",
  "workspace.proposals.read",
  "workspace.proposal.create",
  "workspace.proposal.resolve",
]);

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}
function readable(value: unknown) {
  if (typeof value !== "string") return "";
  const text = value.trim();
  // Only short human labels: never expose scripts, JSON, UUIDs or saved object handles.
  if (
    !text ||
    text.length > 160 ||
    /[\n\r{}<>]|[a-f\d]{8}-[a-f\d]{4}-|(?:^|\s)(?:def |import |function |const |[\w-]+:[\w-]+:)/i.test(
      text,
    )
  )
    return "";
  return text;
}
export type ActivityNames = {
  variables?: Record<string, string>;
  materials?: Record<string, string>;
};
function toolLabel(event: Event, names: ActivityNames) {
  const tool = String(event.data.tool ?? "");
  const args = record(event.data.arguments);
  const base =
    toolLabels[tool] ??
    (recordOnly.has(tool)
      ? "查看研究记录"
      : tool.startsWith("workspace.trial.")
        ? "整理试验材料"
        : tool.startsWith("workspace.material.") ||
            tool.startsWith("workspace.bag.")
          ? "整理研究材料"
          : tool.startsWith("workspace.")
            ? "更新研究工作台"
            : tool.startsWith("analysis.")
              ? "核查分析资料"
              : tool.startsWith("inclusion.")
                ? "核查纳入分析"
                : "处理研究资料");
  const measurement = record(args.measurement);
  const variables = Array.isArray(args.ids)
    ? args.ids
        .map((id) => readable(names.variables?.[String(id)]))
        .filter(Boolean)
        .join("、")
    : "";
  const target =
    readable(args.title) ||
    readable(args.name) ||
    readable(variables) ||
    readable(
      names.variables?.[String(measurement.id ?? args.measurement_id ?? "")],
    ) ||
    readable(names.materials?.[String(args.material_id ?? "")]);
  return {
    tool,
    label: target ? `${base} · ${target}` : base,
    quiet: recordOnly.has(tool),
  };
}

type Operation = {
  id: number;
  generation: number;
  label: string;
  tool: string;
  at: string;
  end?: string;
  state:
    | "running"
    | "completed"
    | "failed"
    | "unfinished"
    | "execution_failed"
    | "execution_stopped";
  quiet: boolean;
  count: number;
  questionKey?: string;
};
function operations(events: Event[], names: ActivityNames, live: boolean) {
  const result: Operation[] = [];
  for (const event of events) {
    if (event.kind === "tool_started") {
      const args = record(event.data.arguments);
      const questionKey = event.data.tool === "research.ask" && typeof args.question === "string"
        ? JSON.stringify([event.generation, args.question.trim(), args.targets ?? []])
        : undefined;
      result.push({
        id: event.id,
        generation: event.generation,
        ...toolLabel(event, names),
        questionKey,
        at: event.at,
        state: "running",
        count: 1,
      });
    } else if (event.kind === "tool_completed") {
      const tool = String(event.data.tool ?? "");
      const operation = [...result]
        .reverse()
        .find(
          (item) =>
            item.tool === tool &&
            item.generation === event.generation &&
            item.state === "running",
        );
      const item = operation ?? {
        id: event.id,
        generation: event.generation,
        ...toolLabel(event, names),
        at: event.at,
        count: 1,
      };
      const execution =
        tool === "code.execute" ? record(event.data.execution) : {};
      const title = readable(execution.title);
      if (title) item.label = `${toolLabels[tool]} · ${title}`;
      Object.assign(item, {
        end: event.at,
        state:
          event.data.status === "error" || event.data.error
            ? "failed"
            : execution.status === "failed"
              ? "execution_failed"
              : execution.status === "stopped" ||
                  execution.status === "cancelled"
                ? "execution_stopped"
                : "completed",
      });
      if (!operation) result.push(item as Operation);
    }
  }
  if (!live)
    for (const item of result)
      if (item.state === "running") item.state = "unfinished";
  return result;
}
function groupedOperations(items: Operation[]) {
  const result: Operation[] = [];
  for (const item of items.filter(
    (value) => !value.quiet || value.state === "failed",
  )) {
    const previous = result.at(-1);
    if (
      previous &&
      previous.label === item.label &&
      previous.state === item.state &&
      item.state !== "running"
    ) {
      previous.count += item.count;
      previous.end = item.end;
    } else result.push({ ...item });
  }
  return result;
}
function timestamp(at?: string) {
  if (!at || !Number.isFinite(Date.parse(at))) return null;
  return (
    <time dateTime={at} title={new Date(at).toLocaleString()}>
      {new Date(at).toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })}
    </time>
  );
}
function operationState(item: Operation) {
  if (item.state === "failed") return "失败";
  if (item.state === "execution_failed") return "执行未完成";
  if (item.state === "execution_stopped") return "执行已停止";
  if (item.state === "unfinished") return "未确认完成";
  if (item.state === "running") return "进行中";
  if (
    [
      "analysis.start",
      "workspace.plan.start",
      "workspace.plan.compare_start",
    ].includes(item.tool)
  )
    return "已提交";
  // A successful tool response is not scientific validation of an analysis.
  if (item.tool === "code.execute") return "已返回执行反馈";
  return "已完成";
}
function normalize(text: string) {
  return text.trim().replace(/\s+/g, " ");
}

function currentStageEvents(events: Event[]) {
  const boundary = [...events].reverse().findIndex(
    (event) => event.kind === "progress" && event.data.disposition === "continue",
  );
  return boundary < 0 ? [...events] : events.slice(events.length - boundary);
}

export function interimActivityEvents(task: Task | undefined, events: Event[]) {
  if (task?.status !== "running") return [];
  const current = events.filter((event) => event.generation === task.generation);
  return current.some((event) => ["result", "error", "stopped"].includes(event.kind))
    ? []
    : currentStageEvents(current);
}

const savedWorkLabels: Record<string, string> = {
  "code.save_measurement": "已登记的测量",
  "chart.save": "已保存的图表",
  "research.record.save": "已保存的研究记录",
  "workspace.report.generate": "已保存的报告版本",
};

export function savedWorkOnFailure(task: Task | undefined, events: Event[]) {
  if (!task || !["failed", "interrupted", "stale", "stopped"].includes(task.status)) return "";
  const generation = task.status === "stopped" ? task.generation - 1 : task.generation;
  const labels = new Set<string>();
  for (const event of events) {
    if (event.generation !== generation || event.data.status !== "ok") continue;
    if (event.kind === "tool_completed") {
      const label = savedWorkLabels[String(event.data.tool)];
      if (label) labels.add(label);
    }
  }
  return labels.size ? `继续时可使用本轮${[...labels].join("、")}。` : "";
}

const webScopes: Record<string, string> = {
  search_snippet: "搜索结果",
  citation_only: "引文链接",
  title_only: "仅返回标题",
  page_read: "网页打开记录",
  returned_page_text: "已返回网页正文",
};

function savedWebSources(events: Event[]) {
  const sources = new Map<string, { title: string; url: string; scope: string }>();
  for (const { kind, data } of events) {
    if (!["model_completed", "tool_completed"].includes(kind) || !Array.isArray(data.web_sources))
      continue;
    for (const entry of data.web_sources) {
      const { url, title, scope } = record(entry);
      if (typeof url !== "string" || typeof scope !== "string" || !Object.hasOwn(webScopes, scope))
        continue;
      try {
        const target = new URL(url);
        if (!["http:", "https:"].includes(target.protocol) || target.username || target.password)
          continue;
        sources.set(JSON.stringify([target.href, scope]), {
          url: target.href,
          title: typeof title === "string" && title.trim() ? title.trim() : target.hostname,
          scope,
        });
      } catch {
        continue;
      }
    }
  }
  return [...sources.values()];
}

export function AssistantWebSources({ events }: { events: Event[] }) {
  const sources = savedWebSources(events);
  const fetches = events.filter((event) =>
    event.kind === "tool_completed" && event.data.tool === "web.fetch",
  );
  const scopedFetches = fetches.flatMap((event) =>
    Array.isArray(event.data.web_sources) ? event.data.web_sources.map(record) : [],
  );
  const textCount = scopedFetches.filter((source) => source.scope === "returned_page_text").length;
  const titleCount = scopedFetches.filter((source) => source.scope === "title_only").length;
  const unavailableCount = fetches.filter((event) =>
    event.data.status === "error" || event.data.error,
  ).length;
  const summary = [
    textCount && `获取正文 ${textCount} 次`,
    titleCount && `仅返回标题 ${titleCount} 次`,
    unavailableCount && `未取回网页 ${unavailableCount} 次`,
  ].filter(Boolean).join(" · ");
  if (!sources.length && !summary) return null;
  return (
    <section className="assistant-web-progress" aria-label="网页查证进展">
      {summary && <p>{summary}</p>}
      {sources.length > 0 && (
        <details className="assistant-web-sources">
          <summary>已保存的网页来源（{sources.length} 条记录）</summary>
          <ul>
            {sources.map(({ url, title, scope }) => (
              <li key={JSON.stringify([url, scope])}>
                <a href={url} target="_blank" rel="noopener noreferrer">{title}</a>
                {" · "}{webScopes[scope]}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

const phaseEvents = new Set([
  "progress",
  "model_started",
  "model_completed",
  "model_failed",
  "tool_started",
  "tool_completed",
  "code_work",
  "reviewer_initial",
  "result",
  "error",
  "stopped",
]);

export function assistantPhase(task: Task, events: Event[], names: ActivityNames = {}) {
  const event = [...events].reverse().find(
    (item) => item.generation === task.generation && phaseEvents.has(item.kind),
  );
  const waiting = task.result?.report_review_wait
    ? "报告草稿已保存，等待独立审阅"
    : task.result?.disposition === "wait_background"
      ? "等待后台工作，完成后继续"
      : task.result?.disposition === "wait_researcher"
        ? "等待补充回答"
        : undefined;
  const current = {
    label: task.status === "succeeded" && waiting ? waiting : labels[task.status],
    event,
    active: pollingStatuses.has(task.status),
  };
  if (task.status !== "running" || !event) return current;
  const status = event.data.status;
  const label = (text: string, active = true) => ({ label: text, event, active });
  if (event.kind === "tool_completed" && record(event.data.error).code === "page_unavailable")
    return label("网页链接已失效，助手正在处理");
  // A tool receipt confirms delivery. Only the code run itself confirms execution.
  const pending = new Set<string>();
  for (const step of events) {
    if (step.generation !== task.generation) continue;
    if (step.kind === "result") pending.clear();
    if (step.kind !== "code_work" && step.kind !== "tool_completed") continue;
    const codeWork = step.kind === "code_work";
    const tool = codeWork ? "code.execute" : String(step.data.tool ?? "");
    const outcome = codeWork ? step.data.status : record(step.data.execution).status;
    if (step.data.error || step.data.status === "error" ||
        ["failed", "stopped", "cancelled"].includes(String(outcome))) {
      pending.add(tool);
    } else if (tool === "code.execute" ? outcome === "succeeded" : step.data.status === "ok") {
      pending.delete(tool);
    }
  }
  if (pending.size) {
    if (event.kind === "tool_started" && pending.has(String(event.data.tool)))
      return label(event.data.tool === "code.execute" ? "助手正在再次执行代码" : "助手正在重试这项操作");
    if (event.kind === "code_work" && status === "running") return label("助手正在再次执行代码");
    if (event.kind === "model_started" || event.kind === "model_completed" ||
        (event.kind === "tool_completed" && pending.has(String(event.data.tool))) ||
        (event.kind === "code_work" && ["failed", "stopped", "cancelled"].includes(String(status)))) {
      if (record(event.data.error).code === "invalid_input") return label("操作参数有误，助手正在处理");
      return label(pending.has("code.execute") ? "助手正在检查代码执行问题" : "助手正在检查操作反馈");
    }
  }
  const figureReady = currentStageEvents(events.filter(e => e.generation === task.generation))
    .some(e => e.kind === "tool_completed" && e.data.tool === "chart.save" && e.data.status === "ok");
  if (figureReady && (event.kind === "model_started" || event.kind === "model_completed" ||
      (event.kind === "tool_completed" && event.data.tool === "chart.save" && status === "ok")))
    return label("研究图已就绪，助手正在整理回复");
  switch (event.kind) {
    case "model_started":
      return label("助手正在工作");
    case "model_completed":
      if (Array.isArray(event.data.web_sources) && event.data.web_sources.length > 0)
        return label("已保存网页来源");
      return label("助手正在工作");
    case "model_failed":
      return label("模型请求失败，正在确认任务状态", false);
    case "tool_started":
      return label(toolLabel(event, names).label);
    case "tool_completed": {
      const execution = record(event.data.execution).status;
      if (record(event.data.error).code === "invalid_input")
        return label("操作参数有误，助手正在处理");
      if (status === "error" || event.data.error)
        return label("操作失败，正在处理反馈", false);
      if (["failed", "stopped", "cancelled"].includes(String(execution)))
        return label("执行未完成，正在处理反馈", false);
      if (event.data.tool === "web.search" && Array.isArray(event.data.web_sources))
        return label(event.data.web_sources.length ? "已保存网页搜索结果" : "没有找到网页来源");
      if (event.data.tool === "web.fetch" && Array.isArray(event.data.web_sources)) {
        const scope = record(event.data.web_sources[0]).scope;
        return label(
          scope === "title_only"
            ? "网页仅返回标题"
            : scope === "returned_page_text"
              ? "已保存返回的网页正文"
              : "已保存网页读取记录",
        );
      }
      return label("助手正在整理研究资料");
    }
    case "code_work":
      if (status === "queued") return label(event.data.background ? "后台代码排队中" : "代码排队中");
      if (status === "running") return label(event.data.background ? "正在执行后台代码" : "正在执行代码");
      if (status === "succeeded") return label("代码执行完成，结果已保存", false);
      return label("代码执行未完成，已保存运行状态", false);
    case "reviewer_initial":
      return label("独立审阅已保存初步意见");
    case "result":
      if (event.data.report_review_wait)
        return label("报告草稿已保存，等待独立审阅", false);
      if (event.data.disposition === "wait_background")
        return label("等待后台工作，完成后继续", false);
      if (event.data.disposition === "wait_researcher" || event.data.status === "needs_clarification")
        return label("等待补充回答", false);
      if (event.data.disposition === "blocked")
        return label("研究遇到阻碍，尚未完成", false);
      return label("本阶段已完成", false);
    case "error":
      return label("任务未完成，已保存的工作可查看", false);
    case "stopped":
      return label("研究任务已停止", false);
    default:
      return label(
        event.data.disposition === "continue"
          ? "本阶段已完成，正在接续"
          : readable(event.data.text) || "正在处理研究资料",
      );
  }
}

export function AssistantMessages({
  events,
  finalText,
  onDiscuss,
}: {
  events: Event[];
  finalText?: string | null;
  onDiscuss?: (text: string) => void;
}) {
  const final = normalize(finalText ?? "");
  const seen = new Set<string>();
  return (
    <div
      className="assistant-interim-messages"
      aria-label="助手工作说明"
      aria-live="polite"
      aria-relevant="additions"
    >
      {events
        .filter((event) => event.kind === "model_completed")
        .flatMap((event) => {
          const messages = event.data.messages;
          if (!Array.isArray(messages)) return [];
          return messages.flatMap((text: unknown, index) => {
            if (typeof text !== "string" || !text.trim()) return [];
            const normalized = normalize(text);
            if (seen.has(normalized) || final.includes(normalized)) return [];
            seen.add(normalized);
            return (
              <div
                className="assistant-interim-message"
                key={`${event.id}:${index}`}
              >
                {timestamp(event.at)}
                <ResearchMarkdown text={text} />
                {onDiscuss && <AssistantMessageActions text={text} onDiscuss={onDiscuss} />}
              </div>
            );
          });
        })}
    </div>
  );
}

export function AssistantActivity({
  task,
  events,
  error,
  names = {},
  onRetry,
}: {
  task: Task;
  events: Event[];
  error: boolean;
  names?: ActivityNames;
  onRetry?: () => void;
}) {
  const phase = assistantPhase(task, events, names);
  const live = phase.active && !error;
  const items = operations(currentStageEvents(events), names, live);
  // The audit trail keeps both attempts. Only unresolved questions belong in the status.
  const savedQuestions = new Set<string>();
  const outstanding = items.slice().reverse().filter(item => {
    const key = item.questionKey;
    if (!key) return true;
    if (item.state === "completed") savedQuestions.add(key);
    return item.state !== "failed" || !savedQuestions.has(key);
  }).reverse();
  const groups = task.status === "running" ? [] : groupedOperations(outstanding);
  const recent = groups
    .filter((item) => item.state !== "running" && item.state !== "completed")
    .slice(-2);
  return (
    <section className="assistant-activity" aria-label="助手工作进展">
      <div
        className="assistant-current-action"
        role="status"
        aria-live="polite"
      >
        <span
          className="assistant-activity-dot"
          data-state={task.status}
          data-active={live || undefined}
        />
        <strong>{phase.label}</strong>
        {timestamp(phase.event?.at)}
      </div>
      {error && (
        <p className="assistant-activity-error" role="alert">
          暂时无法读取工作进展；已收到的记录仍保留。
          {onRetry && (
            <button type="button" onClick={onRetry}>
              重试读取进展
            </button>
          )}
        </p>
      )}
      {!!recent.length && (
        <ul className="assistant-recent-activity" aria-label="需留意的操作">
          {recent.map((item) => (
            <li key={item.id} data-state={item.state}>
              <span>
                {operationState(item)} · {item.label}
                {item.count > 1 ? ` · ${item.count} 次` : ""}
              </span>
              {timestamp(item.end ?? item.at)}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
