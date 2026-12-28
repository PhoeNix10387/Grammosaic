import { useRef, useState, type ReactNode } from "react";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import "./original-value.css";

// Count only actual arrays. Commas in notes and quoted strings are not separators.
// Never reconstruct a field from the parsed values, even for a list of integers.
function listSummary(value: string) {
  if (!value.trimStart().startsWith("[")) return;
  try {
    const list = JSON.parse(value);
    if (!Array.isArray(list)) return;
    const integers = list.length > 1 && !/[.eE]/.test(value) && list.every(Number.isSafeInteger);
    const range = integers && list.every((v, i) => v === list[0] + i)
      ? `连续整数 ${list[0]} 至 ${list.at(-1)}` : undefined;
    return { count: list.length, range };
  } catch {
    // An unstructured field is still readable and copyable verbatim.
  }
}

export type LoadOriginal = (signal: AbortSignal) => Promise<string>;

export function OriginalValue({ value, column, row, children, load }: {
  value?: string;
  load?: LoadOriginal;
  column: string;
  row: string;
  children?: ReactNode;
}) {
  if (load) return <LongValue value={value ?? ""} label={`${column}　${row}`} load={load} />;
  if (!value) return children ?? value;
  const list = value.length > 40 ? listSummary(value) : undefined;
  if (value.length <= 120 && (list?.count ?? 0) <= 12 &&
      (!/[\r\n]/.test(value) || value.split(/\r\n?|\n/, 5).length < 5))
    return children ?? value;
  return <LongValue value={value} list={list} label={`${column}　${row}`} />;
}

function LongValue({ value, list, label, load }: {
  value: string; list?: ReturnType<typeof listSummary>; label: string; load?: LoadOriginal;
}) {
  const [open, setOpen] = useState(false);
  const items = list && list.count.toLocaleString("zh-CN") + " 项";
  const snippet = !items && Array.from(value.slice(0, 100)).slice(0, 44).join("").replace(/\s+/g, " ").trim();
  return <>
    <button type="button" className="text-button original-value-link"
      aria-haspopup="dialog" aria-label={`查看${items ? " " + items : "完整原值"}，${label}`}
      onClick={() => setOpen(true)}>
      {snippet && <span>{snippet}…</span>}
      查看{items ? " " + items : "原值"}
    </button>
    {open && <ModalAssistantContext.Provider value={null}>
      <Modal title={label} layout="reading" className="original-value-dialog" close={() => setOpen(false)}>
        {load ? <FetchValue load={load} label={label} /> : <CompleteValue value={value} list={list} />}
      </Modal>
    </ModalAssistantContext.Provider>}
  </>;
}

function FetchValue({ load, label }: { load: LoadOriginal; label: string }) {
  const read = useObjectRead(label, load);
  return read.value === undefined
    ? <ReadFeedback label="完整原值" {...read} />
    : <CompleteValue value={read.value} list={listSummary(read.value)} />;
}

function CompleteValue({ value, list }: { value: string; list?: ReturnType<typeof listSummary> }) {
  const [status, setStatus] = useState("");
  const field = useRef<HTMLTextAreaElement>(null);
  const items = list && list.count.toLocaleString("zh-CN") + " 项";
  async function copy() {
    const input = field.current;
    if (!input) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(value);
        setStatus("已复制完整原值");
        return;
      }
      // HTTP deployments may only support copying a focused selection.
      input.focus();
      input.select();
      if (document.execCommand?.("copy")) {
        setStatus("已复制完整原值");
        return;
      }
    } catch {
      // Leave the full field selected for a manual copy.
    }
    input.focus();
    input.select();
    setStatus("已选中完整原值，请按 Ctrl+C 或 ⌘C 复制");
  }
  return <>
    <div className="original-value-actions">
      {items && <span>共 {items}{list?.range && `，${list.range}`}</span>}
      <button type="button" className="text-button" onClick={copy}>复制完整原值</button>
      <span role="status">{status}</span>
    </div>
    <textarea ref={field} aria-label="完整原值" readOnly spellCheck={false} value={value} />
  </>;
}
