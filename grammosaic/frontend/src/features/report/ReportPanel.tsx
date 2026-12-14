import { useEffect, useRef, useState } from "react";
import { Icon } from "../../shared/Icon";
import { ResearchElement } from "../../shared/ResearchElement";
import "./report.css";
import { SavedReportPreview, reportDeliveryHtml } from "./SavedReportPreview";
import type { Study } from "../../shared/study";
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
  active = true,
  planId,
  onGenerate,
  work,
  reportId,
  onReportChange,
  onOriginal,
  keepReading = false,
  savedEvent,
  findingVersion,
}: {
  study: Study;
  active?: boolean;
  savedEvent?: string;
  findingVersion?: string;
  planId?: string;
  reportId?: string;
  onReportChange?: (report: ProgressReport | null) => void;
  onOriginal?: (target: FindingOriginal, report: ProgressReport) => void;
  keepReading?: boolean;
  onGenerate?: (planId?: string) => Promise<unknown>;
  work?: { pending: boolean; text: string };
}) {
  const research = study.server.id;
  const identity = useRef(research);
  identity.current = research;
  const sequence = useRef(0);
  const generating = useRef<string | null>(null);
  const listedResearch = useRef(research);
  const loadedList = useRef("");
  const [pinned, setPinned] = useState<{
    research: string;
    request?: string;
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
  const [failedReport, setFailedReport] = useState("");
  const [stage, setStage] = useState<"generate" | "read">("read");
  const [retry, setRetry] = useState(0);
  const deliveredReports = JSON.stringify(
    (study.server.delegations ?? [])
      .map((item) =>
        item.deliverable === "research" && item.status === "completed"
          ? item.id
          : null,
      )
      .filter(Boolean),
  );
  const current = report?.research_id === research ? report : null;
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
        !current.html.includes("data-citation-key=")) return;
    const controller = new AbortController();
    const { signal } = controller;
    reportApi.updates(research, current.id, signal).then(
      updates => {
        if (signal.aborted) return;
        checked.current = checkKey;
        setRefreshFailed("");
        setReport(previous => previous === current &&
          JSON.stringify(previous.judgment_updates ?? {}) !== JSON.stringify(updates)
          ? { ...previous, judgment_updates: updates }
          : previous);
      },
      () => { if (!signal.aborted) setRefreshFailed(checkKey); },
    );
    return () => controller.abort();
  }, [active, research, current, checkKey]);
  const needsList = !reportId || Boolean(current);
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
    const listKey = JSON.stringify([
      research,
      retry,
      deliveredReports,
      savedEvent,
    ]);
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
  }, [active, research, needsList, retry, deliveredReports, savedEvent]);

  const latest = listedResearch.current === research ? reports[0] : undefined;
  useEffect(() => {
    setPinned(null);
  }, [research, reportId]);
  const automaticReportId =
    pinned && pinned.research === research && pinned.request === reportId
      ? pinned.id
      : (reportId ?? (keepReading && current ? current.id : latest?.id));
  const selectedSummary = reports.find((item) => item.id === automaticReportId);
  const selectionVersion =
    selectedSummary?.publication ?? selectedSummary?.final_for_delegation_id;
  useEffect(() => {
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
  }, [active, research, reportId, automaticReportId, selectionVersion, retry]);

  async function select(id: string, signal?: AbortSignal) {
    const seq = ++sequence.current;
    setBusy(true);
    setError(null);
    setStage("read");
    setFailedStep("read");
    setFailedReport(id);
    try {
      const saved = await reportApi.read(research, id, signal);
      if (
        !signal?.aborted &&
        identity.current === research &&
        seq === sequence.current
      ) {
        checked.current = revisionKey(saved.id);
        setRefreshFailed("");
        setReport(saved);
      }
    } catch (cause) {
      if (
        !signal?.aborted &&
        identity.current === research &&
        seq === sequence.current
      )
        setError(
          cause instanceof Error ? cause.message : "报告读取失败，请重试。",
        );
    } finally {
      if (
        !signal?.aborted &&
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
      await onGenerate(planId);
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
  useEffect(() => {
    onReportChange?.(current);
    return () => onReportChange?.(null);
  }, [current?.id, onReportChange]);
  const shortDate = (value: string) => {
    const date = new Date(value);
    return Number.isNaN(date.getTime())
      ? value
      : new Intl.DateTimeFormat("zh-CN", {
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
          hour12: false,
        }).format(date);
  };
  // A directly opened edition can be outside the latest list. Keep the
  // selector tied to the visible document while another request is pending.
  const choices = current && latest && !reports.some(item => item.id === current.id)
    ? [...reports, current] : reports;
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
              : "可重试对应步骤；已保存的研究和分析结果不受影响。"}
          </p>
          <p className="report-error-detail">{error}</p>
          {failedStep === "read" && (
            <button
              className="text-button"
              type="button"
              disabled={busy}
              onClick={() => {
                void select(failedReport);
              }}
            >
              重试读取这份报告
            </button>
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
            onChange={(event) => {
              setPinned({
                research,
                request: reportId,
                id: event.target.value,
              });
            }}
          >
            <option value="" disabled>
              {reports.length ? "选择报告" : "暂无报告"}
            </option>
            {choices.map((item) => (
              <option
                key={item.id}
                value={item.id}
                title={`${item.title} · ${item.created_at}`}
              >
                {item.id === latest?.id ? "最新" : "历史版本"} · {shortDate(item.created_at)} · {publicationLabel(item)} · {item.title || "研究报告"}
              </option>
            ))}
          </select>
        )}
        {current && choices.length <= 1 && (
          <time className="report-saved-time" dateTime={current.created_at} title={current.created_at}>
            {publicationLabel(current)} · {shortDate(current.created_at)}
          </time>
        )}
        {keepReading && current && latest && latest.id !== current.id && (
          <button className="text-button" type="button" disabled={busy || listBusy}
            onClick={() => setPinned({ research, request: reportId, id: latest.id })}>
            查看最新报告
          </button>
        )}
        {current && (
          <div className="report-current">
            <ResearchElement
              researchId={research}
              reference={{ kind: "report", report_id: current.id }}
              label="引用报告"
            />
          </div>
        )}
        {current && (
          <button
            className="report-download text-button"
            type="button"
            title="下载当前保存报告的原始 HTML"
            onClick={() => {
              const url = URL.createObjectURL(
                new Blob([reportDeliveryHtml(current)], {
                  type: "text/html;charset=utf-8",
                }),
              );
              const link = document.createElement("a");
              link.href = url;
              link.download = "research-report.html";
              link.click();
              setTimeout(() => URL.revokeObjectURL(url), 1000);
            }}
          >
            <Icon name="download" />
            下载 HTML
          </button>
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
      {current ? (
        <SavedReportPreview report={current} active={active} onOriginal={onOriginal} />
      ) : (
        !busy &&
        !listBusy &&
        !error &&
        !listError && <div className="report-empty">暂无正式报告</div>
      )}
    </section>
  );
}
