import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ApiError, operationId } from "../../shared/api/client";
import { reportApi, type EditableText, type ReportPreference, type ReportSummary } from "../../shared/api/report";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { currentEdition, deliveredOn, reportDate } from "./reportEdition";
import "./report-editing.css";

type Props = {
  item: ReportSummary;
  reports: ReportSummary[];
  onSaved: (id: string) => void;
  onOpen?: () => void;
  superseded?: boolean;
};

const fieldLabels: Record<string, string> = { caption: "图注", qualification: "限定", title: "小标题", text: "正文",
    translation: "译文", locator: "原文位置", transcription_note: "转写说明" };

export function passageLabel(path: string, field = "text") {
  return path === "title" ? "报告标题" : fieldLabels[field] ?? "文字";
}

function positionLabels(texts: EditableText[]) {
  const count = new Map<string, number>();
  const entries = texts.map(({ path, field, before }) => {
    const label = passageLabel(path, field);
    const preview = before.replace(/\s+/g, " ").trim().slice(0, 54);
    const key = label + "　" + preview;
    const occurrence = (count.get(key) ?? 0) + 1;
    count.set(key, occurrence);
    return { key, label, preview, occurrence };
  });
  return entries.map(({ key, label, preview, occurrence }) =>
    count.get(key)! > 1 ? `${label}（第 ${occurrence} 处）　${preview}` : key);
}

