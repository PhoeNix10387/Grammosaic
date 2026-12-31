import { useState } from "react";
import { type Location, Relations, useTrace } from "../features/evidence/EvidenceReader";
import { codeLocator } from "../features/evidence/codeLocator";
import type { Dossier } from "../features/research-history/InquiryDossier";
import type { InquiryOverview, ResearchObjectReference } from "../shared/api/workspace";
import { ReadFeedback } from "../shared/ReadFeedback";

export type DeskSource = {
  title: string;
  target: Location;
};

export function judgmentSource(
  detail?: Dossier,
  inquiry?: InquiryOverview | null,
): DeskSource | undefined {
  const record = detail?.record ?? detail?.combined;
  if (record) return { title: "判断依据", target: { kind: "record", id: record } };
  if (detail?.comparison) {
    const item = inquiry?.items.find((entry) => entry.id === detail.comparison);
    if (item) return {
      title: "比较依据",
      target: { kind: "inquiry", id: item.id, version: String(item.version) },
    };
  }
}

export function selectedSource(
  reference?: ResearchObjectReference | null,
  citation = false,
): DeskSource | undefined {
  if (reference?.kind !== "code" || !reference.artifact_name) return;
  const { selection_ids, row_indices } = reference;
  const selected = !!(selection_ids?.length || row_indices?.length);
  if (!selected && !citation) return;
  return {
    title: selected ? "选区依据" : "原件依据",
    target: {
      kind: "code", id: reference.run_id, artifact_name: reference.artifact_name,
      ...codeLocator(reference),
    },
  };
}

const labels = {
  numerator: "分子",
  denominator: "分母",
  remainder: "分母中其余",
  excluded: "未纳入",
  records: "已选",
};

export type DeskEvidenceProps = {
  source: DeskSource;
  inspect: (where: Location) => void;
};

export function DeskEvidence({
  source: { target },
  research, refresh, inspect,
}: DeskEvidenceProps & { research: string; refresh: string }) {
  const [all, setAll] = useState(false);
  const read = useTrace(research, target, refresh);
  const trace = read.value;
  const inputs = trace?.inputs?.filter((item) => item.role !== "available" && item.role !== "unknown") ?? [];
  const uncertain = trace?.inputs?.filter((item) => item.role === "unknown") ?? [];
  const members = target.member_focus;
  const multiple = (target.selection_ids?.length ?? 0) > 1;
  const rows = (where: NonNullable<Location["member_focus"]>, indices: number[], label: string) => {
    if (!indices.length) return <span>{label}记录 0 行</span>;
    const original: Location | undefined = where.upload
      ? {kind:"upload", id:where.upload.file_id, version:where.upload.sha256, row_indices:indices}
      : where.run_id && where.artifact_name
        ? {kind:"code", id:where.run_id, artifact_name:where.artifact_name, row_indices:indices}
        : undefined;
    return original && (
      <button type="button" onClick={() => inspect(original)}>
        {label}记录 {indices.length} 行
      </button>
    );
  };
  return (
    <section className="desk-evidence" data-desk-reader="evidence" aria-label="当前内容的依据">
      <div className="desk-evidence-actions">
        <button type="button" onClick={() => inspect(target)}>查看完整依据与引用</button>
        {members && rows(members, members.row_indices, multiple && members.role === "numerator"
          ? "各组合并后的命中" : labels[members.role])}
        {members?.reference_rows?.length && members.role !== "denominator"
          ? rows(members, members.reference_rows, multiple ? "各组合并后的参照" : "完整分母") : null}
      </div>
      {members && multiple && <p>合并名单只统计原表行数，各组的分子和分母须分别核对。</p>}
      <ReadFeedback label="当前依据" {...read} />
      {trace && (inputs.length ? <>
        <Relations
          heading={target.kind === "report" ? "报告引用的原件" : "直接依据"}
          links={all ? inputs : inputs.slice(0, 4)}
          select={inspect}
        />
        {inputs.length > 4 && <button type="button" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "收起" : "查看其余 " + (inputs.length - 4) + " 项"}
        </button>}
        {!!trace.member_page?.next_offset && <small>打开完整依据可继续翻查来源成员。</small>}
      </> : !uncertain.length && <p>未登记这项内容的直接依据。</p>)}
      {uncertain.map((item, i) => <p key={i}>{item.label}</p>)}
    </section>
  );
}
