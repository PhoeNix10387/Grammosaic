import type { Task } from "./taskState";

/** A branch shares its source timeline up to the message that was edited. */
export function discussionBranch(tasks: Task[], branchId: string | null) {
  const segments: Task[][] = [];
  const eventCutoffs = new Map<string, number>();
  const visited = new Set<string>();
  let end = tasks.length;
  let cutoff = Infinity;
  for (;;) {
    const segment = tasks.slice(0, end).filter(task => (task.branch_id ?? null) === branchId);
    segments.push(segment);
    if (Number.isFinite(cutoff)) for (const task of segment) eventCutoffs.set(task.id, cutoff);
    if (!branchId || visited.has(branchId)) break;
    visited.add(branchId);
    const root = tasks.find(task => task.id === branchId);
    cutoff = Math.min(cutoff, root?.edit_of_event_id ?? Infinity);
    end = tasks.findIndex(task => task.id === root?.edit_of_task_id);
    if (end < 0) break;
    branchId = tasks[end].branch_id ?? null;
  }
  return { tasks: segments.reverse().flat(), eventCutoffs };
}

/** All replacements of the same user message, including edits of an edit. */
export function messageVersions(tasks: Task[]) {
  const byId = new Map(tasks.map(task => [task.id, task]));
  const groups = new Map<string, Task[]>();
  const firstVersion = new Map<string, string>();
  const key = (id: string, generation: number) => JSON.stringify([id, generation]);
  for (const task of tasks) {
    const source = task.edit_of_task_id && byId.get(task.edit_of_task_id);
    if (!source) continue;
    const sourceKey = key(source.id, task.edit_of_generation ?? 1);
    const first = firstVersion.get(sourceKey) ?? sourceKey;
    firstVersion.set(key(task.id, 1), first);
    const group = groups.get(first) ?? [source];
    group.push(task);
    groups.set(first, group);
  }
  return (taskId: string, generation: number) => {
    const message = key(taskId, generation);
    return groups.get(firstVersion.get(message) ?? message) ?? [];
  };
}

/** Earlier generations of a partially replaced round can span nested edits. */
export function editedMessagePrefixes(task: Task, tasks: Task[]) {
  const prefixes: { task: Task; beforeEvent: number }[] = [];
  const seen = new Set<string>();
  let edit: Task | undefined = task;
  while (edit?.edit_of_task_id && !seen.has(edit.id)) {
    seen.add(edit.id);
    const source: Task | undefined = tasks.find(candidate => candidate.id === edit?.edit_of_task_id);
    if (!source) break;
    if ((edit.edit_of_generation ?? 1) > 1 && edit.edit_of_event_id)
      prefixes.unshift({ task: source, beforeEvent: edit.edit_of_event_id });
    edit = source;
  }
  return prefixes;
}
