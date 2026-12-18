import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
  type Ref,
} from "react";
import { FigureComparison } from "../features/code/figureComparison";
import { NativeCodeView } from "../features/code/NativeCodeView";
import { SavedCodeArtifact } from "../features/code/CodeRunsPanel";
import { DomainVisualizationReading } from "../features/samples/DomainVisualization";
import { SourceExploration } from "../features/samples/SourceExploration";
import { Icon } from "../shared/Icon";
import type { Study } from "../shared/study";
import type { CodeRunSummary } from "../shared/api/code";
import type { ResearchObjectReference } from "../shared/api/workspace";
import {
  explorationIdentity,
  type ExplorationReference,
} from "./explorationPages";
import "./parallel-reading.css";

type Target = Extract<
  ResearchObjectReference,
  {
    kind: "code" | "visualization" | "exploration";
  }
>;
export type ReadingPin = {
  research: string;
  reference: Target;
  label: string;
  sha256?: string;
};

// Keep a locator, never a copy of a result or a second active workspace context.
export function readingPin(
  research: string,
  reference: ResearchObjectReference | null,
  runs: CodeRunSummary[],
): ReadingPin | undefined {
  if (!reference) return;
  if (reference.kind === "exploration" || reference.kind === "visualization")
    return { research, reference, label: "视图" };
  if (reference.kind !== "code") return;
  const run = runs.find(
    (r) => r.id === reference.run_id && r.research_id === research,
  );
  const artifact = run?.artifacts?.find(
    (a) => a.name === reference.artifact_name,
  );
  if (!artifact) return;
  const pinned = { research, reference, sha256: artifact.sha256 };
  if (artifact.view || artifact.media_type.startsWith("image/"))
    return { ...pinned, label: "图表" };
  if (artifact.science) return { ...pinned, label: "计算结果" };
  if (
    artifact.media_type === "text/csv" &&
    reference.row_indices?.length !== 0
  ) {
    const count = reference.row_indices?.length;
    return { ...pinned, label: count ? `表中 ${count} 行` : "数表" };
  }
}

// Selecting another mark does not move the plot under the pointer.
export function sameReading(pin: ReadingPin, current: ReadingPin) {
  const a = pin.reference,
    b = current.reference;
  if (pin.research !== current.research) return false;
  if (a.kind === "code" && b.kind === "code")
    return (
      a.run_id === b.run_id &&
      a.artifact_name === b.artifact_name &&
      pin.sha256 === current.sha256 &&
      (a.row_indices ?? []).length === (b.row_indices ?? []).length &&
      (!a.row_indices ||
        a.row_indices.every((row, i) => row === b.row_indices?.[i]))
    );
  if (a.kind === "visualization" && b.kind === "visualization")
    return (
      a.visualization_id === b.visualization_id &&
      a.reading === b.reading &&
      a.observation_material_id === b.observation_material_id
    );
  return (
    a.kind === "exploration" &&
    b.kind === "exploration" &&
    (a.common_sample_ref ?? null) === (b.common_sample_ref ?? null) &&
    explorationIdentity(a) === explorationIdentity(b) &&
    a.reading?.view === b.reading?.view &&
    a.reading?.column_id === b.reading?.column_id &&
    a.reading?.variable_id === b.reading?.variable_id
  );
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
  ...resources
}: Resources & {
  pin: ReadingPin;
  toolbar: HTMLElement | null;
  onReading: (reference: ResearchObjectReference | null) => void;
}) {
  const target = pin.reference;
  if (target.kind === "exploration")
    return <LocalExploration {...resources} initial={target} onReading={onReading} />;
  if (target.kind === "visualization")
    return (
      <DomainVisualizationReading
        research={pin.research}
        id={target.visualization_id}
        initialView={target.reading}
        initialCoverage={target.coverage}
        initialObservationMaterialId={target.observation_material_id}
        initialPattern={target.missing_pattern}
        initialScope={target.missing_scope}
        objectKeys={target.object_keys}
        onReference={onReading}
      />
    );
  const run = resources.runs.find(
    (r) => r.id === target.run_id && r.research_id === pin.research,
  );
  const artifact = run?.artifacts?.find((a) => a.name === target.artifact_name);
  if (!run || !artifact || artifact.sha256 !== pin.sha256)
    return (
      <p role="status">
        无法读取对应版本的原件。请返回原页面核对来源。
      </p>
    );
  return artifact.view ? (
    <NativeCodeView
      run={run}
      artifact={artifact}
      figureToolbar={toolbar}
      selectionIds={target.selection_ids}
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
        if (citation && event.key === "Escape" && !event.defaultPrevented && !event.nativeEvent.isComposing) {
          event.preventDefault();
          citation.close();
        }
      }}>
      <header ref={heading} tabIndex={-1} aria-label={name} hidden={!!switchTools}>
        {citation ? <button className="text-button citation-back" onClick={citation.close}>
          <Icon name="arrow-left" size={15} />返回报告
        </button> : <><Icon name="compare" size={16} /><span>已固定{pin.label}</span></>}
        <div ref={setToolbar} />
        {citation ? <button className="text-button citation-open" disabled={!selected}
          onClick={() => selected && citation.open(selected)}>
          进入分析<Icon name="arrow-right" size={15} />
        </button> : <Unpin close={close} />}
      </header>
      <div className="pinned-content" data-kind={pin.reference.kind}>
        <ReferenceObject pin={pin} toolbar={switchTools ?? toolbar} onReading={onReading} {...resources} />
      </div>
    </aside>
  );
}

