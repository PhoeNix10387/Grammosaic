import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { reportApi, type ProgressReport, type RevisionComparison,
  type RevisionDecision, type ReportSummary } from "../../shared/api/report";
import type { FindingOriginal } from "../research-history/ResearchHistoryView";
import { originalAt } from "./reportOriginals";
import { passageLabel } from "./ReportEditing";

export type RevisionView = {
  base: string;
  revision: string;
  pending: boolean;
  focus?: string;
};

export function revisionView(item: ReportSummary, focus?: string): RevisionView | undefined {
  if (item.suggestion) return {
    base: item.id, revision: item.suggestion.report_id, pending: true, focus,
  };
  if (item.edition?.previous_id && item.edition.changed_paths?.length) return {
    base: item.edition.previous_id, revision: item.id, pending: false, focus,
  };
}

/** An invitation to compare text. The original article and private destinations stay immutable. */
export function useRevisionMarkers(loaded: {document: Document} | null, report: ReportSummary,
  onReview?: (path: string) => void) {
  const review = useRef(onReview);
  review.current = onReview;
  const enabled = !!onReview;
  useLayoutEffect(() => {
    const doc = loaded?.document;
    if (!doc || !enabled) return;
    const compare = report.suggestion?.paths ?? report.edition?.changed_paths ?? [];
    const manual = report.edition?.manual_fields ?? {};
    const paths = new Set([...compare, ...Object.keys(manual)]);
    if (!paths.size) return;
    const anchors = new Map<string, Element>();
    const title = doc.querySelector("body > header > h1");
    if (title) anchors.set("title", title);
    doc.querySelectorAll(".finding > h3").forEach((el, i) => anchors.set(`findings[${i}].title`, el));
    doc.querySelectorAll<HTMLElement>("[data-evidence-passage]").forEach(el => {
      if (el.dataset.evidencePassage) anchors.set(el.dataset.evidencePassage, el);
    });
    const marks: Element[] = [];
    for (const path of paths) {
      const anchor = anchors.get(path);
      if (!anchor) continue;
      if (!compare.includes(path)) {
        const note = doc.createElement("small");
        note.className = "revision-note";
        note.textContent = "含研究者改写的文字";
        anchor.after(note);
        marks.push(note);
        continue;
      }
      const trigger = doc.createElement("button");
      trigger.className = "revision-note";
      trigger.type = "button";
      const label = report.suggestion ? "有修订建议" : "查看此处改动";
      trigger.textContent = manual[path] ? "研究者改写　" + label : label;
      trigger.setAttribute("aria-label", trigger.textContent + "　" + passageLabel(path));
      trigger.onclick = () => review.current?.(path);
      anchor.after(trigger);
      marks.push(trigger);
    }
    return () => marks.forEach(mark => mark.remove());
  }, [loaded, report.edition, report.suggestion, enabled]);
}

