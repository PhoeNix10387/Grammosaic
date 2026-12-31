import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
  type Ref,
} from "react";
import { FigureComparison } from "../features/code/figureComparison";
import { NativeCodeView } from "../features/code/LazyNativeCodeView";
import { SavedCodeArtifact } from "../features/code/CodeRunsPanel";
import { DomainVisualizationReading } from "../features/samples/LazyDomainVisualization";
import { SourceExploration } from "../features/samples/LazyExploration";
import { CommonSampleDialog } from "../features/samples/CommonSampleDialog";
import type { SampleDisplay, ParallelPosition } from "../features/evidence/ParallelWindow";
import { OriginalSelection } from "../features/evidence/EvidenceReader";
import { uploadLocation } from "../features/files/discussionFiles";
import { Icon } from "../shared/Icon";
import type { Study } from "../shared/study";
import type { CodeRunSummary } from "../shared/api/code";
import type { ResearchObjectReference } from "../shared/api/workspace";
import { researchReferenceKey } from "../shared/ResearchElement";
import { ReaderPlaceProvider, VisitTableProvider, useVisitTable, type ReaderPlaces } from "../shared/readerPlace";
import type { FigureReference } from "../features/code/chartMemberTables";
import {
  explorationIdentity,
  type ExplorationReference,
} from "./explorationPages";
import "./parallel-reading.css";

export { ParallelSampleContext } from "../features/evidence/ParallelWindow";

type Target = Extract<
  ResearchObjectReference,
  {
    kind: "code" | "visualization" | "exploration" | "common_sample" | "upload";
  }
>;
export type ReadingPin = {
  research: string;
  reference: Target;
  label: string;
  sha256?: string;
  cursors?: ReaderPlaces & { view?: Extract<Target, {kind: "visualization" | "exploration" | "code"}> };
  sample?: SampleDisplay;
  column?: string;
  // Native readers render their own title. Keep it for navigation only.
  artifactTitle?: string;
  title?: string;
};

function codeFile(research: string, ref: Extract<Target, {kind: "code"}>, runs: CodeRunSummary[]) {
  const run = runs.find(r => r.id === ref.run_id && r.research_id === research);
  const artifact = run?.artifacts?.find(a => a.name === ref.artifact_name);
  return run && artifact ? {run, artifact} : undefined;
}

// Keep a locator, never a copy of a result or a second active workspace context.
export function readingPin(
  research: string,
  reference: ResearchObjectReference | null,
  runs: CodeRunSummary[],
  sample?: SampleDisplay,
): ReadingPin | undefined {
  if (!reference) return;
  if (reference.kind === "upload") {
    if (!reference.row_indices?.length || !reference.sha256 || reference.sheet) return;
    return { research, reference, label: "原表选区", sha256: reference.sha256, cursors: {} };
  }
  if (reference.kind === "common_sample") {
    const label = sample?.members === "denominator" ? "分母" :
      reference.sample_reading?.estimate ? "样本比较" : "样本";
    return { research, reference, sample, label, cursors: {} };
  }
  if (reference.kind === "exploration" || reference.kind === "visualization")
    return { research, reference, label: "视图", cursors: {} };
  if (reference.kind !== "code") return;
  const file = codeFile(research, reference, runs);
  if (!file) return;
  const {run, artifact} = file;
  const pinned = { research, reference, sha256: artifact.sha256, cursors: {} };
  if (artifact.view || artifact.media_type.startsWith("image/"))
    return { ...pinned, label: "图表", artifactTitle: artifact.view?.title };
  if (artifact.science) return { ...pinned, label: "计算结果", artifactTitle: artifact.science.title };
  if (
    artifact.media_type === "text/csv" &&
    reference.row_indices?.length !== 0
  ) {
    const count = reference.row_indices?.length;
    return { ...pinned, title: run.title, label: count ? `表中 ${count} 行` : "数表" };
  }
}