function useReaderSelection(pin?: ReadingPin) {
  const [point, setPoint] = useState<{ owner: ReadingPin; reference: ResearchObjectReference | null }>();
  const track = useCallback((reference: ResearchObjectReference | null) => {
    if (pin) setPoint({ owner: pin, reference });
  }, [pin]);
  return { track, reading: pin && point?.owner === pin ? point.reference : pin?.reference ?? null };
}

export function useParallelReading(
  reference: ResearchObjectReference | null,
  resources: Resources,
  sideBySide = true,
  citation?: Citation,
  page?: string,
) {
  const { study, runs } = resources;
  const research = study.server.id;
  const current = readingPin(research, reference, runs);
  const [saved, setSaved] = useState<ReadingPin>();
  const [showPin, setShowPin] = useState(false);
  const [switchTools, setSwitchTools] = useState<HTMLDivElement | null>(null);
  // Highlighting within a reader may change what gets opened or discussed.
  // It cannot rewrite the pinned address or the report's citation.
  const [withTable, showTable] = useState(false);
  const pin = saved?.research === research ? saved : undefined;
  const fixed = useReaderSelection(pin);
  const original = useReaderSelection(citation?.pin);
  useEffect(() => { setShowPin(false); }, [page]);
  useEffect(() => {
    setSaved(undefined);
  }, [research]);
  const comparing = !!(
    pin &&
    current &&
    !withTable &&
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
  return {
    parallel,
    compact,
    primaryHidden,
    visibleReference: citation ? original.reading : primaryHidden ? fixed.reading : undefined,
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
            showTable,
            sideBySide,
          }
        : !pin && !citation ? {
            automatic: true as const,
            sideBySide,
            fix: (run_id: string, artifact_name: string, selection_ids: string[]) => {
              setSaved(readingPin(research, { kind: "code", run_id, artifact_name, selection_ids }, runs));
            },
          } : undefined,
    action: pin
      ? { label: "取消固定", run: () => setSaved(undefined) }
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
      {pin && <ReferencePane pin={pin} visible={comparing && !citation && (!compact || showPin)}
        switchTools={compact && showPin && !citation ? switchTools : null}
        onReading={fixed.track} selected={fixed.reading}
        close={close} {...resources} />}
      {citation && <ReferencePane key={JSON.stringify(citation.pin.reference)} pin={citation.pin}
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
