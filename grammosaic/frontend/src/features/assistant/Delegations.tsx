import { useState } from "react";
import { operationId, request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import type { PathTarget } from "../../shared/api/workspace";
import type { Study } from "../../shared/study";
import { activeTask, type Task } from "./taskState";

type Delegation = components["schemas"]["ResearchDelegation"];
const unfinished = (value: Delegation) =>
  ["active", "waiting", "delivering", "needs_input", "blocked"].includes(value.status);
const labels: Record<Delegation["status"], string> = {
  active: "研究未完成",
  waiting: "等待后台工作",
  delivering: "正在交付",
  needs_input: "等待补充",
  blocked: "工作受阻",
  completed: "已交付",
  failed: "未完成",
  stopped: "已停止",
  interrupted: "已中断",
};
const productNames = { table: "表格", figure: "图", report: "研究报告" };
export function Delegations({
  study,
  openTask,
  openProduct,
  resume,
  panel,
  tasks = [],
}: {
  study: Study;
  openTask: (id: string) => void;
  openProduct?: (target: PathTarget) => void;
  resume?: (id: string) => Promise<unknown> | void;
  /** Actions and feedback already shown above this list in work details. */
  panel?: {
    taskId?: string;
    stopDelegation?: string;
    resumeDelegation?: string;
    failedDelegation?: string;
  };
  tasks?: Task[];
}) {
  const [busy, setBusy] = useState<string>();
  const [error, setError] = useState("");
  const [expanded, setExpanded] = useState(false);
  const values = study.server.delegations ?? [];
  if (!values.length) return null;
  const command = async (value: Delegation, action: "stop" | "resume") => {
    setBusy(value.id);
    setError("");
    try {
      if (action === "resume" && resume) {
        await resume(value.id);
        return;
      }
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
  const materialStatus = (value: Delegation) => {
    const wanted = (value.shelf_delivery ?? []).filter((item) => !item.withdrawn);
    if (!unfinished(value) || !wanted.length) return null;
    const pending = wanted.filter((item) => study.server.pending_shelf_item_ids?.includes(item.id));
    return <p>已备妥 {wanted.length - pending.length}/{wanted.length} 项可复用材料
      {pending.length > 0 && `，${pending.map((item) => item.label).join("、")}待补充或更新`}
    </p>;
  };
  const render = (value: Delegation) => {
    const linked = tasks.filter(task => task.id === value.task_id || task.delegation_id === value.id);
    const active = linked.some(activeTask);
    const clarification = linked.find(task => task.status === "waiting_for_input");
    const destination = value.delivered_reply?.task_id ?? value.task_id;
    const canResume = !active && panel?.resumeDelegation !== value.id &&
      ["active", "blocked", "failed", "interrupted", "needs_input", "stopped"].includes(value.status);
    return (
      <div key={value.id} className="delegation-item">
        <header className="delegation-heading">
          <strong>{value.request}</strong>
          <span>
            {value.status === "active" && active
              ? clarification
                ? "等待补充"
                : "正在研究"
              : labels[value.status]}
          </span>
        </header>
        {value.change_source && <p>最新要求「{value.change_source.excerpt}」</p>}
        {!!value.requested_outputs?.length && value.status !== "completed" && (
          <p>约定交付{value.requested_outputs.map(kind => productNames[kind]).join("、")}和答复</p>
        )}
        {!!value.targets?.length && (
          <p className="delegation-targets">
            涉及：
            {value.targets
              .map((target) => {
                const label =
                  target.kind === "material"
                    ? study.server.materials.find((item) => item.id === target.id)
                        ?.name
                    : study.server.analyses?.find((item) => item.id === target.id)
                        ?.title;
                return label ?? "原研究对象";
              })
              .join("、")}
          </p>
        )}

        {materialStatus(value)}
        {value.feedback && value.status !== "completed" && !active && panel?.failedDelegation !== value.id && (
          <p className="delegation-feedback">{value.feedback}</p>
        )}
        {destination && destination !== panel?.taskId &&
          !(unfinished(value) && destination === clarification?.id) && (
          <button type="button" onClick={() => openTask(destination)}>
            {value.delivered_reply ? "阅读委托答复" : "查看原工作与交付"}
          </button>
        )}
        {openProduct && value.delivered_artifacts?.map(({ target, label, artifact_category }, index, all) => {
          const kind = artifact_category === "table" ? "原表" : "原图";
          return (
            <button type="button" key={index} title={label} onClick={() => openProduct(target)}>
              打开{kind}{all.length > 1 ? `　${label}` : ""}
            </button>
          );
        })}
        {panel?.stopDelegation !== value.id && (unfinished(value) || ["failed", "interrupted"].includes(value.status)) && (
          <button
            type="button"
            disabled={!!busy}
            onClick={() => void command(value, "stop")}
          >
            停止此委托
          </button>
        )}
        {unfinished(value) && clarification && clarification.id !== panel?.taskId && (
          <button
            type="button"
            onClick={() => openTask(clarification.id)}
          >
            补充原委托
          </button>
        )}
        {canResume && (
          <button
            type="button"
            disabled={!!busy}
            onClick={() => void command(value, "resume")}
          >
            继续研究
          </button>
        )}
      </div>
    );
  };
  return (
    <details className="assistant-delegations" onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary>委托与交付</summary>
      {expanded && [...values].reverse().map(render)}
      {error && <p role="alert">{error}</p>}
    </details>
  );
}