export function ReportRevision({ view, report, onSaved, onClose, onOriginal }: {
  view: RevisionView;
  report: ProgressReport;
  onSaved: (id: string) => void;
  onClose: () => void;
  onOriginal?: (target: FindingOriginal, report: ProgressReport) => void;
}) {
  const [data, setData] = useState<RevisionComparison>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const study = report.research_id;
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setError("");
    reportApi.changes(study, view.base, view.revision, signal).then(value => {
      if (!signal.aborted) setData(value);
    }).catch(cause => {
      if (!signal.aborted)
        setError(cause instanceof Error ? cause.message : "暂时无法读取修订。");
    });
    return () => controller.abort();
  }, [study, view.base, view.revision, reload]);

  const pending = data?.decision_required && view.pending;
  async function decide(decision: RevisionDecision["decision"]) {
    if (busy || !pending) return;
    setBusy(true);
    setError("");
    try {
      const id = await reportApi.decide(study, view.base, { report_id: view.revision, decision });
      onSaved(id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "未能保存选择，请重试。");
    } finally {
      setBusy(false);
    }
  }

  const changes = data ? [...data.changes] : [];
  if (view.focus) changes.sort((a, b) =>
    Number(b.path === view.focus) - Number(a.path === view.focus));
  return createPortal(
    <ModalAssistantContext.Provider value={null}>
      <Modal title={view.pending ? "修订建议" : "与上一版对照"}
        className="report-revision" layout="reading" close={busy ? undefined : onClose}
        footer={<>
          {pending ? <>
            <button className="primary" type="button" disabled={busy}
              onClick={() => void decide("accept")}>采用并保存为新版</button>
            <button type="button" disabled={busy} onClick={() => void decide("decline")}>
              不采用这次修订</button>
          </> : data && (
            <button type="button" onClick={() => onSaved(view.pending ? view.revision : view.base)}>
              {view.pending ? "查看已采用的版本" : "阅读上一版"}
            </button>
          )}
          <button type="button" onClick={onClose} disabled={busy}>{pending ? "稍后看" : "关闭"}</button>
        </>}>
        <div className="edition-changes">
          {!error && !data && <p role="status">正在读取改动…</p>}
          {error && <p role="alert">{error} {!data &&
            <button type="button" onClick={() => setReload(n => n + 1)}>重新读取</button>}</p>}
          {data?.reason && <p className="revision-reason">{data.reason}</p>}
          {pending && <p>仅修改这份报告。保留原版、研究记录和计算结果，编码与分析样本不会改变。</p>}
          {changes.some(change => report.edition?.manual_fields?.[change.path]) &&
            <p>本段含研究者直接改写的文字。保存改动不代表原有依据支持新的表述。</p>}
          {changes.map(change => <section key={change.path}>
            <h3>{passageLabel(change.path)}</h3>
            {change.before === change.after ? (
              <div className="revision-unchanged">
                <small>文字未改，引用或用途有调整</small>
                <p>{change.before}</p>
              </div>
            ) : <div className="revision-pair">
              <div><small>原文</small><p>{change.before}</p></div>
              <div><small>{pending ? "建议改为" : "本版"}</small><p>{change.after}</p></div>
            </div>}
            <RevisionSources change={change} pending={pending} busy={busy}
              onOpen={onOriginal && (address => {
                try {
                  const original = originalAt(address);
                  onClose();
                  onOriginal(original, report);
                } catch {
                  setError("这项依据暂时无法直接打开，请回到报告核对。");
                }
              })} />
          </section>)}
        </div>
      </Modal>
    </ModalAssistantContext.Provider>, document.body,
  );
}

function RevisionSources({ change, pending, busy, onOpen }: {
  change: RevisionComparison["changes"][number];
  pending?: boolean;
  busy: boolean;
  onOpen?: (address: string) => void;
}) {
  if (!change.links.length)
    return change.citations_changed ? <small>这处的依据或引用方式也有改动。</small> : null;
  const labels = {
    removed: pending ? "拟移除" : "已移除",
    added: pending ? "拟新增" : "已新增",
    retained: "沿用",
  };
  return (
    <details className="revision-references" open={change.before === change.after}>
      <summary>
        {change.citations_changed ? "依据有更新，查看" : "查看依据"}（{change.links.length}）
      </summary>
      {(["removed", "added", "retained"] as const).map(group => {
        const links = change.links.filter(item => (item.change ?? "retained") === group);
        if (!links.length) return null;
        return <div key={group}>
          {change.citations_changed && <small>{labels[group]}</small>}
          {links.map(({ target, label, url }, index) => target && onOpen ? (
            <button type="button" className="text-button" key={index} disabled={busy}
              onClick={() => onOpen(JSON.stringify(target))}>{label}</button>
          ) : url?.startsWith("https://") ? (
            <a key={index} href={url} target="_blank" rel="noopener noreferrer">{label}</a>
          ) : <span key={index}>{label}</span>)}
        </div>;
      })}
    </details>
  );
}
