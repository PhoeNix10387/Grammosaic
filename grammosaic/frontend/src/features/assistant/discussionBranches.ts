import type { Task } from "./taskState";

/** A branch shares its source timeline up to the message that was edited. */
export function discussionBranch(tasks: Task[], branchId: string | null) {
  const segments: Task[][] = [];
  const eventCutoffs = new Map<string, number>();
  const visited = new Set<string>();
  let cutoff = Infinity;
  let editedSource: Task | undefined;
  let sourceIndex = tasks.length;
  for (;;) {
    const segment = tasks.filter((task, index) => {
      if ((task.branch_id ?? null) !== branchId) return false;
      if (!editedSource) return true;
      if (task.first_message_event_id !== undefined && Number.isFinite(cutoff))
        return task.first_message_event_id !== null && task.first_message_event_id < cutoff;
      // Older summary responses may lack the first event. Use known task order for those.
      return index < sourceIndex ||
        (task.id === editedSource?.edit_of_task_id && (editedSource.edit_of_generation ?? 1) > 1);
    });
    segments.push(segment);
    if (Number.isFinite(cutoff)) for (const task of segment) eventCutoffs.set(task.id, cutoff);
    if (!branchId || visited.has(branchId)) break;
    visited.add(branchId);
    editedSource = tasks.find(task => task.id === branchId);
    sourceIndex = tasks.findIndex(task => task.id === editedSource?.edit_of_task_id);
    if (sourceIndex < 0) break;
    cutoff = Math.min(cutoff, editedSource?.edit_of_event_id ?? Infinity);
    branchId = tasks[sourceIndex].branch_id ?? null;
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

/** The edited clarification and its shared earlier rounds stay open together. */
export function editedPrefixIds(task: Task | undefined, tasks: Task[]) {
  const prefixes = new Set<string>();
  const seen = new Set<string>();
  let edit: Task | undefined = task;
  while (edit?.edit_of_task_id && !seen.has(edit.id)) {
    seen.add(edit.id);
    const source: Task | undefined = tasks.find(candidate => candidate.id === edit?.edit_of_task_id);
    if (!source) break;
    if ((edit.edit_of_generation ?? 1) > 1) prefixes.add(source.id);
    edit = source;
  }
  return prefixes;
}
