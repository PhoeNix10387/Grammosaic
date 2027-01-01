import { useContext, useEffect, useRef, useState } from "react";
import { SessionPaused } from "../../shared/session";
import { Icon } from "../../shared/Icon";
import { request } from "../../shared/api/client";
import type { PathTarget } from "../../shared/api/workspace";
import type { components } from "../../shared/api/generated";
import { isCalculationActive, isCalculationFailure, runStatus } from "../code/runStatus";
import { ResearchMarkdown } from "./ResearchMarkdown";
import type { MessageCommands } from "../../shared/MessageDiscussion";
import { AssistantMessageActions } from "./AssistantMessageActions";
import { ReviewReading, reviewCalculation } from "./ReviewReading";
import { labels, readableWorkLabel, replyDestination, type Event, type Task } from "./taskState";
import { isReviewCall, researchProgress, type ResearchProgress } from "./researchProgress";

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

// Both stop and service interruption retire a writer by advancing its generation.
function hasRetiredAttempt(task: Task) {
  return task.status === "stopped" || task.status === "interrupted";
}

export function useAssistantEvents(
  research: string,
  task?: Task,
  enabled = true,
): AssistantEventState {
  const paused = useContext(SessionPaused);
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
  const retiredHistory = (value?: { scope: string; generation?: number }) =>
    task && hasRetiredAttempt(task) &&
    value?.scope === scope &&
    Number.isInteger(value.generation) &&
    value.generation! <= task.generation;
  useEffect(() => {
    if (!task || !enabled || paused) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const previousRead =
      received.current?.key === key || retiredHistory(received.current)
        ? received.current
        : undefined;
    const previous = previousRead?.events ?? [];
    let lastUpdatedAt = previousRead?.lastUpdatedAt;
    const events = new Map<number, Event>(
      previous.map((event) => [event.id, event]),
    );
    // Re-read from page one on recovery so already saved work remains visible.
    let cursor =
      hasRetiredAttempt(task)
        ? 0
        : previous.reduce((max, event) => Math.max(max, event.id), 0);
    function publish(error: boolean) {
      // A successful empty poll confirms the connection, not new research work.
      const saved = [...events.values()].sort((a, b) => a.id - b.id);
      if (!error) lastUpdatedAt = saved.at(-1)?.at ?? lastUpdatedAt;
      const value = {
        key,
        scope,
        generation: task?.generation,
        events: saved,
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
            { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(30_000)]) },
          );
          if (controller.signal.aborted) return;
          const previous = cursor;
          for (const event of next) {
            cursor = Math.max(cursor, event.id);
            if (
              !event.kind.startsWith("late_") &&
              (event.generation === task!.generation ||
                (hasRetiredAttempt(task!) &&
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
  }, [key, task?.status, attempt, enabled, paused]);
  return {
    ...(history?.key === key || retiredHistory(history)
      ? history!
      : { events: [], error: false }),
    retry: () => setAttempt((value) => value + 1),
  };
}

const toolLabels: Record<string, string> = {
  "web.fetch": "正在核对网页来源",
  "web.import_data": "正在下载公开数据并核对文件",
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
  "code.edit": "编辑研究脚本",
  "code.workspace": "查看研究脚本",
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
  "research.files": "读取研究中的文件",
  "evidence.find_passages": "正在定位原文段落",
  "evidence.result": "读取保存的研究依据",
  "workspace.activity.update": "整理研究记录",
  "workspace.visualize": "生成工作台图表",
  "workspace.visualization.read": "读取图表与所选对象",
  "workspace.report.generate": "撰写研究报告",
  "workspace.report.progress": "保存研究进展报告",
  "workspace.report.read": "阅读研究报告",
  "workspace.reduction.read": "读取降维结果",
  "workspace.transform.read": "核查加工前后资料",
  "exploration.read": "探索资料分布",
  "exploration.form": "形成样本并核对观察单位",
  "exploration.sample": "核查共同样本",
  "exploration.diagnose": "核查样本缺口与分布",
  "exploration.missing_records": "核查缺失记录",
  "exploration.pairing": "核查语言与社会配对",
  "exploration.pairing_compare": "比较备选配对",
  "exploration.sensitivity": "比较样本敏感性",
  "exploration.imputation": "开展多重插补分析",
  "exploration.masked_prediction": "检验遮蔽预测",
  "data.assets": "读取原始资料",
  "data.connections": "核查资料之间的对应关系",
  "data.source_schema": "核查原始资料的表和字段",
  "research.ask": "提出研究问题",
};
const recordOnly = new Set([
  "workspace.read",
  "research.context",
  "research.memory",
  "research.history",
  "research.actions",
  "code.list",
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
const searchCollections: Record<string, string> = {
  "variables.semantic": "变量", "variables.keyword": "变量",
  "literature.catalogue": "文献", "literature.keyword": "文献", "literature.hybrid": "文献",
};

function namedSelection(names: string[], total: number) {
  if (!names.length) return "";
  return names.length === total && total <= 2 ? names.join("、") : `${names.slice(0, 2).join("、")}等 ${total} 项`;
}

// Official spellings for researcher-facing activity labels.
const publicSourceLabels = {
  wals: "WALS", grambank: "Grambank", dplace: "D-PLACE",
  glottolog: "Glottolog", autotyp: "AUTOTYP", edge: "EDGE",
} satisfies Record<components["schemas"]["SourceTableInput"]["source"], string>;

function publicSourceLabel(source: unknown) {
  if (typeof source !== "string" || !Object.hasOwn(publicSourceLabels, source)) return;
  return publicSourceLabels[source as keyof typeof publicSourceLabels];
}

function operationTopic(event: Event, names: ActivityNames, task?: Task) {
  const tool = String(event.data.tool ?? "");
  const args = record(event.data.arguments);
  if (tool === "research.files" && args.project_id) {
    const target = args.path ? "项目文件" : "项目目录";
    return { active: `读取${target}`, done: `已读取${target}` };
  }
  if (tool === "project.inspect" && args.action === "software")
    return { active: "核对软件环境", done: "已核对软件环境" };
  if (tool === "project.inspect" && args.action === "components")
    return { active: "查找科研组件", done: "已查阅科研组件目录" };
  const collection = searchCollections[tool];
  if (collection) {
    const topic = (args.rerank !== false && readable(args.rerank_query)) || readable(args.query);
    if (topic) return {
      active: `正在查找与“${topic}”有关的${collection}`,
      done: `已检索与“${topic}”有关的${collection}`,
      topic,
    };
  }
  if (["variables.read", "variables.source"].includes(tool) && Array.isArray(args.ids)) {
    const ids = args.ids.flatMap((id: unknown) => {
      if (typeof id !== "string") return [];
      const name = readable(names.variables?.[id]);
      if (name) return [name];
      const key = /^([a-z][a-z0-9-]{0,24}):([\w.-]{1,45})$/i.exec(id);
      const source = key && publicSourceLabel(key[1].toLowerCase());
      return key && source ? [`${source} ${key[2]}`] : [];
    });
    const selection = namedSelection(ids, args.ids.length);
    if (selection) {
      const subject = `${selection}的${tool === "variables.read" ? "测量定义" : "来源资料"}`;
      return { active: `正在核查${subject}`, done: `已读取${subject}` };
    }
  }
  if (tool === "data.source_schema") {
    if (!args.source) return {active: "正在查看可用数据来源", done: "已读取可用数据来源"};
    const source = publicSourceLabel(args.source) ?? "原始资料";
    const table = readable(args.table);
    const subject = args.table == null ? `${source} 的表和字段目录`
      : table ? `${source} 的 ${table} 表字段定义` : `${source} 的字段定义`;
    return { active: `正在查看 ${subject}`, done: `已读取 ${subject}` };
  }
  if (tool === "exploration.read") {
    const variables = record(args.query).variables;
    if (Array.isArray(variables)) {
      const selected = variables.map(id => readable(names.materials?.[String(id)])).filter(Boolean);
      const selection = namedSelection(selected, variables.length);
      if (selection) return { active: `正在查看${selection}的分布`, done: `已读取${selection}的分布` };
    }
  }
  if (tool === "code.artifact") {
    const target = task?.products?.find(({ target }) => target.kind === "code" &&
      target.id === args.run_id && target.artifact_name === args.name);
    if (target) {
      const format = target.artifact_category === "table" ? "数表" : "";
      return { active: `正在核查${format}《${target.label}》`, done: `已读取${format}《${target.label}》` };
    }
  }
}

function toolLabel(event: Event, names: ActivityNames, task?: Task) {
  const tool = String(event.data.tool ?? "");
  const args = record(event.data.arguments);
  if (tool === "research.review") {
    const label = args.mode === "challenge" ? "请另一位助手检查论证漏洞"
      : args.mode === "independent" ? "请另一位助手独立复核争点" : "请另一位助手复核争点";
    return { tool, label, quiet: false };
  }
  const topic = operationTopic(event, names, task);
  if (topic) return { tool, label: topic.active, quiet: false };
  const base =
    operationDetail(tool, args) ?? toolLabels[tool] ??
    (recordOnly.has(tool)
      ? "查看研究记录"
      : tool.startsWith("workspace.material.") || tool.startsWith("workspace.bag.")
        ? "整理研究材料"
        : tool.startsWith("workspace.")
          ? "更新研究工作台"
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
    label: target ? `${base}（${target}）` : base,
    quiet: recordOnly.has(tool),
  };
}

function operationDetail(tool: string, args: Record<string, unknown>) {
  if (tool === "project.inspect")
    return args.action === "diff" ? "比较项目版本" : "搜索项目";
  if (tool === "project.edit") {
    if (args.action === "create") return "新建项目文件";
    if (args.action === "rename") return "更改项目路径";
    return "修改项目文件";
  }
  if (tool === "code.execute" && args.project) return "运行项目命令";
  if (tool === "data.connections" && args.kind === "coverage") return "核查哪些记录可以共同使用";
  if (tool === "exploration.sample") {
    if (args.view === "formation") return "核查共同样本形成过程";
    if (args.view === "members") return "核查共同样本成员";
    if (args.view === "table") return "计算共同样本交叉表";
  }
  if (tool === "exploration.imputation" && args.mode === "coverage")
    return "核查插补辅助变量覆盖";
  if (tool === "code.workspace") {
    if (args.action === "create" || args.action === "fork") return "保存研究脚本";
    if (args.action === "search") return "查找研究脚本内容";
  }
}

const completedOperationLabels: Record<string, string> = {
  "research.review": "已收到复核意见",
  "project.inspect": "项目检查完成",
  "project.edit": "项目新版本已保存",
  "data.assets": "已读取资料库可用状态",
  "code.artifact": "已读取分析产物",
  "code.edit": "脚本修订已保存",
  "exploration.sample": "共同样本读取完成",
  "exploration.missing_records": "缺失记录读取完成",
  "exploration.pairing": "配对读取完成",
  "exploration.pairing_compare": "备选配对比较完成",
  "exploration.sensitivity": "样本敏感性比较完成",
  "exploration.imputation": "插补检查完成",
  "exploration.masked_prediction": "遮蔽预测检验完成",
};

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
    | "execution_timed_out"
    | "execution_stopped";
  quiet: boolean;
  count: number;
  questionKey?: string;
  project?: boolean;
  invocation?: string;
  reviewRef?: string;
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
        project: event.data.tool === "project.inspect" || event.data.tool === "project.edit" ||
          (event.data.tool === "research.files" && !!args.project_id) ||
          (event.data.tool === "code.execute" && !!args.project),
        questionKey,
        invocation: typeof event.data.invocation_id === "string" ? event.data.invocation_id : undefined,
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
            item.invocation === event.data.invocation_id &&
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
      if (title && !operation?.project) item.label = `${toolLabels[tool]}（${title}）`;
      if (tool === "research.review") {
        const calculation = reviewCalculation(event.data.calculation_status);
        if (calculation) item.label += `（${calculation}）`;
        if (event.data.status === "ok" && !event.data.error && typeof event.data.result_ref === "string")
          Object.assign(item, { reviewRef: event.data.result_ref });
      }
      Object.assign(item, {
        end: event.at,
        state:
          event.data.status === "error" || event.data.error
            ? "failed"
            : isCalculationFailure(execution.status) || execution.status === "stopped"
              ? `execution_${execution.status}`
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
      !previous.reviewRef && !item.reviewRef &&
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
export function timestamp(at?: string) {
  if (!at || !Number.isFinite(Date.parse(at))) return null;
  return (
    <time dateTime={at} title={new Date(at).toLocaleString()}>
      {new Date(at).toLocaleTimeString([], {
        hourCycle: "h23",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })}
    </time>
  );
}

export function LastConfirmation({ at }: { at: string }) {
  return <span className="assistant-confirmation">上次确认 {timestamp(at)}</span>;
}
function operationState(item: Operation) {
  if (item.state === "failed") return "失败";
  if (item.state === "execution_failed") return "执行未完成";
  if (item.state === "execution_timed_out") return `执行${runStatus.timed_out}`;
  if (item.state === "execution_stopped") return `执行${runStatus.stopped}`;
  if (item.state === "unfinished") return "未确认完成";
  if (item.state === "running") return "进行中";
  // A successful tool response is not scientific validation of an analysis.
  if (item.tool === "code.execute") return "已返回执行反馈";
  if (item.tool === "research.review") return "已收到意见";
  return "已完成";
}

export function AssistantOperationHistory({ task, events, full = false }: {
  task: Task;
  events: Event[];
  full?: boolean;
}) {
  const operationsForRound = groupedOperations(operations(
    events.filter((event) => event.generation === task.generation ||
      (hasRetiredAttempt(task) && event.generation <= task.generation)),
    {},
    full && pollingStatuses.has(task.status),
  )).filter((item) => full || item.project || item.tool === "code.workspace" || completedOperationLabels[item.tool]);
  if (!operationsForRound.length) return null;
  return (
    <details className="assistant-research-operations">
      <summary>{full ? "操作经过" : operationsForRound.some(item => item.tool === "research.review")
        ? "研究与复核操作" : operationsForRound.some(item => item.project)
          ? "项目与分析操作" : "样本与脚本操作"}</summary>
      <ul className="assistant-recent-activity">
        {operationsForRound.map((item) => (
          <li key={item.id} data-state={item.state} className={item.reviewRef ? "assistant-review-entry" : undefined}>
            <span>
              {operationState(item)}：{item.label}
              {item.count > 1 ? `（${item.count} 次）` : ""}
            </span>
            {timestamp(item.end ?? item.at)}
            {item.reviewRef && <ReviewReading
              key={JSON.stringify([task.research_id, task.id, item.generation, item.reviewRef])}
              task={task} reference={item.reviewRef} />}
          </li>
        ))}
      </ul>
    </details>
  );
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
  const current = events.filter((event) => event.generation === task.generation && !isReviewCall(event));
  return current.some((event) => ["result", "error", "stopped"].includes(event.kind))
    ? []
    : currentStageEvents(current);
}

/** Keep a delivered stage separate from the short-lived working notes that preceded it. */
export function stageReplies(task: Task | undefined, events: Event[]) {
  if (!task) return [];
  const generation = hasRetiredAttempt(task) ? task.generation - 1 : task.generation;
  const stages = new Map<number, {
    id: number; text: string; links: Task["reply_links"]; revision?: string;
  }>();
  for (const event of events) {
    if (event.generation !== generation) continue;
    const { disposition, text, reply_links } = event.data;
    const stage = event.kind === "progress" && disposition === "continue";
    if (!stage && event.kind !== "result") continue;
    const { event_id, reason } = record(event.data.stage_revision);
    const earlier = typeof event_id === "number" && stages.get(event_id);
    if (earlier && typeof reason === "string" && reason.trim()) earlier.revision = reason.trim();
    if (stage && typeof text === "string" && text.trim())
      stages.set(event.id, { id: event.id, text, links: reply_links as Task["reply_links"] });
  }
  return [...stages.values()];
}

export function StageReplies({
  task, events, finalText, onOpenDelivery, commands,
}: {
  task: Task;
  events: Event[];
  finalText?: string | null;
  onOpenDelivery?: (target: PathTarget) => void;
  commands?: MessageCommands;
}) {
  const final = normalize(finalText ?? "");
  const stages = stageReplies(task, events).filter(({ text, links, revision }) => {
    if (revision || !final.includes(normalize(text))) return true;
    // Short aliases are scoped to a reply. Repeated words may cite a different version or row.
    return Object.entries(links ?? {}).some(([alias, target]) => {
      const later = task.reply_links?.[alias];
      return !later || JSON.stringify(replyDestination(target)) !== JSON.stringify(replyDestination(later));
    });
  });
  if (!stages.length) return null;
  const completed = !!final && task.status === "succeeded" &&
    !["wait_background", "wait_researcher", "blocked"].includes(task.result?.disposition ?? "");
  return (
    <div className="assistant-stages">
      {stages.map(({ id, text, links, revision }, index) => {
        const label = (stages.length === 1 ? "阶段答复" : `阶段答复 ${index + 1}`) +
          (revision ? "（后续已修订）" : "");
        const content = (
          <div className="assistant-interim-message">
            {revision && <p className="assistant-stage-revision" role="note">{revision}</p>}
            <ResearchMarkdown verbatim text={text} task={{ research_id: task.research_id, reply_links: links }}
              onOpenDelivery={onOpenDelivery} />
            {commands && <AssistantMessageActions text={text} commands={commands} taskId={task.id} eventId={id} />}
          </div>
        );
        return completed || index < stages.length - 1 ? (
          <details key={id}>
            <summary>{label}</summary>
            {content}
          </details>
        ) : (
          <section key={id} aria-label={label}>
            <span>{label}</span>
            {content}
          </section>
        );
      })}
    </div>
  );
}

const savedWorkLabels: Record<string, string> = {
  "code.save_measurement": "已登记的测量",
  "chart.save": "已保存的图表",
  "research.record.save": "已保存的研究记录",
  "workspace.report.generate": "已保存的报告版本",
};

export function savedWorkOnFailure(task: Task | undefined, events: Event[]) {
  if (!task || !["failed", "interrupted", "stale", "stopped"].includes(task.status)) return "";
  const generation = hasRetiredAttempt(task) ? task.generation - 1 : task.generation;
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
  search_snippet: "搜索摘录",
  citation_only: "仅有链接",
  title_only: "仅返回标题",
  abstract_only: "仅返回摘要",
  page_read: "已保存网页片段",
  returned_page_text: "已返回网页正文",
};

function savedWebSources(events: Event[]) {
  const sources = new Map<string, { title: string; url: string; scope: string }>();
  for (const event of events) {
    if (isReviewCall(event)) continue;
    const { data } = event;
    if (!Array.isArray(data.web_sources)) continue;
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

export function AssistantWebSources({ events, completed }: {
  events: Event[]; completed?: boolean;
}) {
  const sources = savedWebSources(events);
  const fetches = events.filter((event) =>
    event.kind === "tool_completed" && event.data.tool === "web.fetch",
  );
  const scopedFetches = fetches.flatMap((event) =>
    Array.isArray(event.data.web_sources) ? event.data.web_sources.map(record) : [],
  );
  const textCount = scopedFetches.filter((source) => source.scope === "returned_page_text").length;
  const leads = new Set(sources.filter(s => s.scope === "search_snippet" || s.scope === "citation_only").map(s => s.url));
  const titleCount = scopedFetches.filter((source) => source.scope === "title_only").length;
  const abstractCount = scopedFetches.filter((source) => source.scope === "abstract_only").length;
  const unavailableCount = fetches.filter((event) =>
    event.data.status === "error" || event.data.error,
  ).length;
  const summary = [
    leads.size && `发现 ${leads.size} 个网页线索`,
    textCount && `获取正文 ${textCount} 次`,
    abstractCount && `仅返回摘要 ${abstractCount} 次`,
    titleCount && `仅返回标题 ${titleCount} 次`,
    unavailableCount && `未取回网页 ${unavailableCount} 次`,
  ].filter(Boolean).join("，");
  if (!sources.length && !summary) return null;
  return (
    <section className="assistant-web-progress" aria-label="网页查证进展">
      {summary && (!completed || !sources.length) && <p role="status">{summary}</p>}
      {sources.length > 0 && (
        <details className="assistant-web-sources">
          <summary>{completed ? "查看网页查阅记录" : "网页查阅记录"}（{sources.length}）</summary>
          {completed && summary && <p>{summary}</p>}
          {leads.size > 0 && <p>搜索摘录和链接只提供线索，不能据此确认网页原文。</p>}
          <ul>
            {[...sources].sort((a, b) => Number(b.scope === "returned_page_text") - Number(a.scope === "returned_page_text")).map(({ url, title, scope }) => (
              <li key={JSON.stringify([url, scope])}>
                <a href={url} target="_blank" rel="noopener noreferrer">{title}</a>
                <small>{webScopes[scope]}</small>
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
  "model_progress",
  "model_started",
  "model_completed",
  "model_failed",
  "tool_started",
  "tool_completed",
  "code_work",
  "result",
  "error",
  "stopped",
]);

/** Use the saved event time across reloads, tab switches and polling. A quiet
 * period changes the reading advice, never the result or the execution state. */
export function useAssistantPhase(
  task: Task | undefined, events: Event[], names: ActivityNames, unavailable: boolean,
) {
  const phase = task && assistantPhase(task, events, names);
  const event = phase?.event;
  // A status check confirms an existing wait. Keep the stop control available.
  const checkedWait = event?.kind === "model_progress" && event.data.state === "waiting";
  const since = !unavailable && phase?.active && task?.status !== "stopping"
    ? event?.at ?? (task?.status === "queued" ? task.updated_at ?? task.created_at : undefined)
    : undefined;
  const receipt = since && JSON.stringify([task?.id, task?.generation, event?.id, since]);
  const [waiting, setWaiting] = useState<string>();
  useEffect(() => {
    if (checkedWait || !receipt || !since) return;
    const elapsed = Date.now() - Date.parse(since);
    if (!Number.isFinite(elapsed)) return;
    if (elapsed >= 60_000) {
      setWaiting(receipt);
      return;
    }
    const timer = setTimeout(() => setWaiting(receipt), 60_000 - Math.max(0, elapsed));
    return () => clearTimeout(timer);
  }, [checkedWait, receipt, since]);
  const quietSince = receipt && (checkedWait || waiting === receipt) ? since : undefined;
  return task && phase && {
    ...phase,
    progress: researchProgress(task, events),
    label: quietSince && "onLongWait" in phase ? phase.onLongWait : phase.label,
    quietSince,
  };
}

function executionStatus(event: Event) {
  if (event.kind === "code_work") return event.data.status;
  if (event.kind === "tool_completed" && event.data.tool === "code.execute")
    return record(event.data.execution).status;
}

export function assistantPhase(task: Task, events: Event[], names: ActivityNames = {}) {
  const event = [...events].reverse().find(
    (item) => item.generation === task.generation && (
      phaseEvents.has(item.kind) ||
      (item.kind === "native_request" && Array.isArray(item.data.web_sources))
    ),
  );
  const waiting = task.result?.disposition === "wait_background"
    ? "等待后台工作，完成后继续"
    : task.result?.disposition === "wait_researcher"
      ? "等待补充回答"
      : undefined;
  const current = {
    label: task.status === "queued" && task.origin === "user"
      ? "已收到请求，正在排队"
      : task.status === "succeeded" && waiting ? waiting : labels[task.status],
    event,
    active: pollingStatuses.has(task.status),
  };
  if (task.status !== "running" || !event) return current;
  const status = event.data.status;
  const label = (text: string, active = true) => ({ label: text, event, active });
  // A nested model response may request a calculation. Only the tool receipt
  // confirms that the main assistant received an assessment.
  if (isReviewCall(event)) {
    if (event.kind === "model_failed") return label("复核请求未成功，本轮仍在进行");
    if (event.kind === "model_completed") return label("复核助手已回应，正在核对反馈");
    if (event.data.state === "retrying") return label("正在重试复核请求");
    if (event.data.state === "queued") return label("正在排队等待复核助手");
    return label(event.data.review_step === "after_calculation"
      ? "复核助手正在查看单独复算的反馈" : "另一位助手正在复核争点");
  }
  if (event.kind === "tool_completed" && event.data.tool === "research.review") {
    if (status !== "ok" || event.data.error) return label("未取得复核意见，本轮仍在进行");
    const calculation = reviewCalculation(event.data.calculation_status);
    const receipt = completedOperationLabels["research.review"];
    return label(calculation ? `${receipt}，${calculation}` : receipt);
  }
  const currentExecution = executionStatus(event);
  if (event.kind === "code_work") {
    const recovery = event.data.recovery_state;
    if (status === "stopped" && recovery === "checkpoint")
      return label("计算中断，已保留检查点", false);
    if (status === "stopped" && recovery === "rerun_required")
      return label("计算中断，无法直接接续", false);
    if (status === "running" && recovery === "reconnected")
      return label("已接回原计算，程序仍在运行");
    if (status === "succeeded" && recovery === "completed_offline")
      return label("已取回原计算结果，等待助手继续");
  }
  if (currentExecution === "stopped") return label(`这项计算${runStatus.stopped}`, false);
  if (currentExecution === "timed_out") return label(`这项计算${runStatus.timed_out}，助手正在处理`);
  if (event.kind === "tool_completed" && status === "ok" && isCalculationActive(currentExecution))
    return label(currentExecution === "queued" ? "后台计算排队中" : "计算正在后台运行");
  if (event.kind === "tool_completed" && record(event.data.error).code === "page_unavailable")
    return label("暂时无法取得网页，助手正在处理");
  // A tool receipt confirms delivery. Only the code run itself confirms execution.
  const pending = new Set<string>();
  for (const step of events) {
    if (step.generation !== task.generation) continue;
    if (step.kind === "result") pending.clear();
    if (step.kind !== "code_work" && step.kind !== "tool_completed") continue;
    const codeWork = step.kind === "code_work";
    const tool = codeWork ? "code.execute" : String(step.data.tool ?? "");
    if (tool === "research.review") continue;
    const outcome = executionStatus(step);
    if (outcome === "stopped") {
      pending.delete(tool);
    } else if (step.data.error || step.data.status === "error" || isCalculationFailure(outcome)) {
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
        (event.kind === "code_work" && isCalculationFailure(status))) {
      if (record(event.data.error).code === "invalid_input") return label("操作参数有误，助手正在处理");
      return label(pending.has("code.execute") ? "助手正在检查代码执行问题" : "助手正在检查操作反馈");
    }
  }
  const stage = currentStageEvents(events.filter(e => e.generation === task.generation)).reverse();
  const lastOperation = stage.find(e => e.kind === "tool_started" || e.kind === "tool_completed" ||
    e.kind === "code_work" || e.kind === "result");
  const started = lastOperation?.kind === "tool_completed"
    ? stage.find(e => e.id < lastOperation.id && e.kind === "tool_started" &&
        e.data.tool === lastOperation.data.tool && e.data.invocation_id === lastOperation.data.invocation_id)
    : lastOperation?.kind === "tool_started" ? lastOperation : undefined;
  const topic = started && operationTopic(started, names, task);
  const receipt = lastOperation?.kind === "tool_completed" && lastOperation.data.status === "ok"
    && !lastOperation.data.error ? lastOperation.data : undefined;
  const execution = record(receipt?.execution);
  const title = readable(execution.title);
  let confirmed = receipt && (topic?.done ?? completedOperationLabels[String(receipt.tool)]);
  if (receipt?.tool === "code.execute" && execution.status === "succeeded" && title)
    confirmed = `已完成计算《${title}》`;
  const preparing = confirmed && `${confirmed}，正在准备下一步`;
  switch (event.kind) {
    case "model_progress":
      if (event.data.state === "web_active") return label("正在查阅公开网页");
      if (event.data.state === "web_finished") return label("正在整理网页查证结果");
      if (event.data.state === "queued") return label("正在排队，等待助手");
      if (event.data.state === "retrying") {
        const reason = event.data.code === "provider_rate_limit" ? "模型服务请求受限"
          : event.data.code === "provider_overloaded" ? "模型服务繁忙"
          : event.data.code === "provider_connection" ? "模型连接中断"
          : "模型请求暂遇问题";
        return {
          ...label(`${reason}，正在自动重试`),
          onLongWait: `${reason}，尚未恢复响应`,
        };
      }
      if (event.data.state === "resumed") return {
        ...label("助手已恢复响应"), onLongWait: "助手恢复响应后，暂时没有新进展",
      };
      if (event.data.state === "waiting") return label("本轮尚未结束，仍在等待助手回应");
      if (event.data.state === "compacting") return {
        ...label("助手正在整理前文"), onLongWait: "助手开始整理前文后，暂时没有新进展",
      };
      if (event.data.state === "compacted") return {
        ...label("助手已整理前文"), onLongWait: "助手整理完前文后，暂时没有新进展",
      };
      if (event.data.state === "responding") {
        const action = event.data.writing === true ? "助手正在生成内容"
          : confirmed ? "助手正在处理" : "助手正在处理本轮问题";
        return {
          ...label(confirmed ? `${confirmed}，${action}` : action),
          onLongWait: confirmed ? `${confirmed}，暂时没有新进展` : "暂时没有新进展",
        };
      }
      if (event.data.state === "accepted") {
        const wait = "助手已接收，暂时没有新进展";
        return {
          ...label(preparing ?? "助手正在工作"),
          onLongWait: confirmed ? `${confirmed}。${wait}` : wait,
        };
      }
      return label(preparing ?? "助手正在工作");
    case "model_started":
      return label(event.data.source === "surrogate"
        ? confirmed ? `${confirmed}，正在连接助手` : "正在连接助手"
        : preparing ?? "助手正在工作");
    case "native_request":
    case "model_completed":
      if (Array.isArray(event.data.web_sources) && event.data.web_sources.length > 0)
        return label("已记录网页线索");
      return label(confirmed ?? "助手正在工作");
    case "model_failed":
      if (event.data.outcome === "unknown")
        return label("尚未收到完整答复，正在核对任务状态", false);
      return label("模型请求失败，正在确认任务状态", false);
    case "tool_started":
      return label(toolLabel(event, names, task).label);
    case "tool_completed": {
      if (record(event.data.error).code === "invalid_input")
        return label("操作参数有误，助手正在处理");
      if (status === "error" || event.data.error)
        return label("操作失败，正在处理反馈", false);
      if (event.data.tool === "web.fetch" && Array.isArray(event.data.web_sources)) {
        const scope = record(event.data.web_sources[0]).scope;
        if (scope === "abstract_only") return label("网页仅返回摘要");
        return label(
          scope === "title_only"
            ? "网页仅返回标题"
            : scope === "returned_page_text"
              ? "已保存返回的网页正文"
              : "已保存网页读取记录",
        );
      }
      return label(confirmed ?? "助手正在整理研究资料");
    }
    case "code_work":
      if (readable(event.data.title) && (isCalculationActive(status) || status === "succeeded")) {
        const action = status === "running" ? "正在计算" : status === "queued" ? "排队等待计算" : "已完成计算";
        const background = event.data.background && status !== "succeeded" ? "后台" : "";
        return label(`${background}${action}《${readable(event.data.title)}》`);
      }
      if (status === "queued") return label(event.data.background ? "后台代码排队中" : "代码排队中");
      if (status === "running") return label(event.data.background ? "正在执行后台代码" : "正在执行代码");
      if (status === "succeeded") return label("代码执行完成，结果已保存", false);
      return label("代码执行未完成，已保存运行状态", false);
    case "result":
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
      if (lastOperation?.kind === "tool_started" && topic?.topic &&
          /^(正在准备查找|正在等待查找|正在查找)(变量|文献)$/.test(String(event.data.text)))
        return label(`${event.data.text}“${topic.topic}”`);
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
  commands,
  taskId,
  showTime = true,
}: {
  events: Event[];
  finalText?: string | null;
  showTime?: boolean;
  taskId?: string;
  commands?: MessageCommands;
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
        .filter((event) => event.kind === "model_completed" && !isReviewCall(event))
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
                {showTime && timestamp(event.at)}
                <ResearchMarkdown verbatim text={text} />
                {commands && <AssistantMessageActions text={text} commands={commands} taskId={taskId}
                  eventId={event.id} part={messages.length > 1 ? text : undefined} />}
              </div>
            );
          });
        })}
    </div>
  );
}

const terminalStatuses = new Set<Task["status"]>([
  "failed",
  "interrupted",
  "stale",
  "stopped",
]);

export function showAssistantActivity(
  task: Task,
  events: Event[],
  answerText: string | undefined,
  eventsError: boolean,
  connectionError?: string,
) {
  if (terminalStatuses.has(task.status)) return true;
  if (answerText?.trim()) return false;
  const receipt = [...events].reverse().find(
    (event) => event.generation === task.generation && event.kind === "result",
  )?.data;
  if (receipt?.disposition === "deliver") return false;
  return (
    pollingStatuses.has(task.status) ||
    task.status === "waiting_for_input" ||
    task.result?.disposition === "wait_background" ||
    task.result?.disposition === "wait_researcher" ||
    eventsError ||
    !!connectionError
  );
}

function TaskRetry({
  retry,
  disabled,
}: {
  retry: () => Promise<unknown>;
  disabled?: boolean;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const tryAgain = async () => {
    setPending(true);
    setError("");
    try {
      await retry();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setPending(false);
    }
  };
  return (
    <>
      <button type="button" disabled={disabled || pending} onClick={() => void tryAgain()}>
        {pending ? "正在提交重试" : "重试本轮"}
      </button>
      {error && (
        <p className="assistant-activity-error" role="alert">
          重试未确认。{error}
        </p>
      )}
    </>
  );
}

export function WorkBrief({ progress: { intent, sample }, onOpenProduct }: {
  progress: ResearchProgress;
  onOpenProduct?: (target: PathTarget) => void;
}) {
  return <>
    {sample && (onOpenProduct ? (
      <button type="button" className="text-button assistant-sample-read" title="查看样本"
        aria-label={`查看样本，${sample.text}`}
        onClick={() => onOpenProduct({ kind: "common_sample", id: sample.ref })}>
        <span>{sample.text}</span><Icon name="chevron-right" size={14} />
      </button>
    ) : <p className="assistant-sample-read">{sample.text}</p>)}
    {intent && <p className="assistant-work-intent" role="note">{intent}</p>}
  </>;
}

export function AssistantActivity({
  task,
  managed = false,
  events,
  error,
  names = {},
  onOpenProduct,
  onRetry,
  connectionError,
  onRefreshStatus,
  onRetryTask,
  retryTaskDisabled,
  onStop,
  stopDisabled,
  waitingOnOriginal,
}: {
  task: Task;
  events: Event[];
  error: boolean;
  names?: ActivityNames;
  onOpenProduct?: (target: PathTarget) => void;
  onRetry?: () => void;
  connectionError?: string;
  onRefreshStatus?: () => void;
  onRetryTask?: () => Promise<unknown>;
  retryTaskDisabled?: boolean;
  onStop?: () => void;
  stopDisabled?: boolean;
  waitingOnOriginal?: boolean;
  managed?: boolean;
}) {
  const transportError = error || !!connectionError;
  const phase = useAssistantPhase(task, events, names, transportError)!;
  const terminal = terminalStatuses.has(task.status);
  const live = phase.active && !transportError && !phase.quietSince;
  const phaseLabel = waitingOnOriginal
    ? "追问已排队，等助手处理完当前这一步"
    : terminal
      ? readableWorkLabel(task) ?? (task.status === "failed" ? "本轮任务失败" : phase.label)
      : phase.label;
  const items = managed ? [] : operations(currentStageEvents(events), names, phase.active);
  // The audit trail keeps both attempts. Only unresolved questions belong in the status.
  const savedQuestions = new Set<string>();
  const outstanding = items.slice().reverse().filter(item => {
    const key = item.questionKey;
    if (!key) return true;
    if (item.state === "completed") savedQuestions.add(key);
    return item.state !== "failed" || !savedQuestions.has(key);
  }).reverse();
  const groups = pollingStatuses.has(task.status) ? [] : groupedOperations(outstanding);
  const recent = groups
    .filter((item) => item.state !== "running" && item.state !== "completed")
    .slice(-2);
  return (
    <section className="assistant-activity" aria-label="助手工作进展">
      <WorkBrief progress={phase.progress} onOpenProduct={onOpenProduct} />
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
        <strong>
          {transportError && !terminal ? `上次确认的状态：${phaseLabel}` : phaseLabel}
        </strong>
        {!managed && !phase.quietSince && timestamp(phase.event?.at)}
      </div>
      {!transportError && (phase.quietSince || (task.status === "queued" && onStop)) && (
        <p className="assistant-wait-note">
          {phase.quietSince && <LastConfirmation at={phase.quietSince} />}
          {onStop && (
            <button type="button" className="text-button" disabled={stopDisabled}
              title={task.status === "queued" ? "只取消这条消息，不影响正在进行的任务" : "停止当前任务，保留已保存的成果"}
              onClick={onStop}>
              {waitingOnOriginal ? "停止这条追问" : task.status === "queued" ? "取消排队" : "停止本轮"}
            </button>
          )}
        </p>
      )}
      {terminal && task.error && (
        <p className="assistant-activity-error" role="alert">{task.error}</p>
      )}
      {error && !connectionError && (
        <div>
          <p className="assistant-activity-error" role="alert">
            暂时无法读取工作进展，已收到的记录仍保留。
          </p>
          {onRetry && (
            <button type="button" onClick={onRetry}>
              重试读取进展
            </button>
          )}
        </div>
      )}
      {connectionError && (
        <div>
          <p className="assistant-activity-error" role="alert">{connectionError}</p>
          {(onRefreshStatus || (error && onRetry)) && (
            <button type="button" onClick={() => {
              onRefreshStatus?.();
              if (error) onRetry?.();
            }}>
              {error ? "重试读取进展" : "重试读取任务状态"}
            </button>
          )}
        </div>
      )}
      {task.status === "failed" && onRetryTask && (
        <TaskRetry
          key={`${task.research_id}:${task.id}:${task.generation}`}
          retry={onRetryTask}
          disabled={retryTaskDisabled}
        />
      )}
      {!!recent.length && (
        <ul className="assistant-recent-activity" aria-label="需留意的操作">
          {recent.map((item) => (
            <li key={item.id} data-state={item.state}>
              <span>
                {operationState(item)}：{item.label}
                {item.count > 1 ? `（${item.count} 次）` : ""}
              </span>
              {timestamp(item.end ?? item.at)}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
