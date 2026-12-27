import type { ScientificReading, ResultSource } from "../../shared/api/code";
import { formatNumber } from "../../shared/formatNumber";
import "./auxiliary-reading.css";

type Item = ScientificReading["items"][number];
const rules = {
  strict: "在训练资料中，新增变量必须覆盖基准能预测的全部记录，才有资格入选。留出时只比较双方都能预测的记录。",
  expanded: "只看实际用上新增变量的记录。这里的差异不能推广到全部留出记录。",
  strategy: "逐条尝试用新增变量预测。未选中变量或用不上时沿用固定基准，这些记录也计入比较。",
};

export function isAuxiliary(item: Item) {
  return item.kind === "auxiliary_prediction" && Object.hasOwn(rules, item.key);
}

function count(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

export function AuxiliaryReading({item, open}: {item: Item; open?: (source: ResultSource) => void}) {
  const {point, baseline, alternative, paired, held_out, units, fallback, unsupported, no_selection} = item.values;
  const members = item.relations.filter(source => source.role === "members");
  const unit = item.labels?.units === "不同社会记录数" ? "社会记录"
    : item.labels?.units === "不同语言记录数" ? "语言记录" : "原始对象";
  const scored = count(paired) && paired > 0;
  const amount = <strong>{paired} 次</strong>;
  return <>
    <p>{rules[item.key as keyof typeof rules]}</p>
    <div className="prediction-explanation auxiliary-reading">
      {scored && item.point_status === "reported" && typeof point === "number" && Number.isFinite(point) &&
        <p>与固定基准相比，平均概率平方误差
          <strong title={String(point)}>{point === 0 ? "相同" :
            (point < 0 ? "降低 " : "增加 ") + formatNumber(Math.abs(point))}</strong>
          {typeof baseline === "number" && typeof alternative === "number" &&
            <>（基准 {formatNumber(baseline)}，方案 {formatNumber(alternative)}）</>}。
        </p>}
      {count(paired) && <p>
        {count(held_out) && <>留出 {held_out} 次，</>}成对评分{" "}
        {open && scored && members.length === 1 && members[0].row_indices?.length === paired ?
          <button type="button" aria-label={`查看成对评分的 ${paired} 条原始记录`}
            onClick={() => open(members[0])}>{amount}</button> : amount}
        {scored && count(units) && <>，涉及 {units} 个不同{unit}</>}。
      </p>}
      {item.key === "strategy" && <p className="auxiliary-coverage">
        {count(no_selection) && <span>未选中新增变量 {no_selection} 次</span>}
        {count(fallback) && <span>选中后退回基准 {fallback} 次</span>}
        {count(unsupported) && <span>基准无法预测 {unsupported} 次</span>}
      </p>}
    </div>
  </>;
}
