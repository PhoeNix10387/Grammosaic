import type { components } from "../../shared/api/generated";
import "./research-visuals.css";

/** Presentation of explicit roles; source IDs never determine scientific type. */
export function VariableRoleCards({
  variables,
  response,
  names = {},
  codes = [],
  openDefinition,
}: {
  variables: string[];
  response: string;
  names?: Record<string, string>;
  codes?: components["schemas"]["CodeOption"][];
  openDefinition?: (variable: string) => void;
}) {
  return (
    <div className="variable-role-cards" aria-label="变量角色">
      {variables.map((variable) => {
        const definitions = codes.filter(
          (code) => code.variable_id === variable,
        );
        return (
          <article className="research-visual-card" key={variable}>
            <span className="research-role">
              {variable === response ? "Y · 待解释变量" : "候选变量"}
            </span>
            <h3>{names[variable] ?? variable}</h3>
            {openDefinition ? (
              <button onClick={() => openDefinition(variable)}>查看定义</button>
            ) : (
              <details>
                <summary>定义与类别</summary>
                {definitions.length ? (
                  definitions.map((code) => (
                    <div key={code.code_id}>
                      <strong>{code.label ?? "源标签未提供"}</strong>
                      <p>{code.definition ?? "源定义未提供"}</p>
                      <small>
                        原代码 {code.code_id} · {code.semantic}
                      </small>
                    </div>
                  ))
                ) : (
                  <p>类别定义未提供。</p>
                )}
              </details>
            )}
          </article>
        );
      })}
    </div>
  );
}
