import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ReadFeedback } from "../shared/ReadFeedback";
import type { MaterialRelations } from "./materialRelations";
import { describeSample } from "./tableInputs";
import { DisclosureIcon, Icon } from "../shared/Icon";
import {
  CiteSelection,
  writeResearchElementsDrag,
} from "../shared/ResearchElement";
import type {
  Material,
  ResearchObjectReference,
} from "../shared/api/workspace";
import {
  materialScopeText,
  readingLabel,
  sourceNumber,
} from "../shared/materials";
import type {
  MaterialDeskState,
  MaterialQuestion,
  MaterialUse,
  useMaterialReadings,
} from "./useMaterialDesk";
import type { ExplorationReference } from "./explorationPages";
import { TableBrowser, type TableActions } from "./TableBrowser";
import { DeskEvidence, type DeskEvidenceProps } from "./DeskEvidence";
import { AnalysisInputs } from "./AnalysisInputs";
import "./material-desk.css";

type Row = { material?: Material; name: string; use?: MaterialUse };
const roles = {
  adopted: "已采用",
  alternative: "备选",
  candidate: "候选",
} as const;
const order = { adopted: 0, alternative: 1, candidate: 2 };

export function MaterialDesk({
  research,
  desk,
  questions,
  active,
  registered,
  available,
  readings,
  focused,
  onEdit,
  onOpen,
  onRead,
  onLocate,
  relations,
  onExplore,
  onSearch,
  currentExploration,
  onAdd,
  tableActions,
  inputs,
  evidence,
  children,
}: {
  research: string;
  desk: MaterialDeskState;
  questions: MaterialQuestion[];
  active?: MaterialQuestion;
  registered: Material[];
  available: Material[];
  readings: ReturnType<typeof useMaterialReadings>;
  focused: boolean;
  onEdit: (id: string) => void;
  onOpen: (id: string) => void;
  onRead: (material: Material) => void;
  onLocate?: (material: Material) => void;
  relations?: MaterialRelations;
  onExplore: (materials: Material[]) => void;
  onSearch: () => void;
  currentExploration?: ExplorationReference;
  onAdd: (material: Material) => void;
  tableActions?: TableActions;
  evidence?: DeskEvidenceProps;
  inputs?: {analysisId?: string; runId?: string; questionId?:string; title?:string};
  children: ReactNode;
}) {
  const expanded = desk.mode === "below";
  const full = desk.mode === "full";
  const [height, setHeight] = useState(254);
  const [view, setView] = useState<"tables" | "measurements" | "inputs">();
  const evidenceKey = evidence && JSON.stringify(evidence.source);
  useLayoutEffect(() => {
    setView(undefined);
  }, [desk.located, desk.locatedTable, evidenceKey, active?.id, inputs?.analysisId, inputs?.runId, inputs?.questionId]);
  const [wide, setWide] = useState<string>();
  const question = active && active.id !== wide ? active : undefined;
  const panel = useRef<HTMLElement>(null);
  const fullTitle = useRef<HTMLButtonElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const [visited, setVisited] = useState(false);
  const initialPosition = useRef<{ y: number; height: number } | undefined>(
    undefined,
  );
  const openRows = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (full) {
      setVisited(true);
      fullTitle.current?.focus({ preventScroll: true });
    } else if (
      visited &&
      (!document.activeElement ||
        document.activeElement === document.body ||
        panel.current?.contains(document.activeElement))
    ) {
      const trigger = desk.opener.current;
      (trigger?.isConnected ? trigger : toggle.current)?.focus({ preventScroll: true });
      desk.opener.current = null;
    }
  }, [full]);
  useEffect(() => {
    if (!full) return;
    const close = (event: KeyboardEvent) => {
      if (
        event.key !== "Escape" ||
        event.defaultPrevented ||
        document.querySelector(
          "dialog[open], [role=dialog]:not([hidden]), [role=menu]",
        ) ||
        (event.target instanceof Element &&
          event.target.closest("input, textarea, [contenteditable]"))
      )
        return;
      event.preventDefault();
      desk.restore();
    };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, [full, desk.restore]);
  const resize = (value: number) => {
    const bottom = panel.current?.parentElement?.clientHeight ?? 720;
    setHeight(Math.round(Math.max(140, Math.min(bottom * 0.7, value))));
  };
  const index = new Map(registered.map((m) => [m.id, m]));
  const usable = new Set(available.map((m) => m.id));
  const located = desk.located && {
    ...desk.located,
    name: index.get(desk.located.id)?.name ?? desk.located.name,
  };
  const target = desk.locatedTable;
  const locating = !!(located || target);
  const rows: Row[] = located
    ? [{ material: located, name: located.name }]
    : target ? [] : question
      ? [...question.uses]
          .sort((a, b) => order[a.role] - order[b.role])
          .map((use) => {
            const current = index.get(use.adoption.id);
            const material =
              current?.adoption?.digest === use.adoption.digest
                ? current
                : readings.values.get(use.adoption.digest)?.material;
            return {
              use,
              material,
              name: current?.name ?? material?.name ?? "材料未找到",
            };
          })
      : available.map((material) => ({ material, name: material.name }));
  const chosen = rows.flatMap(({ material, use }) =>
    material && use?.role === "adopted" ? [material] : [],
  );
  const canExplore =
    chosen.length > 1 &&
    chosen.every((m) => usable.has(m.id)) &&
    chosen.length === rows.filter((r) => r.use?.role === "adopted").length;
  const related = located
    ? questions.flatMap((q) =>
        q.uses
          .filter((use) => use.adoption.id === located.id)
          .map((use) => ({ q, use })),
      )
    : [];
  const viewingTables = !!tableActions && view === "tables";
  const viewingEvidence = !!evidence && !locating && !view;
  const viewingInputs = !!tableActions && !!inputs && !locating && !viewingEvidence && (!view || view === "inputs");
  const viewingRows = !viewingTables && !viewingInputs && !viewingEvidence;
  const heading = viewingEvidence ? evidence.source.title : viewingTables ? "研究数据表" : viewingInputs ? "分析用表" : target ? "表的用途" : located ? "材料用途" : question ? "问题材料" : "研究材料";
  const place = viewingEvidence ? undefined : viewingInputs ? inputs.title : target ? describeSample(target) : located?.name ?? question?.text;
  const rowPosition = target?.sample_ref ?? located?.adoption?.digest ?? question?.id;
  useLayoutEffect(() => {
    if (openRows.current) openRows.current.scrollTop = 0;
  }, [rowPosition]);
  return (
    <section
      id="workspace-materials"
      ref={panel}
      aria-label={full ? "全部材料" : "材料视图"}
      className="material-desk"
      data-mode={desk.mode}
      hidden={focused && !full}
      style={expanded ? { height: height } : undefined}
    >
      {expanded && (
        <div
          className="desk-height"
          tabIndex={0}
          role="separator"
          aria-label="调整材料视图高度"
          aria-valuemin={140}
          aria-valuemax={Math.max(
            140,
            height,
            Math.round(
              (panel.current?.parentElement?.clientHeight ?? 720) * 0.7,
            ),
          )}
          aria-valuenow={height}
          aria-orientation="horizontal"
          onKeyDown={(e) => {
            if (e.key === "ArrowUp" || e.key === "ArrowDown") {
              e.preventDefault();
              resize(height + (e.key === "ArrowUp" ? 32 : -32));
            }
          }}
          onPointerDown={(e) => {
            if (e.button !== 0) return;
            initialPosition.current = {
              y: e.clientY,
              height: panel.current!.clientHeight,
            };
            e.currentTarget.setPointerCapture(e.pointerId);
          }}
          onPointerMove={(e) => {
            const start = initialPosition.current;
            if (start && e.currentTarget.hasPointerCapture(e.pointerId))
              resize(start.height + start.y - e.clientY);
          }}
          onLostPointerCapture={() => {
            initialPosition.current = undefined;
          }}
        />
      )}
      <header className="desk-heading">
        <button
          hidden={!full}
          ref={fullTitle}
          onClick={desk.restore}
          aria-label="返回原工作页"
        >
          <Icon name="arrow-left" size={16} />
          返回
        </button>
        {full && <h2>全部材料</h2>}
        <button
          hidden={full}
          ref={toggle}
          className="desk-trigger"
          aria-expanded={expanded}
          aria-controls="desk-contents"
          onClick={desk.toggle}
        >
          <Icon name="library" size={16} />
          {heading}
          {viewingRows && !locating && rows.length > 0 && <span>{rows.length} 项测量</span>}
          <DisclosureIcon expanded={expanded} size={14} />
        </button>
        {!full && (
          <span className="desk-place" title={place}>
            {!viewingTables && place}
          </span>
        )}
        {expanded && tableActions && !locating && (
          <>
            {evidence && !viewingEvidence && (
              <button onClick={() => setView(undefined)}>{evidence.source.title}</button>
            )}
            {inputs && !viewingInputs && (
              <button onClick={() => setView("inputs")}>分析用表</button>
            )}
            {(viewingInputs || viewingEvidence) && (
              <button onClick={() => setView("measurements")}>查看测量</button>
            )}
            <button aria-pressed={viewingTables} onClick={() => setView(viewingTables ? "measurements" : "tables")}>
              {viewingTables ? "返回测量" : "配对与表"}
            </button>
          </>
        )}
        {expanded && viewingRows && locating && (
          <button onClick={desk.clearLocation}>取消定位</button>
        )}
        {expanded && viewingRows && !locating && active && (
          <>
            <button onClick={() => setWide(question?.id)}>
              {question ? "查看全研究" : "回到当前问题"}
            </button>
            {question && (
              <button onClick={() => onEdit(question.id)}>整理用途</button>
            )}
          </>
        )}
        {expanded && viewingRows && canExplore && (
          <button className="desk-explore" onClick={() => onExplore(chosen)}>
            一起探索
          </button>
        )}
        {!full && (
          <button className="desk-all" onClick={() => desk.full(viewingTables ? "tables" : undefined)}>
            全部材料
            <Icon name="expand" size={14} />
          </button>
        )}
        {full && (
          <button
            className="desk-all"
            aria-label="关闭全部材料"
            onClick={desk.restore}
          >
            <Icon name="close" size={16} />
          </button>
        )}
      </header>
      {readings.error && (expanded || full) && (
        <p role="alert">
          材料判读暂时无法读取。{readings.error}
          <button onClick={readings.retry}>重试</button>
        </p>
      )}
      {viewingEvidence && expanded && (
        <DeskEvidence key={evidenceKey} research={research} refresh={tableActions?.refresh ?? ""} {...evidence} />
      )}
      {viewingInputs && desk.mode !== "closed" && (
        <div className="desk-preserved" hidden={!expanded}>
          <AnalysisInputs research={research} actions={tableActions} {...inputs} />
        </div>
      )}
      {viewingTables && (
        <div className="desk-preserved" hidden={!expanded}>
          <TableBrowser actions={tableActions} active={expanded} compact />
        </div>
      )}
      <div
        id="desk-contents"
        className="desk-rows"
        ref={openRows}
        hidden={!expanded || !viewingRows}
      >
        {expanded && viewingRows &&
          rows.map(({ material, name, use }) => {
            const reference = use?.adoption ?? material?.adoption;
            const reading = reference
              ? readings.values.get(reference.digest)
              : undefined;
            const old =
              reference &&
              reference.digest !== index.get(reference.id)?.adoption?.digest;
            if (!material)
              return (
                <p key={reference!.digest}>
                  {name}　
                  {readings.pending ? "正在读取所选版本" : "所选版本不可读"}
                </p>
              );
            const attachment: ResearchObjectReference = {
              kind: "material",
              material_id: material.id,
              adoption_digest: reference?.digest,
            };
            const scope = materialScopeText(material, reading);
            const label = readingLabel(reading);
            return (
              <article
                key={reference?.digest ?? material.id}
                className="desk-row"
                draggable
                onDragStart={(e) =>
                  writeResearchElementsDrag(
                    e.dataTransfer,
                    research,
                    [attachment],
                    name,
                  )
                }
              >
                <div className="desk-material-main">
                  <small data-role={use?.role}>
                    {use
                      ? roles[use.role]
                      : material.scope.kind === "language"
                        ? "语言"
                        : "社会"}
                    {old && "（保留版）"}
                  </small>
                  <button onClick={() => onRead(material)} title={name}>
                    {name}
                  </button>
                  <span>{sourceNumber(material.measurement.id)}</span>
                </div>
                <div className="desk-purpose">
                  <span title={scope}>{scope}</span>
                  {label && (
                    <span title={reading?.basis ?? label}>{label}</span>
                  )}
                </div>
                <div className="desk-use">
                  {use ? (
                    <>
                      <span>{use.purpose}</span>
                      {use.reason && <small>{use.reason}</small>}
                    </>
                  ) : (
                    !located && (
                      <button onClick={() => (onLocate ?? desk.reveal)(material)}>
                        查看用途
                      </button>
                    )
                  )}
                </div>
                <div className="desk-row-actions">
                  {currentExploration &&
                    usable.has(material.id) &&
                    (currentExploration.query.variables.includes(
                      material.id,
                    ) ? (
                      <small>
                        {(
                          currentExploration.query.input_materials?.find(
                            (m) => m.id === material.id,
                          ) ?? index.get(material.id)
                        )?.adoption?.digest === reference?.digest
                          ? "已在本页"
                          : "本页使用另一版"}
                      </small>
                    ) : (
                      <button onClick={() => onAdd(material)}>加入本页</button>
                    ))}
                  {usable.has(material.id) ? (
                    <button onClick={() => onExplore([material])}>探索</button>
                  ) : (
                    <span>已排除</span>
                  )}
                  <CiteSelection
                    researchId={research}
                    reference={attachment}
                    selectionLabel={name}
                  />
                </div>
              </article>
            );
          })}
        {expanded && viewingRows && !rows.length && !target && (
          <p>
            {question ? "本题未单独指定测量。" : "还没有可用的测量。"}
            {question?.hasAnalyses && "打开图中的分析，可从「分析用表」核对它使用的资料。"}
            <button onClick={onSearch}>查找变量</button>
          </p>
        )}
        {expanded && relations && tableActions && (
          <div className="desk-connections">
            {target && (
              <button onClick={() => tableActions.open(target, false)}>
                {target.columns.map(c => sourceNumber(c.measurement_id) ?? c.name).join(" × ")}
                <small>查看原表</small>
                <Icon name="arrow-right" size={15} />
              </button>
            )}
            <ReadFeedback label="材料用途" {...relations.links} />
            {relations.directory && <ReadFeedback label="原表目录" {...relations.directory} />}
            {relations.items.map(({id, title, kind, labels, used}) => (
              <button key={kind + id} onClick={() => tableActions.browse({ kind, id })}>
                <span>{title}</span>
                <small>{used && "计算依据 "}{[...labels].join("、")}</small>
                <Icon name="arrow-right" size={15} />
              </button>
            ))}
            {!relations.items.length && relations.links.value &&
              (!relations.directory || relations.directory.value) &&
              <span>未查到这版材料参与的分析或运行</span>}
          </div>
        )}
        {expanded && located && (
          <div className="desk-connections">
            {related.length === 0 && <span>没有问题单独指定这项测量</span>}
            {related.map(({ q, use }) => (
              <button
                key={q.id + use.adoption.digest}
                onClick={() => onOpen(q.id)}
              >
                <span>{q.text}</span>
                <small>
                  {use.adoption.digest === located.adoption?.digest
                    ? roles[use.role]
                    : "采用版本不同"}
                  ，{use.purpose}
                </small>
                <Icon name="arrow-right" size={15} />
              </button>
            ))}
          </div>
        )}
      </div>
      {(full || visited) && (
        <div className="desk-library" hidden={!full}>
          {children}
        </div>
      )}
    </section>
  );
}
