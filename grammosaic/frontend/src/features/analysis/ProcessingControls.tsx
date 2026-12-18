import { useEffect, useState } from "react";
import type { TransformRequest } from "../../shared/api/workspace";
function ProcessingField({
  label,
  caption = label,
  value,
  change,
  type,
}: {
  label: string;
  caption?: string;
  value: string | number | undefined;
  change: (value: string) => void;
  type: string;
}) {
  const display =
    typeof value === "number" && !Number.isFinite(value)
      ? ""
      : String(value ?? "");
  const [text, setText] = useState(display);
  useEffect(() => setText(display), [display]);
  return (
    <label>
      {caption}
      <input
        aria-label={label}
        type={type}
        step={type === "number" ? "any" : undefined}
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          change(
            type === "number" && !event.target.value.trim()
              ? "NaN"
              : event.target.value,
          );
        }}
      />
    </label>
  );
}
type Method = TransformRequest["method"];
export function ProcessingControls({
  method,
  setMethod,
  codes,
  counts,
  inputs,
}: {
  method: Method;
  setMethod: (method: Method) => void;
  codes: { ID: string; Name?: string }[];
  counts?: {
    byCode: ReadonlyMap<string, number>;
    valid: number;
    excluded: number;
    unit: string;
  };
  inputs: { id: string; name: string }[];
}) {
  const field = (
    label: string,
    value: string | number | undefined,
    change: (value: string) => void,
    type = "text",
  ) => (
    <ProcessingField
      key={label}
      label={label}
      value={value}
      change={change}
      type={type}
    />
  );
  const select = (
    label: string,
    value: string,
    options: Record<string, string>,
    change: (v: string) => void,
  ) => (
    <label>
      {label}
      <select
        aria-label={label}
        value={value}
        onChange={(e) => change(e.target.value)}
      >
        {Object.entries(options).map(([key, text]) => (
          <option key={key} value={key}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
  const patch = (values: object) =>
    setMethod({ ...method, ...values } as Method);
  const selected =
    method.kind === "binary" && counts && method.selected_codes.length
      ? method.selected_codes.reduce(
          (sum, id) => sum + (counts.byCode.get(id) ?? 0),
          0,
        )
      : undefined;
  return (
    <div className="processing-controls">
      {method.kind === "reduction" && (
        <div className="transform-parameter-bar">
          <strong>{method.algorithm.toUpperCase()}</strong>
          <span>
            {method.algorithm === "pca"
              ? "连续输入 · 均值中心化与标准化"
              : method.algorithm === "mca"
                ? "类别输入 · 完全析取编码"
                : "连续与类别混合输入 · 连续列标准化，类别指示列按频率缩放"}
          </span>
        </div>
      )}
      {method.kind === "affine" && (
        <>
          <output className="processing-equation">
            X′ = {method.multiplier} × X + {method.offset}
          </output>
          {field(
            "倍数",
            method.multiplier,
            (v) => patch({ multiplier: Number(v) }),
            "number",
          )}
          {field(
            "平移量",
            method.offset,
            (v) => patch({ offset: Number(v) }),
            "number",
          )}
          {field("产物单位", method.unit, (v) => patch({ unit: v }))}
        </>
      )}
      {method.kind === "numeric" && (
        <>
          {select(
            "对数底数",
            method.function,
            { ln: "ln(X)", log10: "log₁₀(X)" },
            (v) => patch({ function: v }),
          )}
          <output
            className="processing-equation"
            title="只对有限正值定义；不自动添加常数。"
          >
            X′ = {method.function === "ln" ? "ln(X)" : "log₁₀(X)"}
          </output>
        </>
      )}
      {method.kind === "bin" &&
        field("切点（逗号分隔）", method.cutpoints.join(", "), (v) =>
          patch({
            cutpoints: v
              .split(/[,，]/)
              .map((part) => (part.trim() ? Number(part) : Number.NaN)),
          }),
        )}
      {method.kind === "binary" && (
        <div className="processing-binary-mapping">
          <div className="processing-binary-heading">
            <h3>类别如何编码</h3>
            <span>选中为 1，其余有效类别为 0</span>
          </div>
          {codes.map((code) => (
            <label key={code.ID}>
              <input
                type="checkbox"
                aria-label={`事件类别 ${code.Name ?? code.ID}`}
                checked={method.selected_codes.includes(code.ID)}
                onChange={(e) =>
                  patch({
                    selected_codes: e.target.checked
                      ? [...method.selected_codes, code.ID]
                      : method.selected_codes.filter((id) => id !== code.ID),
                  })
                }
              />
              <span className="processing-category-name">
                {code.Name ?? code.ID}
                {counts && (
                  <small>
                    {(counts.byCode.get(code.ID) ?? 0).toLocaleString("zh-CN")}{" "}
                    {counts.unit}
                  </small>
                )}
              </span>
              <output aria-label={`${code.Name ?? code.ID} 加工后的值`}>
                {method.selected_codes.includes(code.ID) ? 1 : 0}
              </output>
            </label>
          ))}
          {counts && selected !== undefined && (
            <div className="processing-binary-preview" role="status">
              <span>
                {selected.toLocaleString("zh-CN")} {counts.unit}记为 1
              </span>
              <span>
                {(counts.valid - selected).toLocaleString("zh-CN")}{" "}
                {counts.unit}记为 0
              </span>
              {counts.excluded > 0 && (
                <span>
                  另有 {counts.excluded.toLocaleString("zh-CN")} {counts.unit}
                  不参与编码
                </span>
              )}
            </div>
          )}
        </div>
      )}
      {method.kind === "category_score" && (
        <div className="processing-category-rows processing-scores">
          <p>分数决定类别间的数值距离。只需表达先后顺序时，请用类别重排。</p>
          {codes.map((code) => (
            <ProcessingField
              key={code.ID}
              label={`赋分 ${code.Name ?? code.ID}`}
              caption={code.Name ?? code.ID}
              value={method.scores.find((item) => item.code === code.ID)?.score}
              type="number"
              change={(v) =>
                patch({
                  scores: codes.map((c) => ({
                    code: c.ID,
                    score:
                      c.ID === code.ID
                        ? Number(v)
                        : (method.scores.find((item) => item.code === c.ID)
                            ?.score ?? Number.NaN),
                  })),
                })
              }
            />
          ))}
        </div>
      )}
      {method.kind === "category_order" && (
        <ol className="processing-category-rows">
          {method.ordered_codes.map((id, i) => (
            <li key={id}>
              <span aria-hidden="true">{i + 1}</span>
              <span>{codes.find((c) => c.ID === id)?.Name ?? id}</span>
              <button
                type="button"
                aria-label={`上移 ${id}`}
                disabled={i === 0}
                onClick={() => {
                  const order = [...method.ordered_codes];
                  [order[i - 1], order[i]] = [order[i], order[i - 1]];
                  patch({ ordered_codes: order });
                }}
              >
                ↑
              </button>
              <button
                type="button"
                aria-label={`下移 ${id}`}
                disabled={i === method.ordered_codes.length - 1}
                onClick={() => {
                  const order = [...method.ordered_codes];
                  [order[i], order[i + 1]] = [order[i + 1], order[i]];
                  patch({ ordered_codes: order });
                }}
              >
                ↓
              </button>
            </li>
          ))}
        </ol>
      )}
      {method.kind === "formula" && (
        <div className="processing-formula">
          <div className="processing-formula-tools">
            <div className="processing-tokens" aria-label="公式变量">
              {inputs.map((input, i) => (
                <button
                  type="button"
                  key={input.id}
                  aria-label={`${input.name} x${i + 1}`}
                  title={input.name}
                  draggable
                  onDragStart={(e) =>
                    e.dataTransfer.setData("text/plain", `x${i + 1}`)
                  }
                  onClick={() =>
                    patch({ expression: method.expression + ` x${i + 1}` })
                  }
                >
                  x{i + 1}
                </button>
              ))}
            </div>
            <div className="processing-operators" aria-label="公式运算符">
              {["+", "-", "*", "/", "**", "(", ")"].map((op) => (
                <button
                  type="button"
                  key={op}
                  onClick={() =>
                    patch({ expression: method.expression + ` ${op} ` })
                  }
                >
                  {op}
                </button>
              ))}
              <button type="button" onClick={() => patch({ expression: "" })}>
                清空
              </button>
            </div>
          </div>
          <div className="processing-formula-fields">
            <label>
              公式
              <input
                aria-label="加工公式"
                value={method.expression}
                onChange={(e) => patch({ expression: e.target.value })}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  const token = e.dataTransfer.getData("text/plain");
                  if (/^x\d+$/.test(token))
                    patch({ expression: method.expression + ` ${token}` });
                }}
              />
            </label>
            {field("产物单位", method.unit, (v) => patch({ unit: v }))}
          </div>
        </div>
      )}
      {method.kind === "composite" && (
        <>
          {select(
            "组合方式",
            method.mode,
            {
              sum: "总分",
              mean: "均分",
              weighted_mean: "加权分",
              count: "计数（值为 1）",
              any: "任一为 1",
              all: "全部为 1",
            },
            (v) =>
              patch({
                mode: v,
                ...(v === "any" || v === "all" ? { unit: null } : {}),
                ...(v === "weighted_mean"
                  ? { weights: inputs.map(() => 1) }
                  : { weights: null }),
              }),
          )}
          {method.mode === "weighted_mean" && (
            <div className="processing-composite-inputs">
              {inputs.map((input, i) => (
                <div key={input.id}>
                  <span className="transform-input-key">x{i + 1}</span>
                  <span>{input.name}</span>
                  <ProcessingField
                    label={`权重 ${input.name}`}
                    caption="权重"
                    type="number"
                    value={method.weights?.[i] ?? 1}
                    change={(v) =>
                      patch({
                        weights: inputs.map((_, j) =>
                          j === i ? Number(v) : (method.weights?.[j] ?? 1),
                        ),
                      })
                    }
                  />
                </div>
              ))}
            </div>
          )}
          {method.mode !== "any" &&
            method.mode !== "all" &&
            field("产物单位", method.unit ?? "", (v) => patch({ unit: v }))}
          <small title="总分、均分和加权分需有共同指标定义及权重依据；不会自动发现潜在构念。">
            完整输入共同有效。计数、任一和全部要求输入值为 0 或 1。
          </small>
        </>
      )}
    </div>
  );
}
