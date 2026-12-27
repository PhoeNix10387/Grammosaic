import { useState } from "react";
import { operationId, request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import type { PathTarget } from "../../shared/api/workspace";
import type { Study } from "../../shared/study";
import { activeTask, type Task } from "./taskState";

type Delegation = components["schemas"]["ResearchDelegation"];
const unfinished = (value: Delegation) =>
  ["active", "waiting", "delivering", "needs_input", "blocked"].includes(value.status);
const archived = (value: Delegation) =>
  ["completed", "stopped"].includes(value.status);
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
  compact = false,
  tasks = [],
}: {
  study: Study;
  openTask: (id: string) => void;
  openProduct?: (target: PathTarget) => void;
  resume?: (id: string) => Promise<unknown> | void;
  compact?: boolean;
  tasks?: Task[];
}) {
  const [busy, setBusy] = useState<string>();
  const [error, setError] = useState("");
  const [expanded, setExpanded] = useState(false);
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
    !hasActiveTask(value) &&
    ["active", "blocked", "failed", "interrupted", "needs_input", "stopped"].includes(value.status);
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
  const render = (value: Delegation) => (
    <div key={value.id} className="delegation-item">
      <header className="delegation-heading">
        <strong>{value.request}</strong>
        <span>
          {value.status === "active" && hasActiveTask(value)
            ? clarification(value)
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
                  : target.kind === "analysis"
                    ? study.server.analyses?.find((item) => item.id === target.id)
                        ?.title
                    : "试验";
              return label ?? "原研究对象";
            })
            .join("、")}
        </p>
      )}

      {materialStatus(value)}
      {value.feedback && value.status !== "completed" && !hasActiveTask(value) && (
        <p className="delegation-feedback">{value.feedback}</p>
      )}
      {value.delivered_reply ? (
        <button type="button" onClick={() => openTask(value.delivered_reply!.task_id)}>
          阅读委托答复
        </button>
      ) : value.task_id && (
        <button type="button" onClick={() => openTask(value.task_id!)}>
          查看原工作与交付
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
      {(unfinished(value) || ["failed", "interrupted"].includes(value.status)) && (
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
            继续研究
          </button>
        )
      )}
    </div>
  );
  if (compact) return (
    <details className="assistant-delegations" onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary>委托与交付</summary>
      {expanded && [...values].reverse().map(render)}
      {error && <p role="alert">{error}</p>}
    </details>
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
