import { Icon } from "../../shared/Icon";
import type { ReportDelivery, PathTarget } from "../../shared/api/workspace";
import "./research-delivery.css";

export function ResearchDelivery({ value, onOpen }: {
  value: ReportDelivery;
  onOpen: (target: PathTarget) => void;
}) {
  const reading = {
    id: value.report_id,
    title: value.title,
    created_at: value.created_at,
  };
  return (
    <section className="research-delivery" aria-label="研究报告">
      <header>
        <div className="research-delivery-heading">
          <span className="research-delivery-symbol"><Icon name="book" size={20} /></span>
          <div className="research-delivery-caption">
            <strong className="research-delivery-title" title={reading.title}>{reading.title}</strong>
            <div className="research-delivery-meta">
              <span>{["superseded", "retired", "needs_review"].includes(value.closure_status) ? "交付时的结论 · 后续有更新" : "正式报告"}</span>
              <time dateTime={reading.created_at}>{new Date(reading.created_at).toLocaleString("zh-CN", { hour12: false })}</time>
            </div>
          </div>
        </div>
        <button className="primary" onClick={() => onOpen({ kind: "report", id: reading.id })}>
          阅读研究报告
        </button>
      </header>
    </section>
  );
}
