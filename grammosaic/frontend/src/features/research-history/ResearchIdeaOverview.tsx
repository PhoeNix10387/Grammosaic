import type { WheelEvent } from "react";
import { activityGroups, activityJudgment, relationLabels, type Activity } from "./researchHistoryProjection";

export function ideaGroups(activities: Activity[], methods: ReadonlyMap<string, unknown>, ungrouped: string, findings?: Record<string, string> | null) {
  const scientific = activities.filter(a => a.id !== ungrouped);
  const ids = new Set(scientific.map(a => a.id));
  const compared = new Set<string>();
  const following = new Map<string, Set<string>>();
  const children = new Map<string, number>();
  for (const a of scientific) {
    if (a.parent_id) children.set(a.parent_id, (children.get(a.parent_id) ?? 0) + 1);
    for (const relation of a.relations ?? []) {
      if (!ids.has(relation.target_id)) continue;
      if (relation.kind === "contrast") {
        compared.add(a.id);
        compared.add(relation.target_id);
      } else {
        const next = following.get(relation.target_id) ?? new Set<string>();
        following.set(relation.target_id, next.add(a.id));
      }
    }
  }
  return activityGroups(scientific).map(({ root, members }) => {
    const joins = new Set(members.filter(({activity}) => new Set((activity.relations ?? [])
      .filter(r => r.kind !== "contrast" && ids.has(r.target_id)).map(r => r.target_id)).size > 1)
      .map(({activity}) => activity.id));
    const branches = members.map(m => m.activity).filter(a => a.id !== root.id && !joins.has(a.id) && (
      activityJudgment(a, findings) || methods.has(a.id) || compared.has(a.id) || (following.get(a.id)?.size ?? 0) > 1 ||
      (children.get(a.id) ?? 0) > 1 || (!following.has(a.id) && !children.has(a.id))
    ));
    const kept = new Set([root.id, ...branches.map(a => a.id), ...joins]);
    const ancestors: string[] = [];
    const parentOf = new Map<string,string>();
    for (const {activity, depth} of members) {
      ancestors.length = depth;
      const parent = [...ancestors].reverse().find(id => kept.has(id));
      if (parent) parentOf.set(activity.id, parent);
      ancestors.push(activity.id);
    }
    return {root, branches, parentOf, joins: members.map(m => m.activity).filter(a => a.id !== root.id && joins.has(a.id))};
  });
}

export function ResearchIdeaOverview({ groups, findings, onZoom, onReason, arrivalIds }: {
  groups: ReturnType<typeof ideaGroups>;
  findings?: Record<string, string> | null;
  arrivalIds: ReadonlySet<string>;
  onZoom: (id: string) => void;
  onReason: (id: string, record: string) => void;
}) {
  const visible = new Map(groups.flatMap(g => [g.root, ...g.branches, ...g.joins]).map(a => [a.id, a]));
  function wheel(e: WheelEvent<HTMLDivElement>) {
    if (e.deltaY >= 0 || e.deltaMode === 0 && Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
    const el = e.currentTarget;
    if (el.scrollHeight > el.clientHeight && !e.ctrlKey) return;
    const target = e.target instanceof Element ? e.target.closest<HTMLElement>("[data-idea]") : null;
    onZoom(target?.dataset.idea ?? groups[0].root.id);
  }
  function links(a: Activity, skip: Set<string>) {
    return (a.relations ?? []).filter(r => visible.has(r.target_id) && !skip.has(r.target_id)).map((r,i) =>
      <button className="idea-relation" key={i} onClick={() => onReason(a.id, r.record_id)}>
        {relationLabels[r.kind]} · {visible.get(r.target_id)?.title}
      </button>);
  }
  function button(a: Activity, type: "question" | "branch" | "judgment") {
    const finding = activityJudgment(a, findings);
    return <button type="button" className={'idea-node idea-'+type+(arrivalIds.has(a.id) ? ' idea-arrival' : '')}
      data-idea={a.id} onClick={() => onZoom(a.id)} aria-label={'展开'+a.title}>
      <span className="idea-label">{type === "question" ? "研究问题" : type === "judgment" ? finding ? "综合判断" : "汇合问题" : "研究分支"}</span>
      <strong>{type === "judgment" && finding ? finding : a.title}</strong>
      {type === "question" && a.question && a.question !== a.title && a.question !== finding && <span className="idea-question-text">{a.question}</span>}
      {type !== "judgment" && finding && finding !== a.title.trim() && <span className="idea-note">{finding}</span>}
    </button>;
  }
  return <div className="history-idea-overview" aria-label="研究思路全图" role="region" onWheel={wheel}>
    {groups.map(({root, branches, joins, parentOf}) => {
      const pair = branches.length === 2 ? branches.flatMap(a => (a.relations ?? []).filter(r =>
        r.kind === "contrast" && branches.some(b => b.id === r.target_id)).map(r => ({a,r})))[0] : undefined;
      const joined = joins.length === 1 && branches.length > 0 && branches.every(a =>
        (joins[0].relations ?? []).some(r => r.kind === "progression" && r.target_id === a.id));
      const pairedIds = new Set(pair ? [pair.r.target_id] : []);
      const joinIds = new Set(joined ? branches.map(a => a.id) : []);
      const siblings = branches.every(a => a.parent_id === root.id);
      const bracket = branches.length === 2 && siblings;
      const fan = branches.length > 2 && siblings;
      return <section className="idea-group" key={root.id}>
        {button(root, "question")}
        {!!branches.length && <div role="group" aria-label="研究分支" className={'idea-branches'+(bracket?' has-bracket':'')+(fan?' has-fan':'')+(joined && branches.length === 2?' has-join':'')}>
          {branches.map(a => <div className="idea-branch-wrap" key={a.id}>
            {parentOf.get(a.id) && parentOf.get(a.id) !== root.id && <span className="idea-parent">{visible.get(parentOf.get(a.id)!)?.title}</span>}
            {button(a,"branch")}{links(a,pair?.a.id === a.id ? pairedIds : new Set())}
          </div>)}
          {pair && <button type="button" className="idea-contrast" title="读取对照理由"
            onClick={() => onReason(pair.a.id,pair.r.record_id)}>对照</button>}
        </div>}
        {joins.map(a => <div className="idea-merge" key={a.id}>
          {button(a,"judgment")}{links(a,branches.length === 2 ? joinIds : new Set())}
        </div>)}
      </section>;
    })}
  </div>;
}
