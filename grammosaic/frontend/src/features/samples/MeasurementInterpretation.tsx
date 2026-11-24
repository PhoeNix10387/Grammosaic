import { useState } from "react";
import type { components } from "../../shared/api/generated";
import { request } from "../../shared/api/client";

type S = components["schemas"];
type Reading = S["MeasurementReading"];
export const interpretationMeaningLabels = {
  substantive: "实质测量值",
  source_missing: "来源缺失",
  unknown: "未知",
  not_applicable: "不适用",
  uncertain: "不确定",
  mixed: "混合含义",
  uninterpreted: "尚未解释",
} as const;

export function MeasurementInterpretation({
  research,
  material,
  onSaved,
}: {
  research: string;
  material: string;
  onSaved: () => void;
}) {
  const [reading, setReading] = useState<Reading>();
  const [rules, setRules] = useState<S["CategoryInterpretation-Input"][]>([]);
  const [statement, setStatement] = useState("");
  const [basis, setBasis] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const path = `/researches/${encodeURIComponent(research)}/materials/${encodeURIComponent(material)}/interpretation`;
  const load = async () => {
    setBusy(true);
    setError("");
    try {
      const value = await request<Reading>(path);
      setReading(value);
      setRules([
        ...new Map(
          value.interpretations
            .flatMap((item) => item.category_rules ?? [])
            .map((rule) => [JSON.stringify(rule.code), rule]),
        ).values(),
      ]);
      setStatement(
        value.interpretations.map((item) => item.statement).join("\n"),
      );
      setBasis(value.interpretations.map((item) => item.basis).join("\n"));
    } catch (reason) {
      setError(String(reason));
    } finally {
      setBusy(false);
    }
  };
  const save = async () => {
    if (!reading) return;
    setBusy(true);
    setError("");
    try {
      setReading(
        await request<Reading>(path, {
          method: "PUT",
          body: JSON.stringify({
            measurement: reading.measurement_ref,
            expected_interpretations: reading.interpretation_refs,
            statement,
            basis,
            category_rules: rules,
          }),
        }),
      );
      onSaved();
    } catch (reason) {
      setError(String(reason));
    } finally {
      setBusy(false);
    }
  };
  return (
    <details
      onToggle={(event) => {
        if (event.currentTarget.open && !reading && !busy) void load();
      }}
    >
      <summary>本研究的测量解释</summary>
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">正在读取或保存解释…</p>}
      {reading && (
        <>
          <p>
            {reading.adopted
              ? "材料已保存实际采用的解释。修改说明不会重算已有结果。"
              : "当前读取共享解释。保存后仅作用于本研究。"}
          </p>
          <p>{reading.measurement.definition ?? "来源未提供定义正文"}</p>
          <label>
            解释说明
            <textarea
              value={statement}
              onChange={(event) => setStatement(event.target.value)}
            />
          </label>
          <label>
            判断依据
            <textarea
              value={basis}
              onChange={(event) => setBasis(event.target.value)}
            />
          </label>
          {rules.map((rule, index) => (
            <label key={index}>
              {reading.measurement.value_domain.categories?.find(
                (category) =>
                  JSON.stringify(category.code) === JSON.stringify(rule.code),
              )?.label ?? JSON.stringify(rule.code)}
              <select
                aria-label={`编码 ${JSON.stringify(rule.code)} 的含义`}
                value={rule.semantic}
                onChange={(event) =>
                  setRules(
                    rules.map((item, i) =>
                      i === index
                        ? {
                            ...item,
                            semantic: event.target
                              .value as typeof rule.semantic,
                            support: "project_interpreted",
                          }
                        : item,
                    ),
                  )
                }
              >
                {Object.entries(interpretationMeaningLabels).map(
                  ([meaning, label]) => (
                    <option key={meaning} value={meaning}>
                      {label}
                    </option>
                  ),
                )}
              </select>
              <input
                aria-label={`编码 ${JSON.stringify(rule.code)} 的依据`}
                value={rule.basis}
                onChange={(event) =>
                  setRules(
                    rules.map((item, i) =>
                      i === index
                        ? {
                            ...item,
                            basis: event.target.value,
                            support: "project_interpreted",
                          }
                        : item,
                    ),
                  )
                }
              />
            </label>
          ))}
          <button
            type="button"
            disabled={busy || !statement.trim() || !basis.trim()}
            onClick={() => void save()}
          >
            保存本研究解释
          </button>
        </>
      )}
    </details>
  );
}
