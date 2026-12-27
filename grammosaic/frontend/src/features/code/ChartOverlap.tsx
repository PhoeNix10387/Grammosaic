import { KeepMembers } from "../../shared/MemberLists";
import {
  createContext,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { CiteSelection } from "../../shared/ResearchElement";
import type { NativeView } from "../../shared/api/code";
import { chartMemberTables, type FigureReference } from "./chartMemberTables";

type Operand = {
  research: string;
  identity: string;
  hasRecordKeys: boolean;
  caption: string;
  original: string;
  reference: FigureReference;
  rows: number[];
};

const Overlap = createContext<
  | {
      pin?: Operand;
      setPin: (operand?: Operand) => void;
    }
  | undefined
>(undefined);

export function ChartOverlapProvider({ children }: { children: ReactNode }) {
  const [pin, setPin] = useState<Operand>();
  return (
    <Overlap.Provider value={{ pin, setPin }}>{children}</Overlap.Provider>
  );
}

// Highlight marks, never select them. A shared denominator alone doesn't put
// the pinned rows in every outcome of a partition.
export function useChartOverlap(
  research: string,
  run: string,
  view?: NativeView | null,
) {
  const context = useContext(Overlap);
  const pin = context?.pin?.research === research ? context.pin : undefined;
  const highlights = useMemo(() => {
    const ids = new Set<string>();
    if (!pin || !view?.selections) return ids;
    const selected = new Set(pin.rows);
    for (const table of chartMemberTables(view.selections, run, view)) {
      if (table.identity !== pin.identity || !table.markId) continue;
      // A denominator can be inspected explicitly, but it does not tell
      // which rows belong to the plotted outcome.
      if (table.proportion?.denominator && !table.proportion.numerator) continue;
      const rows = table.proportion?.numerator ?? table.rows;
      if (rows.some((row) => selected.has(row))) ids.add(table.markId);
    }
    return ids;
  }, [pin, view, run]);
  return { pin, highlights, setPin: context?.setPin };
}

function overlapReference(base: Operand, rows: number[]): FigureReference {
  return {
    ...base.reference,
    member_focus: {
      ...base.reference.member_focus!,
      role: "records",
      row_indices: rows,
      reference_rows: base.rows,
    },
  };
}

// A saved intersection already has its own denominator. Restore it only
// when the pinned operand reproduces exactly that intersection.
function restoreOperand(current: Operand, pinned: Set<number>) {
  const focus = current.reference.member_focus;
  const base = focus?.role === "records" ? focus.reference_rows : undefined;
  if (!focus || !base?.length) return current;
  const shared = new Set(base.filter((row) => pinned.has(row)));
  if (
    shared.size !== current.rows.length ||
    !current.rows.every((row) => shared.has(row))
  )
    return current;
  return {
    ...current,
    rows: base,
    reference: {
      ...current.reference,
      member_focus: { ...focus, row_indices: base, reference_rows: null },
    },
  };
}

export function compareCharts(
  { pin, highlights, setPin }: ReturnType<typeof useChartOverlap>,
  current?: Operand,
) {
  if (!setPin) return;
  if (!pin)
    return (
      current && {
        tools: (
          <button
            type="button"
            className="text-button"
            onClick={() => setPin(current)}
          >
            跨图核对 {current.rows.length} 条
          </button>
        ),
      }
    );
  const base = new Set(pin.rows);
  const candidate =
    current && current.identity === pin.identity
      ? restoreOperand(current, base)
      : current;
  const other =
    candidate &&
    (candidate.reference.run_id !== pin.reference.run_id ||
      candidate.reference.artifact_name !== pin.reference.artifact_name ||
      candidate.identity !== pin.identity ||
      JSON.stringify(candidate.reference.selection_ids) !==
        JSON.stringify(pin.reference.selection_ids) ||
      JSON.stringify(candidate.rows) !== JSON.stringify(pin.rows))
      ? candidate
      : undefined;
  const matching = other?.identity === pin.identity;
  const rows =
    matching && other ? other.rows.filter((row) => base.has(row)) : [];
  const reference =
    rows.length && other ? overlapReference(other, rows) : undefined;
  const tools = (
    <div className="chart-overlap">
      <div>
        <strong>跨图核对</strong>
        <span>
          {rows.length
            ? "共同记录 " + rows.length + " 条"
            : pin.caption + " " + pin.rows.length + " 条"}
        </span>
        {reference && other?.hasRecordKeys && (
          <KeepMembers
            source={reference}
            alongside={pin.reference}
            count={rows.length}
          />
        )}
        <button type="button" className="text-button" onClick={() => setPin()}>
          结束核对
        </button>
      </div>
      {!other ? (
        <span>
          {highlights.size ? "已标出含有这些记录的图形，原读数不变。" : ""}
          选择另一处有成员名单的读数。
        </span>
      ) : !matching ? (
        <span>两处明细表或成员标识不同，无法按原行核对。</span>
      ) : !rows.length ? (
        <span>两组没有共同记录。</span>
      ) : (
        <>
          {[other, pin].map((operand, i) => {
            const ratio = rows.length + "/" + operand.rows.length;
            const counterpart = i ? other : pin;
            return (
              <div key={i}>
                <span className="chart-overlap-basis">
                  <strong>以{operand.caption}为分母</strong>
                  {operand.original && <span>{operand.original}</span>}
                </span>
                <CiteSelection
                  researchId={operand.research}
                  reference={overlapReference(operand, rows)}
                  contextReferences={[counterpart.reference]}
                  selectionLabel={
                    operand.caption +
                    "中有 " +
                    ratio +
                    " 同属" +
                    counterpart.caption
                  }
                  label={"引用 " + ratio}
                />
              </div>
            );
          })}
        </>
      )}
    </div>
  );
  return { tools, reference };
}
