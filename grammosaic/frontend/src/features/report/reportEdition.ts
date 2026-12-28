import type { ReportSummary } from "../../shared/api/report";
import type { components } from "../../shared/api/generated";

type VersionedReport = {
  id: string;
  edition?: components["schemas"]["ReportEditionRef"] | null;
  primary?: ReportSummary["primary"];
};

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

export const deliveredOn = (report: Pick<VersionedReport, "edition"> & { created_at: string }) =>
  report.edition?.delivered_at ?? report.created_at;

export function currentEdition<T extends VersionedReport>(reports: readonly T[], item?: T | null) {
  if (!item?.edition) return;
  const work = item.edition.work_id;
  return reports.reduce((current, candidate) => {
    const next = candidate.edition;
    return next && next.work_id === work && next.number > current.edition!.number
      ? candidate : current;
  }, item);
}

export function defaultReport(reports: ReportSummary[]) {
  const first = reports.find(item => item.primary) ?? reports[0];
  return currentEdition(reports, first) ?? first;
}

export function versionLabel(reports: readonly VersionedReport[], item: VersionedReport) {
  const version = item.edition;
  if (!version) return "";
  const later = currentEdition(reports, item)?.id !== item.id;
  const label = version.number > 1 || later ? `第 ${version.number} 版` : "";
  return [item.primary && !later && "主要报告", later && "旧版", label].filter(Boolean).join("　");
}

/** Keep the order of works. Within one work, order only by its assigned edition number. */
export function byWork<T extends VersionedReport>(reports: readonly T[]) {
  const groups = new Map<string, T[]>();
  for (const item of reports) {
    const key = item.edition ? "work:" + item.edition.work_id : "document:" + item.id;
    const group = groups.get(key) ?? [];
    group.push(item);
    groups.set(key, group);
  }
  return Array.from(groups.values()).flatMap(versions =>
    versions.sort((a, b) => (b.edition?.number ?? 0) - (a.edition?.number ?? 0)),
  );
}

type TitledReport = VersionedReport & { title: string };

/** Dates and local name disambiguators are reading aids, never destinations or edition numbers. */
export function editionCaption(
  reports: readonly TitledReport[], item: TitledReport,
) {
  const version = versionLabel(reports, item);
  if (!item.edition) return version;
  const work = item.edition.work_id;
  const others = reports.flatMap(r =>
    r.title === item.title && r.edition && r.edition.work_id !== work ? [r.edition] : [],
  );
  if (!others.length) return version;
  const date = (stamp?: string | null) => stamp ? reportDate(stamp) : "";
  const stamp = date(item.edition.delivered_at);
  if (others.some(other => date(other.delivered_at) === stamp)) {
    const names = [...new Set([work, ...others.map(r => r.work_id)])].sort();
    return [version, "同名作品 " + (names.indexOf(work) + 1)].filter(Boolean).join("　");
  }
  return [version, stamp].filter(Boolean).join("　");
}

export function reportProductLabel(
  products: readonly components["schemas"]["DeliveryArtifact"][], id: string,
  known: readonly TitledReport[] = [],
) {
  const reports = [...products
    .filter(p => p.target.kind === "report" && p.edition)
    .map(p => ({ id: p.target.id, edition: p.edition, title: p.label })), ...known];
  const item = reports.find(r => r.id === id);
  return item ? editionCaption(reports, item) : "";
}

/** The displayed date is a reading aid. Only the report id identifies the edition. */
export function reportCaption(report: Pick<ReportSummary, "title" | "edition" | "created_at">) {
  return [reportDate(deliveredOn(report)), report.title || "研究报告"].join("　");
}