function originalPin(research: string, position: ParallelPosition, runs: CodeRunSummary[]) {
  if ("reference" in position) return readingPin(research, position.reference, runs, position.display);
  const { table, title } = position;
  if (!table.row_indices?.length) return;
  if (table.kind === "upload" && table.version) {
    const pin = readingPin(research, {
      kind: "upload", file_id: table.id, sha256: table.version,
      row_indices: table.row_indices, column: table.column,
    }, runs);
    return pin && { ...pin, title };
  }
  if (table.kind === "code" && table.artifact_name && !table.pointer && !table.version) {
    const pin = readingPin(research, {
      kind: "code", run_id: table.id, artifact_name: table.artifact_name, row_indices: table.row_indices,
    }, runs);
    return pin && { ...pin, column: table.column ?? undefined, title };
  }
}

function viewAddress(view: Extract<Target, {kind: "visualization" | "exploration"}>) {
  // Labels and pagination are presentation. The frozen input, selected objects,
  // missingness frame and coverage group all contribute to the reading.
  if (view.kind === "visualization") return researchReferenceKey(view);
  // The page identity already names the versions of the input materials.
  // Ignore local names and compare the remaining choices at the same page.
  const query = { ...view.query, input_materials: undefined, offset: 0, limit: 100 };
  return JSON.stringify([explorationIdentity(view), researchReferenceKey({ ...view, query })]);
}

// Pinning compares the particular reading, including any selected marks and
// their reference population. It does not change the work page's identity.
export function sameReading(pin: ReadingPin, current: ReadingPin) {
  const a = pin.reference,
    b = current.reference;
  if (pin.research !== current.research) return false;
  if (a.kind === "upload" || b.kind === "upload") {
    const ordered = (target: Extract<Target, {kind: "upload"}>) =>
      researchReferenceKey({...target, row_indices: target.row_indices?.slice().sort((x,y) => x-y)});
    return a.kind === "upload" && b.kind === "upload" && ordered(a) === ordered(b);
  }
  if (a.kind === "code" || b.kind === "code")
    return pin.sha256 === current.sha256 && pin.column === current.column &&
      researchReferenceKey(a) === researchReferenceKey(b);
  if (a.kind === "common_sample" || b.kind === "common_sample")
    return pin.sample?.members === current.sample?.members && researchReferenceKey(a) === researchReferenceKey(b);
  return viewAddress(a) === viewAddress(b);
}

// The fixed side belongs to this window. Back/forward may restore its
// scroll position, but should never undo a more recent pin or dismissal.
export function pinForVisit(current?: ReadingPin, saved?: ReadingPin, reopen = false) {
  if (saved && current && sameReading(saved, current)) return saved;
  return current ?? (reopen ? saved : undefined);
}

type Resources = {
  study: Study;
  runs: CodeRunSummary[];
  cards: ComponentProps<typeof SourceExploration>["cards"];
  openMaterials: () => void;
};

function LocalExploration({
  study,
  initial,
  cards,
  openMaterials,
  onReading,
}: Resources & { initial: ExplorationReference; onReading: (next: ExplorationReference) => void }) {
  const [reference, setReference] = useState(initial);
  return (
    <SourceExploration
      study={study}
      cards={cards}
      reference={reference}
      openMaterials={openMaterials}
      onReferenceChange={next => { setReference(next); onReading(next); }}
    />
  );
}

