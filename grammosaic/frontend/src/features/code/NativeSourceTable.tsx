import type { ShowReference } from "../../shared/ResearchElement";
import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { NativeView } from "../../shared/api/code";
import { readCodeTable } from "./readCodeTable";
import { ResearchElement, requestResearchAttachment } from "../../shared/ResearchElement";
import { useObjectRead } from "../../shared/useObjectRead";
import { CodeArtifactPreview } from "./CodeArtifactPreview";
import { Icon } from "../../shared/Icon";
import type { BoundTable, TableExploration, FigureReference } from "./chartMemberTables";

type Member = BoundTable & {
  key: string;
  glottocodeColumn?: string | null;
  languageKeyColumn?: string | null;
  chartReference?: FigureReference;
  compare?: TableExploration["compare"];
  label?: string;
  scopeLabel?: string;
  memberUnit?: string | null;
  companion?: BoundTable;
  groups?: { label: string; rows: number[] }[];
  scopes?: { key: string; label: string; rows: number[] }[];
  activeScope?: string;
  chooseScope?: (scope: string) => void;
  figureDenominators?: number[];
};

function MemberScopes({ member, change }: {member: Member; change: (value: string) => void}) {
  const scopes = member.scopes;
  if (!scopes || scopes.length < 2) return null;
  if (scopes.every(s => s.key === "numerator" || s.key === "denominator" || s.key === "remainder"))
    return <div className="member-subsets" role="group" aria-label="成员范围">
      {scopes.map(s => <button type="button" key={s.key} aria-pressed={member.activeScope === s.key}
        onClick={() => change(s.key)}>{s.label} <b>{s.rows.length}</b></button>)}
    </div>;
  return <label className="native-member-choice">成员范围
    <select value={member.activeScope} onChange={event => change(event.target.value)}>
      {scopes.map(s => <option key={s.key} value={s.key}>{s.label}（{s.rows.length} 条）</option>)}
    </select>
  </label>;
}

