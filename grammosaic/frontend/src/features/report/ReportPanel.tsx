import { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type Ref } from "react";
import { createPortal } from "react-dom";
import { currentEdition, defaultReport, deliveredOn, reportDate as shortDate, versionLabel } from "./reportEdition";
import { ReportEditing } from "./ReportEditing";
import { ReportRevision, revisionView, type RevisionView, type RevisionReturn } from "./ReportRevision";
import { useReadingWindow } from "../../shared/useReadingWindow";
import { Icon } from "../../shared/Icon";
import { CiteSelection } from "../../shared/ResearchElement";
import "./report.css";
import { ReportDownload } from "./ReportDownload";
import { SavedReportPreview, reportKey, type EditionPosition, type ReportPositions } from "./SavedReportPreview";
import type { Study } from "../../shared/study";
import type { ViewState } from "../../shared/api/client";
import type { FindingOriginal } from "../research-history/ResearchHistoryView";
import {
  reportApi,
  type ProgressReport,
  type ReportSummary,
} from "../../shared/api/report";

function publicationLabel(item: Pick<ReportSummary, "publication" | "final_for_delegation_id">) {
  if (item.publication === "published" || item.final_for_delegation_id) return "正式报告";
  return item.publication === "draft" ? "草稿" : "已保存报告";
}

