import type { ReportSummary } from "../../shared/api/report";

const dateFormat = new Intl.DateTimeFormat("zh-CN", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

export function reportDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : dateFormat.format(date);
}

/** The displayed date is a reading aid. Only the report id identifies the edition. */
export function reportCaption(report: Pick<ReportSummary, "title" | "created_at">) {
  return [reportDate(report.created_at), report.title || "研究报告"].join("　");
}
