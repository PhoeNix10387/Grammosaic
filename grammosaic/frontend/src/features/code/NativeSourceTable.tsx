import { ResearchElement, requestResearchAttachment, type ShowReference } from "../../shared/ResearchElement";
import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { NativeView } from "../../shared/api/code";
import { filesApi } from "../../shared/api/files";
import { browseCodeTable } from "./readCodeTable";
import { useObjectRead } from "../../shared/useObjectRead";
import { CodeArtifactPreview } from "./CodeArtifactPreview";
import { Icon } from "../../shared/Icon";
import { ReaderPlaceProvider, readerPlaceKey, useReaderPlaces, type FigureTablePlace, type ReaderPlaces } from "../../shared/readerPlace";
import { sameTable, uploadReference, uploadVersion, type BoundTable, type SourceRows, type TableExploration, type FigureReference } from "./chartMemberTables";

type TableCursor = NonNullable<FigureTablePlace["source"]> & {
  controls: ReaderPlaces;
  sha256?: string;
  count?: number;
};

type Member = SourceRows & {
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
  const reasons = scopes.filter(s => s.key.startsWith("excluded:"));
  const main = scopes.filter(s => !s.key.startsWith("excluded:"));
  if (main.every(s => ["numerator", "denominator", "remainder", "excluded", "all"].includes(s.key)))
    return <>
      <div className="member-subsets" role="group" aria-label="成员范围">
        {main.map(s => <button type="button" key={s.key} aria-pressed={member.activeScope === s.key}
          onClick={() => change(s.key)}>{s.label} <b>{s.rows.length}</b></button>)}
      </div>
      {reasons.length > 0 && <label className="native-member-choice">
        <select aria-label="未纳入原因" value={member.activeScope?.startsWith("excluded:") ? member.activeScope : ""}
          onChange={event => change(event.target.value)}>
          <option value="" disabled>按原因核对</option>
          {reasons.map(s => <option key={s.key} value={s.key}>{s.label}（{s.rows.length} 条）</option>)}
        </select>
      </label>}
    </>;
  return <label className="native-member-choice">成员范围
    <select value={member.activeScope} onChange={event => change(event.target.value)}>
      {scopes.map(s => <option key={s.key} value={s.key}>{s.label}（{s.rows.length} 条）</option>)}
    </select>
  </label>;
}

