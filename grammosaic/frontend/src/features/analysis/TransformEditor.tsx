import { sampleReason } from "../samples/sampleReasons";
import {
  estimationDescription,
  applicationDescription,
} from "./derivedCoverage";
import { formatNumber } from "../../shared/formatNumber";
import "./TransformEditor.css";
import { codeApi } from "../../shared/api/code";
import { CodeRunReading } from "../code/CodeRunsPanel";
import { Modal } from "../../shared/Modal";
import { ProcessingControls } from "./ProcessingControls";
import { Icon } from "../../shared/Icon";
import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type DragEvent,
} from "react";
import { workspaceApi } from "../../shared/api/workspace";
import { useObjectRead } from "../../shared/useObjectRead";
import { ReadFeedback } from "../../shared/ReadFeedback";
import type {
  TransformRequest,
  TransformSummary,
  ExplorationResult,
  ExplorationQuery,
} from "../../shared/api/workspace";

export type TransformLayoutDraft = {
  groups: { id: string; name: string; members: string[] }[];
  selected: string[];
  nextGroup: number;
};
export type TransformEditorDraft = Omit<
  TransformRequest,
  "input_variable_ids" | "scope"
>;
type TransformFamily = "category" | "numeric" | "combine" | "reduction" | "";

function measurementType(kind?: "nominal" | "ordinal" | "continuous") {
  return kind && { nominal: "分类", ordinal: "有序分类", continuous: "数值" }[kind];
}
type EditorState = {
  method?: TransformEditorDraft["method"];
  name: string;
  family: TransformFamily;
  basis?: "variable" | "common_sample";
};
function finiteParameters(value: unknown): boolean {
  return typeof value === "number"
    ? Number.isFinite(value)
    : value && typeof value === "object"
      ? Object.values(value).every(finiteParameters)
      : true;
}
type Distribution = ExplorationResult["descriptive"]["variables"][number];

// Use the single material's full distribution, never the preview page or the weights of pairs.
function originalCategoryCounts(summary?: ExplorationResult["descriptive"]) {
  if (!summary || summary.variables.length !== 1) return;
  const { basis } = summary;
  if (basis !== "language_equal" && basis !== "society_equal") return;
  const { categories, valid_units, excluded_units } = summary.variables[0];
  if (
    !categories ||
    categories.some(({ weight }) => !Number.isInteger(weight)) ||
    categories.reduce((n, item) => n + item.weight, 0) !== valid_units
  )
    return;
  return {
    byCode: new Map(categories.map(({ code, weight }) => [code, weight])),
    unit: basis === "language_equal" ? "种语言" : "个社会",
    valid: valid_units,
    excluded: excluded_units,
  };
}

export const operationLabel: Record<string, string> = {
  category_merge: "类别合并／重编码",
  binary: "二值事件",
  category_order: "类别重排",
  category_score: "类别赋分",
  affine: "单位换算／反向计分",
  numeric: "对数尺度",
  bin: "明确阈值分组",
  formula: "公式",
  composite: "复合指标",
  reduction: "降维",
  code: "代码生成测量",
};
const operationHints: Record<string, string> = {
  category_merge: "把多个原类别合为一组，逐项核对归属。",
  binary: "选择一个或多个事件类别，其余有效类别记为非事件。",
  category_order: "按研究需要调整类别的先后顺序。",
  category_score: "给每个类别指定一个数值，再进行数值计算。",
  affine: "设置倍数和偏移量，例如将米换算成千米。",
  numeric: "对正值取自然对数，检查非正值的处理。",
  bin: "指定分界点，例如按人口规模分组。",
  formula: "用输入代号写算式，例如用人口除以面积得到密度。",
  composite: "把多项数值测量合为一个指标，先检查计量单位与方向。",
  reduction: "在共同有效样本上计算，查看各成分后再选择要保存的结果。",
};