export function NativeSourceTable({
  researchId, runId: chartRun, name: chartName, rowIndices, plot, plotGroups,
  member, related = [], fixedLabel, plotLabel, onFix, unavailable,
  expanded, paired, onExpand, onReference, onExplore, children,
}: {
  researchId: string;
  runId: string;
  name: string;
  rowIndices: number[];
  plot?: NativeView["chart"];
  plotGroups?: TableExploration["groups"];
  expanded?: boolean;
  paired?: boolean;
  onExpand?: (open: boolean) => void;
  onReference?: ShowReference;
  onExplore?: (sample: TableExploration, trigger: HTMLButtonElement) => void;
  children?: ReactNode;
  member?: Member;
  related?: BoundTable[];
  onFix?: () => void;
  fixedLabel?: string;
  plotLabel?: string;
  unavailable?: string;
}) {
  const id = useId();
  const region = useRef<HTMLDivElement>(null);
  const controls = useRef<HTMLDivElement>(null);
  const [localOpen, setOpen] = useState(false);
  const open = expanded ?? localOpen;
  const [choice, setChoice] = useState<{basis: string; kind: string}>();
  const basis = JSON.stringify([researchId, chartRun, chartName, rowIndices, member?.key, related]);
  useLayoutEffect(() => {
    if (!open || choice?.basis !== basis) setChoice(undefined);
  }, [open, basis, choice]);
  const kind = choice?.basis === basis ? choice.kind : member ? "member" : "plot";
  const extra = kind.startsWith("related:") ? related[Number(kind.slice(8))] : undefined;
  const target = extra || kind === "plot" ? undefined : member;
  const runId = target?.runId ?? extra?.runId ?? chartRun;
  const name = target?.name ?? extra?.name ?? chartName;
  const empty = kind === "member" && target?.rows.length === 0;
  const read = useObjectRead(JSON.stringify([researchId, runId, name]),
    signal => readCodeTable(researchId, runId, name, signal),
    undefined, { enabled: open && !empty, reuseCompleted: true });
  const source = read.value;
  const union = target?.figureDenominators;
  const outside = useMemo(() => {
    if (!source || !union || union.some(i => !source.table.rows[i])) return;
    const inside = new Set(union);
    return source.table.rows.map((_, i) => i).filter(i => !inside.has(i));
  }, [source, union]);
  const rows = kind === "outside" ? outside : kind === "union" ? union : target?.rows ?? extra?.rows;
  const scope = kind === "outside" ? "图中分母外" : kind === "union" ? "合并各组分母" : target?.scopeLabel;
  const entireGroup = kind === "member" && (!scope || target?.scopes?.length === 1);
  const valid = kind === "plot" || (!!rows?.length && (!source || rows.every(i => !!source.table.rows[i])));
  const chartReference = kind === "member" ? target?.chartReference : undefined;
  // A field can be constant within the numerator or its complement precisely
  // because it separates them. Choose columns once against the whole group.
  const columnBasis = kind === "member" && (target?.activeScope === "numerator" || target?.activeScope === "remainder")
    ? target.scopes?.find(scope => scope.key === "denominator")?.rows
    : undefined;
  const reference = valid ? chartReference ?? { kind: "code", run_id: runId, artifact_name: name,
    ...(rows ? { row_indices: rows } : {}) } as const : null;
  useLayoutEffect(() => {
    if (open && (!valid || !source)) onReference?.(null);
  }, [open, valid, source, runId, name, !!onReference]);
  useEffect(() => {
    if (open) {
      region.current?.focus({ preventScroll: true });
      controls.current?.scrollIntoView?.({ block: "nearest" });
    }
  }, [open]);
  const caption = target?.scopeLabel ? `查看${target.scopeLabel}（${target.rows.length} 条）`
    : target ? `查看所选成员（${target.rows.length} 条）` : "查看原始数表";
  const subsets = member && <MemberScopes member={member} change={key => {
    setChoice(undefined);
    member.chooseScope?.(key);
  }} />;
  const total = union && outside && union.length > 0;
  return (
    <>
      <div className="native-source-actions" ref={controls}>
        {children}
        {!open && subsets}
        <ResearchElement
          researchId={researchId}
          reference={reference}
          label={open ? paired ? "收起数表" : "返回图表" : member?.scopes?.length && member.scopes.length > 1 ? "查看名单" : caption}
          controls={id}
          expanded={open}
          onOpen={() => {
            (onExpand ?? setOpen)(!open);
            if (open) {
              setChoice(undefined);
              requestAnimationFrame(() => {
                const root = controls.current?.closest(".native-code-view");
                const mark = root?.querySelector<SVGElement>('[data-source-row][aria-pressed="true"]') ??
                  root?.querySelector<SVGElement>('.native-code-chart svg');
                mark?.focus({ preventScroll: true });
              });
            }
          }}
        />
        {reference && <button type="button" className="cite-table" title={rows ? "所查记录" : "整表"}
          onClick={() => requestResearchAttachment(researchId, reference)}>
          <Icon name="link" size={15} />
          {rows ? `引用全部 ${rows.length} 条` : "引用整表"}
        </button>}
      </div>
      <div id={id} ref={region} className="source-table-region" role="region"
        aria-label="原始数表" tabIndex={-1} hidden={!open}>
        {open && <>
          <div className="sample-table-context">
            <div className="sample-table-title">
              {member || related.length ? (
                <select aria-label="核对的数表" title={name} value={kind}
                  onChange={event => setChoice({basis, kind: event.target.value})}>
                  {member && <option value="member">成员名单{member.memberUnit && `（${member.memberUnit}）`}　{member.name}</option>}
                  {total && <option value="union">合并各组分母（{union.length} 条）</option>}
                  {!!outside?.length && <option value="outside">图中分母外（{outside.length} 条）</option>}
                  <option value="plot">绘图原表　{chartName}</option>
                  {related.map((file, i) => <option key={i} value={"related:" + i}>
                    关联原行　{file.name}（{file.rows.length} 条）
                  </option>)}
                </select>
              ) : <strong title={name}>{name}</strong>}
              {onFix && <button className="text-button" type="button" onClick={onFix}
                title="保留这组对象的依据，切换图上选区时仍可对照"><Icon name="compare" size={15}/> 固定依据</button>}
            </div>
            {fixedLabel && <p className="fixed-scope">固定依据　{fixedLabel}</p>}
            {kind === "member" && <div className="sample-table-scopes">
              {subsets}
              {member?.scopeLabel && !empty && (member.scopes?.length ?? 0) < 2 &&
                <p>{member.scopeLabel}（{member.rows.length} 条）</p>}
              {!!outside?.length && <button type="button" className="text-button"
                onClick={() => setChoice({basis, kind:"outside"})}>
                图中分母外 {outside.length} 条 <Icon name="chevron-right" size={13}/>
              </button>}
            </div>}
            {kind === "outside" ? <p>这些记录未计入图中任何一组的分母。可查阅原行，核对原因。</p>
              : kind === "union" ? <p>合并本图各组的分母，同一原行只计一次。</p>
              : target && !target.glottocodeColumn && !target.languageKeyColumn && !empty ? <p>原表没有指定用于地图和谱系的语言标识。</p>
              : unavailable && <p>{unavailable}</p>}
          </div>
          {empty ? <p>该范围有 0 条成员记录。</p> : read.error ? (
            <p role="alert">{read.error} <button type="button" onClick={read.retry}>重新读取</button></p>
          ) : !source ? <p role="status">正在读取原始数表…</p> : !valid ? (
            <p role="alert">无法核对这组记录的原行，请重新选择范围。</p>
          ) : (
            <CodeArtifactPreview
              key={JSON.stringify([runId, name, kind, member?.key])}
              name={name}
              mediaType="text/csv"
              text={source.text}
              review={{ table: source.table, chart: kind === "plot" ? plot : undefined, columnBasis }}
              url={source.artifact.url}
              researchId={researchId}
              runId={runId}
              rowIndices={kind === "plot" ? rowIndices : undefined}
              rowCaption={kind === "plot" && plotLabel ? { label: plotLabel, fixed: !!fixedLabel } : undefined}
              visibleRowIndices={rows}
              companion={entireGroup ? target?.companion : undefined}
              groups={kind === "plot" ? plotGroups : kind === "member" ? target?.groups : undefined}
              onExplore={onExplore && ((sample, trigger) => {
                const label = [kind === "member" && target?.label, scope, sample.label].filter(Boolean).join("，");
                onExplore({ ...sample, label }, trigger);
              })}
              onReference={onReference}
              glottocodeColumn={target ? target.glottocodeColumn : extra || unavailable ? null : undefined}
              chartReference={chartReference}
              compare={kind === "member" ? target?.compare : undefined}
              languageKeyColumn={target?.languageKeyColumn ?? undefined}
              memberUnit={target?.memberUnit ?? undefined}
              locateSelection
            />
          )}
        </>}
      </div>
    </>
  );
}
