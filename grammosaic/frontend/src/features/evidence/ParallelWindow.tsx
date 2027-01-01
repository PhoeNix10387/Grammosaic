import {
  createContext,
  useContext,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { components } from "../../shared/api/generated";
import { researchReferenceKey } from "../../shared/ResearchElement";
import { Modal, type ModalDockPlace } from "../../shared/Modal";
import { Icon } from "../../shared/Icon";

export type SampleReference = Extract<
  ResearchObjectReference,
  { kind: "common_sample" }
>;

// Reading the numerator or the full denominator uses the same statistic.
// Keep this choice and the initial page outside the scientific reference.
export type SampleDisplay = {
  members?: "numerator" | "denominator";
  offset?: number;
};
export type EmbeddedSample = {
  display?: SampleDisplay;
  onReading: (reading: SampleReference | null) => void;
};
type Original = components["schemas"]["RecordTarget"];
export type ParallelPosition =
  | { reference: SampleReference; display?: SampleDisplay }
  | { table: Original; title?: string };
type Pair = {
  research: string;
  compact: boolean;
  enter: () => () => void;
  fixed?: ReactNode;
  prepare: (
    position: ParallelPosition,
  ) => { fix: () => void; same: boolean } | undefined;
  release: () => void;
};
export const ParallelSampleContext = createContext<Pair | undefined>(undefined);

type SampleDetail = { reference: SampleReference; display?: SampleDisplay };
const Detail = createContext<((point?: SampleDetail) => void) | undefined>(
  undefined,
);

// Estimates and candidate audits determine the reading after their own
// responses arrive. A pending or failed request must not pin the last result.
export function useSampleDetail(reference?: SampleReference, offset?: number) {
  const update = useContext(Detail);
  const address = reference && researchReferenceKey(reference);
  useLayoutEffect(() => {
    update?.(
      reference && { reference, display: offset ? { offset } : undefined },
    );
    return () => update?.(undefined);
  }, [update, address, offset]);
}

export function ParallelWindow({
  research,
  title,
  close,
  children,
  embedded,
  reference,
  display,
  table,
  closeLabel,
}: {
  research: string;
  title: string;
  close: () => void;
  children: ReactNode;
  embedded?: EmbeddedSample;
  reference?: SampleReference;
  display?: SampleDisplay;
  table?: { target?: Original; title?: string; pending: boolean };
  closeLabel?: string;
}) {
  // Leave room for the names and denominators in a comparison table when opened.
  const sampleDock = useRef<ModalDockPlace>({ collapsed: true, width: 460 });
  const comparison = useContext(ParallelSampleContext);
  const pair = comparison?.research === research ? comparison : undefined;
  const [detail, select] = useState<SampleDetail>();
  const [showFixed, switchToFixed] = useState(false);
  const [comparing, rememberComparison] = useState(false);
  const active = !table || !!(table.target || table.pending);
  useLayoutEffect(() => {
    if (!embedded && active) return pair?.enter();
  }, [!!embedded, active, pair?.enter]);
  const current = reference ?? detail?.reference;
  const address = current && researchReferenceKey(current);
  useLayoutEffect(() => {
    embedded?.onReading(current ?? null);
  }, [embedded?.onReading, address]);
  const position =
    !embedded && pair
      ? current
        ? pair.prepare({
            reference: current,
            display: display ?? detail?.display,
          })
        : table?.target
          ? pair.prepare({ table: table.target, title: table.title })
          : undefined
      : undefined;
  // Keep the other reader mounted during a new page request.
  const parallel =
    !embedded &&
    !!pair?.fixed &&
    active &&
    (position ? !position.same : comparing);
  const compact = parallel && pair.compact;
  useLayoutEffect(() => {
    rememberComparison(parallel);
    if (!compact) switchToFixed(false);
  }, [parallel, compact]);
  const content = <Detail.Provider value={select}>{children}</Detail.Provider>;
  if (embedded) return content;
  const controls = pair && active && (
    <>
      {compact && (
        <button
          className="text-button"
          onClick={() => switchToFixed(!showFixed)}
        >
          {showFixed
            ? table
              ? "查看当前原件"
              : "查看当前样本"
            : "查看固定对照"}
        </button>
      )}
      {pair.fixed
        ? !parallel && (
            <button className="text-button" onClick={pair.release}>
              取消固定
            </button>
          )
        : position && (
            <button className="text-button" onClick={position.fix}>
              <Icon name="compare" size={15} />
              固定对照
            </button>
          )}
    </>
  );
  return (
    <Modal
      title={title}
      close={close}
      closeLabel={closeLabel}
      headingContent={controls}
      layout="reading"
      dockPlace={table ? undefined : sampleDock.current}
      className={
        (table
          ? "evidence-reader"
          : "research-detail-window common-sample-dialog") +
        (parallel ? " paired-originals" : "") +
        (compact ? " paired-compact" : "")
      }
    >
      {parallel && (
        <div className="paired-fixed" hidden={compact && !showFixed}>
          {pair.fixed}
        </div>
      )}
      <div className="paired-current" hidden={compact && showFixed}>
        {parallel && !table && !compact && (
          <div className="paired-current-label">当前样本</div>
        )}
        {content}
      </div>
    </Modal>
  );
}
