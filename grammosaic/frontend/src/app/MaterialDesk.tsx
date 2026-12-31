import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentProps,
} from "react";
import { ReadFeedback } from "../shared/ReadFeedback";
import type { MaterialRelations } from "./materialRelations";
import { describeSample } from "./tableInputs";
import { DisclosureIcon, Icon } from "../shared/Icon";
import {
  CiteSelection,
  writeResearchElementsDrag,
} from "../shared/ResearchElement";
import type { Material } from "../shared/api/workspace";
import {
  materialReference,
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
import { sameMaterialInput, type ExplorationReference } from "./explorationPages";
import type { TableActions } from "./TableBrowser";
import { VariableBag, type MaterialRowControls } from "../features/measurements/VariableBag";
import { MaterialName } from "../features/measurements/MaterialName";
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
  library,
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
  library: Pick<ComponentProps<typeof VariableBag>, "study" | "cards" | "focusMaterials" |
    "onAddToExploration" | "onExplore" | "onProcess" | "openSource">;
}) {
  const below = desk.mode === "below";
  const full = desk.mode === "full";
  const libraryOpen = !!desk.entry;
  const showCurrent = !libraryOpen && desk.mode !== "closed";
  const [height, setHeight] = useState(228);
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
  const enlarge = useRef<HTMLButtonElement>(null);
  const previous = useRef({ full, libraryOpen });
  const initialPosition = useRef<{ y: number; height: number } | undefined>(
    undefined,
  );
  const openRows = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (full) {
      fullTitle.current?.focus({ preventScroll: true });
    } else if (
      previous.current.full &&
      (!document.activeElement ||
        document.activeElement === document.body ||
        panel.current?.contains(document.activeElement))
    ) {
      const trigger = previous.current.libraryOpen ? desk.opener.current : enlarge.current;
      (trigger?.isConnected ? trigger : toggle.current)?.focus({ preventScroll: true });
    }
    if (!libraryOpen) desk.opener.current = null;
    previous.current = { full, libraryOpen };
  }, [full, libraryOpen]);
  useEffect(() => {
    if (!full) return;
    const close = (event: KeyboardEvent) => {
      if (
        event.key !== "Escape" ||
        event.defaultPrevented ||
        (typeof HTMLElement.prototype.showPopover === "function" &&
          panel.current?.querySelector(":popover-open")) ||
        document.querySelector(
          "dialog[open], [role=dialog]:not([hidden]), [role=menu]",
        ) ||
        (event.target instanceof Element &&
          event.target.closest("input:not([type=checkbox]), textarea, [contenteditable]"))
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
      : [];
  const count = question || locating ? rows.length : available.length;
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
  const scopedRows = viewingRows && !!(locating || question);
  const currentList = viewingRows && !scopedRows && !!available.length;
  const showBrowser = libraryOpen || (showCurrent && (currentList || viewingTables));
  const [visited, setVisited] = useState(showBrowser);
  useLayoutEffect(() => {
    if (showBrowser) setVisited(true);
  }, [showBrowser]);
  const rowPosition = target?.sample_ref ?? located?.adoption?.digest ?? question?.id;
  useLayoutEffect(() => {
    if (openRows.current) openRows.current.scrollTop = 0;
  }, [rowPosition]);
  // A larger viewport can clamp the position to zero. Preserve the requested
  // offset separately from the one the browser could actually display.
  const positions = useRef(new WeakMap<HTMLElement, {
    list: string; requested: number; displayed: number;
  }>());
  const remember = (node: HTMLElement) => {
    const list = node.dataset.deskReader;
    if (list === undefined || node.closest("[hidden]")) return;
    const previous = positions.current.get(node);
    if (previous?.list === list && previous.displayed === node.scrollTop) return;
    positions.current.set(node, { list, requested: node.scrollTop, displayed: node.scrollTop });
  };
  useLayoutEffect(() => {
    panel.current?.querySelectorAll<HTMLElement>("[data-desk-reader]").forEach(node => {
      const saved = positions.current.get(node);
      if (!saved || node.closest("[hidden]")) return;
      if (saved.list !== node.dataset.deskReader) {
        positions.current.delete(node);
        return;
      }
      node.scrollTop = saved.requested;
      saved.displayed = node.scrollTop;
    });
  }, [full, libraryOpen, below, view, rowPosition]);
  const scopedId = useId();
  const renderRow = (
    { material, name, use }: Row, descriptionId: string, controls?: MaterialRowControls,
  ) => {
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
    const attachment = controls?.reference ?? materialReference(material);
    const scope = materialScopeText(material, reading);
    const label = readingLabel(reading);
    return (
      <article
        key={reference?.digest ?? material.id}
        className="desk-row"
        draggable
        onDragStart={controls?.drag ?? (e => writeResearchElementsDrag(e.dataTransfer, research, [attachment], name))}
      >
        <div className="desk-material-main">
          {controls?.checkbox}
          <small data-role={use?.role}>
            {use
              ? roles[use.role]
              : material.scope.kind === "language"
                ? "语言"
                : "社会"}
            {old && "（保留版）"}
          </small>
          <MaterialName
            material={material}
            name={name}
            study={library.study}
            cards={library.cards}
            onRead={onRead}
            descriptionId={descriptionId}
          />
          <span>{sourceNumber(material.measurement.id)}</span>
        </div>
        <div className="desk-purpose" id={descriptionId}>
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
                {sameMaterialInput(
                  (currentExploration.query.input_materials ?? available).find(m => m.id === material.id),
                  material,
                )
                  ? "已在本页"
                  : "本页使用另一版"}
              </small>
            ) : (
              <button onClick={() => onAdd(material)}>加入本页</button>
            ))}
          {usable.has(material.id) ? (
            controls?.explore ?
              <button onClick={controls.explore} title="跟随当前材料，已打开时接着看">探索</button> :
              <button onClick={() => onExplore([material])} title="固定本版材料，已打开时接着看">探索这个版本</button>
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
  };
  return (
    <>
      {full && !focused && (
        <div aria-hidden="true" className="desk-space" style={desk.docked ? { height } : undefined} />
      )}
      <section
        id="workspace-materials"
        ref={panel}
        aria-label={libraryOpen ? "全部材料" : "材料视图"}
        className="material-desk"
        data-mode={desk.mode}
        onScrollCapture={event => { if (event.target instanceof HTMLElement) remember(event.target); }}
        hidden={focused && !full}
        style={below ? { height } : undefined}
      >
        {below && (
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
            aria-label={libraryOpen && desk.enlarged ? "返回材料视图" : "返回原工作页"}
          >
            <Icon name="arrow-left" size={16} />
            {libraryOpen && desk.enlarged ? "返回材料视图" : "返回原工作页"}
          </button>
          {full && <h2>{libraryOpen ? "全部材料" : heading}</h2>}
          <button
            hidden={full}
            ref={toggle}
            className="desk-trigger"
            aria-expanded={below}
            aria-controls="desk-contents"
            onClick={desk.toggle}
          >
            <Icon name="library" size={16} />
            {heading}
            {viewingRows && !locating && count > 0 && <span>{count} 项测量</span>}
            <DisclosureIcon expanded={below} size={14} />
          </button>
          {!libraryOpen && (
            <span className="desk-place" title={place}>
              {!viewingTables && place}
            </span>
          )}
          {showCurrent && tableActions && !locating && (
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
              <button onClick={() => setView(viewingTables ? "measurements" : "tables")}>
                {viewingTables ? "查看测量" : "配对与表"}
              </button>
            </>
          )}
          {showCurrent && viewingRows && locating && (
            <button onClick={desk.clearLocation}>取消定位</button>
          )}
          {showCurrent && viewingRows && !locating && active && (
            <>
              <button onClick={() => setWide(question?.id)}>
                {question ? "查看全研究" : "回到当前问题"}
              </button>
              {question && (
                <button onClick={() => onEdit(question.id)}>整理用途</button>
              )}
            </>
          )}
          {showCurrent && viewingRows && canExplore && (
            <button className="desk-explore" title="按本问题采用的版本一起探索" onClick={() => onExplore(chosen)}>
              一起探索
            </button>
          )}
          <button hidden={full} ref={enlarge} className="desk-expand" onClick={desk.expand}>
            展开
            <Icon name="expand" size={14} />
          </button>
        </header>
        <div id="desk-contents" className="desk-preserved" hidden={desk.mode === "closed"}>
          {readings.error && desk.mode !== "closed" && (
            <p role="alert">
              材料判读暂时无法读取。{readings.error}
              <button onClick={readings.retry}>重试</button>
            </p>
          )}
          {viewingEvidence && (desk.docked || desk.enlarged) && (
            <div className="desk-preserved" hidden={!showCurrent}>
              <DeskEvidence key={evidenceKey} research={research} refresh={tableActions?.refresh ?? ""} {...evidence} />
            </div>
          )}
          {viewingInputs && (desk.docked || desk.enlarged) && (
            <div className="desk-preserved" hidden={!showCurrent}>
              <AnalysisInputs research={research} actions={tableActions} {...inputs} />
            </div>
          )}
          <div
            className="desk-rows"
            data-desk-reader={rowPosition}
            ref={openRows}
            hidden={!showCurrent || !viewingRows || currentList}
          >
            {showCurrent && scopedRows && rows.map((item, i) => renderRow(item, `${scopedId}-${i}`))}
            {showCurrent && viewingRows && !count && !target && (
              <p>
                {question ? "本题未单独指定测量。" : "还没有可用的测量。"}
                {question?.hasAnalyses && "打开图中的分析，可从「分析用表」核对它使用的资料。"}
                <button onClick={onSearch}>查找变量</button>
              </p>
            )}
            {showCurrent && relations && tableActions && (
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
            {showCurrent && located && (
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
          {(showBrowser || visited) && (
            <VariableBag
              {...library}
              embedded
              entry={desk.entry}
              visible={showBrowser}
              tableActions={tableActions}
              readings={readings.values}
              onLocate={onLocate ?? desk.reveal}
              openCard={onRead}
              discover={onSearch}
              deskView={libraryOpen ? undefined : {
                tab: viewingTables ? "tables" : "variables",
                compact: below,
                row: (material, controls) => renderRow(
                  { material, name: material.name }, controls.descriptionId, controls,
                ),
              }}
            />
          )}
        </div>
      </section>
    </>
  );
}
