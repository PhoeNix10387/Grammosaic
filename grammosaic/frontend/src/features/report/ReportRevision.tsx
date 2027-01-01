import { useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { ApiError } from "../../shared/api/client";
import { reportApi, type ProgressReport, type RevisionComparison,
  type RevisionDecision, type ReportSummary } from "../../shared/api/report";
import { useObjectRead } from "../../shared/useObjectRead";
import type { FindingOriginal } from "../research-history/ResearchHistoryView";
import { originalAt } from "./reportOriginals";
import { passageLabel } from "./ReportEditing";

export type RevisionView = {
  base: string;
  revision: string;
  pending: boolean;
  focus?: string;
  source?: number;
  selected?: string[];
};

export type RevisionReturn = { research: string; view: RevisionView };

export function revisionView(item: ReportSummary, pending: boolean): RevisionView | undefined {
  if (pending) return item.suggestion ? {
    base: item.id, revision: item.suggestion.report_id, pending,
  } : undefined;
  if (item.edition?.previous_id && item.edition.changed_paths?.length) return {
    base: item.edition.previous_id, revision: item.id, pending,
  };
}

/** Pending suggestions and the changes already delivered can coexist on one edition. */
export function useRevisionMarkers(loaded: {document: Document} | null, report: ReportSummary,
  onReview?: (pending: boolean, path: string) => void) {
  const review = useRef(onReview);
  review.current = onReview;
  const enabled = !!onReview;
  useLayoutEffect(() => {
    const doc = loaded?.document;
    if (!doc || !enabled) return;
    const proposed = new Set(report.suggestion?.paths);
    const changed = new Set(report.edition?.previous_id ? report.edition.changed_paths : []);
    const manual = report.edition?.manual_fields ?? {};
    const marks: Element[] = [];
    for (const path of new Set([...proposed, ...changed, ...Object.keys(manual)])) {
      const anchor = doc.getElementById(path);
      if (!anchor) continue;
      const field = anchor.matches("h1,h2,h3,h4") ? "title" :
        anchor.matches(".report-figure,.attachment-block") ? "caption" : "text";
      const note = doc.createElement("span");
      note.className = "revision-notes";
      if (manual[path]) {
        const label = doc.createElement("small");
        label.className = "revision-note";
        label.textContent = "含研究者改写的文字";
        note.append(label);
      }
      for (const pending of [true, false]) {
        if (!(pending ? proposed : changed).has(path)) continue;
        const trigger = doc.createElement("button");
        trigger.className = "revision-note";
        trigger.type = "button";
        trigger.textContent = pending ? "有修订建议" : "查看此处改动";
        trigger.setAttribute("aria-label", trigger.textContent + "　" + passageLabel(path, field));
        trigger.setAttribute("aria-haspopup", "dialog");
        trigger.onclick = () => review.current?.(pending, path);
        note.append(trigger);
      }
      anchor.after(note);
      marks.push(note);
    }
    return () => marks.forEach(mark => mark.remove());
  }, [loaded, report.edition, report.suggestion, enabled]);
}

type Change = RevisionComparison["changes"][number];

function changeLabel(change: Change) {
  if (change.disposition === "added") return "新增";
  if (change.disposition === "removed") return "移除";
  if (change.moved) return "位置或层级改变";
  return passageLabel(change.path, change.field ?? undefined);
}

export function ReportRevision({ view, report, onSaved, onRead, onClose, onOriginal, replaced }: {
  view: RevisionView;
  report: ProgressReport;
  onSaved: (id: string) => void;
  onRead: (id: string) => void;
  onClose: () => void;
  onOriginal?: (target: FindingOriginal, resume: RevisionView) => void;
  replaced: boolean;
}) {
  const study = report.research_id;
  const { value: data, error: readError, retry } = useObjectRead(
    JSON.stringify([study, view.base, view.revision]),
    signal => reportApi.changes(study, view.base, view.revision, signal),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [selected, setSelected] = useState<string[]>(view.selected ?? []);
  const [uncertain, setUncertain] = useState<RevisionDecision>();
  const live = useRef(false);
  const focused = useRef<HTMLElement>(null);
  const alert = useRef<HTMLParagraphElement>(null);
  useLayoutEffect(() => {
    live.current = true;
    return () => { live.current = false; };
  }, []);
  useLayoutEffect(() => {
    if (!data || !focused.current) return;
    const source = focused.current.querySelector<HTMLElement>(`[data-source="${view.source}"]`);
    const target = source ?? focused.current;
    target.focus({ preventScroll: true });
    target.scrollIntoView?.({ block: "center" });
  }, [data, view.source]);

  const pending = !!data?.decision_required && view.pending;
  const expired = conflict || (pending && replaced && !uncertain && !busy);
  const message = error || readError || (expired ? "建议已在其他窗口变动，请重新核对。" : "");
  useLayoutEffect(() => {
    if (message) alert.current?.focus();
  }, [message]);
  const changes = data?.changes ?? [];
  const partial = pending && data?.partial && changes.length > 1;
  const paths = changes.map(change => change.path);
  const chosen = paths.filter(path => selected.includes(path));
  const locked = busy || expired || !!uncertain;

  async function submit(command: RevisionDecision) {
    if (busy || !pending || expired) return;
    setBusy(true);
    setError("");
    try {
      const id = await reportApi.decide(study, view.base, command);
      if (live.current) onSaved(id);
    } catch (cause) {
      if (!live.current) return;
      if (cause instanceof ApiError && [404, 409].includes(cause.status)) {
        setConflict(true);
        setUncertain(undefined);
      } else if (!(cause instanceof ApiError) || !cause.status || cause.status >= 500) {
        setUncertain(command);
      }
      setError(cause instanceof Error ? cause.message : "未能确认选择，请重试。");
    } finally {
      if (live.current) setBusy(false);
    }
  }

  function decide(decision: RevisionDecision["decision"]) {
    if (locked || (partial && !chosen.length)) return;
    void submit({ report_id: view.revision, decision, ...(partial ? { paths: chosen } : {}) });
  }

  const all = changes.length > 1;
  return createPortal(
    <ModalAssistantContext.Provider value={null}>
      <Modal title={view.pending ? "修订建议" : "与上一版对照"}
        className="report-revision" layout="reading" close={busy ? undefined : onClose}
        footer={<>
          {uncertain ? (
            <button type="button" disabled={busy} onClick={() => void submit(uncertain)}>
              重试原决定
            </button>
          ) : expired ? (
            <button type="button" onClick={onClose}>刷新报告列表</button>
          ) : pending ? <>
            {partial && <span className="revision-count" role="status">
              {chosen.length === paths.length ? `已选全部 ${paths.length} 处` :
                `已选 ${chosen.length} 处，未选 ${paths.length - chosen.length} 处仍待决定`}
            </span>}
            <button type="button" disabled={busy || (partial && !chosen.length)}
              onClick={() => decide("accept")}>
              {partial ? "采用所选并保存为新版" : all ? "全部采用并保存为新版" : "采用并保存为新版"}
            </button>
            <button type="button" disabled={busy || (partial && !chosen.length)} onClick={() => decide("decline")}>
              {partial ? "不采用所选" : all ? "全部不采用" : "不采用这次修订"}
            </button>
          </> : data && (
            <button type="button" onClick={() => onRead(view.pending ? view.revision : view.base)}>
              {view.pending ? "查看已采用的版本" : "阅读上一版"}
            </button>
          )}
          <button type="button" onClick={onClose} disabled={busy}>{pending && !expired ? "稍后看" : "关闭"}</button>
        </>}>
        <div className="edition-changes">
          {!message && !data && <p role="status">正在读取改动…</p>}
          {message && <p ref={alert} tabIndex={-1} role="alert">
            {message} {readError && <button type="button" onClick={retry}>重新读取</button>}
          </p>}
          {data?.reason && <p className="revision-reason">{data.reason}</p>}
          {pending && <p>仅修改报告，原版和计算结果保留。不会改变研究判断、编码或样本，也不会对外发表。</p>}
          {partial ? (
            <div className="revision-scope">
              <span>逐处选择，同一处的文字和引用一起处理。</span>
              <button type="button" className="text-button" disabled={locked}
                onClick={() => setSelected(chosen.length === paths.length ? [] : paths)}>
                {chosen.length === paths.length ? "清除选择" : "选择全部"}
              </button>
            </div>
          ) : pending && all && <p>这组改动需要一起处理，请逐处核对后决定。</p>}
          {changes.some(change => change.disposition === "removed") &&
            <p>有内容从原稿移除。拆分或合并后的陈述请逐处核对，原句的引用没有自动转给新句。</p>}
          {changes.map((change, index) => {
            const { path } = change;
            const label = (all ? `第 ${index + 1} 处　` : "") + changeLabel(change);
            const manual = change.manual_fields?.map(field => passageLabel(path, field)).join("、");
            return (
              <section key={path} ref={view.focus === path ? focused : undefined} tabIndex={-1} aria-label={label}>
                <h3>{partial ? (
                  <label>
                    <input type="checkbox" checked={chosen.includes(path)} disabled={locked}
                      onChange={event => setSelected(event.target.checked ? [...chosen, path] : chosen.filter(p => p !== path))} />
                    {label}
                  </label>
                ) : label}</h3>
                {change.reason && <p className="revision-reason">{change.reason}</p>}
                {pending && manual ? (
                  <p className="revision-manual">采用会替换你改写的{manual}，请核对依据能否支持新表述。</p>
                ) : report.edition?.manual_fields?.[path] && (
                  <p className="revision-manual">此处含研究者改写的文字。</p>
                )}
                {change.before === change.after ? (
                  <div className="revision-unchanged">
                    {change.citations_changed && <small>文字未改，引用或用途有调整</small>}
                    <p>{change.before}</p>
                  </div>
                ) : <div className="revision-pair">
                  <div><small>原文</small><p>{change.before}</p></div>
                  <div><small>{pending ? "建议改为" : "本版"}</small><p>{change.after}</p></div>
                </div>}
                <RevisionSources change={change} pending={pending} busy={locked}
                  expanded={view.focus === path && view.source != null}
                  onOpen={onOriginal && ((address, source) => {
                    try {
                      const original = originalAt(address);
                      onOriginal(original, { ...view, focus: path, selected: chosen, source });
                    } catch {
                      setError("这项依据暂时无法直接打开，请回到报告核对。");
                    }
                  })} />
              </section>
            );
          })}
        </div>
      </Modal>
    </ModalAssistantContext.Provider>, document.body,
  );
}

function RevisionSources({ change, pending, expanded, busy, onOpen }: {
  change: Change;
  pending: boolean;
  expanded: boolean;
  busy: boolean;
  onOpen?: (address: string, source: number) => void;
}) {
  if (!change.links.length)
    return change.citations_changed ? <small>这处的依据或引用方式也有改动。</small> : null;
  const labels = {
    removed: pending ? "拟移除" : "已移除",
    added: pending ? "拟新增" : "已新增",
    retained: "沿用",
  };
  return (
    <details className="revision-references" open={expanded || change.before === change.after}>
      <summary>
        {change.citations_changed ? "依据有更新，查看" : "查看依据"}（{change.links.length}）
      </summary>
      {(["removed", "added", "retained"] as const).map(group => {
        const links = change.links.filter(item => (item.change ?? "retained") === group);
        if (!links.length) return null;
        return <div key={group}>
          {change.citations_changed && <small>{labels[group]}</small>}
          {links.map(link => {
            const {target, label, url} = link;
            const index = change.links.indexOf(link);
            return target && onOpen ? (
              <button type="button" className="text-button" key={index} disabled={busy} data-source={index}
                onClick={() => onOpen(JSON.stringify(target), index)}>{label}</button>
            ) : url?.startsWith("https://") ? (
              <a key={index} href={url} target="_blank" rel="noopener noreferrer">{label}</a>
            ) : <span key={index}>{label}</span>;
          })}
        </div>;
      })}
    </details>
  );
}
