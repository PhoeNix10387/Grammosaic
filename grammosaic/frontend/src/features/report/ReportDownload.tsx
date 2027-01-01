import { useEffect, useId, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import type { ProgressReport, ReportSummary } from "../../shared/api/report";
import { fileSize } from "../files/FileUpload";
import { contentsOf, readingCopy } from "./readingCopy";
import { downloadDocument, loadExportFont } from "./offlineFont";
import { standaloneReportHtml } from "./SavedReportPreview";
import { deliveredOn, reportDate } from "./reportEdition";
import { useReportHandover } from "./ReportHandover";
import "./report-download.css";

function saveFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

type Selection = { report: ProgressReport; distinction: string; newer?: ReportSummary; suggestion?: boolean };

function EditionDownload({ report, distinction, newer, suggestion, close }: Selection & { close: () => void }) {
  const version = report.edition && `第 ${report.edition.number} 版`;
  const label = reportDate(deliveredOn(report));
  const name = useId();
  const [full, setFull] = useState(false);
  const [prepared, setPrepared] = useState<string>();
  const [failure, setFailure] = useState("");
  const [saveError, setSaveError] = useState(false);
  const [font, setFont] = useState<string>();
  const edition = useMemo(() => {
    if (!report.html?.trim()) return;
    try {
      const html = standaloneReportHtml(report);
      return { html, ...contentsOf(html) };
    } catch {
      return;
    }
  }, [report]);
  useEffect(() => {
    if (!edition) return;
    let live = true;
    loadExportFont().then((data) => { if (live) setFont(data); });
    readingCopy(edition.html, [version, label].filter(Boolean).join("　")).then(
      (text) => {
        if (live) setPrepared(text);
      },
      (err: Error) => {
        if (live) setFailure(err.message || "无法核对阅读副本的内容。");
      },
    );
    return () => {
      live = false;
    };
  }, [edition, label, version]);
  const count = edition?.attachments.length ?? 0;
  const omitted = [
    count ? count + " 份附件" : "",
    edition?.tables ? edition.tables + " 张内嵌数表" : "",
    edition?.hasInventory ? "计算文件清单" : "",
  ]
    .filter(Boolean)
    .join("、");
  const canExport = report.publication === "published" && !!report.edition;
  const handover = useReportHandover(report, saveFile, close);
  const chooseHtml = (original: boolean) => {
    handover.choose();
    setFull(original);
    setSaveError(false);
  };
  const alternatives =
    canExport ||
    count > 0 ||
    !!edition?.tables ||
    !!edition?.hasInventory ||
    !!edition?.embeddedPages ||
    !!failure;
  const selected = full ? edition?.html : prepared;
  const kind = full ? "交付原件" : "阅读副本";
  const save = () => {
    if (!selected || font === undefined) return;
    try {
      const title = report.title?.replace(/[\\/:*?"<>|]/g, "_").trim().slice(0, 54);
      const time = deliveredOn(report).replace(/\D/g, "").slice(0, 14);
      const filename = [title || "研究报告", report.edition && `第${report.edition.number}版`, time, distinction, kind]
        .filter(Boolean).join("-") + ".html";
      saveFile(new Blob([downloadDocument(selected, font)], { type: "text/html;charset=utf-8" }), filename);
      close();
    } catch {
      setSaveError(true);
    }
  };
  return (
    <Modal
      title="下载报告"
      layout="reading"
      close={close}
      className="report-download-window"
      footer={
        <>
          {handover.kind ? handover.action : (
            <button type="button" className="primary" disabled={!selected || font === undefined} onClick={save}>
              下载{kind}
            </button>
          )}
          <button type="button" onClick={close}>
            取消
          </button>
        </>
      }
    >
      <section className="report-download-body">
        <p className="edition-date">
          {version && version + "　"}<time dateTime={deliveredOn(report)}>{label}</time>{" 交付　"}
          {distinction && distinction + "　"}{handover.kind ? "ZIP 压缩包" : "HTML 文件"}
        </p>
        <h3>{report.title}</h3>
        {newer?.edition && <p role="note">已有第 {newer.edition.number} 版。这里下载的是当前打开的{version}。</p>}
        {suggestion && <p>下载文件只含本版内容，未决定的修订建议不随本版下载。</p>}
        {!!Object.keys(report.edition?.manual_fields ?? {}).length && <p>本版含研究者直接改写的文字。请核对引用能否支持相应说法。</p>}
        {!edition ? (
          <p role="alert">无法读取这版报告的原件。请关闭窗口，重新打开这份报告。</p>
        ) : (
          <>
            {!!Object.keys(report.affected_passages ?? {}).length && (
              <p>这份文件保留交付时的内容。后来的判断变化只在工作台显示。</p>
            )}
            {alternatives && (
              <fieldset>
                <legend>要保留哪些内容？</legend>
                <label>
                  <input type="radio" name={name} checked={!handover.kind && !full} onChange={() => chooseHtml(false)} />
                  <span>
                    <strong>阅读副本</strong>
                    <small>正文、静态图表与引文，可打印，不带数据附件</small>
                  </span>
                </label>
                <label>
                  <input type="radio" name={name} checked={!handover.kind && full} onChange={() => chooseHtml(true)} />
                  <span>
                    <strong>交付原件</strong>
                    <small>
                      {count
                        ? "含 " + count + " 份可单独取出的附件"
                        : edition.embeddedPages
                          ? "含内嵌页面，可能附带数据"
                          : "保留交付时的完整内容"}
                    </small>
                  </span>
                </label>
                {canExport && (
                  <>
                    <label>
                      <input type="radio" name={name} checked={handover.kind === "supplement"}
                        onChange={() => handover.choose("supplement")} />
                      <span>
                        <strong>补充材料</strong>
                        <small>供本人离线核对本版详表</small>
                      </span>
                    </label>
                    <label>
                      <input type="radio" name={name} checked={handover.kind === "project"}
                        onChange={() => handover.choose("project")} />
                      <span>
                        <strong>复算项目</strong>
                        <small>为接手人选择可提供的文件</small>
                      </span>
                    </label>
                  </>
                )}
              </fieldset>
            )}
            {handover.kind ? handover.panel : (
              <>
                {!alternatives && <p>本版没有数据附件。阅读副本保留正文、静态图表和引用，可直接打印。</p>}
                {!full &&
                  (failure ? (
                    <p role="alert">{failure}</p>
                  ) : !prepared ? (
                    <p role="status">正在本机核对图文与引用…</p>
                  ) : (
                    alternatives && (
                      <p className="report-file-contents">
                        {!!edition.figures && <>{edition.figures} 幅图已转为静态图片。</>}
                        {omitted && <>{omitted}不随副本保存。</>}
                      </p>
                    )
                  ))}
                {full && !!count && (
                  <div className="download-inventory">
                    <p className="download-responsibility">
                      附件无需登录就能取出。明细表可能还原原始记录。
                      {edition.attachments.some(file => file.archive)
                        && "压缩包还可能包含上传原件或其他压缩包，请逐层核对。"}
                      {canExport && "复算项目的勾选不影响这里的附件。"}
                      转交前请核实权限。
                    </p>
                    <table>
                      <thead>
                        <tr>
                          <th>附件</th>
                          <th>内容</th>
                          <th>规模</th>
                        </tr>
                      </thead>
                      <tbody>
                        {edition.attachments.map((file, index) => (
                          <tr key={index}>
                            <td>{file.filename}</td>
                            <td>{file.archive ? "压缩包（未列出包内文件）" : file.purpose}</td>
                            <td>
                              {file.rows != null
                                ? file.rows + " 行 × " + file.columns + " 列"
                                : file.bytes != null
                                  ? fileSize(file.bytes)
                                  : "未能核对"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {edition.attachments.some(file => file.rows != null) && <small>行数不计表头。</small>}
                  </div>
                )}
                {full && !!edition.embeddedPages && <p>内嵌页面中还可能含有其他数据，无法逐项核对。</p>}
                {(!full || !count) && <p className="download-responsibility">
                  {selected?.includes("<table") && "正文表格仍可能保留原值。"}
                  转交前请检查引语、图中标签和小样本数值是否会暴露具体对象。
                </p>}
                {font === undefined && <p role="status">正在准备离线字体…</p>}
                {font === "" && <p role="note">未能附上离线字体，请在已安装中文字体的设备上阅读。</p>}
                {saveError && <p role="alert">浏览器未能保存文件，可重新尝试。</p>}
              </>
            )}
          </>
        )}
      </section>
    </Modal>
  );
}

/** Freeze the chosen edition before preparing any files. No lookup of "latest". */
export function ReportDownload({
  report,
  distinction = "",
  newer,
  suggestion,
}: {
  report: ProgressReport;
  distinction?: string;
  newer?: ReportSummary;
  suggestion?: boolean;
}) {
  const [selected, setSelected] = useState<Selection>();
  return (
    <>
      <button
        type="button"
        className="report-download text-button"
        title="核对这版报告和随附内容"
        aria-haspopup="dialog"
        onClick={() => setSelected({ report, distinction, newer, suggestion })}
      >
        <Icon name="download" />
        下载报告
      </button>
      {selected &&
        createPortal(
          <ModalAssistantContext.Provider value={null}>
            <EditionDownload {...selected} close={() => setSelected(undefined)} />
          </ModalAssistantContext.Provider>,
          document.body,
        )}
    </>
  );
}
