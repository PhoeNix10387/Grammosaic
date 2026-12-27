import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import {
  codeApi,
  type NativeView,
  type CodeArtifact,
} from "../../shared/api/code";

import { Icon } from "../../shared/Icon";
import { ApiError, operationId } from "../../shared/api/client";

type Definition = Omit<
  NativeView,
  "columns" | "rows" | "row_indices" | "x_offsets" | "derived_selections" |
  "generated_selection_ids" | "resolved_key_comparisons" | "linked_rows" | "empty_members"
>;

/** The plotted records survive a change of measure. A rate's operands do not. */
function changeMeasure(value: Definition, y: string, runId: string): Definition {
  const {chart} = value;
  const contribution = chart.contributions;
  const selections = value.selections?.map(mark => ({
    ...mark,
    sources: mark.sources.flatMap(source => {
      if (!source.member_role && !(source.sample_members && contribution &&
        source.artifact_name === contribution.artifact_name &&
        (source.run_id ?? runId) === (contribution.run_id ?? runId))) return [source];
      // One source may also be the selection's only anchor in the plotting CSV.
      if (source.artifact_name !== chart.source.artifact_name ||
          (source.run_id ?? runId) !== (chart.source.run_id ?? runId)) return [];
      const {run_id, artifact_name, row_indices} = source;
      return [{run_id, artifact_name, row_indices}];
    }),
  }));
  return {
    ...value, selections, key_comparisons: [], comparison_refs: [],
    chart: {
      ...chart, y, measure: null, contributions: null, y_label: null,
      denominator_columns: [], category_labels: {}, group_labels: {},
      member_links: chart.member_links?.filter(link => !link.member_role),
      lower: null, upper: null,
    },
  };
}

export type ChartSaved = (artifact: CodeArtifact) => void | Promise<void | (() => void)>;
type Attempt = {
  definition: Definition;
  body: Parameters<typeof codeApi.saveChart>[2];
};

