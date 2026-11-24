import { formatNumericText } from "../../shared/formatNumber";
import {
  NormalPriorPreview,
  PcSigmaPriorPreview,
  SpdeRangePriorPreview,
  PriorEditor,
} from "./ReadablePrior";
import { useEffect, useState } from "react";
import { ReadFeedback } from "../../shared/ReadFeedback";

import type { components } from "../../shared/api/generated";
import type { RelationshipSpecification as Specification } from "../../shared/api/relationships";
export type PreparedRelationship = components["schemas"]["PreparationOut"];
// Local text buffer; only PlanDefinition is persisted as the adopted plan.
export type DraftParameters = Record<
  | "phylo_sigma"
  | "phylo_probability"
  | "spatial_range_km"
  | "spatial_range_probability"
  | "spatial_sigma"
  | "spatial_sigma_probability"
  | "mesh_globe",
  string
>;
export type SpecificationForm = {
  y: string;
  event: string;
  complement: string;
  interceptCenter: string;
  interceptSd: string;
  phylogenyEnabled?: boolean;
  spatialEnabled?: boolean;
  familyHeterogeneity?: {
    intercept_prior: { sigma: string; probability: string } | null;
    coefficient: {
      focal_variable_id: string;
      prior: { sigma: string; probability: string };
    } | null;
  };
  familyDecomposition?: {
    focal_variable_id: string;
    between_prior: components["schemas"]["JsonValue"];
  };
  reason?: string;
  society_collection_id?: string;
  scope?: NonNullable<components["schemas"]["WorkspacePlan"]["scope"]>;
  parameters?: DraftParameters;
  terms?: components["schemas"]["JsonValue"][];
};
export const dependencyParameterFields: {
  key: keyof DraftParameters;
  label: string;
  probability?: boolean;
  integer?: boolean;
}[] = [
  { key: "phylo_sigma", label: "谱系标准差阈值（log odds）" },
  {
    key: "phylo_probability",
    label: "谱系超过阈值的先验概率",
    probability: true,
  },
  { key: "spatial_range_km", label: "空间名义范围阈值（km）" },
  {
    key: "spatial_range_probability",
    label: "空间范围低于阈值的先验概率",
    probability: true,
  },
  { key: "spatial_sigma", label: "空间标准差阈值（log odds）" },
  {
    key: "spatial_sigma_probability",
    label: "空间超过标准差阈值的先验概率",
    probability: true,
  },
  { key: "mesh_globe", label: "球面网格分辨率（mesh_globe）", integer: true },
];
export function dependencyForm(
  parameters?: components["schemas"]["WorkspacePlan"]["definition"]["parameters"],
): DraftParameters {
  const p = parameters?.phylogeny,
    s = parameters?.spatial;
  const text = (value: number | null | undefined) =>
    value == null ? "" : String(value);
  return {
    phylo_sigma: p ? text(p.sigma) : "",
    phylo_probability: p ? text(p.probability) : "",
    spatial_range_km: s ? text(s.range_km) : "",
    spatial_range_probability: s ? text(s.range_probability) : "",
    spatial_sigma: s ? text(s.sigma) : "",
    spatial_sigma_probability: s ? text(s.sigma_probability) : "",
    mesh_globe: s ? text(s.mesh_globe) : "",
  };
}
export function familyForm(
  family: components["schemas"]["WorkspacePlan"]["definition"]["family_heterogeneity"],
): SpecificationForm["familyHeterogeneity"] {
  const prior = (p: { sigma: number; probability: number }) => ({
    sigma: String(p.sigma),
    probability: String(p.probability),
  });
  return family
    ? {
        intercept_prior: family.intercept_prior
          ? prior(family.intercept_prior)
          : null,
        coefficient: family.coefficient
          ? {
              focal_variable_id: family.coefficient.focal_variable_id,
              prior: prior(family.coefficient.prior),
            }
          : null,
      }
    : undefined;
}
export function specificationForm(
  prepared: PreparedRelationship,
  initial?: Specification,
): SpecificationForm {
  const form = {
    y: initial?.y_id ?? prepared.input.response_variable_id,
    society_collection_id:
      initial?.society_collection_id ??
      prepared.input.society_collection_id ??
      "",
    event:
      Object.entries(initial?.y_codes ?? {}).find(([, v]) => v === 1)?.[0] ??
      "",
    complement:
      Object.entries(initial?.y_codes ?? {}).find(([, v]) => v === 0)?.[0] ??
      "",
    scope: {
      family_roots: initial?.scope?.family_roots ?? null,
      society_areas: initial?.scope?.society_areas ?? null,
      glottocodes: null,
      excluded_family_roots: null,
      excluded_society_areas: null,
    },
    parameters: dependencyForm(initial?.parameters),
    phylogenyEnabled: initial ? !!initial.parameters.phylogeny : true,
    spatialEnabled: initial ? !!initial.parameters.spatial : true,
    familyHeterogeneity: familyForm(initial?.family_heterogeneity ?? null),
    familyDecomposition: initial?.family_decomposition ?? undefined,
    reason: "",
    terms: initial?.terms ?? [],
    interceptCenter: initial ? String(initial.intercept_prior.center) : "",
    interceptSd: initial ? String(initial.intercept_prior.sd) : "",
  } satisfies SpecificationForm;
  return form;
}

