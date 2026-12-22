import { useMemo, useState } from "react";
import { codeApi, type NativeView } from "../../shared/api/code";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { requestResearchAttachment } from "../../shared/ResearchElement";
import type { FigureReference } from "./chartMemberTables";
import { csvRows } from "./csvRows";
import { samplingScale } from "./resampling";
import "./sampling-result.css";

type Measure = NonNullable<NativeView["chart"]["measure"]>;
type Series = NonNullable<Measure["posterior_draws"]>[number];

export function parsePosterior(text: string, source: Series) {
  const [fields, ...rows] = csvRows(text);
  if (!fields || !rows.length) throw new Error("原表中没有抽取记录。");
  function index(name?: string | null) {
    if (!name) return -1;
    const i = fields.indexOf(name);
    if (i < 0 || i !== fields.lastIndexOf(name))
      throw new Error("无法确认原始列 " + name);
    return i;
  }
  const value = index(source.value_column),
    id = index(source.draw_column);
  const lhs = index(source.focal_column),
    rhs = index(source.reference_column);
  return rows.map((row, i) => {
    const number = row[value]?.trim();
    return {
      index: i,
      label: row[id] || String(i + 1),
      value: row[value],
      first: row[lhs],
      second: row[rhs],
      estimate: number && Number.isFinite(+number) ? +number : null,
    };
  });
}

export function PosteriorDraws({
  source,
  research,
  figure,
  measure,
}: {
  source: Series;
  research: string;
  figure: FigureReference;
  measure: Measure;
}) {
  const [open, toggle] = useState(false);
  const [chosen, choose] = useState(0);
  const [selected, select] = useState<number>();
  const run = source.run_id ?? figure.run_id;
  const key = JSON.stringify([research, run, source]);
  const result = useObjectRead(open ? key : null, async (signal) =>
    parsePosterior(
      await codeApi.text(
        codeApi.fileUrl(research, run, source.artifact_name),
        signal,
      ),
      source,
    ),
  );
  const draws = result.value;
  const histogram = useMemo(() => {
    if (!draws) return;
    const scale = samplingScale(draws, []);
    if (!scale) return;
    const bars = Array.from({ length: scale.bins }, () => [] as number[]);
    let missing = 0;
    draws.forEach((d) => {
      if (d.estimate != null) bars[scale.bin(d.estimate)].push(d.index);
      else missing++;
    });
    return {
      bars,
      scale,
      top: Math.max(...bars.map((b) => b.length)),
      missing,
    };
  }, [draws]);
  const current = draws?.[chosen];
  const hasComponents = source.focal_column && source.reference_column;
  const part = selected != null ? histogram?.bars[selected] : undefined;
  const selectedPosition = part ? part.indexOf(chosen) : chosen;
  const size = part?.length ?? draws?.length ?? 0;
  return (
    <details
      className="posterior-reader"
      onToggle={(e) => toggle(e.currentTarget.open)}
    >
      <summary>核对同一次模型抽取</summary>
      <ReadFeedback label="抽取原表" {...result} />
      {draws && current && (
        <>
          <p>
            共 {draws.length.toLocaleString("zh-CN")}{" "}
            次模型抽取，每次保留同一组参数下的结果。
            {histogram?.missing
              ? histogram.missing + " 次缺少可绘数值，仍可逐行查看。"
              : ""}
          </p>
          {histogram && (
            <>
              <div className="sampling-bins" aria-label="模型抽取的数值分布">
                {histogram.bars.map((indices, i) => {
                  const { lo, hi, bins } = histogram.scale;
                  const position = (k: number) =>
                    Number((lo + ((hi - lo) * k) / bins).toPrecision(5));
                  const label =
                    position(i) +
                    " 至 " +
                    position(i + 1) +
                    "，" +
                    indices.length +
                    " 次";
                  return (
                    <button
                      type="button"
                      key={i}
                      aria-label={label}
                      title={label}
                      disabled={!indices.length}
                      aria-pressed={selected === i}
                      onClick={() => {
                        select(i);
                        choose(indices[0]);
                      }}
                    >
                      <i
                        style={{
                          height: (100 * indices.length) / histogram.top + "%",
                        }}
                      />
                    </button>
                  );
                })}
              </div>
              <div className="sampling-axis">
                <span>{Number(histogram.scale.lo.toPrecision(5))}</span>
                <span>
                  {part
                    ? "选中 " + part.length + " 次"
                    : "点击柱子查看这个范围内的抽取"}
                </span>
                <span>{Number(histogram.scale.hi.toPrecision(5))}</span>
              </div>
            </>
          )}
          <div className="sampling-controls">
            <button
              type="button"
              disabled={selectedPosition <= 0}
              onClick={() => choose(part?.[selectedPosition - 1] ?? chosen - 1)}
            >
              上一次
            </button>
            <label>
              原表第{" "}
              <input
                aria-label="定位模型抽取的原行"
                type="number"
                min={1}
                max={draws.length}
                value={chosen + 1}
                onChange={(e) => {
                  const n = Number(e.target.value) - 1;
                  if (draws[n]) {
                    choose(n);
                    select(undefined);
                  }
                }}
              />{" "}
              行
            </label>
            <button
              type="button"
              disabled={selectedPosition >= size - 1}
              onClick={() => choose(part?.[selectedPosition + 1] ?? chosen + 1)}
            >
              下一次
            </button>
            <button
              type="button"
              className="text-button"
              onClick={() =>
                requestResearchAttachment(
                  research,
                  {
                    kind: "code",
                    run_id: run,
                    artifact_name: source.artifact_name,
                    row_indices: [chosen],
                  },
                  figure,
                )
              }
            >
              引用本次抽取和图中估计
            </button>
            {part && (
              <button type="button" onClick={() => select(undefined)}>
                查看全部抽取
              </button>
            )}
          </div>
          <dl aria-live="polite">
            {source.draw_column && (
              <div>
                <dt>抽取编号</dt>
                <dd>{current.label}</dd>
              </div>
            )}
            {hasComponents && (
              <>
                <div>
                  <dt>{measure.focal || source.focal_column}</dt>
                  <dd>{current.first || "未保存"}</dd>
                </div>
                <div>
                  <dt>{measure.reference || source.reference_column}</dt>
                  <dd>{current.second || "未保存"}</dd>
                </div>
              </>
            )}
            <div>
              <dt>
                {measure.unit === "ratio"
                  ? "比值"
                  : measure.unit === "percentage_points"
                    ? "差值（百分点）"
                    : measure.unit === "difference"
                      ? "差值"
                      : "抽取值"}
              </dt>
              <dd>{current.value || "未保存"}</dd>
            </div>
          </dl>
          {!hasComponents && measure.reference && (
            <p>此范围的原表只关联了比较结果，没有关联两边各自的预测。</p>
          )}
        </>
      )}
    </details>
  );
}
