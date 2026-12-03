import { createContext, useContext } from "react";
import type { components } from "../../shared/api/generated";
import type { RelationshipJob, RelationshipPlan } from "../../shared/api/relationships";
import type { Task } from "../assistant/taskState";

type Preparation = components["schemas"]["PreparationOut"];
type Target = { kind: string; id: string };
export type GroupProgress = { label: string; results: RelationshipJob[] };
type ProgressIndex = Map<string, GroupProgress>;

export const GroupProgressContext = createContext<ProgressIndex>(new Map());
export const useGroupProgress = () => useContext(GroupProgressContext);

export function progressFor(index: ProgressIndex, targets: (Target | undefined)[]) {
  const matches = new Set(targets.flatMap(target => {
    const group = target && index.get(target.kind + ":" + target.id);
    return group ? [group] : [];
  }));
  return matches.size === 1 ? [...matches][0] : undefined;
}

export function taskProgress(index: ProgressIndex, task?: Task) {
  return task && progressFor(index, [{kind: "task", id: task.id}, ...(task.products ?? []).map(item => item.target)]);
}

function latestJob(items: RelationshipJob[]) {
  return items.reduce<RelationshipJob | undefined>((latest, job) =>
    !latest || job.created_at > latest.created_at ? job : latest, undefined);
}

/** Membership comes from the original request, including branches which failed preparation. */
export function groupProgress(research: string, tasks: Task[], preparations: Preparation[], plans: RelationshipPlan[], jobs: RelationshipJob[]) {
  const index: ProgressIndex = new Map();
  const byId = new Map(preparations.filter(p => p.research_id === research).map(p => [p.id, p]));
  for (const task of tasks) {
    const members = task.preparation_members ?? [];
    if (task.research_id !== research || members.length < 2) continue;
    const targets: Target[] = [{kind: "task", id: task.id}];
    const counts = new Map<string, number>();
    const results: RelationshipJob[] = [];
    for (const member of members) {
      const prep = member.preparation_job_id && byId.get(member.preparation_job_id);
      let state = "未完成";
      if (member.status === "ready" && (!prep || prep.generation !== member.generation)) {
        state = "待核对";
      } else if (member.status === "ready" && prep) {
        targets.push({kind: "preparation", id: prep.id});
        const related = plans.filter(plan => plan.research_id === research &&
          plan.preparation.preparation_job_id === prep.id && plan.preparation.preparation_id === prep.preparation_id);
        const memberJobs = jobs.filter(job => job.research_id === research && related.some(plan =>
          plan.id === job.plan_id && plan.revision === job.revision));
        for (const plan of related) targets.push({kind: "plan", id: plan.id});
        for (const job of memberJobs) targets.push({kind: "job", id: job.id});
        const completed = memberJobs.filter(job => job.kind === "run" && job.input_id && job.content_result_id && job.result_handle);
        for (const job of completed) targets.push({kind: "result", id: job.result_handle!});
        const readable = latestJob(completed);
        const lastJob = latestJob(memberJobs);
        if (readable) {
          results.push(readable);
          state = "已有结果";
        } else if (memberJobs.some(job => job.status === "queued" || job.status === "running")) {
          state = "处理中";
        } else if (prep.status === "ready" && !prep.analysis_error && !prep.analysis_stopped &&
          !["interrupted", "failed", "stopped"].includes(lastJob?.status ?? "")) {
          state = "可开始拟合";
        }
      }
      counts.set(state, (counts.get(state) ?? 0) + 1);
    }
    const parts = ["已有结果", "处理中", "可开始拟合", "未完成", "待核对"]
      .filter(state => counts.has(state)).map(state => counts.get(state) + " 项" + state);
    const progress = {label: "这组 " + members.length + " 项分析：" + parts.join("，"), results};
    for (const target of targets) index.set(target.kind + ":" + target.id, progress);
  }
  return index;
}