function Editor({ item, reports, onSaved, preference, onPreference, close }: Props & {
  preference: ReportPreference | null;
  onPreference: (value: ReportPreference | null) => void;
  close: () => void;
}) {
  const { id, research_id: research } = item;
  const [mode, setMode] = useState<"text" | "reading">("text");
  const [active, setActive] = useState(0);
  const [texts, setTexts] = useState<EditableText[]>([]);
  const labels = useMemo(() => positionLabels(texts), [texts]);
  const [after, setAfter] = useState("");
  const [switching, setSwitching] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [epoch, setEpoch] = useState(0);
  const [loadError, setLoadError] = useState("");
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState<{ latest?: ReportSummary; text?: string }>();
  // Follow incoming preferences until the first local edit. An unrelated
  // refresh must not replace the expected value of a pending write.
  const [settings, setSettings] = useState<{
    expected: ReportPreference | null; chosen: boolean; maintain: boolean;
  }>();
  const expected = settings ? settings.expected : preference;
  const primary = expected && reports.find(r => r.edition?.work_id === expected.work_id);
  const wasChosen = !!expected && expected.work_id === item.edition?.work_id;
  const wasMaintained = wasChosen && expected.maintain;
  const chosen = settings?.chosen ?? wasChosen;
  const maintain = settings?.maintain ?? wasMaintained;
  function changeSettings(chosen: boolean, maintain: boolean) {
    setSettings(chosen === wasChosen && maintain === wasMaintained
      ? undefined : { expected, chosen, maintain });
  }
  const retry = useRef<{ request: string; op: string } | null>(null);
  const [blocked, setBlocked] = useState(false);
  const selected = texts[active];
  const edited = !!selected && after !== selected.before;
  const changed = !!settings;
  const disabled = busy || blocked ||
    (mode === "text" ? !edited || !after.trim() : !changed);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    reportApi.text(research, id, signal).then(
      data => {
        if (signal.aborted) return;
        setTexts(data);
        setAfter(data[0]?.before ?? "");
        if (!data.length) setLoadError("这版报告没有可修改的文字。");
      },
      () => { if (!signal.aborted) setLoadError("未能读取这版报告的文字。"); },
    );
    return () => controller.abort();
  }, [id, research, epoch]);

  async function save() {
    if (disabled) return;
    setBusy(true);
    setError("");
    try {
      if (mode === "reading") {
        const saved = await reportApi.primary(research, {
          expected, report_id: chosen ? id : null, maintain,
        });
        onPreference(saved);
        onSaved(id);
      } else {
        const request = JSON.stringify([active, after]);
        if (retry.current?.request !== request) retry.current = { request, op: operationId() };
        const next = await reportApi.replace(research, id, {
          ...selected, after, operation_id: retry.current.op,
        });
        onSaved(next);
      }
      close();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setBlocked(true);
        if (mode === "reading") {
          setError("主要报告已在其他窗口改变。请关闭后重新打开确认。");
          onSaved(id);
        } else {
          try {
            const latest = currentEdition(await reportApi.list(research), item);
            const values = latest && latest.id !== id && await reportApi.text(research, latest.id);
            const text = values && values.find(t =>
              t.path === selected.path && t.field === selected.field)?.before;
            setConflict({ latest, text: text || undefined });
          } catch {
            setConflict({});
          }
        }
      } else setError(e instanceof Error ? e.message : "保存失败，请重试。");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal layout="reading" title="编辑与维护" close={busy ? undefined : close} className="report-editor"
      footer={<>
        {conflict?.latest && conflict.latest.id !== id
          ? <button type="button" className="primary"
              onClick={() => { onSaved(conflict.latest!.id); close(); }}>查看新版</button>
          : <button type="button" className="primary" onClick={save} disabled={disabled}>
              {busy ? "正在保存…" : mode === "text" ? "保存为新版" : "保存设置"}
            </button>}
        <button type="button" onClick={close} disabled={busy}>取消</button>
      </>}>
      <div className="edition-options">
        <div className="edition-modes" role="group" aria-label="报告操作">
          <button type="button" aria-pressed={mode === "text"}
            disabled={busy || blocked || changed} title={changed ? "请先保存或取消设置" : undefined} onClick={() => { setMode("text"); setError(""); }}>修改文字</button>
          <button type="button" aria-pressed={mode === "reading"}
            disabled={busy || blocked || edited} title={edited ? "请先保存或取消文字修改" : undefined} onClick={() => { setMode("reading"); setError(""); }}>阅读与维护</button>
        </div>
        <p>{item.title}　{reportDate(deliveredOn(item))}</p>
        {mode === "text" && (selected ? <>
          <label>修改位置
            <select value={active} disabled={busy || blocked} onChange={e => {
              const next = Number(e.target.value);
              if (edited) { setSwitching(next); return; }
              setActive(next);
              setAfter(texts[next].before);
              setError("");
            }}>
              {labels.map((label, index) =>
                <option key={index} value={index}>{label}</option>)}
            </select>
          </label>
          {switching != null && <div role="alert">
            当前位置还有未保存的文字。
            <button type="button" onClick={() => {
              setActive(switching); setAfter(texts[switching].before); setSwitching(undefined);
            }}>放弃修改并切换</button>
            <button type="button" onClick={() => setSwitching(undefined)}>继续编辑</button>
          </div>}
          <label>改为
            <textarea rows={selected.field === "title" ? 2 : 6} value={after}
              readOnly={busy || blocked} onChange={e => setAfter(e.target.value)} />
          </label>
          {item.suggestion && edited && <p>保存为新版后，基于原版的待定修订建议将无法再采用。</p>}
          {conflict ? <div role="alert">
            报告已有变动，本次修改没有写入。请先保留你的文字。
            <p>原稿　{selected.before}</p>
            <p>新版同一位置　{conflict.text ?? "暂时无法对应"}</p>
          </div> : <p>只替换所选文字，原版和计算结果保留。若改动涉及结论，引用能否支持新说法仍需核对。</p>}
        </> : loadError ? <p role="alert">{loadError} <button type="button" onClick={() => {
            setLoadError(""); setEpoch(n => n + 1);
          }}>重试</button></p> : <p role="status">正在读取报告文字…</p>)}
        {mode === "reading" && <>
          <label><input type="checkbox" checked={chosen} disabled={busy || blocked}
            onChange={e => changeSettings(e.target.checked, false)} />
            设为主要报告</label>
          <p>打开报告时优先阅读这份作品的当前版。原有链接仍指向当时的版本。</p>
          {primary && !wasChosen && <p>当前主要报告为《{primary.title}》。更换后，原报告停止自动拟稿。</p>}
          <label><input type="checkbox" checked={maintain} disabled={!chosen || busy || blocked}
            onChange={e => changeSettings(chosen, e.target.checked)} />允许助手随研究进展拟改这份报告</label>
          <p>若本轮发现改变了重要判断，助手可以提出修订。未经同意，建议稿不会替换已交付的版本。</p>
        </>}
        {error && <p role="alert">{error}</p>}
      </div>
    </Modal>
  );
}

export function ReportEditing(props: Props) {
  const [open, setOpen] = useState(false);
  // Reopening can precede the list refresh triggered by a successful save.
  const [receipt, setReceipt] = useState<{ reports: ReportSummary[]; value: ReportPreference | null }>();
  const preference = receipt?.reports === props.reports ? receipt.value
    : props.item.primary ?? props.reports.find(report => report.primary)?.primary ?? null;
  // A live publication may retire the base while the reader is typing. Keep
  // that dialog mounted so the addressed save can show the version conflict.
  if (props.superseded && !open) return null;
  return <>
    <button type="button" className="report-edit text-button" title="修改文字、设置主要报告或持续维护"
      aria-label="编辑与维护" onClick={() => { props.onOpen?.(); setOpen(true); }}>
      <Icon name="edit" size={16} /><span>编辑与维护</span>
    </button>
    {open && createPortal(
      <ModalAssistantContext.Provider value={null}>
        <Editor {...props} preference={preference}
          onPreference={value => setReceipt({ reports: props.reports, value })}
          close={() => setOpen(false)} />
      </ModalAssistantContext.Provider>, document.body,
    )}
  </>;
}