/** Editing creates a new immutable view; original records and discussions stay intact. */
export function NativeChartEditor({
  researchId,
  runId,
  columns,
  rows,
  initialOffsets,
  initial,
  onSaved,
  close,
  renderPreview,
}: {
  researchId: string;
  runId: string;
  columns: string[];
  rows: string[][];
  initialOffsets?: number[] | null;
  initial: Definition;
  onSaved: ChartSaved;
  close: () => void;
  renderPreview: (draft: NativeView) => ReactNode;
}) {
  const [value, setValue] = useState(initial);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [unknown, setUnknown] = useState<Attempt>();
  const [stored, setStored] = useState<{ definition: Definition; artifact: CodeArtifact }>();
  const latest = useRef(value);
  useLayoutEffect(() => { latest.current = value; }, [value]);
  const changed = !!stored && JSON.stringify(stored.definition) !== JSON.stringify(value);
  const [tab, setTab] = useState("数据映射");
  const form = useRef<HTMLFormElement>(null);
  useLayoutEffect(() => {
    form.current?.focus({ preventScroll: true });
    form.current?.scrollIntoView?.({ block: "start", inline: "nearest" });
  }, []);
  const update = (patch: Partial<Definition["chart"]>) =>
    setValue({ ...value, chart: { ...value.chart, ...patch } });
  const originalCategories = (column: string) => [
    ...new Set(rows.map((row) => row[columns.indexOf(column)])),
  ];
  const categoryScatter = value.chart.kind === "scatter" && value.chart.x_scale === "category";
  const categorical =
    value.chart.kind === "bar" || value.chart.kind === "point_interval" || categoryScatter;
  const keys = value.chart.point_key;
  const amplitude = categoryScatter ? value.chart.x_jitter || 0 : 0;
  const originalAmplitude = initial.chart.x_jitter || 0;
  const useOriginalOffsets = !!initialOffsets && originalAmplitude > 0 &&
    (keys ?? null) === (initial.chart.point_key ?? null);
  const [jitter, setJitter] = useState<{ amplitude: number; keys: string | null; offsets: number[] }>();
  useEffect(() => {
    if (!amplitude || useOriginalOffsets || !globalThis.crypto?.subtle) return;
    let current = true;
    const column = keys ? columns.indexOf(keys) : -1;
    const encoder = new TextEncoder();
    void Promise.all(rows.map((row, index) =>
      crypto.subtle.digest("SHA-256", encoder.encode(row[column] ?? String(index)))
        .then((hash) => amplitude * (2 * new DataView(hash).getUint32(0) / 0xffffffff - 1)),
    )).then((offsets) => {
      if (current) setJitter({ amplitude, keys: keys ?? null, offsets });
    }).catch(() => {
      if (current) setJitter(undefined);
    });
    return () => { current = false; };
  }, [amplitude, keys, columns, rows, useOriginalOffsets]);
  const numericFields = [
    ...(!categorical ? [value.chart.x] : []),
    value.chart.y,
    ...(value.chart.kind === "point_interval" ? [value.chart.lower, value.chart.upper] : []),
  ];
  const numericIndices = numericFields.map((field) => columns.indexOf(field ?? ""));
  const validMapping = columns.includes(value.chart.x) && rows.length > 0 &&
    numericIndices.every((index) => index >= 0) &&
    rows.every((row) => numericIndices.every((index) =>
      row[index]?.trim() && Number.isFinite(Number(row[index])),
    )) &&
    (value.chart.kind !== "point_interval" || rows.every((row) => {
      const [y, lower, upper] = numericIndices.map((index) => Number(row[index]));
      return lower <= y && y <= upper;
    }));
  const offsets = useOriginalOffsets
    ? initialOffsets.map((offset) => offset * (amplitude / originalAmplitude))
    : jitter?.amplitude === amplitude && jitter.keys === (keys ?? null)
      ? jitter.offsets : undefined;
  const tabs = [
    "数据映射",
    "文字标注",
    ...(categorical || value.chart.group ? ["顺序与图例"] : []),
  ];
  return (
    <form
      className="chart-editor"
      aria-label="原生图形设置"
      ref={form}
      tabIndex={-1}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || event.nativeEvent.isComposing) return;
        event.preventDefault();
        event.stopPropagation();
        if (!saving && !unknown) close();
      }}
      onSubmit={async (e) => {
        e.preventDefault();
        if (saving) return;
        // An uncertain save is retried byte for byte. Never put later edits under
        // the old operation id, even if only one label changed.
        const attempt = unknown ?? {
          definition: value,
          body: { ...value, operation_id: operationId(), ...(stored && {
            replaces: {run_id: runId, artifact_name: stored.artifact.name},
          }) },
        };
        setSaving(true);
        setError("");
        let artifact = !unknown && !changed ? stored?.artifact : undefined;
        try {
          artifact ??= await codeApi.saveChart(researchId, runId, attempt.body);
          setUnknown(undefined);
          setStored({definition: attempt.definition, artifact});
          const show = await onSaved(artifact);
          if (form.current && JSON.stringify(latest.current) === JSON.stringify(attempt.definition)) {
            close();
            show?.();
          }
        } catch (cause) {
          if (artifact) {
            setError("图形已保存，刷新成果失败。可以重新打开已保存的图形。");
          } else if (cause instanceof ApiError && cause.status >= 400 && cause.status < 500 && cause.status !== 408) {
            setUnknown(undefined);
            setError(cause.message);
          } else {
            setUnknown(attempt);
          }
        } finally {
          setSaving(false);
        }
      }}
    >
      <header className="chart-editor-bar">
        <nav aria-label="绘图设置">
        {tabs.map((name) => (
          <button
            key={name}
            type="button"
            aria-pressed={tab === name}
            onClick={() => setTab(name)}
          >
            {name}
          </button>
        ))}
        </nav>
        <div className="chart-editor-actions">
          <button type="button" disabled={saving} onClick={close}>
            {unknown ? "关闭编辑" : stored && changed ? "放弃后续修改" : "取消"}
          </button>
          <button type="submit" className="primary" disabled={saving} formNoValidate={!!unknown}>
            {saving ? "正在保存…" : unknown ? "核对上次保存" : stored && !changed ? "打开已保存的图形" : "保存图形"}
          </button>
        </div>
        {unknown ? <p role="status">尚未确认「{unknown.definition.title}」是否保存。核对时只补交当时的版本，保留之后的修改。</p>
          : !saving && changed && <p role="status">已保存「{stored?.definition.title}」，当前修改尚未保存。</p>}
        {error && <p role="alert">{error}</p>}
      </header>
      <div className="chart-editor-grid" hidden={tab !== "数据映射"}>
        <label>
          图形形式
          <select
            value={value.chart.kind}
            onChange={(e) => {
              const kind = e.target.value as Definition["chart"]["kind"];
              update({
                kind,
                ...(kind !== "scatter" && {x_scale: null, x_jitter: 0, point_key: null}),
                ...(value.chart.measure?.posterior_draws && kind !== "point_interval" &&
                  {measure: {...value.chart.measure, posterior_draws: null}}),
              });
            }}
          >
            <option value="bar">条形图</option>
            <option value="point_interval">点区间图</option>
            <option value="scatter">散点图</option>
            <option value="line">线图</option>
          </select>
        </label>
        {value.chart.kind === "scatter" && (
          <label>
            横轴类型
            <select
              value={categoryScatter ? "category" : "numeric"}
              onChange={(e) => {
                const category = e.target.value === "category";
                update({
                  x_scale: category ? "category" : "numeric",
                  category_order: category ? originalCategories(value.chart.x) : [],
                  category_labels: {},
                  x_jitter: category ? 0.2 : 0,
                  point_key: null,
                });
              }}
            >
              <option value="numeric">数值</option>
              <option value="category">原始类别</option>
            </select>
          </label>
        )}
        {(
          [
            "x",
            "y",
            "group",
            ...(value.chart.kind === "point_interval"
              ? (["lower", "upper"] as const)
              : []),
          ] as const
        ).map((field) => (
          <label key={field}>
            {
              {
                x: "横轴列",
                y: "纵轴列",
                group: "分组列",
                lower: "区间下界",
                upper: "区间上界",
              }[field]
            }
            <select
              value={value.chart[field] ?? ""}
              onInvalid={() => setTab("数据映射")}
              required={field !== "group"}
              onChange={(e) => {
                if (field === "y" && e.target.value !== value.chart.y) {
                  setValue(changeMeasure(value, e.target.value, runId));
                  return;
                }
                update({
                  [field]: e.target.value || null,
                  ...(field === "x"
                    ? {
                        category_order: categoryScatter && e.target.value
                          ? originalCategories(e.target.value)
                          : [],
                        category_labels: {},
                      }
                    : field === "group"
                      ? {
                          group_order: [],
                          group_labels: {},
                          color_namespace: "",
                          group_keys: {},
                        }
                      : {}),
                });
              }}
            >
              <option value="">
                {field === "group" ? "不分组" : "选择列"}
              </option>
              {columns.map((column) => (
                <option key={column}>{column}</option>
              ))}
            </select>
          </label>
        ))}
        {value.chart.y !== initial.chart.y && (
          <p role="status">纵轴已更换，请核对标题与说明。原数值的比较和分母不会沿用。</p>
        )}
        {categoryScatter && (
          <>
            <label>
              类别内抖动
              <input
                type="number"
                min="0"
                max="0.45"
                step="0.01"
                value={value.chart.x_jitter ?? 0}
                onInvalid={() => setTab("数据映射")}
                onChange={(e) => update({x_jitter: Number(e.target.value)})}
              />
            </label>
            <label>
              原始对象键
              <select
                value={value.chart.point_key ?? ""}
                onChange={(e) => update({point_key: e.target.value || null})}
              >
                <option value="">不指定</option>
                {columns.map((column) => <option key={column}>{column}</option>)}
              </select>
            </label>
          </>
        )}
      </div>
      <div className="chart-editor-grid" hidden={tab !== "文字标注"}>
        <label>
          图形标题
          <input
            onInvalid={() => setTab("文字标注")}
            required
            value={value.title}
            onChange={(e) => setValue({ ...value, title: e.target.value })}
          />
        </label>
        <label>
          说明
          <input
            value={value.description ?? ""}
            onChange={(e) =>
              setValue({ ...value, description: e.target.value })
            }
          />
        </label>
        <label>
          横轴标题
          <input
            value={value.chart.x_label ?? ""}
            onChange={(e) => update({ x_label: e.target.value || null })}
          />
        </label>
        <label>
          纵轴标题
          <input
            value={value.chart.y_label ?? ""}
            onChange={(e) => update({ y_label: e.target.value || null })}
          />
        </label>
      </div>
      {tab === "顺序与图例" && (
        <div className="chart-editor-order">
          {(["x", "group"] as const).map((field) => {
            const column = value.chart[field];
            if (!column || (field === "x" && !categorical)) return null;
            const order = field === "x" ? "category_order" : "group_order";
            const labels = field === "x" ? "category_labels" : "group_labels";
            const labelValues = value.chart[labels] ?? {};
            const index = columns.indexOf(column);
            const codes = [
              ...new Set([
                ...(value.chart[order] ?? []),
                ...rows.map((row) => row[index]),
              ]),
            ];
            function move(at: number, offset: number) {
              const next = [...codes];
              [next[at], next[at + offset]] = [next[at + offset], next[at]];
              update({ [order]: next });
            }
            return (
              <section key={field}>
                <h4>{field === "x" ? "类别" : "分组"}</h4>
                <ul>
                  {codes.map((code, at) => (
                    <li key={code}>
                      <label>
                        <span title={code}>{code}</span>
                        <input
                          value={Object.hasOwn(labelValues, code) ? labelValues[code] : code}
                          onChange={(e) =>
                            update({
                              [labels]: {
                                ...value.chart[labels],
                                [code]: e.target.value,
                              },
                            })
                          }
                        />
                      </label>
                      {([-1, 1] as const).map((offset) => {
                        const text = (offset === -1 ? "上移 " : "下移 ") + code;
                        return (
                          <button
                            type="button"
                            key={offset}
                            aria-label={text}
                            title={text}
                            disabled={
                              at + offset < 0 || at + offset >= codes.length
                            }
                            onClick={() => move(at, offset)}
                          >
                            <Icon
                              name={
                                offset === -1 ? "chevron-up" : "chevron-down"
                              }
                              size={14}
                            />
                          </button>
                        );
                      })}
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}
          {value.chart.group && (
            <label>
              <input
                type="checkbox"
                checked={value.chart.show_legend ?? true}
                onChange={(e) => update({ show_legend: e.target.checked })}
              />{" "}
              显示图例
            </label>
          )}
        </div>
      )}
      <section className="chart-editor-preview" aria-label="图形预览">
        <h4>图形预览</h4>
        {validMapping ? renderPreview({
          ...value,
          title: value.title.trim() || "未命名图形",
          columns,
          rows,
          row_indices: rows.map((_, index) => index),
          selections: [],
          x_offsets: amplitude ? offsets : undefined,
        }) : <p>请选择与图形形式匹配的列和数值，预览将随设置更新。</p>}
        {validMapping && amplitude > 0 && !offsets && !globalThis.crypto?.subtle && (
          <p>当前浏览器无法在预览中显示类别抖动。</p>
        )}
      </section>
    </form>
  );
}
