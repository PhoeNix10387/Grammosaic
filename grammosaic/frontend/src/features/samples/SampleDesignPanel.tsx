import { useState } from "react";
import { request } from "../../shared/api/client";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";

interface Support {
  sample_ref: string;
  languages: number;
  societies: number;
  members: number;
  unit: "original_language" | "original_society" | "language_society_pair";
  weighting: "members" | "equal_language";
}
interface Design {
  joint: Support;
  target_population?: string;
  uses: (Support & {
    label: string;
    relative_to_joint:
      | { comparison: "different_unit_or_anchor" | "ambiguous_projection" }
      | {
          comparison: "same_unit";
          retained: number;
          retained_reweighted: number;
          only_in_use: number;
          only_in_joint: number;
        };
  })[];
}

function units(s: Support) {
  if (s.unit === "language_society_pair")
    return `${s.languages} 种语言，${s.members} 对`;
  return s.unit === "original_language"
    ? `${s.members} 种语言`
    : `${s.members} 个社会`;
}

export function SampleDesignPanel({
  research,
  sampleRef,
  designs,
  initial,
  onOpen,
}: {
  research: string;
  sampleRef: string;
  designs: string[];
  initial?: string;
  onOpen: (scope: Support) => void;
}) {
  const [chosen, setChosen] = useState<string>();
  const selected = chosen || initial || designs[0];
  const read = useObjectRead(research + selected, (signal) =>
    request<Design>(`/researches/${research}/samples/form`, {
      method: "POST",
      signal,
      body: JSON.stringify({ mode: "read", design_ref: selected }),
    }),
  );
  const data = read.value;
  return (
    <section className="sample-design" aria-label="共同样本对照">
      <header>
        <strong>各项分析能用哪些资料</strong>
        {designs.length > 1 && (
          <label>
            已冻结的对照
            <select
              value={selected}
              onChange={(e) => setChosen(e.target.value)}
            >
              {designs.map((ref, i) => (
                <option key={ref} value={ref}>
                  第 {i + 1} 组
                </option>
              ))}
            </select>
          </label>
        )}
      </header>
      <ReadFeedback label="共同样本对照" {...read} />
      {data && data.joint.sample_ref !== sampleRef && (
        <p>这份方案使用了另一组样本。</p>
      )}
      {data && data.joint.sample_ref === sampleRef && (
        <>
          {data.target_population && (
            <details>
              <summary>研究范围</summary>
              <p>{data.target_population}</p>
            </details>
          )}
          <p>
            所有方案共同可用 <b>{units(data.joint)}</b>。
            {data.joint.unit === "language_society_pair" &&
              (data.joint.weighting === "equal_language"
                ? "按语言条目等权，同一条目下的配对平分一份权重。"
                : "每对各计一次。")}
          </p>
          <table>
            <thead>
              <tr>
                <th>分析</th>
                <th>单独使用</th>
                <th>转到共同样本后</th>
              </tr>
            </thead>
            <tbody>
              {data.uses.map((use) => {
                const r = use.relative_to_joint;
                return (
                  <tr key={use.label}>
                    <th scope="row">{use.label}</th>
                    <td>
                      {use.sample_ref === sampleRef ? (
                        units(use)
                      ) : (
                        <button
                          type="button"
                          className="text-button"
                          onClick={() => onOpen(use)}
                          aria-label={`查看${use.label}单独可用的样本`}
                        >
                          {units(use)} ↗
                        </button>
                      )}
                    </td>
                    <td>
                      {r.comparison === "same_unit" ? (
                        <>
                          {r.only_in_use || r.only_in_joint
                            ? `保留 ${r.retained}${r.only_in_use ? `，退出 ${r.only_in_use}` : ""}`
                            : "成员相同"}
                          {!!r.only_in_joint && `，新增 ${r.only_in_joint}`}
                          {!!r.retained_reweighted && (
                            <small>
                              保留的配对中有 {r.retained_reweighted} 对权重改变
                            </small>
                          )}
                        </>
                      ) : (
                        r.comparison === "ambiguous_projection"
                          ? "同一原始对象无法唯一对应，未计算保留数"
                          : "计数单位或配对依据不同，不能直接相减"
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
