import { Icon } from "../../shared/Icon";
import type { ReportDelivery, PathTarget } from "../../shared/api/workspace";
import { currentEdition, deliveredOn, reportDate, versionLabel } from "./reportEdition";
import "./research-delivery.css";

export function ResearchDelivery({ value, onOpen }: {
  value: ReportDelivery;
  onOpen: (target: PathTarget) => void;
}) {
  const reading = {
    id: value.report_id,
    title: value.title,
    created_at: value.created_at,
    edition: value.edition,
  };
  const editions = value.latest_report ? [reading, value.latest_report] : [reading];
  const latest = currentEdition(editions, reading);
  const newer = latest && latest.id !== reading.id ? latest : null;
  const label = versionLabel(editions, reading);
  const delivered = deliveredOn(reading);
  return (
    <section className="research-delivery" aria-label="研究报告">
      <header>
        <div className="research-delivery-heading">
          <span className="research-delivery-symbol"><Icon name="book" size={20} /></span>
          <div className="research-delivery-caption">
            <strong className="research-delivery-title" title={reading.title}>{reading.title}</strong>
            <div className="research-delivery-meta">
              <span>{value.closure_status === "needs_review" ? "交付时的判断待核对"
                : ["superseded", "retired"].includes(value.closure_status)
                  ? "交付后的判断有更新" : "正式交付"}</span>
              {label && <span>{label}</span>}
              <time dateTime={delivered}>{reportDate(delivered)}</time>
            </div>
          </div>
        </div>
        <button type="button" className="primary" onClick={() => onOpen({ kind: "report", id: reading.id })}>
          {newer ? "阅读交付时的版本" : "阅读研究报告"}
        </button>
      </header>
    </section>
  );
}