type Json = components["schemas"]["JsonValue"];
const object = (value: unknown): Record<string, Json> =>
  value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, Json>)
    : {};
const text = (value: unknown) =>
  typeof value === "string"
    ? value
    : typeof value === "number"
      ? String(value)
      : "";

// Resolve display labels from the current preparation; execution binding belongs to the backend.
function displayRepresentation(
  value: Json,
  measurements: components["schemas"]["FrozenMeasurementOption"][],
  codes: components["schemas"]["CodeOption"][],
): Json {
  const term = object(value);
  const measurement = measurements.find(
    (m) => m.variable_id === term.variable_id,
  );
  const variable = object(measurement?.variable);
  if (term.kind === "continuous")
    return {
      ...term,
      source_declared_type:
        object(variable.value_domain).declared_scale ?? null,
    };
  const ids = Array.isArray(term.code_ids)
    ? term.code_ids.map(text)
    : Array.isArray(term.levels)
      ? term.levels.map((level) => text(object(level).code_id))
      : [];
  return {
    ...term,
    source_declared_type: object(variable.value_domain).declared_scale ?? null,
    levels: ids.map((code_id) => ({
      code_id,
      label:
        codes.find(
          (code) =>
            code.variable_id === term.variable_id && code.code_id === code_id,
        )?.label ?? code_id,
    })),
  };
}

