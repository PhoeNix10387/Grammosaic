import { useEffect, useRef, useState, type Ref } from "react";
import { codeApi } from "../../shared/api/code";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { filesApi } from "../../shared/api/files";
import { saveCsvDownload } from "./CsvSourceDownload";

export function RecordSearch({ value, apply, inputRef }: { value: string; apply: (value: string) => void; inputRef: Ref<HTMLInputElement> }) {
  const [draft, setDraft] = useState(value);
  return <form role="search" aria-label="数表查找" className="code-row-search"
    onSubmit={event => {
      event.preventDefault();
      apply(draft.trim());
    }}>
    <input ref={inputRef} type="search" aria-label="查找原表记录" placeholder="跨页查找原值" value={draft}
      onChange={event => setDraft(event.target.value)} />
    <button type="submit" className="text-button">查找</button>
    {value && <button type="button" className="text-button" onClick={() => apply("")}>清除查找</button>}
  </form>;
}

type ColumnOptions = {
  researchId: string;
  runId?: string;
  uploadId?: string;
  name: string;
  sha256: string;
  columns: string[];
  selected: number[];
  visible?: number[];
  filtered: boolean;
  total: number;
};

export function ExportColumns(props: ColumnOptions) {
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" className="text-button" aria-haspopup="dialog"
      onClick={() => setOpen(true)}>按列导出</button>
    {open && <ModalAssistantContext.Provider value={null}>
      <ColumnDialog {...props} close={() => setOpen(false)} />
    </ModalAssistantContext.Provider>}
  </>;
}

function ColumnDialog({ researchId, runId, uploadId, name, sha256, columns, selected, visible, filtered, total, close }:
  ColumnOptions & { close: () => void }) {
  const [scope, setScope] = useState(selected.length ? "selected" : visible?.length ? "visible" : "all");
  const [fields, setFields] = useState<number[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  const rows = scope === "selected" ? selected : scope === "visible" ? visible : undefined;
  const count = rows?.length ?? total;
  async function download() {
    if (active.current || !count || !fields.length) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError("");
    try {
      const query = { sha256, columns: fields, row_indices: rows };
      const file = await (uploadId
        ? filesApi.columns(researchId, uploadId, query, controller.signal)
        : codeApi.columns(researchId, runId!, name, query, controller.signal));
      if (controller.signal.aborted) return;
      saveCsvDownload(file, name.split("/").at(-1)!.slice(0, -4) + "-选列.csv");
      close();
    } catch (cause) {
      if (!controller.signal.aborted)
        setError(cause instanceof Error ? cause.message : "导出失败，请重试。");
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return <Modal title="按列导出" layout="reading" close={close} footer={<div className="code-export-actions">
    <span>{count} 条记录，已选 {fields.length} 列</span>
    <button type="button" className="primary" disabled={busy || !fields.length || !count}
      onClick={download}>{busy ? "正在导出…" : "下载 CSV"}</button>
  </div>}>
    <div className="code-export-options">
      <label>导出范围
        <select value={scope} disabled={busy} onChange={event => setScope(event.target.value)}>
          {!!selected.length && <option value="selected">全部已勾选记录（{selected.length} 条）</option>}
          {!!visible?.length && <option value="visible">{filtered ? "筛选结果" : "当前范围"}（共 {visible.length} 条）</option>}
          <option value="all">整张原表（{total} 条）</option>
        </select>
      </label>
      <div className="code-export-actions">
        <span>保留原值，按勾选顺序排列各列。行序不随页面排序改变。</span>
        <button className="text-button" type="button" disabled={busy}
          onClick={() => setFields(columns.map((_, i) => i))}>全选</button>
        <button className="text-button" type="button" disabled={busy}
          onClick={() => setFields([])}>清空</button>
      </div>
      <div className="code-export-columns">
        {columns.map((name, i) => {
          const position = fields.indexOf(i);
          return <label key={i}><input type="checkbox" aria-label={name || `第 ${i + 1} 列`}
            checked={position >= 0} disabled={busy}
            onChange={event => setFields(event.target.checked ? [...fields, i] : fields.filter(x => x !== i))} />
            {name || `第 ${i + 1} 列`}
            {position >= 0 && <b>{position + 1}</b>}
          </label>;
        })}
      </div>
      {error && <p role="alert">{error}</p>}
    </div>
  </Modal>;
}