function ReferenceObject({
  pin,
  toolbar,
  onReading,
  close,
  ...resources
}: Resources & {
  pin: ReadingPin;
  toolbar: HTMLElement | null;
  close: () => void;
  onReading: (reference: ResearchObjectReference | null) => void;
}) {
  // Opening a recorded visit restores that visit's last view. Subsequent
  // gestures belong to the mounted reader and must not reinitialize it.
  const target = useMemo(() => pin.cursors?.view ?? pin.reference, [pin]);
  if (target.kind === "upload")
    return <OriginalSelection research={pin.research} target={uploadLocation(target)} />;
  if (target.kind === "common_sample")
    return (
      <CommonSampleDialog
        research={pin.research}
        sampleRef={target.sample_ref}
        focus={target.sample_reading}
        embedded={{ display: pin.sample, onReading }}
        close={close}
      />
    );
  if (target.kind === "exploration")
    return <LocalExploration {...resources} initial={target} onReading={onReading} />;
  if (target.kind === "visualization")
    return (
      <DomainVisualizationReading
        research={pin.research}
        id={target.visualization_id}
        opening={target}
        onReference={onReading}
      />
    );
  const file = codeFile(pin.research, target, resources.runs);
  if (!file || file.artifact.sha256 !== pin.sha256)
    return (
      <p role="status">
        无法读取对应版本的原件。请返回原页面核对来源。
      </p>
    );
  const {run, artifact} = file;
  if (pin.column)
    return <OriginalSelection research={pin.research} target={{
      kind: "code", id: run.id, artifact_name: artifact.name, column: pin.column,
      row_indices: target.row_indices,
    }} />;
  return artifact.view ? (
    <NativeCodeView
      run={run}
      artifact={artifact}
      figureToolbar={toolbar}
      selectionIds={target.selection_ids}
      selectionRequest={pin}
      memberFocus={target.member_focus}
      onSelectReading={position => {
        // The displayed table publishes its own reference. Keep the user's
        // figure selection separately from both that table and the citation.
        if (pin.cursors) pin.cursors.view = position;
      }}
      onReference={onReading}
    />
  ) : (
    <SavedCodeArtifact
      researchId={pin.research}
      runId={run.id}
      artifact={artifact}
      figureToolbar={toolbar}
      visibleRowIndices={target.row_indices ?? undefined}
      onReference={onReading}
    />
  );
}

function Unpin({ close }: { close: () => void }) {
  return (
    <button
      type="button"
      className="icon-button"
      aria-label="取消固定"
      title="取消固定，回到单页"
      onClick={close}
    >
      <Icon name="close" size={16} />
    </button>
  );
}

type Citation = {
  pin: ReadingPin;
  close: () => void;
  open: (reference: ResearchObjectReference) => void;
};

function ReferencePane({
  pin,
  visible,
  close,
  citation,
  switchTools,
  onReading,
  selected,
  ...resources
}: Resources & {
  pin: ReadingPin;
  visible: boolean;
  close: () => void;
  citation?: Citation;
  switchTools?: HTMLElement | null;
  onReading: (reference: ResearchObjectReference | null) => void;
  selected: ResearchObjectReference | null;
}) {
  const [toolbar, setToolbar] = useState<HTMLElement | null>(null);
  const visitTable = useVisitTable();
  const heading = useRef<HTMLElement>(null);
  // Defer loading until there is actually a second object to read.
  const [visited, setVisited] = useState(false);
  useEffect(() => {
    if (visible) setVisited(true);
  }, [visible]);
  useEffect(() => {
    if (citation && visible) heading.current?.focus({ preventScroll: true });
  }, [pin, visible]);
  if (!visible && !visited) return null;
  const name = citation ? "报告引用的原件" : "固定对照";
  return (
    <aside className="pinned-pane" hidden={!visible} aria-label={name} data-citation={!!citation || undefined}
      onKeyDown={event => {
        if (!citation || event.key !== "Escape" || event.defaultPrevented || event.nativeEvent.isComposing) return;
        // Leave Escape to the browser's cancel event on the open record dialog.
        if (event.target instanceof Element && event.target.closest("dialog")) return;
        event.preventDefault();
        citation.close();
      }}>
      <header ref={heading} tabIndex={-1} aria-label={name} hidden={!!switchTools}>
        {citation ? <button className="text-button citation-back" onClick={citation.close}>
          <Icon name="arrow-left" size={15} />返回报告
        </button> : <><Icon name="compare" size={16} /><span>已固定{pin.label}</span></>}
        <div ref={setToolbar} />
        {citation ? <button className="text-button citation-open" disabled={!selected}
          onClick={() => selected && citation.open(selected)}>
          {selected?.kind === "upload" ? "查看上传原行"
            : selected?.kind === "code" && pin.reference.kind === "code" &&
              (selected.run_id !== pin.reference.run_id || selected.artifact_name !== pin.reference.artifact_name)
              ? "打开原表" : "进入分析"}<Icon name="arrow-right" size={15} />
        </button> : <Unpin close={close} />}
      </header>
      <div className="pinned-content" data-kind={pin.reference.kind}>
        {pin.title && <h3>{pin.title}</h3>}
        <ReaderPlaceProvider value={pin.cursors}>
          <VisitTableProvider value={citation ? visitTable : undefined}>
            <ReferenceObject pin={pin} toolbar={switchTools ?? toolbar} onReading={onReading} close={close} {...resources} />
          </VisitTableProvider>
        </ReaderPlaceProvider>
      </div>
    </aside>
  );
}

