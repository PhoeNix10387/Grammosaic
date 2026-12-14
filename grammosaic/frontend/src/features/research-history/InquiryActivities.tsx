import type { PathNode } from "../../shared/api/workspace";
import { Icon } from "../../shared/Icon";
import { writeResearchElementDrag } from "../../shared/ResearchElement";
import { activityJudgment, relationLabels, type Activity } from "./researchHistoryProjection";

type Props = {
  research: string;
  activities: Activity[];
  methods: Map<string, PathNode[]>;
  work: Map<string, PathNode[]>;
  titles?: Record<string, string> | null;
  selected?: string;
  select: (id: string) => void;
  read: (activity: string, record: string) => void;
  open: (node: PathNode) => void;
};

// Activity membership is a way to revisit a discussion. It is not an assertion
// that an activity, its parent or its products constitute a question's evidence.
export function InquiryActivities({
  research,
  activities,
  methods,
  work,
  titles,
  selected,
  select,
  read,
  open,
}: Props) {
  const byId = new Map(activities.map((a) => [a.id, a]));
  return (
    <section aria-label="按研究活动查阅" className="graph-activities">
      <h3>研究活动</h3>
      <div>
        {activities.map((activity) => {
          const id = activity.id;
          const entries = [...(methods.get(id) ?? []), ...(work.get(id) ?? [])];
          const judgment = activityJudgment(activity, titles);
          const parent = activity.parent_id && byId.get(activity.parent_id);
          const change = activity.reviewed_change;
          return (
            <article key={id} data-finding={id}>
              {parent && (
                <button type="button" className="graph-parent" onClick={() => select(parent.id)}>
                  <Icon name="arrow-left" size={13} />
                  {parent.title}
                </button>
              )}
              <button
                type="button"
                aria-pressed={id === selected}
                draggable
                onDragStart={(event) =>
                  writeResearchElementDrag(event.dataTransfer, research, {
                    kind: "activity",
                    activity_id: id,
                    source: null,
                  })
                }
                onClick={() => select(id)}
              >
                <strong>{activity.title}</strong>
                <Icon name="chevron-right" size={15} />
              </button>
              {activity.question && activity.question.trim() !== activity.title.trim() && (
                <p>{activity.question}</p>
              )}
              {judgment && judgment !== activity.title && <p>{judgment}</p>}
              {change?.record_id && (
                <button type="button" onClick={() => read(id, change.record_id!)}>
                  查看修订依据
                </button>
              )}
              {activity.relations?.map((r) => (
                <button type="button" key={r.record_id + r.target_id} onClick={() => read(id, r.record_id)}>
                  {relationLabels[r.kind]}　{byId.get(r.target_id)?.title}
                </button>
              ))}
              {entries.length > 0 && (
                <details className="graph-activity-work">
                  <summary>{entries.length} 项分析与成果</summary>
                  {entries.map((node) =>
                    node.target ? (
                      <button
                        key={node.id}
                        type="button"
                        data-evidence={node.id}
                        onClick={() => open(node)}
                      >
                        {node.title}
                        <Icon name="arrow-right" size={14} />
                      </button>
                    ) : (
                      <p key={node.id}>
                        {node.title}　{node.status}
                      </p>
                    ),
                  )}
                </details>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}