/** Draw only domain-supplied bins/categories; threshold positions never estimate quantiles. */
export function TransformDistribution({
  value,
  label,
  unit,
}: {
  value?: Distribution;
  label: string;
  unit?: string | null;
}) {
  if (!value) return <p>{label}：尚无分布读数。</p>;
  const bins = value.histogram ?? [];
  const categories = value.categories ?? [];
  const max = Math.max(
    1,
    ...bins.map((bin) => bin.weight),
    ...categories.map((category) => category.weight),
  );
  const low = bins[0]?.lower ?? 0;
  const high = bins.at(-1)?.upper ?? 1;
  const x = (number: number) => 40 + (420 * (number - low)) / (high - low || 1);
  return (
    <section className="transform-distribution" aria-label={label}>
      <h3>
        {label}
        {unit ? ` · ${unit}` : ""}
      </h3>
      <p>
        有效原对象 {value.valid_units} · 排除 {value.excluded_units} · 有效权重{" "}
        {formatNumber(value.weight)}
      </p>
      {bins.length > 0 && (
        <svg role="img" aria-label={`${label}直方图`} viewBox="0 0 500 220">
          {bins.map((bin, i) => (
            <rect
              key={i}
              x={x(bin.lower)}
              y={170 - (140 * bin.weight) / max}
              width={Math.max(1, x(bin.upper) - x(bin.lower) - 1)}
              height={(140 * bin.weight) / max}
              fill="#4b8875"
            >
              <title>
                {formatNumber(bin.lower)}–{formatNumber(bin.upper)}：权重{" "}
                {formatNumber(bin.weight)}
              </title>
            </rect>
          ))}
          <line x1="40" x2="460" y1="170" y2="170" stroke="currentColor" />
          <text x="40" y="195" fontSize="13">
            {low}
          </text>
          <text x="460" y="195" textAnchor="end" fontSize="13">
            {high}
          </text>
          <text x="40" y="18" fontSize="13">
            权重（最高 {max}）
          </text>
        </svg>
      )}
      {categories.length > 0 && (
        <div className="transform-category-bars">
          {categories.map((category) => (
            <div key={category.code}>
              <span>{category.label}</span>
              <meter
                min="0"
                max={max}
                value={category.weight}
                aria-label={`${category.label}权重`}
              />
              <span>{formatNumber(category.weight)}</span>
            </div>
          ))}
        </div>
      )}
      {!bins.length && !categories.length && (
        <p>当前范围没有可绘制的有效分布。</p>
      )}
      {Object.entries(value.exclusion_reasons ?? {}).map(([reason, count]) => (
        <span className="transform-exclusion" key={reason}>
          {sampleReason(reason)} {count}
        </span>
      ))}
    </section>
  );
}

