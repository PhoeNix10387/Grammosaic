import { useLayoutEffect, useRef, useState } from "react";
import { ApiError } from "../../shared/api/client";
import { reportHandoverApi, type ReportHandover, type ReportExport } from "../../shared/api/reportHandover";
import type { ProgressReport } from "../../shared/api/report";
import { readSignal } from "../../shared/useObjectRead";
import { fileSize } from "../files/FileUpload";

type Kind = ReportExport["kind"];
type Item = ReportHandover["items"][number];

function groupFiles(items: Item[]) {
  const groups = new Map<string, Item[]>();
  for (const item of items) {
    // A missing digest cannot establish identity. Never extend a choice to a restricted item.
    const group = item.selectable && item.available && item.sha256 ? "content:" + item.sha256 : "item:" + item.key;
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group)!.push(item);
  }
  return Array.from(groups.values());
}

function Limits({ notes }: { notes: string[] }) {
  return notes.length ? <ul>{notes.map((note, i) => <li key={i}>{note}</li>)}</ul> : null;
}

function ProjectFiles({ data, selected, toggle, review }: {
  review: (file: Item) => void;
  data: ReportHandover;
  selected: string[];
  toggle: (keys: string[], checked: boolean) => void;
}) {
  const unavailable = data.items.filter(item => !item.available || !item.selectable).length;
  return (
    <>
      <p>这里按计算步骤打包所选文件。若助手答复另附独立复算包，请从该答复的下载链接另行取回。</p>
      {unavailable > 0 && (
        <p><strong>有 {unavailable} 项受限或无法提供。</strong>即使选齐其余文件，相关步骤仍可能无法复跑。</p>
      )}
      <p>只勾选已审阅且有权转交的文件。未提供的文件列为缺口。下载不会执行程序或核验许可。</p>
      {!!data.runs.length && (
        <details>
          <summary>原计算步骤与限制（{data.runs.length} 步）</summary>
          {data.runs.map(run => (
            <div key={run.step}>
              <strong>{run.step}　{run.title}</strong>
              <small>{[run.language, run.status].filter(Boolean).join("　")}</small>
              <Limits notes={run.limitations} />
            </div>
          ))}
        </details>
      )}
      {groupFiles(data.items).map(group => {
        const item = group[0];
        const allowed = item.available && item.selectable;
        return (
          <div className="handover-file" key={item.key}>
            <label>
              <input type="checkbox" disabled={!allowed} checked={selected.includes(item.key)}
                onChange={event => toggle(group.map(file => file.key), event.target.checked)} />
              <span>
                <strong>{item.label}</strong>
                <small>{item.step}　{item.role}{item.available && "　" + fileSize(item.size)}</small>
                {group.length > 1 && <small>内容相同，一并选择其余 {group.length - 1} 处</small>}
                {group.slice(1).map(file => (
                  <small key={file.key}>{file.step}　{file.role}　{file.label}</small>
                ))}
                {!allowed && <small>缺口　{item.reason || "无法提供"}</small>}
              </span>
            </label>
            {(allowed || item.preview || item.sha256) && (
              <details>
                <summary>核对文件<span className="sr-only">　{item.step}　{item.label}</span></summary>
                {item.preview && <pre>{item.preview}</pre>}
                {item.sha256 && <small>SHA-256　{item.sha256}</small>}
                {allowed && (
                  <button type="button" className="text-button" onClick={() => review(item)}>
                    下载全文核对（TXT）<span className="sr-only">　{item.step}　{item.label}</span>
                  </button>
                )}
              </details>
            )}
          </div>
        );
      })}
      <p role="status">
        {selected.length ? `已选 ${selected.length} 项，另有 ${data.items.length - selected.length} 项文件列为缺口。`
          : "未选择研究文件。可下载缺口清单，包内另附说明和核对工具。"}
      </p>
    </>
  );
}

