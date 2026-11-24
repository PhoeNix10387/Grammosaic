import { useState } from "react";
import "./model-preset.css";
import {
  NormalPriorPreview,
  PriorEditor,
  PcSigmaPriorPreview,
} from "./ReadablePrior";
import type { SpecificationForm } from "./RelationshipSpecification";

const prior = () => ({ sigma: "1", probability: "0.05" });
export type ModelPreset =
  | "background"
  | "common"
  | "baseline"
  | "association"
  | "decomposition";
const betweenPrior = (term: Record<string, unknown>) =>
  term.prior ??
  (term.kind === "continuous"
    ? {
        version: "independent-gaussian-v1",
        center: 0,
        sd:
          term.scale &&
          typeof term.scale === "object" &&
          "kind" in term.scale &&
          term.scale.kind === "natural_unit"
            ? ""
            : 1,
      }
    : {
        version: "symmetric-centered-index-gaussian-v1",
        pairwise_log_odds_sd: 1,
      });
export function applyModelPreset(
  form: SpecificationForm,
  preset: ModelPreset,
): SpecificationForm {
  const terms = preset === "background" ? [] : (form.terms ?? []);
  const focal = terms.find(
    (term) => term && typeof term === "object" && !Array.isArray(term),
  );
  return {
    ...form,
    terms,
    phylogenyEnabled: true,
    spatialEnabled: true,
    familyDecomposition:
      preset === "decomposition" &&
      focal &&
      typeof focal === "object" &&
      !Array.isArray(focal)
        ? {
            focal_variable_id: String(
              (focal as Record<string, unknown>).variable_id,
            ),
            between_prior: betweenPrior(
              focal as Record<string, unknown>,
            ) as NonNullable<
              SpecificationForm["familyDecomposition"]
            >["between_prior"],
          }
        : undefined,
    familyHeterogeneity:
      preset === "baseline" ||
      preset === "association" ||
      preset === "decomposition"
        ? {
            intercept_prior: prior(),
            coefficient:
              preset === "association" &&
              focal &&
              typeof focal === "object" &&
              !Array.isArray(focal)
                ? {
                    focal_variable_id: String(
                      (focal as Record<string, unknown>).variable_id,
                    ),
                    prior: prior(),
                  }
                : null,
          }
        : undefined,
  };
}
export function FamilyHeterogeneitySetting({
  form,
  disabled,
  names,
  onChange,
  onPreset,
}: {
  form: SpecificationForm;
  disabled: boolean;
  names: Record<string, string>;
  onChange: (form: SpecificationForm) => void;
  onPreset?: (preset: ModelPreset) => void;
}) {
  const [preset, setPreset] = useState<ModelPreset | "">("");
  const setting = form.familyHeterogeneity;
  const terms = (form.terms ?? []).filter(
    (
      term,
    ): term is Record<
      string,
      import("../../shared/api/generated").components["schemas"]["JsonValue"]
    > => !!term && typeof term === "object" && !Array.isArray(term),
  );
  const update = (
    intercept_prior: NonNullable<typeof setting>["intercept_prior"],
    coefficient: NonNullable<typeof setting>["coefficient"],
  ) =>
    onChange({
      ...form,
      familyHeterogeneity:
        intercept_prior || coefficient
          ? { intercept_prior, coefficient }
          : undefined,
    });
  return (
    <fieldset disabled={disabled} className="research-visual-card">
      <legend>模型组成</legend>
      <div className="model-preset-bar" aria-label="推荐配置">
        <label>
          配置起点
          <select
            aria-label="选择推荐配置"
            value={preset}
            onChange={(event) =>
              setPreset(event.target.value as ModelPreset | "")
            }
          >
            <option value="">选择后查看影响</option>
            {(
              [
                ["background", "背景结构"],
                ["common", "共同关联"],
                ["baseline", "语系基线"],
                ["association", "语系关联"],
                ["decomposition", "语系间／内部关联"],
              ] as const
            ).map(([key, label]) => (
              <option
                key={key}
                value={key}
                disabled={key !== "background" && !terms.length}
              >
                {label}
              </option>
            ))}
          </select>
        </label>
        {preset && (
          <div className="model-preset-impact" role="status">
            <strong>
              {preset === "background"
                ? `移出全部 ${terms.length} 项 X`
                : `保留 ${terms.length} 项 X`}{" "}
              · 开启 BM 与 SPDE
            </strong>
            <span>
              {preset === "common" || preset === "background"
                ? "关闭语系变截距、变系数与组间—组内分解。"
                : preset === "baseline"
                  ? "使用语系变截距的默认先验；关闭变系数与分解。"
                  : preset === "association"
                    ? `以 ${names[String(terms[0]?.variable_id)] ?? String(terms[0]?.variable_id ?? "X")} 为关注变量，使用语系变截距与变系数的默认先验；关闭分解。`
                    : `分解 ${names[String(terms[0]?.variable_id)] ?? String(terms[0]?.variable_id ?? "X")} 的组间与组内关联，沿原 X 先验；使用语系变截距默认先验和共同组内斜率。`}
            </span>
          </div>
        )}
        <button
          type="button"
          disabled={
            !preset || disabled || (preset !== "background" && !terms.length)
          }
          onClick={() => {
            if (!preset) return;
            onChange(applyModelPreset(form, preset));
            onPreset?.(preset);
            setPreset("");
          }}
        >
          应用配置
        </button>
      </div>
      <div
        style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 12 }}
      >
        <span>共同截距 ✓</span>
        <label>
          <input
            type="checkbox"
            checked={form.phylogenyEnabled !== false}
            onChange={(e) =>
              onChange({ ...form, phylogenyEnabled: e.target.checked })
            }
          />
          谱系 BM
        </label>
        <label>
          <input
            type="checkbox"
            checked={form.spatialEnabled !== false}
            onChange={(e) =>
              onChange({ ...form, spatialEnabled: e.target.checked })
            }
          />
          社会空间 SPDE
        </label>
        <label>
          <input
            type="checkbox"
            checked={!!setting?.intercept_prior}
            onChange={(e) =>
              update(
                e.target.checked ? prior() : null,
                setting?.coefficient ?? null,
              )
            }
          />
          语系变截距
        </label>
        <label>
          <input
            type="checkbox"
            checked={!!setting?.coefficient}
            disabled={!terms.length}
            onChange={(e) =>
              update(
                e.target.checked
                  ? (setting?.intercept_prior ?? prior())
                  : (setting?.intercept_prior ?? null),
                e.target.checked
                  ? {
                      focal_variable_id:
                        form.familyDecomposition?.focal_variable_id ??
                        String(terms[0].variable_id),
                      prior: prior(),
                    }
                  : null,
              )
            }
          />
          语系变系数
        </label>
      </div>
      {!!terms.length && (
        <label>
          <input
            type="checkbox"
            checked={!!form.familyDecomposition}
            onChange={(e) => {
              const focal =
                terms.find(
                  (term) =>
                    term.variable_id ===
                    setting?.coefficient?.focal_variable_id,
                ) ?? terms[0];
              onChange({
                ...form,
                familyDecomposition: e.target.checked
                  ? {
                      focal_variable_id: String(
                        (focal as Record<string, unknown>).variable_id,
                      ),
                      between_prior: betweenPrior(
                        focal as Record<string, unknown>,
                      ) as NonNullable<
                        SpecificationForm["familyDecomposition"]
                      >["between_prior"],
                    }
                  : undefined,
              });
            }}
          />
          语系组间—组内分解
        </label>
      )}
      {form.familyDecomposition &&
        (() => {
          const decomposition = form.familyDecomposition;
          const focal = terms.find(
            (term) => term.variable_id === decomposition.focal_variable_id,
          );
          const continuous = focal?.kind === "continuous";
          const p: Record<string, unknown> =
            decomposition.between_prior &&
            typeof decomposition.between_prior === "object" &&
            !Array.isArray(decomposition.between_prior)
              ? (decomposition.between_prior as Record<string, unknown>)
              : {};
          const changePrior = (key: string, value: string) =>
            onChange({
              ...form,
              familyDecomposition: {
                ...decomposition,
                between_prior: { ...p, [key]: value },
              },
            });
          return (
            <section>
              <label>
                分解对应的 X
                <select
                  value={decomposition.focal_variable_id}
                  onChange={(e) => {
                    const term = terms.find(
                      (term) => term.variable_id === e.target.value,
                    )!;
                    onChange({
                      ...form,
                      familyDecomposition: {
                        focal_variable_id: e.target.value,
                        between_prior: betweenPrior(
                          term,
                        ) as typeof decomposition.between_prior,
                      },
                      familyHeterogeneity: setting?.coefficient
                        ? {
                            ...setting,
                            coefficient: {
                              ...setting.coefficient,
                              focal_variable_id: e.target.value,
                            },
                          }
                        : setting,
                    });
                  }}
                >
                  {terms.map((term) => (
                    <option
                      key={String(term.variable_id)}
                      value={String(term.variable_id)}
                    >
                      {names[String(term.variable_id)] ??
                        String(term.variable_id)}
                    </option>
                  ))}
                </select>
              </label>
              <p>
                语系之间：语系平均 X
                的条件关联；语系内部：相对本语系平均值偏离的关联。原 X
                共同项由两层替换；原 X 先验用于组内，其他 X 保持共同关联。
              </p>
              <p>
                {setting?.coefficient
                  ? "语系变系数作用于组内关联。"
                  : "默认各语系共享组内关联。"}
                关闭分解恢复原 X 的整体关联；两层不是因果贡献份额。
              </p>
              <h4>语系之间的先验</h4>
              <NormalPriorPreview
                kind={continuous ? "coefficient" : "pairwise"}
                center={continuous ? String(p.center ?? "") : 0}
                sd={String(
                  continuous ? (p.sd ?? "") : (p.pairwise_log_odds_sd ?? ""),
                )}
              />
              <PriorEditor label="组间精确先验设置">
                {(continuous
                  ? [
                      ["center", "组间先验中心"],
                      ["sd", "组间先验标准差"],
                    ]
                  : [["pairwise_log_odds_sd", "组间类别对比先验标准差"]]
                ).map(([key, label]) => (
                  <label key={key}>
                    {label}
                    <input
                      type="number"
                      step="any"
                      min={key === "center" ? undefined : "0"}
                      value={String(p[key] ?? "")}
                      onChange={(e) => changePrior(key, e.target.value)}
                    />
                  </label>
                ))}
              </PriorEditor>
            </section>
          );
        })()}
      {setting?.coefficient && (
        <label>
          变化系数对应的 X
          <select
            disabled={!!form.familyDecomposition}
            value={setting.coefficient.focal_variable_id}
            onChange={(e) =>
              update(setting.intercept_prior, {
                ...setting.coefficient!,
                focal_variable_id: e.target.value,
              })
            }
          >
            {terms.map((term) => (
              <option
                key={String(term.variable_id)}
                value={String(term.variable_id)}
              >
                {names[String(term.variable_id)] ?? String(term.variable_id)}
              </option>
            ))}
          </select>
        </label>
      )}
      {setting?.coefficient && !setting.intercept_prior && (
        <small>无独立语系基线项</small>
      )}
      <p>Y 必选 · 共同 X {terms.length} 项 · 每语言一次 Bernoulli</p>
      {setting?.intercept_prior && (
        <PcSigmaPriorPreview
          subject="语系基线差异"
          sigma={setting.intercept_prior.sigma}
          probability={setting.intercept_prior.probability}
        />
      )}
      {setting?.coefficient && (
        <PcSigmaPriorPreview
          subject={
            form.familyDecomposition ? "语系组内关系偏差" : "语系关系偏差"
          }
          sigma={setting.coefficient.prior.sigma}
          probability={setting.coefficient.prior.probability}
        />
      )}
      {setting && (
        <details>
          <summary>语系变化的 PC 先验</summary>
          {(
            [
              ["intercept_prior", "截距"],
              ["coefficient", "系数偏差"],
            ] as const
          ).map(([key, label]) => {
            const value =
              key === "intercept_prior"
                ? setting.intercept_prior
                : setting.coefficient?.prior;
            if (!value) return null;
            const change = (patch: Partial<typeof value>) =>
              key === "intercept_prior"
                ? update({ ...value, ...patch }, setting.coefficient)
                : update(setting.intercept_prior, {
                    ...setting.coefficient!,
                    prior: { ...value, ...patch },
                  });
            return (
              <div key={key}>
                <label>
                  {label}标准差阈值（log odds）
                  <input
                    type="number"
                    min="0"
                    step="any"
                    value={value.sigma}
                    onChange={(e) => change({ sigma: e.target.value })}
                  />
                </label>
                <label>
                  {label}超过阈值的先验概率
                  <input
                    type="number"
                    min="0"
                    max="1"
                    step="any"
                    value={value.probability}
                    onChange={(e) => change({ probability: e.target.value })}
                  />
                </label>
              </div>
            );
          })}
        </details>
      )}
    </fieldset>
  );
}
