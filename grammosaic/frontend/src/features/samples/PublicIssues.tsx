import type { components } from "../../shared/api/generated";
type Schema = components["schemas"];
export function PublicIssues({ issues }: { issues?: Schema["PublicIssue"][] }) {
  if (!issues?.length) return null;
  return (
    <ul className="frozen-public-issues">
      {issues.map((issue, i) => (
        <li key={i}>
          <strong>{issue.message}</strong> · {issue.code}
          <p>
            {issue.stage} · {issue.category} · {issue.unit} · {issue.reference}
            {issue.affected_count != null && ` · ${issue.affected_count}`}
          </p>
          <p>
            负责：{issue.responsibility}
            {issue.next_actions?.length
              ? ` · 下一步：${issue.next_actions.join("；")}`
              : ""}
          </p>
          {!!issue.locations?.length && (
            <details>
              <summary>原来源位置</summary>
              {issue.locations.map((location, j) => (
                <p key={j}>
                  {location.artifact} · {location.source_preparation_id} ·{" "}
                  {location.pointer}
                </p>
              ))}
            </details>
          )}
        </li>
      ))}
    </ul>
  );
}