export function RelationshipSpecification({
  restored,
  revision,
  variableNames = {},
  disabled,
  dirty,
  onDraftChange,
  section,
  variableId,
  methodTab = "prior",
  options,
}: {
  section: "variable" | "scope" | "method";
  variableId?: string;
  methodTab?: "composition" | "prior" | "technical";
  options: {
    options?: components["schemas"]["PreparationOptions"];
    measurements?: components["schemas"]["FrozenMeasurementOption"][];
    loading: boolean;
    error?: string;
    retry?: () => void;
  };
  restored: SpecificationForm;
  revision?: string;
  variableNames?: Record<string, string>;
  disabled: boolean;
  dirty: (value: boolean) => void;
  onDraftChange?: (form: SpecificationForm) => void;
}) {
  const [form, setForm] = useState(() => restored);
  const [error, setError] = useState("");
  const [scopeTab, setScopeTab] = useState<
    "family_roots" | "society_areas" | "glottocodes"
  >("family_roots");
  const [scopeSearch, setScopeSearch] = useState("");
  const [languageCode, setLanguageCode] = useState("");
  // A saved update replaces the draft, while the mounted reader keeps its
  // current disclosure state. Local typing does not change this revision.
  useEffect(() => {
    setForm(restored);
    setError("");
  }, [revision]);

  const codes = options.options?.codes ?? [];
  const measurements = options.measurements ?? [];
  const terms = (form.terms ?? []).map((value) =>
    displayRepresentation(value, measurements, codes),
  );
  const name = (id: string) =>
    variableNames[id] ??
    (text(
      object(measurements.find((m) => m.variable_id === id)?.variable).name,
    ) ||
      id);
  const change = (patch: Partial<SpecificationForm>) => {
    dirty(true);
    const next = { ...form, ...patch };
    if (patch.terms && form.familyDecomposition) {
      const id = form.familyDecomposition.focal_variable_id;
      const before = object(
        form.terms?.find((term) => object(term).variable_id === id),
      );
      const after = patch.terms.find((term) => object(term).variable_id === id);
      if (!after) next.familyDecomposition = undefined;
      else if (
        (before.kind === "continuous") !==
        (object(after).kind === "continuous")
      ) {
        next.familyDecomposition = {
          ...form.familyDecomposition,
          between_prior: object(after).prior ?? {},
        };
      }
    }
    setForm(next);
    onDraftChange?.(next);
  };
  const updateTerm = (index: number, patch: Record<string, Json>) =>
    change({
      terms: terms.map((value, i) =>
        i === index ? { ...object(value), ...patch } : value,
      ),
    });
  const yCodes = (field: "event" | "complement", label: string) => (
    <label>
      {label}
      <select
        required
        disabled={options.loading || !options.options || !!options.error}
        value={form[field]}
        onChange={(e) => change({ [field]: e.target.value })}
      >
        <option value="">请选择原类别</option>
        {codes
          .filter(
            (c) => c.variable_id === form.y && c.semantic === "substantive",
          )
          .map((c) => (
            <option key={c.code_id} value={c.code_id}>
              {c.definition && c.definition !== c.label
                ? `${c.label ?? c.code_id} · ${c.definition}`
                : (c.label ?? c.code_id)}
            </option>
          ))}
        {form[field] &&
          !codes.some(
            (c) => c.variable_id === form.y && c.code_id === form[field],
          ) && <option value={form[field]}>{form[field]}（原值）</option>}
      </select>
    </label>
  );
  return (
    <div className="relationship-specification scoped-specification">
      <fieldset disabled={disabled}>
        <legend>比较设置</legend>
        <ReadFeedback
          label="原测量与类别"
          pending={options.loading}
          error={options.error}
          retry={options.retry}
        />
        {!options.loading && !options.error && !options.options && (
          <p role="status">
            原测量与类别尚未就绪。返回方案，准备样本后可选择原类别与范围；已采用的设置保留。
          </p>
        )}
        {section === "variable" && variableId === form.y && (
          <div className="relationship-fields">
            <p>要解释的变量 Y：{name(form.y)}</p>
            {yCodes("event", "要比较的事件")}
            {yCodes("complement", "事件的对照")}
          </div>
        )}
        {!options.loading && options.options && !measurements.length && (
          <p role="status">
            此准备尚未提供原测量说明，不能补造解释变量的类型或来源。
          </p>
        )}
        {terms.map((value, index) => {
          if (
            section !== "variable" ||
            text(object(value).variable_id) !== variableId
          )
            return null;
          const term = object(value),
            id = text(term.variable_id),
            prior = object(term.prior),
            scale = object(term.scale);
          return (
            <section key={id || index} className="research-visual-card">
              <h3>{name(id)} · 原测量 → 当前表示 → X</h3>

              <p>
                源声明类型：
                {text(term.source_declared_type) || "尚未读取原声明"}
                {term.kind === "continuous" &&
                  `；单位：${text(term.unit) || "待补充"}`}
              </p>
              <p>
                {text(
                  object(
                    measurements.find((m) => m.variable_id === id)?.variable,
                  ).definition,
                ) || "原定义未提供"}
              </p>
              <h4>当前表示</h4>
              <label>
                模型表示 · {name(id)}
                <select
                  disabled={
                    options.loading || !options.options || !!options.error
                  }
                  value={text(term.kind)}
                  onChange={(e) => {
                    const kind = e.target.value;
                    if (kind === "continuous") {
                      const original = object(
                        measurements.find((m) => m.variable_id === id)
                          ?.variable,
                      );
                      if (
                        !measurements.find((m) => m.variable_id === id)?.numeric
                      ) {
                        setError(
                          `${name(id)}在此冻结准备中不支持数值表示，不能把类别码当数量。`,
                        );
                        return;
                      }
                      const {
                        levels: _levels,
                        ordered_code_ids: _order,
                        order_source: _orderSource,
                        ...retained
                      } = term;
                      change({
                        terms: terms.map((item, i) =>
                          i !== index
                            ? item
                            : {
                                ...retained,
                                kind,
                                unit: text(object(original.value_domain).unit),
                                transform: "identity",
                                scale: { kind: "language_weighted_sd" },
                                prior:
                                  term.kind === "continuous"
                                    ? term.prior
                                    : null,
                                representation_reason:
                                  "按原数值测量采用连续项，以共同样本的语言等权标准差为增量。",
                              },
                        ),
                      });
                    } else {
                      const {
                        unit: _unit,
                        transform: _transform,
                        scale: _scale,
                        ...retained
                      } = term;
                      change({
                        terms: terms.map((item, i) =>
                          i !== index
                            ? item
                            : {
                                ...retained,
                                kind,
                                levels: codes.some((c) => c.variable_id === id)
                                  ? codes
                                      .filter(
                                        (c) =>
                                          c.variable_id === id &&
                                          c.semantic === "substantive",
                                      )
                                      .map((c) => ({
                                        code_id: c.code_id,
                                        label: c.label,
                                      }))
                                  : Array.isArray(term.levels)
                                    ? term.levels
                                    : Array.isArray(term.code_ids)
                                      ? term.code_ids.map((code) => ({
                                          code_id: code,
                                          label: code,
                                        }))
                                      : [],
                                prior:
                                  term.kind === "continuous"
                                    ? null
                                    : term.prior,
                                ordered_code_ids:
                                  kind === "ordinal"
                                    ? Array.isArray(term.ordered_code_ids)
                                      ? term.ordered_code_ids
                                      : Array.isArray(term.code_ids)
                                        ? term.code_ids
                                        : Array.isArray(term.levels)
                                          ? term.levels.map(
                                              (value) => object(value).code_id,
                                            )
                                          : []
                                    : null,
                                order_source:
                                  kind === "ordinal" ? term.source : null,
                                representation_reason:
                                  "按原实质类别采用自由索引表示。",
                              },
                        ),
                      });
                    }
                  }}
                >
                  <option value="nominal">名义类别</option>
                  <option value="ordinal">有序类别</option>
                  <option value="continuous">连续测量</option>
                </select>
              </label>
              {term.kind === "nominal" && (
                <p>原实质类别分别进入自由索引；不把类别码当连续数量。</p>
              )}
              {term.kind === "continuous" && (
                <p>
                  {scale.kind === "natural_unit"
                    ? `原单位规则：以 ${formatNumericText(text(scale.reference)) || "待填写参考值"} 为参考，增量 ${formatNumericText(text(scale.amount)) || "待填写增量"} ${text(term.unit)}`
                    : "尺度规则：共同样本语言等权标准差；实际参考值与增量由分析输入计算后保存。"}
                </p>
              )}
              {term.kind === "ordinal" &&
                (() => {
                  const levels = Array.isArray(term.levels)
                    ? term.levels.map(object)
                    : [];
                  const order = Array.isArray(term.ordered_code_ids)
                    ? term.ordered_code_ids.map(text)
                    : levels.map((level) => text(level.code_id));
                  const move = (position: number, direction: number) => {
                    const changed = [...order];
                    [changed[position], changed[position + direction]] = [
                      changed[position + direction],
                      changed[position],
                    ];
                    updateTerm(index, {
                      ordered_code_ids: changed,
                      order_source: term.source,
                    });
                  };
                  return (
                    <section aria-label={`原类别顺序 · ${name(id)}`}>
                      <p>
                        按原定义排列类别。顺序只用于呈现与对比，不施加单调或平滑。
                      </p>
                      <ol>
                        {order.map((code, position) => (
                          <li key={code}>
                            {text(
                              levels.find((level) => level.code_id === code)
                                ?.label,
                            ) || code}
                            <button
                              type="button"
                              disabled={position === 0}
                              aria-label={`上移第${position + 1}个类别`}
                              onClick={() => move(position, -1)}
                            >
                              上移
                            </button>
                            <button
                              type="button"
                              disabled={position === order.length - 1}
                              aria-label={`下移第${position + 1}个类别`}
                              onClick={() => move(position, 1)}
                            >
                              下移
                            </button>
                          </li>
                        ))}
                      </ol>
                    </section>
                  );
                })()}
              <section>
                <h3>
                  {form.familyDecomposition?.focal_variable_id === id
                    ? "语系内部的关系先验"
                    : "关系先验"}
                </h3>
                <NormalPriorPreview
                  center={term.kind === "continuous" ? text(prior.center) : 0}
                  sd={
                    term.kind === "continuous"
                      ? text(prior.sd)
                      : text(prior.pairwise_log_odds_sd)
                  }
                  kind={term.kind === "continuous" ? "coefficient" : "pairwise"}
                  increment={
                    scale.kind === "natural_unit"
                      ? `X 增加 ${formatNumericText(text(scale.amount))} ${text(term.unit)}`
                      : "X 增加一个共同样本语言等权标准差"
                  }
                />
                <PriorEditor label="表示、尺度与精确先验设置">
                  <p>
                    {text(
                      object(
                        measurements.find((m) => m.variable_id === id)
                          ?.variable,
                      ).definition,
                    ) || "原定义未提供"}
                  </p>
                  <label>
                    表示说明 · {name(id)}
                    <textarea
                      value={text(term.representation_reason)}
                      onChange={(e) =>
                        updateTerm(index, {
                          representation_reason: e.target.value,
                        })
                      }
                    />
                  </label>
                  {term.kind === "continuous" ? (
                    <>
                      <label>
                        原单位 · {name(id)}
                        <input
                          value={text(term.unit)}
                          onChange={(e) =>
                            updateTerm(index, {
                              unit: e.target.value,
                              ...(scale.kind === "natural_unit"
                                ? {
                                    scale: {
                                      ...scale,
                                      unit: e.target.value || null,
                                    },
                                  }
                                : {}),
                            })
                          }
                        />
                      </label>
                      <label>
                        对比增量 · {name(id)}
                        <select
                          value={text(scale.kind)}
                          onChange={(e) =>
                            updateTerm(index, {
                              scale:
                                e.target.value === "natural_unit"
                                  ? {
                                      kind: "natural_unit",
                                      reference: "",
                                      amount: "",
                                      unit: text(term.unit),
                                    }
                                  : { kind: "language_weighted_sd" },
                            })
                          }
                        >
                          <option value="language_weighted_sd">
                            共同样本语言等权标准差
                          </option>
                          <option value="natural_unit">明确原单位增量</option>
                        </select>
                      </label>
                      {scale.kind === "natural_unit" && (
                        <>
                          <label>
                            参考值 · {name(id)}
                            <input
                              type="number"
                              step="any"
                              value={text(scale.reference)}
                              onChange={(e) =>
                                updateTerm(index, {
                                  scale: {
                                    ...scale,
                                    reference: e.target.value,
                                  },
                                })
                              }
                            />
                          </label>
                          <label>
                            增量 · {name(id)}
                            <input
                              type="number"
                              min="0"
                              step="any"
                              value={text(scale.amount)}
                              onChange={(e) =>
                                updateTerm(index, {
                                  scale: { ...scale, amount: e.target.value },
                                })
                              }
                            />
                          </label>
                        </>
                      )}
                      <label>
                        斜率先验中心 · {name(id)}
                        <input
                          type="number"
                          step="any"
                          value={text(prior.center)}
                          onChange={(e) =>
                            updateTerm(index, {
                              prior: { ...prior, center: e.target.value },
                            })
                          }
                        />
                      </label>
                      <label>
                        斜率先验标准差 · {name(id)}
                        <input
                          type="number"
                          min="0"
                          step="any"
                          value={text(prior.sd)}
                          onChange={(e) =>
                            updateTerm(index, {
                              prior: { ...prior, sd: e.target.value },
                            })
                          }
                        />
                      </label>
                    </>
                  ) : (
                    <label>
                      两两log-odds差先验标准差 · {name(id)}
                      <input
                        type="number"
                        min="0"
                        step="any"
                        value={text(prior.pairwise_log_odds_sd)}
                        onChange={(e) =>
                          updateTerm(index, {
                            prior: {
                              ...prior,
                              pairwise_log_odds_sd: e.target.value,
                            },
                          })
                        }
                      />
                    </label>
                  )}
                  {Array.isArray(term.levels) && (
                    <p>
                      原类别：
                      {term.levels
                        .map((level) => {
                          const value = object(level);
                          return text(value.label) || text(value.code_id);
                        })
                        .join("、")}
                    </p>
                  )}
                  {term.kind === "ordinal" && (
                    <p>
                      类别次序：
                      {(Array.isArray(term.ordered_code_ids)
                        ? term.ordered_code_ids
                        : []
                      )
                        .map((code) => {
                          const level = Array.isArray(term.levels)
                            ? term.levels
                                .map(object)
                                .find((value) => value.code_id === code)
                            : undefined;
                          return text(level?.label) || text(code);
                        })
                        .join(" → ")}
                    </p>
                  )}
                </PriorEditor>
              </section>
              <p>模型角色：社会解释变量 X，进入语言内平均线性预测量。</p>
            </section>
          );
        })}
        {section === "scope" && (
          <section className="plan-scope-editor" aria-label="共同范围">
            <div
              className="plan-editor-tabs"
              role="tablist"
              aria-label="范围维度"
            >
              {(
                [
                  ["family_roots", "语系"],
                  ["society_areas", "社会区域"],
                  ["glottocodes", "指定语言"],
                ] as const
              ).map(([key, label]) => (
                <button
                  type="button"
                  key={key}
                  role="tab"
                  aria-selected={scopeTab === key}
                  onClick={() => {
                    setScopeTab(key);
                    setScopeSearch("");
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
            <input
              aria-label="查找范围条件"
              value={scopeSearch}
              placeholder="查找名称或编码"
              onChange={(event) => setScopeSearch(event.target.value)}
            />
            <label>
              <input
                type="checkbox"
                checked={form.scope?.[scopeTab] == null}
                onChange={(event) =>
                  change({
                    scope: {
                      ...form.scope!,
                      [scopeTab]: event.target.checked ? null : [],
                    },
                  })
                }
              />
              {scopeTab === "glottocodes" ? "不限定指定语言" : "包含全部"}
            </label>
            {scopeTab === "glottocodes" ? (
              <>
                <div className="plan-language-input">
                  <input
                    aria-label="语言 Glottocode"
                    placeholder="Glottocode"
                    value={languageCode}
                    onChange={(event) => setLanguageCode(event.target.value)}
                  />
                  <button
                    type="button"
                    disabled={!languageCode.trim()}
                    onClick={() => {
                      change({
                        scope: {
                          ...form.scope!,
                          glottocodes: [
                            ...new Set([
                              ...(form.scope?.glottocodes ?? []),
                              languageCode.trim(),
                            ]),
                          ],
                        },
                      });
                      setLanguageCode("");
                    }}
                  >
                    加入范围
                  </button>
                </div>
                {(form.scope?.glottocodes ?? [])
                  .filter((id) => id.includes(scopeSearch))
                  .map((id) => (
                    <div key={id} className="scope-selected">
                      <span>{id}</span>
                      <button
                        type="button"
                        aria-label={`移除语言 ${id}`}
                        onClick={() =>
                          change({
                            scope: {
                              ...form.scope!,
                              glottocodes: form.scope!.glottocodes!.filter(
                                (value) => value !== id,
                              ),
                            },
                          })
                        }
                      >
                        移除
                      </button>
                    </div>
                  ))}
              </>
            ) : (
              (() => {
                const excludedKey =
                  scopeTab === "family_roots"
                    ? "excluded_family_roots"
                    : "excluded_society_areas";
                const groups =
                  options.options?.groups.filter(
                    (group) => group.dimension === scopeTab,
                  ) ?? [];
                const ids = [
                  ...new Set([
                    ...groups.map((group) => group.key),
                    ...(form.scope?.[scopeTab] ?? []),
                    ...(form.scope?.[excludedKey] ?? []),
                  ]),
                ];
                return (
                  <div className="plan-scope-options">
                    <div className="plan-scope-column-labels">
                      <span>范围对象</span>
                      <span>包含</span>
                      <span>排除</span>
                    </div>
                    {ids
                      .filter((id) =>
                        `${groups.find((group) => group.key === id)?.label ?? ""} ${id}`
                          .toLowerCase()
                          .includes(scopeSearch.toLowerCase()),
                      )
                      .map((id) => (
                        <div key={id} className="plan-scope-option">
                          <span>
                            {groups.find((group) => group.key === id)?.label ??
                              id}
                          </span>
                          <input
                            type="checkbox"
                            aria-label={`包含 ${groups.find((group) => group.key === id)?.label ?? id}`}
                            checked={
                              (form.scope?.[scopeTab] == null ||
                                form.scope[scopeTab]!.includes(id)) &&
                              !form.scope?.[excludedKey]?.includes(id)
                            }
                            disabled={form.scope?.[scopeTab] == null}
                            onChange={(event) =>
                              change({
                                scope: {
                                  ...form.scope!,
                                  [scopeTab]: event.target.checked
                                    ? [...(form.scope?.[scopeTab] ?? []), id]
                                    : (form.scope?.[scopeTab] ?? []).filter(
                                        (value) => value !== id,
                                      ),
                                  [excludedKey]: event.target.checked
                                    ? (form.scope?.[excludedKey] ?? []).filter(
                                        (value) => value !== id,
                                      )
                                    : (form.scope?.[excludedKey] ?? null),
                                },
                              })
                            }
                          />
                          <input
                            type="checkbox"
                            aria-label={`排除 ${groups.find((group) => group.key === id)?.label ?? id}`}
                            checked={
                              form.scope?.[excludedKey]?.includes(id) ?? false
                            }
                            onChange={(event) =>
                              change({
                                scope: {
                                  ...form.scope!,
                                  [excludedKey]: event.target.checked
                                    ? [...(form.scope?.[excludedKey] ?? []), id]
                                    : (form.scope?.[excludedKey] ?? []).filter(
                                        (value) => value !== id,
                                      ),
                                  [scopeTab]:
                                    event.target.checked &&
                                    form.scope?.[scopeTab] != null
                                      ? form.scope[scopeTab]!.filter(
                                          (value) => value !== id,
                                        )
                                      : (form.scope?.[scopeTab] ?? null),
                                },
                              })
                            }
                          />
                        </div>
                      ))}
                    {!ids.length && (
                      <p>暂无可选择的范围对象；准备资料后可读取名称。</p>
                    )}
                  </div>
                );
              })()
            )}
          </section>
        )}
        {section === "method" && (
          <section>
            <h3>
              {methodTab === "technical" ? "数值配置" : "共同截距与结构先验"}
            </h3>
            {methodTab === "prior" && (
              <div className="prior-preview-grid">
                <NormalPriorPreview
                  kind="intercept"
                  center={form.interceptCenter}
                  sd={form.interceptSd}
                />
                {form.phylogenyEnabled !== false && (
                  <PcSigmaPriorPreview
                    subject="原全局根单位方差谱系 BM 效应"
                    sigma={form.parameters?.phylo_sigma ?? ""}
                    probability={form.parameters?.phylo_probability ?? ""}
                  />
                )}
                {form.spatialEnabled !== false && (
                  <>
                    <SpdeRangePriorPreview
                      rangeKm={form.parameters?.spatial_range_km ?? ""}
                      probability={
                        form.parameters?.spatial_range_probability ?? ""
                      }
                    />
                    <PcSigmaPriorPreview
                      subject="空间效应"
                      sigma={form.parameters?.spatial_sigma ?? ""}
                      probability={
                        form.parameters?.spatial_sigma_probability ?? ""
                      }
                    />
                  </>
                )}
              </div>
            )}
            <PriorEditor
              label={
                methodTab === "technical" ? "精确数值设置" : "精确先验设置"
              }
            >
              {methodTab === "prior" && (
                <>
                  <label>
                    全局截距先验中心
                    <input
                      type="number"
                      step="any"
                      value={form.interceptCenter}
                      onChange={(e) =>
                        change({ interceptCenter: e.target.value })
                      }
                    />
                  </label>
                  <label>
                    全局截距先验标准差
                    <input
                      type="number"
                      min="0"
                      step="any"
                      value={form.interceptSd}
                      onChange={(e) => change({ interceptSd: e.target.value })}
                    />
                  </label>
                </>
              )}
              {dependencyParameterFields
                .filter(
                  ({ key }) =>
                    (key.startsWith("phylo")
                      ? form.phylogenyEnabled !== false
                      : form.spatialEnabled !== false) &&
                    (methodTab === "technical"
                      ? key === "mesh_globe"
                      : methodTab === "prior" && key !== "mesh_globe"),
                )
                .map(({ key, label, integer, probability }) => (
                  <label key={key}>
                    {label}
                    <input
                      type="number"
                      step={integer ? "1" : "any"}
                      min="0"
                      max={probability ? "1" : undefined}
                      value={form.parameters?.[key] ?? ""}
                      onChange={(e) =>
                        change({
                          parameters: {
                            ...form.parameters!,
                            [key]: e.target.value,
                          },
                        })
                      }
                    />
                  </label>
                ))}
            </PriorEditor>
          </section>
        )}
        {error && <p role="alert">{error}</p>}
      </fieldset>
    </div>
  );
}
