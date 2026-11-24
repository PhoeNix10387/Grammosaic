import { useEffect, useState } from "react";
import { relationshipApi } from "../../shared/api/relationships";
import { ResearchElement } from "../../shared/ResearchElement";
import type { components } from "../../shared/api/generated";
import type { AdditiveResultValue } from "../analysis/relationshipModel";
import { formatNumber } from "../../shared/formatNumber";
import { effectColor, plotColors } from "../../shared/scientificVisuals";
import "./family-comparisons.css";

type Options = Awaited<ReturnType<typeof relationshipApi.familyOptions>>;
type Reading = Awaited<ReturnType<typeof relationshipApi.familyComparison>>;
type Selection = components["schemas"]["FamilyComparisonRequest"];
type Posterior = NonNullable<
  NonNullable<AdditiveResultValue["family_heterogeneity"]>["intercept_sigma"]
>;
function interval(v: Posterior | null) {
  return v
    ? `${formatNumber(v.median)} [${formatNumber(v.q025)}, ${formatNumber(v.q975)}]`
    : "未启用";
}
/** Shared positions only; supplied intervals retain their original estimation semantics. */
function Intervals({
  rows,
  label,
}: {
  rows: { label: string; value: Posterior }[];
  label: string;
}) {
  const lo = Math.min(
    0,
    ...rows.flatMap((r) => [r.value.q025, r.value.median]),
  );
  const hi = Math.max(
    0,
    ...rows.flatMap((r) => [r.value.q975, r.value.median]),
  );
  const padding = (hi - lo || 1) * 0.12;
  const min = lo - padding,
    max = hi + padding;
  const x = (v: number) => 6 + ((v - min) / (max - min)) * 88;
  return (
    <figure className="family-intervals" role="img" aria-label={label}>
      {rows.map((row) => {
        const median = row.value.median;
        const fill = effectColor(median);
        const stroke = median === 0 ? plotColors.axis : fill;
        return (
          <div className="family-interval-row" key={row.label}>
            <span className="family-row-label" title={row.label}>
              {row.label}
            </span>
            <div className="family-row-estimate" title={interval(row.value)}>
              <svg
                viewBox="0 0 1000 30"
                preserveAspectRatio="none"
                aria-hidden="true"
              >
                <line
                  className="family-zero"
                  stroke={plotColors.axis}
                  x1={x(0) * 10}
                  x2={x(0) * 10}
                  y1="0"
                  y2="30"
                />
                <line
                  className="family-range"
                  stroke={stroke}
                  x1={x(row.value.q025) * 10}
                  x2={x(row.value.q975) * 10}
                  y1="15"
                  y2="15"
                  vectorEffect="non-scaling-stroke"
                />
              </svg>
              <span
                className="family-point"
                style={{
                  left: `${x(median)}%`,
                  background: fill,
                  borderColor: stroke,
                }}
              />
              <span className="family-number">{interval(row.value)}</span>
            </div>
          </div>
        );
      })}
      <div className="family-axis">
        {[min, 0, max].map((v, i) => (
          <span key={i} style={{ left: `${x(v)}%` }}>
            {formatNumber(v)}
          </span>
        ))}
      </div>
      <figcaption>log odds · 中位数与 95% 等尾区间；0 对应 OR＝1。</figcaption>
    </figure>
  );
}
export function FamilyComparisons({
  value,
  research,
  resultHandle,
  initialSelection,
  onSelectionChange,
}: {
  value: AdditiveResultValue;
  research: string;
  resultHandle: string;
  initialSelection?: Selection;
  onSelectionChange?: (selection: Selection | undefined) => void;
}) {
  const result = value.family_heterogeneity;
  const [selection, setSelection] = useState<Partial<Selection>>(
    initialSelection ?? {},
  );
  useEffect(() => {
    if (initialSelection) setSelection(initialSelection);
  }, [initialSelection]);
  const [options, setOptions] = useState<{ key: string; value: Options }>();
  const [readings, setReadings] = useState<{
    key: string;
    singles: Reading[];
    pair?: Reading;
  }>();
  const [error, setError] = useState<{ key: string; message: string }>();
  const codes = result?.codes ?? [];
  const contrasts =
    result?.kind === "continuous"
      ? ["increment"]
      : codes.flatMap((a) =>
          codes.filter((b) => b !== a).map((b) => `${a}→${b}`),
        );
  const contrast = selection.contrast_id ?? contrasts[0] ?? "";
  const validContrast = contrasts.includes(contrast);
  const optionsKey = JSON.stringify([
    research,
    resultHandle,
    value.input.input_id,
    value.result_id,
    contrast,
  ]);
  const currentOptions =
    options?.key === optionsKey ? options.value : undefined;
  const support = currentOptions?.support ?? result?.support ?? [];
  const family = support.some((r) => r.family_root === selection.family_root)
    ? (selection.family_root ?? "")
    : "";
  const eligible = currentOptions?.eligible_family_roots ?? [];
  const canPair =
    currentOptions?.pair_comparison_status === "available" &&
    eligible.includes(family);
  const other =
    canPair &&
    eligible.includes(selection.comparison_family_root ?? "") &&
    selection.comparison_family_root !== family
      ? selection.comparison_family_root
      : undefined;
  const invalidFamily = Boolean(selection.family_root && !family);
  const invalidPair = Boolean(
    currentOptions && selection.comparison_family_root && !other,
  );
  const unavailable = !validContrast
    ? "原讨论的 X 对比在此结果中不可用，请明确选择其他对比。"
    : invalidFamily
      ? "原讨论的语系在此结果中不可用，请明确选择其他语系。"
      : invalidPair
        ? "原讨论的两个语系不符合此 X 对比的组间比较资格，未替换为单语系读数。请选择其他语系或明确选择只读单语系。"
        : undefined;
  const readKey = JSON.stringify([
    optionsKey,
    family,
    selection.comparison_family_root,
  ]);
  const current =
    !unavailable && readings?.key === readKey ? readings : undefined;
  const failure =
    error && [optionsKey, readKey].includes(error.key)
      ? error.message
      : undefined;
  const update = (next: Partial<Selection>) => {
    setSelection(next);
    onSelectionChange?.(
      next.family_root && next.contrast_id ? (next as Selection) : undefined,
    );
  };
  useEffect(() => {
    if (!result?.coefficient_sigma || !validContrast) return;
    setError((previous) =>
      previous?.key === optionsKey ? undefined : previous,
    );
    let active = true;
    const controller = new AbortController();
    relationshipApi
      .familyOptions(
        research,
        resultHandle,
        value.input.input_id,
        value.result_id,
        contrast,
        controller.signal,
      )
      .then((response) => {
        if (active) {
          setOptions({ key: optionsKey, value: response });
          setError((previous) =>
            previous?.key === optionsKey ? undefined : previous,
          );
        }
      })
      .catch((cause: unknown) => {
        if (active)
          setError({
            key: optionsKey,
            message: cause instanceof Error ? cause.message : String(cause),
          });
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [optionsKey]);
  useEffect(() => {
    if (!currentOptions || !family || unavailable) return;
    setError((previous) => (previous?.key === readKey ? undefined : previous));
    let active = true;
    const controller = new AbortController();
    const read = (request: Selection) =>
      relationshipApi.familyComparison(
        research,
        resultHandle,
        value.input.input_id,
        value.result_id,
        request,
        controller.signal,
      );
    Promise.all([
      read({ family_root: family, contrast_id: contrast }),
      ...(other
        ? [
            read({ family_root: other, contrast_id: contrast }),
            read({
              family_root: family,
              comparison_family_root: other,
              contrast_id: contrast,
            }),
          ]
        : []),
    ])
      .then(([first, second, pair]) => {
        if (active) {
          setError((previous) =>
            previous?.key === readKey ? undefined : previous,
          );
          setReadings({
            key: readKey,
            singles: second ? [first, second] : [first],
            pair,
          });
        }
      })
      .catch((cause: unknown) => {
        if (active)
          setError({
            key: readKey,
            message: cause instanceof Error ? cause.message : String(cause),
          });
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [readKey, currentOptions, unavailable]);
  if (!result) return null;
  if (!result.coefficient_sigma)
    return (
      <section className="research-visual-card" aria-label="语系基线">
        <h3>语系基线</h3>
        <p>截距标准差：{interval(result.intercept_sigma)}</p>
        <p>{result.support.length} 个语系／独立分类根；未启用语系变系数。</p>
      </section>
    );
  const term = value.input.terms.find(
    (t) => t.variable_id === result.focal_variable_id,
  );
  const codeLabel = (code: string) =>
    term && term.kind !== "continuous"
      ? (term.levels.find((l) => l.code_id === code)?.label ?? code)
      : code;
  const contrastLabel = (id: string) =>
    id === "increment" && term?.kind === "continuous"
      ? `增加 ${formatNumber(term.resolved_scale.original_delta)} ${term.resolved_scale.original_unit}`
      : id.split("→").map(codeLabel).join(" → ");
  const familyLabel = (id: string) =>
    support.find((r) => r.family_root === id)?.family_name || id;
  const reference = (chosen: Selection) => ({
    kind: "result" as const,
    result_handle: resultHandle,
    input_id: value.input.input_id,
    content_result_id: value.result_id,
    family_comparison: chosen,
  });
  return (
    <section
      className="research-visual-card family-comparisons"
      aria-label="语系关联比较"
    >
      <h3>
        {value.family_decomposition ? "语系内部关联的语系差异" : "语系关联比较"}
      </h3>
      {value.family_decomposition && (
        <p>
          以下变系数只作用于组内偏离，不是语系之间的共同关系。缺少组内变化的语系仍参与拟合；汇聚估计不等于本语系有内部观察支持。
        </p>
      )}
      <div className="family-controls">
        <label>
          X 对比
          <select
            value={contrast}
            onChange={(e) => update({ contrast_id: e.target.value })}
          >
            {!validContrast && (
              <option value={contrast}>{contrast}（不可用）</option>
            )}
            {contrasts.map((id) => (
              <option key={id} value={id}>
                {contrastLabel(id)}
              </option>
            ))}
          </select>
        </label>
        <label>
          查看语系
          <select
            value={family}
            onChange={(e) =>
              update({ family_root: e.target.value, contrast_id: contrast })
            }
          >
            <option value="">选择语系</option>
            {support.map((r) => (
              <option key={r.family_root} value={r.family_root}>
                {familyLabel(r.family_root)}
              </option>
            ))}
          </select>
        </label>
        <label>
          比较另一语系
          <select
            value={selection.comparison_family_root ?? ""}
            disabled={!canPair && !selection.comparison_family_root}
            onChange={(e) =>
              update({
                family_root: family,
                contrast_id: contrast,
                ...(e.target.value
                  ? { comparison_family_root: e.target.value }
                  : {}),
              })
            }
          >
            <option value="">只读单语系</option>
            {invalidPair && (
              <option value={selection.comparison_family_root ?? ""}>
                {selection.comparison_family_root}（不可用）
              </option>
            )}
            {eligible
              .filter((id) => id !== family)
              .map((id) => (
                <option key={id} value={id}>
                  {familyLabel(id)}
                </option>
              ))}
          </select>
        </label>
      </div>
      {unavailable && <p role="alert">{unavailable}</p>}
      {failure && <p role="alert">{failure}</p>}
      {!currentOptions && !failure && !unavailable && (
        <p role="status">正在读取比较资格…</p>
      )}
      {currentOptions?.pair_comparison_status !== "available" &&
        currentOptions && (
          <p>此关注 X 的语系间比较准入尚未确定，仍可查看单语系关系。</p>
        )}
      {currentOptions?.pair_comparison_status === "available" &&
        (eligible.length < 2 || (family && !canPair)) && (
          <p>
            {eligible.length < 2 &&
              "当前类别对不足两个符合 10＋3 条件的语系，无法比较。"}
            {family &&
              !canPair &&
              "当前语系不符合本类别对的组间比较条件；仍可阅读单语系估计。"}
          </p>
        )}
      {!family && <p>选择语系查看关联；可按需加入另一语系。</p>}
      {family && !current && !failure && !unavailable && (
        <p role="status">正在读取所选语系关联…</p>
      )}
      {current && (
        <div
          className={`family-reading-grid${current.pair ? " has-pair" : ""}`}
        >
          <section className="family-marginals">
            <h4>同尺度关联 · {contrastLabel(contrast)}</h4>
            <Intervals
              label="单语系关联点区间图"
              rows={current.singles.map((r) => ({
                label: familyLabel(r.comparison.family_root),
                value: r.comparison.log_odds,
              }))}
            />
            <div className="family-support-cards">
              {current.singles.map((r) => {
                const id = r.comparison.family_root,
                  s = support.find((row) => row.family_root === id);
                return (
                  <article key={id}>
                    <ResearchElement
                      researchId={research}
                      reference={reference({
                        family_root: id,
                        contrast_id: contrast,
                      })}
                      label={`${familyLabel(id)} · ${contrastLabel(contrast)}`}
                    />
                    <p title={interval(r.comparison.odds_ratio)}>
                      OR {interval(r.comparison.odds_ratio)}
                    </p>
                    {r.information_reason && (
                      <p role="status" title={r.information_reason}>
                        原样本无法辨识这一语系的组内对比；估计依赖汇聚与先验。
                      </p>
                    )}
                    {s && (
                      <p
                        title={`${s.languages} 种语言 · ${s.contributions} 社会贡献 · ${Object.entries(
                          s.category_support ?? {},
                        )
                          .filter(([code]) =>
                            contrast.split("→").includes(code),
                          )
                          .map(([code, n]) => `${codeLabel(code)}: ${formatNumber(n)}`)
                          .join(" · ")}`}
                      >
                        {s.languages} 种语言 · {s.contributions} 社会贡献
                        <br />
                        {Object.entries(s.category_support ?? {})
                          .filter(([code]) =>
                            contrast.split("→").includes(code),
                          )
                          .map(
                            ([code, n]) =>
                              `${codeLabel(code)}: ${formatNumber(n)}`,
                          )
                          .join(" · ")}
                        {s.continuous_min != null &&
                          `X 范围 ${formatNumber(s.continuous_min)} → ${formatNumber(s.continuous_max)}`}
                      </p>
                    )}
                  </article>
                );
              })}
            </div>
          </section>
          {current.pair && (
            <section className="family-difference">
              <h4>组间关联差 · 独立尺度</h4>
              <p>
                {familyLabel(other!)} − {familyLabel(family)}
              </p>
              <Intervals
                label="组间关联差点区间图"
                rows={[
                  {
                    label: "关联差的 log odds",
                    value: current.pair.comparison.log_odds,
                  },
                ]}
              />
              <p title={interval(current.pair.comparison.odds_ratio)}>
                OR 比值（对照 / 首个语系）：
                {interval(current.pair.comparison.odds_ratio)}
              </p>
              <ResearchElement
                researchId={research}
                reference={reference({
                  family_root: family,
                  comparison_family_root: other!,
                  contrast_id: contrast,
                })}
                label={`${familyLabel(other!)} − ${familyLabel(family)} · ${contrastLabel(contrast)}`}
              />
            </section>
          )}
        </div>
      )}
      <details>
        <summary>实际样本支持（包括未达准入条件的语系）</summary>
        <table>
          <thead>
            <tr>
              <th>语系</th>
              <th>语言</th>
              <th>社会贡献</th>
              <th>类别加权支持／范围</th>
            </tr>
          </thead>
          <tbody>
            {support.map((s) => (
              <tr key={s.family_root}>
                <td>{familyLabel(s.family_root)}</td>
                <td>{s.languages}</td>
                <td>{s.contributions}</td>
                <td>
                  {Object.entries(s.category_support ?? {})
                    .map(
                      ([code, n]) => `${codeLabel(code)}: ${formatNumber(n)}`,
                    )
                    .join(" · ")}
                  {s.continuous_min != null &&
                    `${formatNumber(s.continuous_min)} → ${formatNumber(s.continuous_max)}`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      <details>
        <summary>科学条件与语系变化尺度</summary>
        <p>样本支持量沿原语言与社会贡献计数，不是 ESS。</p>
        <p>组间关联差由同一后验联合抽样直接读取，未将两条边缘区间相减。</p>
        {current?.singles[0]?.conditioning && (
          <p>{current.singles[0].conditioning}</p>
        )}
        <p>
          截距标准差：{interval(result.intercept_sigma)}；系数标准差：
          {interval(result.coefficient_sigma)}
        </p>
      </details>
    </section>
  );
}
