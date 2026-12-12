import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { codeApi, type CodeArtifact } from "../../shared/api/code";
import {
  ResearchElement,
  requestResearchAttachment,
} from "../../shared/ResearchElement";
import { CodeArtifactPreview } from "./CodeArtifactPreview";
import type { BoundTable, TableExploration } from "./chartMemberTables";
import type { ResearchObjectReference } from "../../shared/api/workspace";

export function NativeSourceTable({
  researchId,
  runId: chartRun,
  name: chartName,
  rowIndices,
  plotGroups,
  member,
  expanded,
  onExpand,
  onReference,
  onExplore,
  children,
}: {
  researchId: string;
  runId: string;
  name: string;
  rowIndices: number[];
  plotGroups?: TableExploration["groups"];
  expanded?: boolean;
  onExpand?: (open: boolean) => void;
  onReference?: (reference: ResearchObjectReference | null) => void;
  onExplore?: (sample: TableExploration, trigger: HTMLButtonElement) => void;
  children?: ReactNode;
  member?: BoundTable & { key: string; glottocodeColumn?: string | null; label?: string; scopeLabel?: string; memberUnit?: string | null;
    companion?: BoundTable; groups?: {label: string; rows: number[]}[] };
}) {
  const id = useId();
  const region = useRef<HTMLDivElement>(null);
  const controls = useRef<HTMLDivElement>(null);
  const [localOpen, setOpen] = useState(false);
  const open = expanded ?? localOpen;
  const [plotForMember, setPlotForMember] = useState<string>();
  const target = plotForMember === member?.key ? undefined : member;
  const empty = target?.rows.length === 0;
  const runId = target?.runId ?? chartRun;
  const name = target?.name ?? chartName;
  const [source, setSource] = useState<{ runId: string; artifact: CodeArtifact; text: string }>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (open && (empty || source?.runId !== runId || source.artifact.name !== name)) {
      onReference?.(null);
    }
  }, [open, empty, source, runId, name, !!onReference]);
  useEffect(() => {
    if (open) {
      region.current?.focus({ preventScroll: true });
      controls.current?.scrollIntoView?.({ block: "nearest" });
    }
  }, [open]);
  useEffect(() => {
    if (!open || empty) return;
    const controller = new AbortController();
    const signal = controller.signal;
    setSource(undefined);
    setError("");
    void codeApi.read(researchId, runId, signal).then(async (run) => {
      const artifact = run.artifacts?.find((item) => item.name === name);
      if (!artifact) throw new Error("找不到原始数表。");
      const text = await codeApi.text(artifact.url, signal);
      if (!signal.aborted) setSource({ runId, artifact, text });
    }).catch((cause: Error) => {
      if (!signal.aborted) setError(cause.message);
    });
    return () => controller.abort();
  }, [open, empty, researchId, runId, name]);
  const reference = { kind: "code", run_id: runId, artifact_name: name, ...(target ? { row_indices: target.rows } : {}) } as const;
  const caption = target?.scopeLabel ? `查看${target.scopeLabel}（${target.rows.length} 条）`
    : target ? `查看所选成员 · ${target.rows.length} 条` : "查看原始数表";
  return (
    <>
      <div className="native-source-actions" ref={controls}>
        {children}
        <ResearchElement
          researchId={researchId}
          reference={empty ? null : reference}
          label={open ? "返回图表" : caption}
          controls={id}
          expanded={open}
          onOpen={() => {
            (onExpand ?? setOpen)(!open);
            if (open) requestAnimationFrame(() => {
              const root = controls.current?.closest(".native-code-view");
              const target = root?.querySelector<SVGElement>('[data-source-row][aria-pressed="true"]') ??
                root?.querySelector<SVGElement>('.native-code-chart svg');
              target?.focus({ preventScroll: true });
            });
          }}
        />
        {target?.memberUnit && <span>记录单位为{target.memberUnit}</span>}
        {!empty && <button
          type="button"
          className="cite-table"
          title={target ? "所选成员记录" : "整表"}
          onClick={() => requestResearchAttachment(researchId, reference)}
        >
          {target ? `引用全部 ${target.rows.length} 条` : "引用整表"}
        </button>}
      </div>
      <div
        id={id}
        ref={region}
        className="source-table-region"
        role="region"
        aria-label="原始数表"
        tabIndex={-1}
        hidden={!open}
      >
        {open && member && (
          <select aria-label="核对的数表" title={name} value={target ? "member" : "plot"} onChange={event => setPlotForMember(event.target.value === "plot" ? member.key : undefined)}>
            <option value="member">{member.scopeLabel ?? "成员表"} · {member.name}（{member.rows.length} 条）</option>
            <option value="plot">绘图原表 · {chartName}</option>
          </select>
        )}
        {open && (empty ? <p>该范围有 0 条成员记录。</p> : error ? (
          <p role="alert">{error}</p>
        ) : source?.runId === runId && source.artifact.name === name ? (
          <CodeArtifactPreview
            key={JSON.stringify([runId, name, target?.key])}
            name={name}
            mediaType="text/csv"
            text={source.text}
            url={source.artifact.url}
            researchId={researchId}
            runId={runId}
            rowIndices={target ? undefined : rowIndices}
            visibleRowIndices={target?.rows}
            companion={target?.scopeLabel ? undefined : target?.companion}
            groups={target ? (target.scopeLabel ? undefined : target.groups) : plotGroups}
            onExplore={onExplore && ((sample, trigger) => {
              const label = [target?.label, target?.scopeLabel, sample.label].filter(Boolean).join(" · ");
              onExplore({ ...sample, label }, trigger);
            })}
            onReference={onReference}
            glottocodeColumn={target?.glottocodeColumn}
            memberUnit={target?.memberUnit ?? undefined}
            locateSelection
          />
        ) : (
          <p role="status">正在读取原始数表…</p>
        ))}
      </div>
    </>
  );
}