export function useReportHandover(
  report: ProgressReport, save: (blob: Blob, filename: string) => void, close: () => void,
) {
  const [kind, setKind] = useState<Kind>();
  const [data, setData] = useState<ReportHandover>();
  const [selected, setSelected] = useState<string[]>([]);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  const alert = useRef<HTMLParagraphElement>(null);
  useLayoutEffect(() => {
    if (error) alert.current?.focus();
  }, [error]);
  useLayoutEffect(() => () => active.current?.abort(), []);

  async function choose(next?: Kind) {
    active.current?.abort();
    setKind(next);
    setData(undefined);
    setSelected([]);
    setConfirmed(false);
    setBusy("");
    setError("");
    if (!next) return;
    const controller = active.current = new AbortController();
    try {
      const result = await reportHandoverApi.read(report, readSignal(controller));
      if (!controller.signal.aborted) setData(result);
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "暂时无法读取清单。");
    }
  }

  const project = kind === "project";
  const label = project ? "复算项目" : "补充材料";
  const needsConfirmation = project && selected.length > 0;
  const disabled = !data || !!busy || (needsConfirmation && !confirmed);
  async function download(file?: Item) {
    if (!kind || !data || busy || (!file && disabled)) return;
    const controller = active.current = new AbortController();
    setBusy(file ? "正在读取全文…" : "正在打包…");
    setError("");
    try {
      if (file) {
        const text = await reportHandoverApi.text(report, file.key, data.fingerprint, readSignal(controller));
        if (!controller.signal.aborted) save(text, `核对全文-${file.sha256.slice(0, 12)}.txt`);
        return;
      }
      const blob = await reportHandoverApi.download(report, {
        kind, fingerprint: data.fingerprint, selected: project ? selected : [],
        confirmation: needsConfirmation && confirmed,
      }, readSignal(controller));
      if (controller.signal.aborted) return;
      save(blob, `${label}-第${report.edition!.number}版-${data.edition_sha256.slice(0, 12)}.zip`);
      close();
    } catch (cause) {
      if (controller.signal.aborted) return;
      if (cause instanceof ApiError && cause.status === 409) setData(undefined);
      setError(cause instanceof Error ? cause.message : "未能下载文件，请重试。");
    } finally {
      if (!controller.signal.aborted) setBusy("");
    }
  }
  const panel = kind && (
    <div className="report-handover">
      {data ? (
        <>
          <Limits notes={data.limitations} />
          {project ? (
            <fieldset disabled={!!busy}>
              <legend>逐步复核材料</legend>
              <ProjectFiles data={data} selected={selected} review={download} toggle={(keys, checked) => {
                setSelected(checked ? [...selected, ...keys] : selected.filter(key => !keys.includes(key)));
                setConfirmed(false);
              }} />
            </fieldset>
          ) : (
            <>
              {!!data.sections.length && <p>详表可能保留原值或受限资料，仅供本人核对，请勿直接转交。</p>}
              {data.sections.length ? (
                <ul>{data.sections.map((section, i) => <li key={i}>{section.title}　{section.rows} 行</li>)}</ul>
              ) : <p>本版没有可另列的明细，压缩包只含版次说明和空表清单。</p>}
            </>
          )}
        </>
      ) : !error ? <p role="status">正在读取本版清单…</p> : null}
      {error && (
        <p role="alert" ref={alert} tabIndex={-1}>
          {error} {!data && <button type="button" onClick={() => choose(kind)}>重新读取清单</button>}
        </p>
      )}
    </div>
  );
  const action = (
    <>
      {data && needsConfirmation && (
        <label className="handover-confirm">
          <input type="checkbox" checked={confirmed} disabled={!!busy}
            onChange={event => setConfirmed(event.target.checked)} />
          我已审阅所选 {selected.length} 项，确认有权将它们提供给接手人。
        </label>
      )}
      <button type="button" className="primary" disabled={disabled} aria-busy={!!busy} onClick={() => download()}>
        {busy || (project && data && !selected.length ? "下载缺口清单" : "下载" + label)}
      </button>
    </>
  );
  return { kind, choose, panel, action };
}
