import { useState } from "react";
import { operationId, request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import type { Study } from "../../shared/study";
import { activeTask, type Task } from "./taskState";

type Delegation = components["schemas"]["ResearchDelegation"];
const unfinished = (value: Delegation) =>
  ["active", "waiting", "delivering", "needs_input"].includes(value.status);
const archived = (value: Delegation) =>
  ["completed", "stopped"].includes(value.status);
const labels: Record<Delegation["status"], string> = {
  active: "研究未完成",
  waiting: "等待后台工作",
  delivering: "正在交付",
  needs_input: "等待补充",
  completed: "已交付",
  failed: "未完成",
  stopped: "已停止",
  interrupted: "已中断",
};
const waitingLabels = {
  preparation: "资料准备",
  input: "分析输入",
  run: "分析计算",
};

export function Delegations({
  study,
  openTask,
  tasks = [],
}: {
  study: Study;
  openTask: (id: string) => void;
  tasks?: Task[];
}) {
  const [busy, setBusy] = useState<string>();
  const [error, setError] = useState("");
  const values = study.server.delegations ?? [];
  if (!values.length) return null;
  const linkedTasks = (value: Delegation) =>
    tasks.filter(
      (task) => task.id === value.task_id || task.delegation_id === value.id,
    );
  const hasActiveTask = (value: Delegation) =>
    linkedTasks(value).some(activeTask);
  const clarification = (value: Delegation) =>
    linkedTasks(value).find((task) => task.status === "waiting_for_input");
  const canResume = (value: Delegation) =>
    value.deliverable === "research"
      ? !hasActiveTask(value) &&
        ["active", "failed", "interrupted", "needs_input", "stopped"].includes(
          value.status,
        )
      : ["failed", "interrupted", "needs_input"].includes(value.status) &&
        !!(
          value.result ||
          (value.deliverable === "preparation_overview" &&
            value.preparation_job_id)
        );
  const command = async (value: Delegation, action: "stop" | "resume") => {
    setBusy(value.id);
    setError("");
    try {
      await request(
        `/researches/${study.server.id}/delegations/${value.id}/${action}`,
        {
          method: "POST",
          body: JSON.stringify({ operation_id: operationId() }),
        },
      );
      await study.refresh();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(undefined);
    }
  };
  const shelfStatus = (value: Delegation) => {
    const wanted = (value.shelf_delivery ?? []).filter((item) => !item.withdrawn);
    if (!unfinished(value) || !wanted.length) return null;
    const pending = wanted.filter((item) => study.server.pending_shelf_item_ids?.includes(item.id));
    return <p>可复用材料已入架 {wanted.length - pending.length}/{wanted.length}
      {pending.length > 0 && ` · 待入架或更新：${pending.map((item) => item.label).join("、")}`}
    </p>;
  };
  const render = (value: Delegation) => (
    <div key={value.id} className="delegation-item">
      <header className="delegation-heading">
        <strong>{value.plan?.title ?? value.request}</strong>
        <span>
          {value.status === "active" && hasActiveTask(value)
            ? clarification(value)
              ? "等待补充"
              : "正在研究"
            : labels[value.status]}
          {value.waiting ? ` · ${waitingLabels[value.waiting.kind]}` : ""}
        </span>
      </header>
      {value.plan && <p className="delegation-request">{value.request}</p>}
      {!!value.targets.length && (
        <p className="delegation-targets">
          涉及：
          {value.targets
            .map((target) => {
              const label =
                target.kind === "material"
                  ? study.server.materials.find((item) => item.id === target.id)
                      ?.name
                  : target.kind === "plan"
                    ? study.server.plans.find((item) => item.id === target.id)
                        ?.title
                    : "试验";
              return label ?? target.id;
            })
            .join("、")}
        </p>
      )}

      {shelfStatus(value)}
      {unfinished(value) && (
        <p>
          尚需交付：
          {value.deliverable === "research"
            ? "继续原研究请求"
            : value.deliverable === "preparation_overview"
              ? "资料概览"
              : "读取本次结果并解释"}
        </p>
      )}
      {value.result && (
        <p className="delegation-product">
          已保留：本次分析结果。解释与交付状态见下方。
        </p>
      )}
      {!value.result &&
        value.preparation_job_id && (
          <p className="delegation-product">已关联：原资料准备。</p>
        )}
      {value.feedback && (
        <p className="delegation-feedback">{value.feedback}</p>
      )}
      {!!value.initial_materials.length && (
        <p>初始研究材料：{value.initial_materials.map((item) => item.name).join("、")}</p>
      )}
      {value.task_id && (
        <button type="button" onClick={() => openTask(value.task_id!)}>
          查看原工作与交付
        </button>
      )}
      {(unfinished(value) ||
        (value.deliverable === "research" &&
          ["failed", "interrupted"].includes(value.status))) && (
        <button
          type="button"
          disabled={!!busy}
          onClick={() => void command(value, "stop")}
        >
          停止此委托
        </button>
      )}
      {unfinished(value) && clarification(value) ? (
        <button
          type="button"
          onClick={() => openTask(clarification(value)!.id)}
        >
          补充原委托
        </button>
      ) : (
        canResume(value) && (
          <button
            type="button"
            disabled={!!busy}
            onClick={() => void command(value, "resume")}
          >
            {value.deliverable === "research"
              ? "继续研究"
              : "继续交付"}
          </button>
        )
      )}
    </div>
  );
  return (
    <div className="assistant-delegations" aria-label="研究委托">
      {values.filter((value) => !archived(value)).map(render)}
      {values.some(archived) && (
        <details>
          <summary>已结束的委托与交付</summary>
          {values.filter(archived).map(render)}
        </details>
      )}
      {error && <p role="alert">{error}</p>}

    </div>
  );
}