function useReaderSelection(pin: ReadingPin | undefined, runs: CodeRunSummary[]) {
  const [point, setPoint] = useState<{ owner: ReadingPin; reference: ResearchObjectReference | null }>();
  const track = useCallback((reference: ResearchObjectReference | null) => {
    if (!pin) return;
    const original = pin.reference;
    // Only view settings and object keys for this exact original travel
    // with the pin. Do not rewrite the citation or a different sample.
    if (pin.cursors && reference?.kind === "visualization" && original.kind === "visualization" &&
      reference.visualization_id === original.visualization_id) {
      pin.cursors.view = reference;
    }
    if (pin.cursors && reference?.kind === "exploration" && original.kind === "exploration" &&
      explorationIdentity(reference) === explorationIdentity(original) &&
      (reference.common_sample_ref ?? null) === (original.common_sample_ref ?? null)) {
      pin.cursors.view = reference;
    }
    setPoint({ owner: pin, reference });
  }, [pin]);
  // The title bar and composer must stop offering the same file that the
  // reader declined to open, including while the directory is refreshing.
  const unavailable = pin?.reference.kind === "code" &&
    codeFile(pin.research, pin.reference, runs)?.artifact.sha256 !== pin.sha256;
  return { track, reading: unavailable ? null : pin && point?.owner === pin
    ? point.reference : pin?.cursors?.view ?? pin?.reference ?? null };
}