export function NativeSourceTable({
  researchId, runId: chartRun, name: chartName, rowIndices, plot, plotGroups,
  member, overlap, related = [], fixedLabel, plotLabel, onFix, unavailable,
  expanded, panel, paired, onExpand, onReference, onExplore, children,
}: {
  researchId: string;
  runId: string;
  name: string;
  rowIndices: number[];
  plot?: NativeView["chart"];
  plotGroups?: TableExploration["groups"];
  expanded?: boolean;
  panel?: FigureTablePlace;
  paired?: boolean;
  onExpand?: (open: boolean) => void;
  onReference?: ShowReference;
  onExplore?: (sample: TableExploration, trigger: HTMLButtonElement) => void;
  children?: ReactNode;
  member?: Member;
  overlap?: FigureReference;
  related?: (SourceRows & { calculation?: boolean; sourceRowsColumn?: string })[];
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
  const [choice, setChoice] = useState(panel?.source);
  const basis = readerPlaceKey(researchId, chartRun, chartName, rowIndices, member?.key, member?.rows, related,
    overlap?.member_focus?.row_indices);
  useLayoutEffect(() => {
    if (!open || choice?.basis !== basis) setChoice(undefined);
  }, [open, basis, choice]);
  const kind = choice?.basis === basis ? choice.kind : member ? "member" : "plot";
  // Table controls belong to this visit, not every occurrence of a CSV.
  // A fresh citation to the same mark must never inherit old checked rows.
  const places = useReaderPlaces();
  const cursor = useMemo<TableCursor | undefined>(() => {
    if (!panel) return;
    const previous = panel.source as TableCursor | undefined;
    return previous?.basis === basis && previous.kind === kind ? previous : {basis, kind, controls:{}};
  }, [panel, basis, kind]);
  const extra = kind.startsWith("related:") ? related[Number(kind.slice(8))] : undefined;
  const target = extra || kind === "plot" ? undefined : member;
  const file = target ?? extra ?? {runId:chartRun, name:chartName, upload:undefined};
  const {runId, name, upload} = file;
  const empty = (kind === "member" && target?.rows.length === 0) || extra?.rows.length === 0;
  const read = useObjectRead(upload ? null : JSON.stringify([researchId, runId, name]),
    async signal => runId ? browseCodeTable(researchId, runId, name, signal) : undefined,
    undefined, { enabled: open && !empty, reuseCompleted: true });
  const source = read.value;
  const [measured, setMeasured] = useState<{ sha256: string; count: number }>();
  const changed = !!cursor?.sha256 && !!source && cursor.sha256 !== source.artifact.sha256;
  const recordCount = source?.table?.rows.length ??
    (source && source.artifact.sha256 === measured?.sha256 ? measured?.count : cursor?.count);
  useLayoutEffect(() => {
    if (!panel || !cursor) return;
    panel.source = cursor;
    if (source && !changed) {
      cursor.sha256 = source.artifact.sha256;
      cursor.count = recordCount;
    }
  }, [panel, cursor, source, changed, recordCount]);
  const union = target?.figureDenominators;
  const outside = useMemo(() => {
    if (recordCount == null || !union || union.some(i => !Number.isInteger(i) || i < 0 || i >= recordCount)) return;
    const inside = new Set(union);
    return Array.from({length: recordCount}, (_, i) => i).filter(i => !inside.has(i));
  }, [recordCount, union]);
  const shared = overlap?.member_focus?.row_indices;
  const rows = kind === "overlap" ? shared : kind === "outside" ? outside : kind === "union" ? union : target?.rows ?? extra?.rows;
  const uploadScope = upload && rows?.length ? JSON.stringify([researchId,upload,kind,member?.key,rows]) : undefined;
  const [verified, setVerified] = useState<string>();
  const scope = kind === "overlap" ? "共同记录" : kind === "outside" ? "图中参照范围外" : kind === "union" ? "各组参照记录" : target?.scopeLabel;
  const entireGroup = kind === "member" && (!scope || target?.scopes?.length === 1);
  const valid = !changed && (kind === "plot" || (!!rows?.length && (upload
    ? !open || verified === uploadScope : recordCount == null || rows.every(i => Number.isInteger(i) && i >= 0 && i < recordCount))));
  const chartReference = kind === "overlap" ? overlap : kind === "member" ? target?.chartReference : undefined;
  // A field can be constant within the numerator or its complement precisely
  // because it separates them. Choose columns once against the whole group.
  const columnBasis = chartReference?.member_focus?.reference_rows ?? (kind === "member" && (target?.activeScope === "numerator" || target?.activeScope === "remainder")
    ? target.scopes?.find(scope => scope.key === "denominator")?.rows
    : undefined);
  const reference = !valid ? null : chartReference ?? (upload
    ? rows?.length ? uploadReference(upload, rows) : null
    : { kind: "code", run_id: runId, artifact_name: name, ...(rows ? { row_indices: rows } : {}) } as const);
  useLayoutEffect(() => {
    if (open && (empty || (!upload && (!valid || !source)))) onReference?.(null);
  }, [open, empty, valid, source, upload, runId, name, !!onReference]);
  useEffect(() => {
    if (open) {
      // Navigating back can remount this table while the user is typing.
      if (document.activeElement !== document.body && !controls.current?.contains(document.activeElement)) return;
      region.current?.focus({ preventScroll: true });
      controls.current?.scrollIntoView?.({ block: "nearest" });
    }
  }, [open]);
  const caption = target?.scopeLabel ? `查看${target.scopeLabel}（${target.rows.length} 条）`
    : target ? `查看所选成员（${target.rows.length} 条）` : "查看原始数表";
  const subsets = member && <MemberScopes member={member} change={key => {
    if (key === member.activeScope) return;
    setChoice(undefined);
    member.chooseScope?.(key);
  }} />;
  const total = union && (outside || upload) && union.length > 0;
  return (
    <>
      <div className="native-source-actions" ref={controls}>
        {children}
        {!open && subsets}
        {!open && unavailable && <span className="native-code-hint">{unavailable}</span>}
        {!open && member && rowIndices.length > 0 && <button type="button" className="text-button"
          onClick={() => {setChoice({basis, kind:"plot"}); (onExpand ?? setOpen)(true);}}>
          {rowIndices.length === 1 ? "绘图原表第 " + (rowIndices[0]+1) + " 行" : "绘图原表 " + rowIndices.length + " 行"}
        </button>}
        {!open && shared && <button type="button" className="text-button"
          onClick={() => {setChoice({basis, kind:"overlap"}); (onExpand ?? setOpen)(true);}}>
          查看共同记录 {shared.length} 条
        </button>}
        <ResearchElement
          researchId={researchId}
          reference={reference}
          label={open ? paired ? "收起数表" : "返回图表" : member?.scopes?.length && member.scopes.length > 1 ? "查看名单" : caption}
          controls={id}
          expanded={open}
          onOpen={() => (onExpand ?? setOpen)(!open)}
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
                  {shared && <option value="overlap">共同记录（{shared.length} 行）</option>}
                  {total && <option value="union">各组参照记录（{union.length} 行）</option>}
                  {!!outside?.length && <option value="outside">图中参照范围外（{outside.length} 行）</option>}
                  <option value="plot">绘图原表　{chartName}</option>
                  {related.map((file, i) => <option key={i} value={"related:" + i} title={file.sourceRowsColumn}>
                    {file.calculation ? "计算原行" : "关联原行"}　{file.name}（{file.rows.length} 条）
                    {file.sourceRowsColumn && related.some(other => sameTable(other, file) &&
                      other.sourceRowsColumn && other.sourceRowsColumn !== file.sourceRowsColumn) && `，列 ${file.sourceRowsColumn}`}
                    {file.upload ? `，上传原件 · ${uploadVersion(file.upload, related)}`
                      : related.some(other => other.name === file.name && other.runId !== file.runId) && `，运行 ${file.runId}`}
                  </option>)}
                </select>
              ) : <strong title={name}>{name}</strong>}
              {onFix && <button className="text-button" type="button" onClick={onFix}
                title="保留这组对象的依据，切换图上选区时仍可对照"><Icon name="compare" size={15}/> 固定依据</button>}
            </div>
            {upload && <p title={upload.sha256}>上传原件　{upload.filename} · {upload.sha256.slice(0, 8)}　表头为第 1 行</p>}
            {kind === "overlap" && <p>共同记录 {rows?.length} 行，当前参照 {chartReference?.member_focus?.reference_rows?.length} 行。</p>}
            {!extra && plot && (plot.row_unit || plot.measure?.weighting || target?.memberUnit) &&
              <p>{[target?.memberUnit ? "成员单位为" + target.memberUnit : plot.row_unit && "绘图每行代表" + plot.row_unit,
                plot.measure?.weighting].filter(Boolean).join("，")}</p>}
            {fixedLabel && <p className="fixed-scope">固定依据　{fixedLabel}</p>}
            {kind === "member" && <div className="sample-table-scopes">
              {subsets}
              {member?.scopeLabel && !empty && (member.scopes?.length ?? 0) < 2 &&
                <p>{member.scopeLabel}（{member.rows.length} 条）</p>}
              {!!outside?.length && <p>图中参照范围外 {outside.length} 行</p>}
            </div>}
            {kind === "outside" ? <p>这些原行不在图中已列的分母内，是否属于本次分析需核对原表。</p>
              : kind === "union" ? <p>合并各组的参照记录，同一原表行只列一次。</p>
              : target && !target.glottocodeColumn && !target.languageKeyColumn && !empty ? <p>原表没有指定用于地图和谱系的语言标识。</p>
              : extra?.calculation && !empty ? <p>这些原行用于计算所选图形，不能据此确定样本成员。</p>
              : !extra && unavailable && <p>{unavailable}</p>}
          </div>
          <ReaderPlaceProvider value={cursor?.controls ?? places}>
          {empty ? <p>{extra ? "该范围有 0 条原行。" : "该范围有 0 条成员记录。"}</p> : upload ? (
            uploadScope ? <CodeArtifactPreview key={uploadScope}
              upload={upload} paged name={upload.filename} mediaType="text/csv"
              url={filesApi.download(researchId, upload.file_id)} researchId={researchId}
              visibleRowIndices={rows} onReference={onReference} chartReference={chartReference}
              onVerified={ok => setVerified(ok ? uploadScope : undefined)} locateSelection keepChecks={!!cursor} />
              : <p role="alert">无法核对这份上传原件的版本或所选记录。</p>
          ) : read.error ? (
            <p role="alert">{read.error} <button type="button" onClick={read.retry}>重新读取</button></p>
          ) : !source ? <p role="status">正在读取原始数表…</p> : changed ? (
            <p role="alert">原表与上次查看的版本不一致，无法恢复所选记录。</p>
          ) : !valid ? (
            <p role="alert">无法核对这组记录的原行，请重新选择范围。</p>
          ) : (
            <CodeArtifactPreview
              key={JSON.stringify([runId, name, kind, member?.key])}
              name={name}
              mediaType="text/csv"
              text={source.text}
              paged={!source.table}
              onTotal={count => {
                if (recordCount !== count) setMeasured({sha256: source.artifact.sha256, count});
              }}
              review={{ artifact: source.artifact, table: source.table, chart: kind === "plot" ? plot : undefined, columnBasis }}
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
              keepChecks={!!cursor}
            />
          )}
          </ReaderPlaceProvider>
        </>}
      </div>
    </>
  );
}