export function ReportPanel({
  study,
  active: inWorkbench = true,
  covered = false,
  onGenerate,
  work,
  reportId,
  initialPlace,
  request,
  onLeave,
  onReportChange,
  onEditionSwitch,
  onEdit,
  onOriginal,
  checking,
  onEscape,
  closeWindowRef,
  revisionReturn,
  keepReading = false,
  savedEvent,
  findingVersion,
}: {
  study: Study;
  active?: boolean;
  covered?: boolean;
  savedEvent?: string;
  findingVersion?: string;
  reportId?: string;
  initialPlace?: NonNullable<ViewState["reading_place"]>["report"];
  request?: { manual: boolean; withinReport?: boolean };
  onLeave?: () => void;
  onEdit?: () => void;
  onReportChange?: (report: ProgressReport | null) => void;
  onEditionSwitch?: () => void;
  onOriginal?: (target: FindingOriginal, report: ProgressReport, enter?: boolean) => void;
  checking?: boolean;
  onEscape?: () => void;
  closeWindowRef?: Ref<() => void>;
  revisionReturn?: { current: RevisionReturn | undefined };
  keepReading?: boolean;
  onGenerate?: () => Promise<unknown>;
  work?: { pending: boolean; text: string };
}) {
  const research = study.server.id;
  const [blocked, setBlocked] = useState(false);
  const separate = useReadingWindow(research, "report", setBlocked);
  useImperativeHandle(closeWindowRef, () => () => separate.release(false));
  const { view } = separate;
  const active = inWorkbench || !!view;
  const [positions] = useState<ReportPositions>(() => {
    // With an analysis in front, the report tab's own bookmark survives a
    // reload even though the active page no longer points to a report.
    const saved = study.context?.reading_place?.report ?? initialPlace;
    const map: ReportPositions = new Map();
    if (saved) map.set(reportKey(research, saved.report_id), {
      anchor: saved.anchor ?? -1, top: saved.top ?? 0, scroll: saved.scroll ?? 0,
      expanded: saved.expanded ?? [], review: saved.review ?? undefined,
    });
    return map;
  });
  const remember = (id: string, position?: EditionPosition) => {
    if (request) study.updateContext({ reading_place: {
      report: { report_id: id, anchor: -1, top: 0, scroll: 0, ...position },
    } });
  };
  const identity = useRef(research);
  identity.current = research;
  const sequence = useRef(0);
  const generating = useRef<string | null>(null);
  const listedResearch = useRef(research);
  const loadedList = useRef("");
  const [pinned, setPinned] = useState<{
    research: string;
    request?: string;
    opening?: typeof request;
    id: string;
  } | null>(null);
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [report, setReport] = useState<ProgressReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [listBusy, setListBusy] = useState(false);
  const [listError, setListError] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);
  const [failedStep, setFailedStep] = useState<"generate" | "read">("read");
  const [readAttempt, setReadAttempt] = useState(0);
  const [stage, setStage] = useState<"generate" | "read">("read");
  const [retry, setRetry] = useState(0);
  const [comparison, setComparison] = useState<RevisionView>();
  const deliveredReports = JSON.stringify(
    (study.server.delegations ?? [])
      .map((item) =>
        item.status === "completed" && !item.delivered_reply
          ? item.id
          : null,
      )
      .filter(Boolean),
  );
  const current = report?.research_id === research ? report : null;
  useEffect(() => {
    if (view && current) view.slot.ownerDocument.title = current.title + "　Grammosaic";
  }, [view, current]);
  // A cached edition stays intact. Only the annotations belong to today's study.
  const checked = useRef("");
  const [refreshFailed, setRefreshFailed] = useState("");
  const [refresh, setRefresh] = useState(0);
  const revisionKey = (id: string) => JSON.stringify([research, id, findingVersion, savedEvent, refresh]);
  const checkKey = current && revisionKey(current.id);
  useEffect(() => {
    if (!active) {
      checked.current = "";
      return;
    }
    if (!current || !checkKey || checked.current === checkKey ||
        !/data-(citation-key|evidence-passage)=/.test(current.html)) return;
    const controller = new AbortController();
    const { signal } = controller;
    reportApi.updates(research, current.id, signal).then(
      updates => {
        if (signal.aborted) return;
        checked.current = checkKey;
        setRefreshFailed("");
        setReport(previous => previous === current &&
          JSON.stringify(previous.affected_passages ?? {}) !== JSON.stringify(updates)
          ? { ...previous, affected_passages: updates }
          : previous);
      },
      () => { if (!signal.aborted) setRefreshFailed(checkKey); },
    );
    return () => controller.abort();
  }, [active, research, current, checkKey]);
  const needsList = !reportId || Boolean(current) || !!error;
  const listKey = JSON.stringify([research, retry, deliveredReports, savedEvent]);
  useEffect(() => {
    if (listedResearch.current !== research) {
      setReports([]);
      setReport(null);
      setListError("");
      setError(null);
      setSubmitted(false);
      setBusy(false);
      listedResearch.current = research;
    }
    if (!active) loadedList.current = "";
    if (!active || !needsList || loadedList.current === listKey) {
      setListBusy(false);
      return;
    }
    const controller = new AbortController();
    setListBusy(true);
    setListError("");
    reportApi
      .list(research, controller.signal)
      .then(
        (values) => {
          if (!controller.signal.aborted) {
            loadedList.current = listKey;
            setReports(values);
          }
        },
        (cause) => {
          if (!controller.signal.aborted)
            setListError(
              cause instanceof Error
                ? cause.message
                : "报告列表读取失败，请重试。",
            );
        },
      )
      .finally(() => {
        if (!controller.signal.aborted) setListBusy(false);
      });
    return () => controller.abort();
  }, [active, research, needsList, listKey]);

  const preferred = listedResearch.current === research ? defaultReport(reports) : undefined;
  const listed = reports.find(item => item.id === current?.id) ?? current;
  const latest = currentEdition(reports, listed);
  const newer = current && latest && latest.id !== current.id ? latest : undefined;
  useEffect(() => {
    setPinned(null);
    setComparison(undefined);
  }, [research, reportId, request]);
  const selection = pinned && pinned.research === research && pinned.request === reportId && pinned.opening === request
    ? pinned : null;
  const intent = selection ?? (request?.manual ? request : undefined);
  const acknowledged = useRef<typeof intent>(undefined);
  // Only a new visit through the permanent entry asks for today's primary
  // edition. Later saves must not move the reader away from the open text.
  const openingCurrent = request?.manual && !reportId && acknowledged.current !== request;
  const automaticReportId = selection?.id ?? reportId ?? (openingCurrent
    ? loadedList.current === listKey ? preferred?.id : undefined
    : keepReading && current ? current.id : preferred?.id);
  const choose = (id: string) => setPinned({ research, request: reportId, opening: request, id });
  const localReturn = useRef<RevisionReturn>(undefined);
  const returnPoint = revisionReturn ?? localReturn;
  const suggestion = listed && revisionView(listed, true);
  const previous = listed && revisionView(listed, false);
  const openChanges = (pending: boolean, focus?: string) => {
    const target = pending ? suggestion : previous;
    if (!target || !listed) return;
    returnPoint.current = undefined;
    choose(listed.id);
    setComparison({ ...target, focus });
  };
  // A visit to a source may unmount the report reader. Restore its comparison
  // only after this exact edition is back in front, then reread the proposal.
  useEffect(() => {
    const back = returnPoint.current;
    if (!back) return;
    if (back.research !== research) {
      returnPoint.current = undefined;
      return;
    }
    if (!inWorkbench || checking || covered || !current || current.id !== automaticReportId) return;
    returnPoint.current = undefined;
    const { view } = back;
    if ((view.pending ? view.base : view.revision) === current.id) {
      choose(current.id);
      setComparison(view);
    }
  }, [research, request, automaticReportId, current?.id, inWorkbench, checking, covered, returnPoint]);

  const saved = (id: string) => {
    if (identity.current !== research) return;
    setComparison(undefined);
    choose(id);
    onEdit?.();
    setRetry(value => value + 1);
  };
  useLayoutEffect(() => {
    if (!inWorkbench || !intent || intent === acknowledged.current ||
        !current || current.id !== automaticReportId) return;
    acknowledged.current = intent;
    remember(current.id, positions.get(reportKey(research, current.id)));
  }, [intent, inWorkbench, current?.id, automaticReportId]);
  const selectedSummary = reports.find((item) => item.id === automaticReportId);
  const selectionVersion =
    selectedSummary?.publication ?? selectedSummary?.final_for_delegation_id;
  useEffect(() => {
    if (current && current.id === automaticReportId && failedStep === "read") setError(null);
    if (
      !active ||
      generating.current === research ||
      !automaticReportId ||
      (current?.id === automaticReportId &&
        (!selectionVersion ||
          (current.publication ?? current.final_for_delegation_id) === selectionVersion))
    )
      return;
    const controller = new AbortController();
    void select(automaticReportId, controller.signal);
    const reading = sequence.current;
    return () => {
      controller.abort();
      if (reading === sequence.current) setBusy(false);
    };
  }, [active, research, reportId, automaticReportId, selectionVersion, retry, readAttempt]);

  async function select(id: string, signal: AbortSignal) {
    const seq = ++sequence.current;
    setBusy(true);
    setError(null);
    setStage("read");
    setFailedStep("read");
    try {
      const saved = await reportApi.read(research, id, signal);
      if (
        !signal.aborted &&
        identity.current === research &&
        seq === sequence.current
      ) {
        checked.current = revisionKey(saved.id);
        setRefreshFailed("");
        setReport(saved);
      }
    } catch (cause) {
      if (
        !signal.aborted &&
        identity.current === research &&
        seq === sequence.current
      )
        setError(
          cause instanceof Error ? cause.message : "报告读取失败，请重试。",
        );
    } finally {
      if (
        !signal.aborted &&
        identity.current === research &&
        seq === sequence.current
      )
        setBusy(false);
    }
  }
  async function generate() {
    if (!onGenerate) return;
    generating.current = research;
    setStage("generate");
    setFailedStep("generate");
    const seq = ++sequence.current;
    setBusy(true);
    setError(null);
    setSubmitted(false);
    try {
      await onGenerate();
      if (identity.current !== research || seq !== sequence.current) return;
      setSubmitted(true);
    } catch (cause) {
      if (identity.current === research && seq === sequence.current)
        setError(
          cause instanceof Error ? cause.message : "报告生成失败，请重试。",
        );
    } finally {
      if (generating.current === research) generating.current = null;
      if (identity.current === research && seq === sequence.current) {
        setBusy(false);
        setRetry((value) => value + 1);
      }
    }
  }
  const shown = useRef<string>(undefined);
  useLayoutEffect(() => {
    // Record a step only once the requested text has actually replaced
    // another edition in this reader. A failed load leaves Back untouched.
    if (inWorkbench && shown.current && current && shown.current !== current.id &&
        (selection || request?.withinReport)) onEditionSwitch?.();
    shown.current = current?.id;
    onReportChange?.(current);
    return () => onReportChange?.(null);
  }, [current?.id, onReportChange]);
  // A directly opened edition can be outside the latest list. Keep the
  // selector tied to the visible document while another request is pending.
  const choices = current && preferred && !reports.some(item => item.id === current.id)
    ? [...reports, current] : reports;
  const editionName = (item: ReportSummary) =>
    [
      versionLabel(choices, item),
      item.title || "研究报告",
      !item.edition && publicationLabel(item),
      shortDate(deliveredOn(item)),
    ].filter(Boolean).join("　");
  const editionNames = choices.map(editionName);
  const distinguish = (index: number) => index >= 0 &&
    editionNames.indexOf(editionNames[index]) !== editionNames.lastIndexOf(editionNames[index])
    ? "列表第 " + (index + 1) + " 份" : "";
  const generationFailed = error && failedStep === "generate";
  const listProgress = listBusy && !busy && (
    <p role="status" className={current ? "sr-only" : "report-progress"}>
      正在读取报告列表…
    </p>
  );
  const reportProgress = busy && (
    <p
      role="status"
      className={current && stage === "read" ? "sr-only" : "report-progress"}
    >
      {stage === "generate"
        ? "正在提交报告请求…"
        : current
          ? "正在更新已保存报告…"
          : "正在读取已保存报告…"}
    </p>
  );
  const feedback = (
    <>
      {checkKey && refreshFailed === checkKey && (
        <div role="alert" className="report-progress">
          暂时无法核对后续修订。可继续阅读存档正文。
          <button type="button" onClick={() => setRefresh(n => n + 1)}>重新核对</button>
        </div>
      )}
      {listError && (
        <div className="report-feedback">
          <p role="alert">报告列表暂未更新。</p>
          <p className="report-error-detail">{listError}</p>
          <button
            className="text-button"
            type="button"
            disabled={busy}
            onClick={() => {
              setRetry((value) => value + 1);
            }}
          >
            重新读取报告列表
          </button>
        </div>
      )}
      {error && (
        <div className="report-feedback">
          <p role="alert">
            {failedStep === "generate"
              ? "报告请求提交失败。"
              : "已保存报告读取未完成。"}
            {current
              ? "当前报告仍可继续阅读与导出。"
              : "可以重试，同时保留原来的研究和分析结果。"}
          </p>
          <p className="report-error-detail">{error}</p>
          {failedStep === "read" && (
            <button
              className="text-button"
              type="button"
              disabled={busy}
              onClick={() => setReadAttempt(value => value + 1)}
            >
              重试读取这份报告
            </button>
          )}
          {failedStep === "read" && !current && onLeave && (
            <button type="button" className="text-button" onClick={onLeave}>回到研究</button>
          )}
        </div>
      )}
    </>
  );
  return (
    <section aria-label="研究报告" className="report-panel">
      <div className="report-toolbar">
        {choices.length > 1 && (
          <select
            className="report-picker"
            aria-label="已保存报告"
            title={current?.title || "切换已保存报告"}
            value={current?.id ?? ""}
            disabled={busy || listBusy || !reports.length}
            onChange={(event) => choose(event.target.value)}
          >
            <option value="" disabled>
              {reports.length ? "选择报告" : "暂无报告"}
            </option>
            {choices.map((item, index) => (
              <option
                key={item.id}
                value={item.id}
                title={`${item.title}　${deliveredOn(item)}`}
              >
                {[distinguish(index), editionNames[index]].filter(Boolean).join("　")}
              </option>
            ))}
          </select>
        )}
        {current && listed && choices.length <= 1 && (
          <time className="report-saved-time" dateTime={deliveredOn(current)} title={deliveredOn(current)}>
            {versionLabel(choices, listed) || publicationLabel(current)}　{shortDate(deliveredOn(current))}
          </time>
        )}
        {newer && (
          <button className="text-button" type="button" disabled={busy || listBusy}
            onClick={() => choose(newer.id)}>
            查看第 {newer.edition?.number} 版
          </button>
        )}
        {current && (
          <div className="report-current">
            <CiteSelection
              researchId={research}
              reference={{ kind: "report", report_id: current.id }}
              label="引用报告"
            />
          </div>
        )}
        {current && (
          <button className="report-window-action text-button" type="button"
            aria-label={view ? "前往独立报告窗口" : "在独立窗口阅读报告"}
            title={view ? "前往独立报告窗口" : "在独立窗口阅读报告"}
            onClick={() => { setBlocked(false); separate.open(); }}>
            <Icon name="window" size={16} />
            <span>独立窗口</span>
          </button>
        )}
        {listed?.edition && (
          <ReportEditing item={listed} reports={reports} key={listed.id} superseded={!!newer}
            onOpen={() => choose(listed.id)} onSaved={saved} />
        )}
        {!previous && listed?.edition?.previous_id && (
          <button type="button" className="text-button"
            onClick={() => choose(listed.edition!.previous_id!)}>阅读上一版</button>
        )}
        {previous && <button type="button" className="text-button report-review-change"
          aria-haspopup="dialog" onClick={() => openChanges(false)}>对照上一版</button>}
        {suggestion && <button type="button" className="text-button report-review-change"
          aria-haspopup="dialog" onClick={() => openChanges(true)}>查看修订建议</button>}
        {current && <ReportDownload report={current} key={research} newer={newer}
          suggestion={!!listed?.suggestion}
          distinction={distinguish(choices.findIndex(item => item.id === current.id))} />}
        {!current && !choices.length && !busy && !listBusy && !error &&
          !listError && !work?.text && !submitted && (
            <p className="report-empty">{onGenerate ? "可以根据当前研究记录生成一份报告。" : "暂无正式报告"}</p>
          )}
        {onGenerate && (
          <button
            className={current ? "report-generate text-button" : "report-generate primary"}
            type="button"
            onClick={() => void generate()}
            disabled={busy || listBusy || work?.pending}
          >
            {generationFailed ? "重试提交请求" : "生成报告"}
          </button>
        )}
      </div>
      {listProgress}
      {reportProgress}
      {!busy && (work?.text || (submitted && !work)) && (
        <p role="status" className="report-progress">
          {work?.text || "报告请求已提交。"}
        </p>
      )}
      {feedback}
      {blocked && <p role="alert" className="report-progress">
        浏览器阻止了独立窗口，可以继续在这里阅读。
        <button className="text-button" onClick={() => setBlocked(false)}>知道了</button>
      </p>}
      {current && (
        <SavedReportPreview report={current} summary={listed ?? current}
          onReview={listed?.edition ? openChanges : undefined} active={inWorkbench && !covered} positions={positions} onOriginal={onOriginal}
          onRead={place => remember(current.id, place)}
          checking={checking} onEscape={onEscape} />
      )}
      {comparison && current && (comparison.pending ? comparison.base : comparison.revision) === current.id &&
        <ReportRevision key={JSON.stringify([research, comparison.base, comparison.revision])}
          view={comparison} report={current}
          replaced={!!listed && listed.suggestion?.report_id !== comparison.revision}
          onOriginal={onOriginal && ((target, resume) => {
            returnPoint.current = { research, view: resume };
            setComparison(undefined);
            onOriginal(target, current);
          })}
          onRead={id => { setComparison(undefined); choose(id); }}
          onSaved={saved} onClose={() => { setComparison(undefined); setRetry(value => value + 1); }} />}
      {current && view && <>
        {createPortal(<>
          <Icon name="book" size={18} />
          <strong title={current.title}>{current.title}</strong>
          {listed?.edition && <span>第 {listed.edition.number} 版　{shortDate(deliveredOn(listed))}</span>}
          {newer && <button className="text-button" type="button" onClick={() => choose(newer.id)}>
            查看第 {newer.edition?.number} 版</button>}
          {previous && <button className="text-button" type="button" aria-haspopup="dialog"
            onClick={() => { window.focus(); openChanges(false); }}>对照上一版</button>}
          {suggestion && <button className="text-button" type="button" aria-haspopup="dialog"
            onClick={() => { window.focus(); openChanges(true); }}>查看修订建议</button>}
          <button type="button" className="text-button" onClick={() => { window.focus(); separate.release(); }}>关闭独立窗口</button>
        </>, view.header)}
        {createPortal(<SavedReportPreview report={current} summary={listed ?? current} positions={new Map(positions)}
          onReview={listed?.edition ? (pending, path) => { window.focus(); openChanges(pending, path); } : undefined}
          onRead={place => remember(current.id, place)}
          onOriginal={onOriginal && ((target, version) => {
            onOriginal(target, version, true);
            window.focus();
          })} />, view.slot)}
      </>}
    </section>
  );
}
