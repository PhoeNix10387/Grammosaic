import { taskProgress, useGroupProgress } from "../analysis/groupProgress";
import type { PathTarget } from "../../shared/api/workspace";
import { Icon } from "../../shared/Icon";
import { candidateGroupsForTask, comparisonDeliveryLabel, type Task } from "./taskState";

export function AssistantPageLinks({
  task,
  onOpenCandidates,
  onOpenCoverage,
  onOpenDelivery,
  historical = false,
  readingHistory = false,
}: {
  task: Task;
  onOpenCandidates?: (task: Task) => void;
  onOpenCoverage?: (taskId: string) => void;
  onOpenDelivery?: (target: PathTarget) => void;
  historical?: boolean;
  readingHistory?: boolean;
}) {
  const progress = taskProgress(useGroupProgress(), task);
  const openCandidates = candidateGroupsForTask(task).length > 0 && onOpenCandidates;
  const openCoverage = task.result?.sample_coverage && onOpenCoverage;
  const group = task.products?.find(item => item.target.kind === "comparison_group");
  const memberIds = new Set(group?.comparison_progress?.result_ids);
  const products = onOpenDelivery ? (task.products ?? []).filter(({ target }) =>
    !(target.kind === "job" && target.result_id && memberIds.has(target.result_id)) &&
    (target.kind !== "code" || target.artifact_name || task.status === "succeeded"),
  ) : [];
  const onlyResult = progress?.results.length === 1 ? progress.results[0] : undefined;
  const offerResult = onlyResult && !group && onOpenDelivery && !products.some(({target}) =>
    target.id === onlyResult.id || target.result_id === onlyResult.result_handle);
  if (!openCandidates && !openCoverage && !products.length && !progress) return null;
  const runLabel = historical ? "查看本轮计算结果" : "查看最近一次计算结果";
  return (
    <nav className="assistant-page-links" aria-label={historical ? "此前讨论页面" : "当前讨论页面"}>
      {(readingHistory || group || progress) && (
        <small className="assistant-product-status">
          {readingHistory && <strong>本轮成果</strong>}
          {group ? comparisonDeliveryLabel(task) : progress && `当前进展 · ${progress.label}`}
        </small>
      )}
      <ul aria-label="本轮成果">
        {offerResult && (
          <PageLink icon="chart" label="查看已完成的结果" open={() =>
            onOpenDelivery({kind: "job", id: onlyResult.id, result_id: onlyResult.result_handle})} />
        )}
        {openCandidates && (
          <PageLink icon="search" label="查看候选测量" open={() => openCandidates(task)} />
        )}
        {openCoverage && (
          <PageLink icon="chart" label="查看共同样本图" open={() => openCoverage(task.id)} />
        )}
        {products.map(({ label, target }) => (
          <PageLink
            key={JSON.stringify(target)}
            icon={target.kind === "report" ? "book" : "chart"}
            label={target.kind === "code" && !target.artifact_name ? runLabel : label}
            open={() => onOpenDelivery?.(target)}
          />
        ))}
      </ul>
    </nav>
  );
}

function PageLink({
  icon,
  label,
  open,
}: {
  icon: "search" | "chart" | "book";
  label: string;
  open: () => void;
}) {
  return (
    <li>
      <button type="button" onClick={open}>
        <Icon name={icon} size={15} />
        <span>{label}</span>
        <Icon name="chevron-right" size={14} />
      </button>
    </li>
  );
}