export function TransformEditor({
  numeric,
  codes,
  busy,
  execute,
  source,
  sources,
  sourceName = "原材料",
  generating = false,
  unit,
  initialDraft,
  onDraftChange,
  scopeLabel = "所选材料范围",
  inputs = [],
  onRemoveInput,
  initialLayout,
  onLayoutChange,
  editorState,
  onEditorState,
  reductionOnly = false,
  calculatedRequest,
}: {
  numeric: boolean;
  codes: { ID: string; Name?: string }[];
  busy: boolean;
  generating?: boolean;
  execute: (request: TransformEditorDraft) => void;
  source?: ExplorationResult;
  sources?: Readonly<Record<string, ExplorationResult>>;
  sourceName?: string;
  unit?: string | null;
  initialDraft?: TransformEditorDraft;
  onDraftChange?: (draft: TransformEditorDraft) => void;
  scopeLabel?: string;
  initialLayout?: TransformLayoutDraft;
  onLayoutChange?: (value: TransformLayoutDraft) => void;
  inputs?: {
    id: string;
    name: string;
    sourceNumber?: string;
    numeric: boolean;
    unit?: string | null;
    scopeLabel?: string;
  }[];
  onRemoveInput?: (id: string) => void;
  editorState?: string;
  onEditorState?: (
    state: string,
    validDraft: TransformEditorDraft | null,
  ) => void;
  reductionOnly?: boolean;
  calculatedRequest?: string;
}) {
  const [restored] = useState<EditorState | undefined>(() => {
    if (!editorState) return undefined;
    try {
      const decoded: EditorState | undefined = JSON.parse(
        editorState,
        (_, value) =>
          value && typeof value === "object" && value.invalidNumber === true
            ? Number.NaN
            : value,
      );
      return decoded &&
        typeof decoded.name === "string" &&
        typeof decoded.family === "string"
        ? decoded
        : undefined;
    } catch {
      return undefined;
    }
  });
  const [method, setMethod] = useState<TransformRequest["method"] | undefined>(
    restored ? restored.method : initialDraft?.method,
  );
  const initialGroups =
    initialDraft?.method.kind === "category_merge"
      ? Object.entries(
          initialDraft.method.mapping.reduce<
            Record<
              string,
              { from_code: string; to_code: string; label?: string | null }[]
            >
          >((all, item) => {
            (all[item.to_code] ??= []).push(item);
            return all;
          }, {}),
        ).map(([id, items]) => ({
          id,
          name: items![0].label ?? id,
          members: items!.map((item) => item.from_code),
        }))
      : [];
  const [groups, setGroups] = useState(initialLayout?.groups ?? initialGroups);
  const [selected, setSelected] = useState<string[]>(
    initialLayout?.selected ?? [],
  );
  const [nextGroup, setNextGroup] = useState(initialLayout?.nextGroup ?? 1);
  const [dragOver, setDragOver] = useState<string>();
  const [helpOpen, setHelpOpen] = useState(false);
  const palette = [
    "#477b69",
    "#6a66a3",
    "#a36b34",
    "#3d7b9c",
    "#a05774",
    "#6e7937",
  ];
  const groupColor = (id: string): CSSProperties =>
    ({
      "--category-color":
        palette[
          Math.max(
            0,
            groups.findIndex((group) => group.id === id),
          ) % palette.length
        ],
    }) as CSSProperties;
  const addGroup = () => {
    let sequence = nextGroup;
    while (
      codes.some((code) => code.ID === `merged_${sequence}`) ||
      groups.some((group) => group.id === `merged_${sequence}`)
    )
      sequence++;
    let number = 1;
    while (groups.some((group) => group.name === `新类别${number}`)) number++;
    setGroups([
      ...groups,
      { id: `merged_${sequence}`, name: `新类别${number}`, members: [] },
    ]);
    setNextGroup(sequence + 1);
  };
  const addMembers = (target: string, members: string[]) => {
    const valid = [...new Set(members)];
    if (
      !valid.length ||
      valid.some((id) => !codes.some((code) => code.ID === id))
    )
      return;
    setGroups((old) =>
      old.map((group) => ({
        ...group,
        members:
          group.id === target
            ? [...new Set([...group.members, ...valid])]
            : group.members.filter((id) => !valid.includes(id)),
      })),
    );
    setSelected((old) => old.filter((id) => !valid.includes(id)));
  };
  const startCategoryDrag = (event: DragEvent, id: string) => {
    event.dataTransfer.setData(
      "application/x-grammosaic-category",
      JSON.stringify(selected.includes(id) ? selected : [id]),
    );
    event.dataTransfer.effectAllowed = "move";
  };
  const [basis] = useState<"variable" | "common_sample">(
    restored?.basis ?? initialDraft?.estimation_basis ?? "variable",
  );
  const [name, setName] = useState(restored?.name ?? initialDraft?.name ?? "");
  const [family, setFamily] = useState<TransformFamily>(
    restored?.family ??
      (initialDraft
        ? initialDraft.method.kind === "reduction"
          ? "reduction"
          : ["formula", "composite"].includes(initialDraft.method.kind)
            ? "combine"
            : ["affine", "numeric", "bin"].includes(initialDraft.method.kind)
              ? "numeric"
              : "category"
        : ""),
  );
  const lastLayout = useRef({ groups, selected, nextGroup });
  useEffect(() => {
    const last = lastLayout.current;
    // Selecting original categories is a preview until a group is changed.
    if (last.groups === groups && last.nextGroup === nextGroup) return;
    lastLayout.current = { groups, selected, nextGroup };
    onLayoutChange?.(lastLayout.current);
  }, [groups, selected, nextGroup, onLayoutChange]);
  // Browsing other tools must not replace the current rule. A specific tool
  // selection, unlike opening its family, starts a new edit.
  const [browsing, setBrowsing] = useState<Exclude<TransformFamily, "">>();
  const ruleFamily =
    (reductionOnly ? "reduction" : family) ||
    (inputs.length > 1 ? "combine" : numeric ? "numeric" : "category");
  const activeFamily = browsing ?? ruleFamily;
  const operation = browsing ? "" : method?.kind ?? "";
  const operations = {
    category: ["category_merge", "binary", "category_order", "category_score"],
    numeric: ["affine", "numeric", "bin"],
    combine: ["formula", "composite"],
    reduction: ["reduction"],
  }[activeFamily];
  const reductionAlgorithm = inputs.every((input) => input.numeric)
    ? "pca"
    : inputs.every((input) => !input.numeric)
      ? "mca"
      : "famd";
  const actualMethod =
    method?.kind === "category_merge"
      ? {
          kind: "category_merge" as const,
          mapping: groups.flatMap((group) =>
            group.members.map((from_code) => ({
              from_code,
              to_code: group.id,
              label: group.name.trim(),
            })),
          ),
        }
      : method;
  const semanticDraft = actualMethod
    ? {
        method: actualMethod,
        estimation_basis:
          actualMethod.kind === "reduction"
            ? ("common_sample" as const)
            : basis,
        name: name.trim() || null,
      }
    : undefined;
  const serialized = JSON.stringify(semanticDraft);

  const tools = useRef<HTMLDivElement>(null);
  const commonScope = inputs.every(
    (input) => input.scopeLabel === inputs[0]?.scopeLabel,
  )
    ? inputs[0]?.scopeLabel
    : undefined;
  const chooseOperation = (kind: string) => {
    const defaults: Record<string, TransformRequest["method"]> = {
      reduction: { kind: "reduction", algorithm: reductionAlgorithm },
      category_merge: { kind: "category_merge", mapping: [] },
      binary: { kind: "binary", selected_codes: [] },
      category_order: {
        kind: "category_order",
        ordered_codes: codes.map((c) => c.ID),
      },
      category_score: {
        kind: "category_score",
        scores: codes.map((c) => ({ code: c.ID, score: Number.NaN })),
      },
      affine: { kind: "affine", multiplier: 1, offset: 0, unit: unit ?? "" },
      numeric: { kind: "numeric", function: "ln" },
      bin: { kind: "bin", cutpoints: [] },
      formula: {
        kind: "formula",
        expression: "",
        unit: unit ?? "",
      },
      composite: { kind: "composite", mode: "mean", unit: unit ?? "" },
    };
    if (kind) {
      setFamily(activeFamily);
      setBrowsing(undefined);
      setMethod(defaults[kind]);
    } else {
      setBrowsing(activeFamily);
    }
    if (inputs.length && (!operation || !kind)) {
      // The list and the compact picker replace each other.
      requestAnimationFrame(() =>
        tools.current
          ?.querySelector<HTMLElement>(
            ".transform-tool select, .transform-start button",
          )
          ?.focus(),
      );
    }
    if (kind === "category_merge" && !groups.length) addGroup();
  };
  const [sourceOpen, setSourceOpen] = useState(false);
  const [distributionInput, setDistributionInput] = useState(
    inputs[0]?.id ?? "",
  );
  const counts = originalCategoryCounts(source?.descriptive);
  function draftIssue() {
    if (!actualMethod) return;
    if (reductionOnly && actualMethod.kind !== "reduction")
      return "请选择降维工具。";
    if (
      actualMethod.kind === "reduction" &&
      (inputs.length < 2 || actualMethod.algorithm !== reductionAlgorithm)
    ) {
      return "请核对输入类型，并为至少两项输入重新选择降维方法。";
    }
    if (actualMethod.kind === "category_merge") {
      if (!groups.length) return "请先新建目标类别。";
      if (groups.some((group) => !group.name.trim()))
        return "请填写每个目标类别的名称。";
      if (
        new Set(groups.map((group) => group.name.trim())).size !== groups.length
      )
        return "目标类别的名称不能重复。";
      if (
        groups.some(
          (group) =>
            !group.members.length ||
            group.members.some((id) => !codes.some((code) => code.ID === id)),
        )
      ) {
        return "每个目标类别至少需要一个有效的原类别。";
      }
    }
    if (actualMethod.kind === "formula" && !actualMethod.expression.trim())
      return "请输入公式。";
    if (actualMethod.kind === "binary" && !actualMethod.selected_codes.length)
      return "请选择至少一个事件类别。";
    if (
      actualMethod.kind === "bin" &&
      (!actualMethod.cutpoints.length ||
        !actualMethod.cutpoints.every(
          (value, i, array) =>
            Number.isFinite(value) && (i === 0 || value > array[i - 1]),
        ))
    )
      return "请按从小到大的顺序输入切点，数值不能重复。";
    if (
      actualMethod.kind === "composite" &&
      actualMethod.mode === "weighted_mean" &&
      (!actualMethod.weights?.length ||
        !actualMethod.weights.every(
          (value) => Number.isFinite(value) && value >= 0,
        ) ||
        !actualMethod.weights.some((value) => value > 0))
    )
      return "权重不能为负，至少一项须大于 0。";
    if (!finiteParameters(actualMethod))
      return actualMethod.kind === "category_score"
        ? "请为每个类别填写有效分数。"
        : "请填写有效的数值参数。";
  }
  const issue = draftIssue();
  const methodValid = !!actualMethod && !issue;
  useEffect(() => {
    if (semanticDraft && methodValid) onDraftChange?.(semanticDraft);
  }, [serialized, methodValid, onDraftChange]);
  // Loading a saved rule or regenerating its preview is not a new edit.
  const lastEdit = useRef({ method, name, family, basis, groups });
  useEffect(() => {
    const prior = lastEdit.current;
    if (
      !onEditorState ||
      (method === prior.method && name === prior.name &&
        family === prior.family && basis === prior.basis && groups === prior.groups)
    ) return;
    lastEdit.current = { method, name, family, basis, groups };
    const state = JSON.stringify(
      {
        method: actualMethod,
        name,
        family,
        basis,
      },
      (_, value) =>
        typeof value === "number" && !Number.isFinite(value)
          ? { invalidNumber: true }
          : value,
    );
    onEditorState(state, methodValid ? (semanticDraft ?? null) : null);
  }, [
    method,
    name,
    family,
    basis,
    groups,
    serialized,
    methodValid,
    onEditorState,
    restored,
  ]);
  return (
    <fieldset
      className="transform-editor"
      aria-label="变量加工"
      disabled={busy}
    >
      {!!inputs.length && (
        <section className="transform-inputs" aria-label="加工输入">
          <div className="transform-input-heading">
            <strong>加工材料（{inputs.length} 项）</strong>
            {commonScope && <span>{commonScope}</span>}
          </div>
          <div className="transform-input-list">
            {inputs.map((input, i) => (
              <div key={input.id}>
                {operation === "formula" && (
                  <span className="transform-input-key">x{i + 1}</span>
                )}
                <div className="transform-input-caption">
                  <strong>{input.name}</strong>
                  {(input.sourceNumber ||
                    (!commonScope && input.scopeLabel) ||
                    input.unit || sources?.[input.id]?.variables[0]) && (
                    <small>
                      {[
                        input.sourceNumber,
                        measurementType(sources?.[input.id]?.variables[0]?.distribution_kind),
                        !commonScope && input.scopeLabel,
                        input.unit,
                      ]
                        .filter(Boolean)
                        .join("　")}
                    </small>
                  )}
                </div>
                {onRemoveInput && inputs.length > 1 && (
                  <button
                    type="button"
                    aria-label={`移除加工输入 ${input.name}`}
                    onClick={() => onRemoveInput(input.id)}
                  >
                    <Icon name="close" size={14} />
                  </button>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
      <div className="transform-tools" ref={tools}>
        <div className="transform-methods">
          {!reductionOnly && (
            <div
              className="view-segment transform-families"
              role="group"
              aria-label="加工方法类别"
            >
              {[
                ["category", "类别整理"],
                ["numeric", "测量表示"],
                ["combine", "指标构造"],
                ["reduction", operationLabel.reduction],
              ]
                .filter(
                  ([id]) =>
                    id === "combine" ||
                    (id === "reduction" && inputs.length >= 2) ||
                    (inputs.length <= 1 &&
                      ((id === "numeric" && numeric) ||
                        (id === "category" && !numeric))),
                )
                .map(([id, label]) => (
                  <button
                    type="button"
                    key={id}
                    aria-pressed={activeFamily === id}
                    onClick={() =>
                      setBrowsing(id === ruleFamily ? undefined : id as typeof browsing)
                    }
                  >
                    {label}
                  </button>
                ))}
            </div>
          )}
          {!inputs.length && (
            <strong>
              {sourceName}
              {unit ? ` · ${unit}` : ""}
            </strong>
          )}
          {(!inputs.length || operation) && (
            <label className="transform-tool">
              加工工具
              <select
                aria-label="加工工具"
                value={operation}
                onChange={(e) => chooseOperation(e.target.value)}
              >
                <option value="">选择加工工具…</option>
                {operations.map((kind) => (
                  <option key={kind} value={kind}>
                    {operationLabel[kind]}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        {!operation && !!inputs.length && (
          <section className="transform-start" aria-label="选择加工工具">
            <h3>选择加工工具</h3>
            {operations.map((kind) => (
              <button
                key={kind}
                type="button"
                onClick={() => chooseOperation(kind)}
              >
                <strong>{operationLabel[kind]}</strong>
                <span>
                  {kind === "formula" && inputs.length === 1
                    ? "用 x1 表示输入，例如用 x1 * 100 换算比例。"
                    : operationHints[kind]}
                </span>
                <Icon name="chevron-right" size={16} />
              </button>
            ))}
            <small>
              {inputs.length > 1 && inputs.some(item => !item.numeric) &&
                "类别编号不表示数量。要用类别计算数值指标，请先明确各类别的赋分。"}
              新变量将单独保存，原始输入保持不变。
            </small>
          </section>
        )}
      </div>
      {operation && (
        <>
          <div className="transform-estimation-context">
            {semanticDraft?.estimation_basis === "common_sample" && (
              <span>只使用各项材料都有有效值的对象</span>
            )}
            <button
              className="text-button"
              type="button"
              aria-expanded={helpOpen}
              onClick={() => setHelpOpen(!helpOpen)}
            >
              加工规则与范围
            </button>
            {operation !== "category_merge" && (
              <button
                className="text-button"
                type="button"
                aria-expanded={sourceOpen}
                onClick={() => setSourceOpen(!sourceOpen)}
              >
                原分布
              </button>
            )}
          </div>
          {helpOpen && (
            <aside className="transform-help" aria-label="加工规则与范围说明">
              {method?.kind === "numeric" && method.function === "ln"
                ? "自然对数只接受有限正值；零和负值标为无法加工，不加常数。"
                : operation === "category_merge"
                  ? "单成员目标用于重命名／重编码，多成员目标用于合并。未加入目标的原类别保留，缺失状态不参与合并。"
                  : "只处理有效原观察，缺失不插补；无定义或非有限计算结果单独计数。估计参数生成后固定，改变观察范围不会重估。"}
              <p>计算范围：{scopeLabel}</p>
            </aside>
          )}
          {operation !== "category_merge" && sourceOpen && (
            <section className="transform-source-reading">
              {inputs.length > 1 && (
                <label>
                  分布预览轴
                  <select
                    aria-label="查看原输入分布"
                    value={distributionInput}
                    onChange={(event) =>
                      setDistributionInput(event.target.value)
                    }
                  >
                    {inputs.map((input) => (
                      <option key={input.id} value={input.id}>
                        {input.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <TransformDistribution
                value={
                  inputs.length > 1
                    ? (sources?.[distributionInput]?.descriptive
                        ?.variables[0] ??
                      source?.descriptive?.variables.find(
                        (value) => value.variable_id === distributionInput,
                      ))
                    : source?.descriptive?.variables[0]
                }
                label={
                  inputs.length > 1
                    ? `原分布 · ${inputs.find((input) => input.id === distributionInput)?.name}`
                    : "原分布"
                }
                unit={
                  inputs.length > 1
                    ? (sources?.[distributionInput]?.variables[0]?.measurement
                        ?.value_domain.unit ??
                      source?.variables.find(
                        (value) => value.variable_id === distributionInput,
                      )?.measurement?.value_domain.unit)
                    : unit
                }
              />
            </section>
          )}
          {operation === "category_merge" && (
            <div className="category-merge-workbench">
              <div className="category-merge-picker">
                <div className="category-column-heading">
                  <strong>原类别</strong>
                  <span className="category-selection-count">
                    {selected.length > 0 ? `已选 ${selected.length}` : ""}
                  </span>
                  {selected.length > 0 && (
                    <button
                      type="button"
                      aria-label="取消类别选择"
                      title="取消类别选择"
                      onClick={() => setSelected([])}
                    >
                      <Icon name="close" size={15} />
                    </button>
                  )}
                </div>
                <small>
                  {counts &&
                    `${counts.valid.toLocaleString("zh-CN")} ${counts.unit}有值`}
                </small>
                <div className="category-merge-options">
                  {codes.map((code) => {
                    const group = groups.find((item) =>
                      item.members.includes(code.ID),
                    );
                    return (
                      <label
                        key={code.ID}
                        className={`category-merge-option${group ? " is-assigned" : ""}`}
                        style={group ? groupColor(group.id) : undefined}
                        draggable={!busy}
                        onDragStart={(event) =>
                          startCategoryDrag(event, code.ID)
                        }
                      >
                        <input
                          type="checkbox"
                          aria-label={`选择原类别 ${code.Name ?? code.ID}`}
                          checked={selected.includes(code.ID)}
                          onChange={(event) =>
                            setSelected(
                              event.target.checked
                                ? [...selected, code.ID]
                                : selected.filter((id) => id !== code.ID),
                            )
                          }
                        />
                        <span>{code.Name ?? code.ID}</span>
                        <span
                          className="category-source-count"
                          title="当前范围原对象计数"
                        >
                          {counts
                            ? (counts.byCode.get(code.ID) ?? 0).toLocaleString(
                                "zh-CN",
                              )
                            : "—"}
                        </span>
                        {group && (
                          <small className="category-destination">
                            <i aria-hidden="true" />
                            {group.name || "未命名"}
                          </small>
                        )}
                      </label>
                    );
                  })}
                </div>
              </div>
              <div className="category-targets" aria-label="分组工作区">
                <div className="category-column-heading">
                  <strong>目标类别</strong>
                  <button
                    type="button"
                    aria-label="新增目标类别"
                    title="新增目标类别"
                    onClick={addGroup}
                  >
                    <Icon name="plus" size={17} />
                  </button>
                </div>
                <small>草稿映射 · 未分配的类别保留原值</small>
                {groups.map((group, index) => (
                  <section
                    role="group"
                    className={`category-merge-group${dragOver === group.id ? " is-drag-over" : ""}`}
                    key={group.id}
                    aria-label={`目标类别 ${group.name || index + 1}`}
                    style={groupColor(group.id)}
                    onDragOver={(event) => {
                      if (
                        !busy &&
                        event.dataTransfer.types.includes(
                          "application/x-grammosaic-category",
                        )
                      ) {
                        event.preventDefault();
                        event.dataTransfer.dropEffect = "move";
                        setDragOver(group.id);
                      }
                    }}
                    onDragLeave={(event) => {
                      if (
                        !event.currentTarget.contains(
                          event.relatedTarget as Node | null,
                        )
                      )
                        setDragOver(undefined);
                    }}
                    onDrop={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      setDragOver(undefined);
                      if (busy) return;
                      try {
                        const ids: unknown = JSON.parse(
                          event.dataTransfer.getData(
                            "application/x-grammosaic-category",
                          ),
                        );
                        if (
                          Array.isArray(ids) &&
                          ids.every((id) => typeof id === "string")
                        )
                          addMembers(group.id, ids);
                      } catch {
                        /* Unrelated or malformed drops do not alter the mapping. */
                      }
                    }}
                  >
                    <header className="category-target-heading">
                      <i className="category-color-dot" aria-hidden="true" />
                      <input
                        aria-label={`目标类别名称 ${index + 1}`}
                        placeholder="类别名称"
                        value={group.name}
                        aria-invalid={
                          !group.name.trim() ||
                          groups.some(
                            (other) =>
                              other.id !== group.id &&
                              other.name.trim() === group.name.trim(),
                          )
                        }
                        onChange={(event) =>
                          setGroups(
                            groups.map((item) =>
                              item.id === group.id
                                ? { ...item, name: event.target.value }
                                : item,
                            ),
                          )
                        }
                      />
                      <button
                        type="button"
                        aria-label={`删除目标类别 ${group.name || index + 1}`}
                        title={`删除目标类别 ${group.name || index + 1}`}
                        onClick={() =>
                          setGroups(
                            groups.filter((item) => item.id !== group.id),
                          )
                        }
                      >
                        <Icon name="trash" size={16} />
                      </button>
                    </header>
                    <div className="category-merge-members">
                      {group.members.map((id) => (
                        <span
                          key={id}
                          draggable={!busy}
                          onDragStart={(event) => startCategoryDrag(event, id)}
                        >
                          {codes.find((code) => code.ID === id)?.Name ?? id}
                          <button
                            type="button"
                            aria-label={`移出成员 ${codes.find((code) => code.ID === id)?.Name ?? id}`}
                            title={`移出成员 ${codes.find((code) => code.ID === id)?.Name ?? id}`}
                            onClick={() =>
                              setGroups(
                                groups.map((item) =>
                                  item.id === group.id
                                    ? {
                                        ...item,
                                        members: item.members.filter(
                                          (member) => member !== id,
                                        ),
                                      }
                                    : item,
                                ),
                              )
                            }
                          >
                            <Icon name="close" size={13} />
                          </button>
                        </span>
                      ))}
                      {group.members.length === 0 && (
                        <div className="category-empty-drop">
                          <Icon name="plus" size={18} />
                          <span>拖入类别</span>
                        </div>
                      )}
                    </div>
                    <button
                      className="category-add-selected"
                      type="button"
                      aria-label={`加入此类 ${group.name || index + 1}`}
                      disabled={!selected.length}
                      onClick={() => addMembers(group.id, selected)}
                    >
                      <Icon name="arrow-right" size={15} />
                      加入此类{selected.length ? ` · ${selected.length}` : ""}
                    </button>
                    {!group.name.trim() && (
                      <small className="category-config-error">
                        填写类别名称
                      </small>
                    )}
                  </section>
                ))}
              </div>
            </div>
          )}
          {method && (
            <ProcessingControls
              method={method}
              setMethod={setMethod}
              codes={codes}
              counts={counts}
              inputs={inputs}
            />
          )}
          <div className="transform-command-bar">
            <label>
              产物名称
              <input
                aria-label="产物名称"
                placeholder="可选"
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </label>
            <button
              className={
                serialized === calculatedRequest ? undefined : "primary"
              }
              title={
                operation === "reduction"
                  ? "保存降维计算，再选择要保存为材料的成分"
                  : "保留原材料，另存为新材料"
              }
              type="button"
              disabled={!methodValid}
              onClick={() => semanticDraft && execute(semanticDraft)}
            >
              {operation === "reduction"
                ? generating
                  ? "正在计算降维…"
                  : serialized === calculatedRequest
                    ? "重新计算降维"
                    : "计算降维"
                : generating
                  ? "正在生成…"
                  : "生成并保存到研究"}
            </button>
            <small className="transform-draft-status" aria-live="polite">
              {issue ||
                (!generating &&
                  (operation === "reduction"
                    ? "计算后可选择要保存到研究的成分。"
                    : "另存为新材料，原材料和已有分析不变。"))}
            </small>
          </div>
        </>
      )}
    </fieldset>
  );
}

export function transformScopeLabel(scope?: ExplorationQuery | null) {
  return (
    [
      scope?.society_areas?.length
        ? `社会 Area：${scope.society_areas.join("、")}`
        : "",
      scope?.family_roots?.length
        ? `语系：${scope.family_roots.join("、")}`
        : "",
      scope?.glottocodes?.length ? `语言：${scope.glottocodes.join("、")}` : "",
      scope?.excluded_family_roots?.length
        ? `排除语系：${scope.excluded_family_roots.join("、")}`
        : "",
      scope?.excluded_society_areas?.length
        ? `排除社会 Area：${scope.excluded_society_areas.join("、")}`
        : "",
    ]
      .filter(Boolean)
      .join("；") || "全部原范围"
  );
}

function SavedTransformMethod({
  method,
}: {
  method: TransformSummary["method"];
}) {
  switch (method.kind) {
    case "code":
      return (
        <p>原代码生成的测量：{method.artifact_name}。保留当次输入与原产物。</p>
      );
    case "category_merge":
      return (
        <ul>
          {method.mapping.map((item) => (
            <li key={item.from_code}>
              {item.from_code} → {item.label ?? item.to_code}
            </li>
          ))}
        </ul>
      );
    case "binary":
      return (
        <p>
          事件类别：{method.selected_codes.join("、")}；其余有效类别记为非事件。
        </p>
      );
    case "category_order":
      return <p>类别次序：{method.ordered_codes.join(" → ")}</p>;
    case "category_score":
      return (
        <ul>
          {method.scores.map((item) => (
            <li key={item.code}>
              {item.code}：{item.score}
            </li>
          ))}
        </ul>
      );
    case "affine":
      return (
        <p>
          原值 × {method.multiplier} + {method.offset}；单位：{method.unit}
        </p>
      );
    case "numeric":
      return (
        <p>
          {method.function === "ln" ? "自然对数，底数 e" : "常用对数，底数 10"}
          ；只对有限正值计算。
        </p>
      );
    case "bin":
      return (
        <p>
          分界点：{method.cutpoints.map(formatNumber).join("、")}；左开右闭。
        </p>
      );
    case "formula":
      return (
        <p>
          公式：{method.expression}；单位：{method.unit}
        </p>
      );
    case "composite":
      return (
        <p>
          合成方式：
          {
            {
              sum: "求和",
              mean: "平均",
              weighted_mean: "加权平均",
              count: "计数",
              any: "任一满足",
              all: "全部满足",
            }[method.mode]
          }
          {method.weights
            ? `；按输入顺序的权重：${method.weights.map(formatNumber).join("、")}`
            : ""}
          {method.unit ? `；单位：${method.unit}` : ""}
        </p>
      );
    case "reduction":
      return (
        <p>
          {method.algorithm.toUpperCase()}；沿用原计算的中心、尺度与成分系数。
        </p>
      );
  }
}

export function TransformProvenance({
  product,
  research,
  inputNames,
  showDefinition = true,
}: {
  product: TransformSummary;
  research: string;
  inputNames?: string[];
  showDefinition?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const saved = useObjectRead(
    expanded ? JSON.stringify([research, product.measurement]) : null,
    (signal) =>
      workspaceApi.transformProduct(research, product.measurement.id, signal),
  );
  const [codeOpen, setCodeOpen] = useState(false);
  const codeMethod = product.method.kind === "code" ? product.method : null;
  const code = useObjectRead(
    codeOpen && codeMethod
      ? JSON.stringify([research, codeMethod.run_id])
      : null,
    (signal) => codeApi.read(research, codeMethod!.run_id, signal),
  );
  if (codeMethod)
    return (
      <section className="transform-provenance" aria-label="代码测量来源">
        <p>
          <strong>代码生成测量</strong> · {product.name}
        </p>
        {showDefinition && product.definition && <p>{product.definition}</p>}
        <p>保存原执行中的测量与实际输入；取用此材料不会重新运行代码。</p>
        <button
          className="text-button"
          type="button"
          onClick={() => setCodeOpen(true)}
        >
          查看原代码与产物
        </button>
        {codeOpen && (
          <Modal
            title="测量的原代码与产物"
            layout="reading"
            close={() => setCodeOpen(false)}
          >
            <ReadFeedback label="原代码与产物" {...code} />
            {code.value && (
              <CodeRunReading
                run={code.value}
                artifactName={codeMethod.artifact_name}
              />
            )}
          </Modal>
        )}
      </section>
    );
  const parameters = product.fixed_parameters ?? {};
  const scope = product.estimation_scope;
  const inputLabel = (id: string) => {
    const index = product.input_variable_ids.indexOf(id);
    return (
      product.input_materials?.find((item) => item.measurement.id === id)
        ?.name ??
      inputNames?.[index] ??
      id
    );
  };
  return (
    <section className="transform-provenance" aria-label="固定参数与来源">
      {showDefinition && product.definition && <p>{product.definition}</p>}
      <div className="transform-source-chain">
        <div>
          <small>原材料</small>
          {product.input_variable_ids.map((id) => (
            <strong key={id}>{inputLabel(id)}</strong>
          ))}
        </div>
        <span aria-hidden="true">→</span>
        <div>
          <small>操作与固定参数</small>
          <strong>{operationLabel[product.method.kind]}</strong>
          {product.method.kind === "numeric" &&
            product.method.function === "ln" && (
              <p>底数 e；只对有限正值取自然对数。</p>
            )}
          {product.method.kind === "reduction" && (
            <p>
              {product.method.algorithm.toUpperCase()} · 成分{" "}
              {String(parameters.component)} · 原计算参数固定
            </p>
          )}
          {product.method.kind === "category_merge" && (
            <p>已保存原类别到新类别的固定映射。</p>
          )}
        </div>
        <span aria-hidden="true">→</span>
        <div>
          <small>新材料</small>
          <strong>{product.name}</strong>
        </div>
      </div>
      <p>
        原估计范围：{transformScopeLabel(scope)}。
        {scope?.sample_variables?.length
          ? `要求这些材料都有值：${scope.sample_variables.map(inputLabel).join("、")}。`
          : ""}
      </p>
      <p>
        保存的加工计数：
        {Object.entries(product.counts)
          .map(([key, count]) => `${sampleReason(key)} ${count}`)
          .join("；")}
      </p>
      <p>改变查看范围会保留原有参数。如需重新估计，请另存一份加工结果。</p>
      <button
        className="text-button"
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
      >
        查看保存的加工依据
      </button>
      {expanded && (
        <>
          <ReadFeedback label="保存的加工依据" {...saved} />
          {saved.value && (
            <>
              <p>{saved.value.definition.definition}</p>
              <p>
                {estimationDescription(saved.value)}；
                {applicationDescription(saved.value.application_members)}；
                输出观察：{saved.value.observations.length}；单位：
                {saved.value.definition.value_domain.unit ?? "原来源未提供"}
              </p>
              <SavedTransformMethod method={saved.value.command.method} />
              {parameters.mapping != null &&
                typeof parameters.mapping === "object" && (
                  <ul aria-label="保存的完整类别映射">
                    {Object.entries(parameters.mapping).map(
                      ([code, target]) => {
                        const labels = parameters.labels as
                          | Record<string, string>
                          | undefined;
                        return (
                          <li key={code}>
                            {code} →{" "}
                            {labels?.[String(target)] ?? String(target)}
                          </li>
                        );
                      },
                    )}
                  </ul>
                )}
              {Array.isArray(parameters.features) && (
                <table>
                  <caption>固定的输入中心、尺度与成分系数</caption>
                  <thead>
                    <tr>
                      <th>输入</th>
                      <th>中心</th>
                      <th>尺度</th>
                      <th>系数</th>
                    </tr>
                  </thead>
                  <tbody>
                    {parameters.features.map((item, index) => {
                      const feature = item as {
                        variable_id: string;
                        label: string;
                        center: number;
                        scale: number;
                      };
                      const axes = parameters.components as number[][];
                      const input = product.input_variable_ids.indexOf(
                        feature.variable_id,
                      );
                      const name = inputNames?.[input];
                      return (
                        <tr key={index}>
                          <th>
                            {name && name !== feature.label
                              ? `${name} · ${feature.label}`
                              : feature.label}
                          </th>
                          <td>{formatNumber(feature.center)}</td>
                          <td>{formatNumber(feature.scale)}</td>
                          <td>
                            {axes?.[Number(parameters.component) - 1]?.[index]}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