export function useParallelReading(
  reference: ResearchObjectReference | null,
  resources: Resources,
  sideBySide = true,
  citation?: Citation,
  page?: string,
  initialPin?: ReadingPin,
) {
  const { study, runs } = resources;
  const research = study.server.id;
  const current = readingPin(research, reference, runs);
  const [saved, setSaved] = useState<ReadingPin | undefined>(initialPin);
  // Two visits can pin the very same file at different scroll positions.
  // Remount on an explicit history restore, not on ordinary re-renders.
  const [restored, setRestored] = useState(0);
  const restorePin = useCallback((target?: ReadingPin) => {
    setSaved(target);
    setRestored(value => value + 1);
  }, []);
  const [showPin, setShowPin] = useState(false);
  const [switchTools, setSwitchTools] = useState<HTMLDivElement | null>(null);
  // Highlighting within a reader may change what gets opened or discussed.
  // It cannot rewrite the pinned address or the report's citation.
  const [withTable, showTable] = useState(false);
  const pin = saved?.research === research ? saved : undefined;
  const fixed = useReaderSelection(pin, runs);
  const original = useReaderSelection(citation?.pin, runs);
  // The visible original or sample dialog owns the comparison while the work page is
  // behind it. Do not request another reader just because that page differs.
  const [dialogs, setDialogs] = useState(0);
  const enterDialog = useCallback(() => {
    setDialogs(n => n + 1);
    return () => setDialogs(n => n - 1);
  }, []);
  useEffect(() => { setShowPin(false); }, [page]);
  useEffect(() => {
    setSaved(previous => previous?.research === research ? previous : undefined);
  }, [research]);
  const comparing = !!(
    pin &&
    current &&
    !withTable &&
    !dialogs &&
    !sameReading(pin, current)
  );
  // When the room for two readers disappears, keep both mounted and let
  // the reader choose which one to see. A citation opens on its original.
  const parallel = !!citation || comparing;
  const compact = parallel && !sideBySide;
  const primaryHidden = compact && (!!citation || showPin);
  useEffect(() => {
    if (!compact || !comparing) setShowPin(false);
  }, [compact, comparing]);
  const close = () => {
    setSaved(undefined);
    requestAnimationFrame(() =>
      (
        document.getElementById("workspace-layout") ??
        document.getElementById("workspace-focus")
      )?.focus({ preventScroll: true }),
    );
  };
  const release = () => setSaved(undefined);
  return {
    pin,
    restorePin,
    parallel,
    compact,
    primaryHidden,
    samples: {
      research,
      compact: !sideBySide,
      enter: enterDialog,
      fixed: pin && <ReferencePane key={"sample/" + restored} pin={pin} visible
        onReading={fixed.track} selected={fixed.reading} close={release} {...resources} />,
      prepare: (position: ParallelPosition) => {
        const candidate = originalPin(research, position, runs);
        return candidate && {
          fix: () => setSaved(candidate),
          same: !!pin && sameReading(pin, candidate),
        };
      },
      release,
    },
    // A code column is a precise evidence location but not representable by a
    // CodeReference. Never offer the full rows as the selected column.
    visibleReference: citation ? original.reading : primaryHidden ? pin?.column ? null : fixed.reading : undefined,
    switcher: compact && !citation && pin && (
      <div className="reading-switch" role="group" aria-label="切换对照内容">
        <button type="button" aria-pressed={!showPin} onClick={() => setShowPin(false)}>当前页</button>
        <button type="button" aria-pressed={showPin} onClick={() => setShowPin(true)}>
          <Icon name="compare" size={15} />已固定{pin.label}
        </button>
        <div ref={setSwitchTools} />
        <Unpin close={close} />
      </div>
    ),
    figure:
      pin?.reference.kind === "code" &&
      pin.reference.artifact_name &&
      pin.sha256
        ? {
            research,
            run: pin.reference.run_id,
            artifact: pin.reference.artifact_name,
            sha256: pin.sha256,
            ids: pin.reference.selection_ids,
            memberFocus: pin.reference.member_focus,
            cursors: pin.cursors,
            showTable,
            sideBySide,
          }
        : !pin && !citation ? {
            automatic: true as const,
            sideBySide,
            fix: (selection: FigureReference) => {
              setSaved(readingPin(research, selection, runs));
            },
          } : undefined,
    action: pin
      ? { label: "取消固定", run: release }
      : current && {
          label: "固定" + current.label,
          run: () => setSaved(current),
        },
    pending: pin && !parallel && (
      <div className="pinned-pending">
        <Icon name="compare" size={16} />
        <span role="status">
          {withTable
            ? pin.reference.kind === "code" && pin.reference.selection_ids?.length
              ? "已固定图上依据" : sideBySide ? "图表与数表并列" : "已固定图表"
            : `已固定${pin.label}，打开${pin.label === "图表" ? "原表或" : ""}另一视图对照`}
        </span>
        <Unpin close={close} />
      </div>
    ),
    pane: <>
      {pin && <ReferencePane key={"fixed/" + restored} pin={pin} visible={comparing && !citation && (!compact || showPin)}
        switchTools={compact && showPin && !citation ? switchTools : null}
        onReading={fixed.track} selected={fixed.reading}
        close={close} {...resources} />}
      {citation && <ReferencePane key={restored + "/" + JSON.stringify(citation.pin.reference)} pin={citation.pin}
        onReading={original.track} selected={original.reading}
        visible close={citation.close} citation={citation} {...resources} />}
    </>,
  };
}

export function ReadingStage({
  ref,
  comparison,
  children,
}: {
  ref?: Ref<HTMLElement>;
  comparison: ReturnType<typeof useParallelReading>;
  children: ReactNode;
}) {
  return (
    <div
      className="workspace-readers"
      data-parallel={(comparison.parallel && !comparison.compact) || undefined}
    >
      {comparison.switcher}
      {comparison.pane}
      <FigureComparison.Provider value={comparison.figure}>
        <section ref={ref} hidden={comparison.primaryHidden} className="research-display" aria-label="研究工作页">
          {children}
        </section>
      </FigureComparison.Provider>
    </div>
  );
}
