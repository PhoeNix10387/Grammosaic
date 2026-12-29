import type { ReactNode } from "react";
import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";
import "./sample-estimate.css";

type S = components["schemas"];
type Part = S["EstimatePosition"]["part"];

export function coded(code: string, label?: string) {
  const text = code === "" ? "空字符串" : code;
  return label && label !== code ? text + " " + label : text;
}

export function EstimateFigure({
  result, noun, weights, part, inspect, children,
}: {
  result: S["SampleEstimate"];
  noun: string;
  weights: boolean;
  part?: Part;
  inspect: (part: Part) => void;
  children?: ReactNode;
}) {
  const continuous = result.statistic === "mean";
  const line = continuous ? "均值" : "比例";
  return (
          <figure aria-label={line + "差"} className="estimate-figure">
            <div>
              {result.groups.map((side) => (
                <Side
                  key={side.side}
                  side={side}
                  proportion={!continuous}
                  noun={noun}
                  weighted={weights}
                  part={part}
                  inspect={inspect}
                />
              ))}
            </div>
            <figcaption>
              比较组 − 参照组
              <strong>{difference(result.estimate, !continuous)}</strong>
              {children}
            </figcaption>
          </figure>
  );
}

export function difference(value: number | null, proportion: boolean) {
  if (value == null) return "—";
  const sign = value > 0 ? "+" : "";
  return sign + (proportion ? formatNumber(value * 100) + " 个百分点" : formatNumber(value));
}

function Side({
  side,
  proportion,
  noun,
  weighted,
  part,
  inspect,
}: {
  side: S["EstimateSide"];
  proportion: boolean;
  noun: string;
  weighted: boolean;
  part?: Part;
  inspect: (part: Part) => void;
}) {
  const label = side.side === "reference" ? "参照组" : "比较组";
  const event = side.side === "reference" ? "reference_event" : "comparison_event";
  const value = side.estimate;
  const numerator = formatNumber(side.weighted_numerator);
  return (
    <div className="estimate-side" data-side={side.side}>
      <span>
        <small>{label}</small>
        {coded(side.code, side.label)}
      </span>
      <div className="estimate-measure">
        <b>{value == null ? "—" : proportion ? formatNumber(100 * value) + "%" : formatNumber(value)}</b>
        {proportion && value != null && (
          <div className="estimate-track" aria-hidden="true">
            <span style={{ width: value * 100 + "%" }} />
          </div>
        )}
      </div>
      <div className="estimate-fraction">
        <small>
          {proportion
            ? weighted
              ? "事件权重 / 组内总权重"
              : "事件数 / 总数"
            : weighted
              ? "加权和 / 组内总权重"
              : "总和 / 总数"}
        </small>
        {proportion ? (
          <button
            aria-label={label + "分子 " + numerator}
            aria-pressed={part === event}
            title={String(side.weighted_numerator)}
            onClick={() => inspect(event)}
          >
            {numerator}
          </button>
        ) : (
          <span title={side.weighted_numerator == null ? undefined : String(side.weighted_numerator)}>
            {side.weighted_numerator == null && value != null ? "总和超出数值范围" : numerator}
          </span>
        )}
        {" / "}
        <button
          aria-label={label + "分母 " + formatNumber(side.weight_denominator)}
          aria-pressed={part === side.side}
          title={String(side.weight_denominator)}
          onClick={() => inspect(side.side)}
        >
          {formatNumber(side.weight_denominator)}
        </button>
        <small>
          {weighted && (
            <>
              {proportion && side.event_rows != null ? "事件 " + side.event_rows + " / " : ""}
              {side.rows} {noun}
              {"　"}
            </>
          )}
          {noun === "对" && <>{side.languages} 个语言条目</>}
        </small>
      </div>
    </div>
  );
}
