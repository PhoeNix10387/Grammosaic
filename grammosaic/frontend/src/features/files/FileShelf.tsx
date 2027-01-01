import { useContext, useEffect, useState, useLayoutEffect, useRef } from "react";
import {
  filesApi,
  type ArchiveImport,
  type FilePreview,
  type ResearchFile,
} from "../../shared/api/files";
import type { Study } from "../../shared/study";
import type { ProjectSummary } from "../../shared/api/projects";
import { ProjectReader } from "./ProjectReader";
import { DisclosureIcon, Icon } from "../../shared/Icon";
import { CodeArtifactPreview } from "../code/CodeArtifactPreview";
import { LARGE_TABLE_BYTES } from "../code/readCodeTable";
import { ReadingTable } from "../../shared/ReadingTable";
import { Modal } from "../../shared/Modal";
import { CiteSelection } from "../../shared/ResearchElement";
import { fileReference } from "./discussionFiles";
import { PdfReading } from "./PdfReading";
import { PageImageButton } from "../sources/PageImageButton";
import { useObjectRead } from "../../shared/useObjectRead";
import type { CitedRow } from "../evidence/SourceReadings";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { FileUpload, FileUploadForm, MaterialUpload, fileSize, SkippedList } from "./FileUpload";
import "./FileShelf.css";

const sourceName = (file: ResearchFile) =>
  file.archive
    ? `${file.archive.filename} / ${file.archive.path}`
    : file.filename;
const preparedPdf = (file: ResearchFile) =>
  file.media_type === "application/pdf" && file.purpose === "literature";
type Group = {
  files: ResearchFile[];
  origin?: ResearchFile["archive"];
  project?: ProjectSummary;
  ordinal?: number;
};

function groupImports(files: ResearchFile[], projects: ProjectSummary[], needle: string) {
  const groups = new Map<string, Group>();
  for (const project of projects) {
    const key = project.archive_id ? "zip:" + project.archive_id : "project:" + project.id;
    groups.set(key, { files: [], project });
  }
  for (const file of files) {
    const key = file.archive ? `zip:${file.archive.id}` : `file:${file.id}`;
    let group = groups.get(key);
    if (!group) {
      group = { files: [] };
      groups.set(key, group);
    }
    group.origin ??= file.archive;
    group.files.push(file);
  }
  const created = (group: Group) => (group.project ?? group.files[0]).created_at ?? "";
  const ordered = Array.from(groups.entries()).sort(([, a], [, b]) =>
    created(a).localeCompare(created(b)),
  );
  const batches = new Map<string, number>();
  for (const [, group] of ordered) {
    const name = group.project?.filename ?? group.origin?.filename;
    if (!name) continue;
    group.ordinal = (batches.get(name) ?? 0) + 1;
    batches.set(name, group.ordinal);
  }
  return ordered.reverse().flatMap(([key, group]) => {
    const projectMatch = group.project?.filename.toLocaleLowerCase().includes(needle);
    const matched =
      needle && !projectMatch
        ? group.files.filter((file) => sourceName(file).toLocaleLowerCase().includes(needle))
        : undefined;
    const name = group.project?.filename ?? group.origin?.filename;
    const repeated = name && batches.get(name)! > 1;
    return matched?.length === 0
      ? []
      : [
          {
            key,
            ...group,
            matched,
            ordinal: repeated ? group.ordinal : undefined,
          },
        ];
  });
}

function SkippedMembers({
  research,
  archive,
  known,
  retained,
}: {
  research: string;
  archive: NonNullable<ResearchFile["archive"]>;
  known?: ArchiveImport["skipped"];
  retained?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const read = useObjectRead(
    known ? null : JSON.stringify([research, archive.id]),
    (signal) => filesApi.skipped(research, archive.id, signal),
    undefined,
    { enabled: open, reuseCompleted: true },
  );
  const items = known ?? read.value;
  return (
    <details className="file-upload-skipped" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        有 {archive.skipped_count} 份文件{retained ? "仅随项目保留" : "未导入"}，查看原因
      </summary>
      {items ? (
        <SkippedList skipped={items} />
      ) : (
        open && <ReadFeedback label={retained ? "仅随项目保留的文件" : "未导入的文件"} {...read} />
      )}
    </details>
  );
}

const fileKind = (file: ResearchFile) => (file.purpose === "literature" ? "参考文献" : "研究数据");

function FileEntry({ file, open }: { file: ResearchFile; open: (file: ResearchFile) => void }) {
  const folder = file.archive?.path.split("/").slice(0, -1).join(" / ");
  return (
    <li className="file-entry">
      <button type="button" aria-label={sourceName(file)} onClick={() => open(file)}>
        <span className="file-shelf-icon">
          <Icon name={file.purpose === "literature" ? "book" : "table"} />
        </span>
        <span className="file-shelf-text">
          <strong>{file.filename}</strong>
          <small>
            {folder && `${folder}　`}
            {fileKind(file)}
            {file.public_source && !file.archive && "　来自公开网站"}
          </small>
          {!file.readable && <small className="file-attention">导入时无法预览，可下载原件</small>}
        </span>
        <Icon name="chevron-right" size={14} />
      </button>
    </li>
  );
}

function ArchiveGroup({
  origin,
  files,
  matched,
  search,
  ordinal,
  research,
  receipt,
  open,
  retained,
}: {
  origin: NonNullable<ResearchFile["archive"]>;
  files: ResearchFile[];
  matched?: ResearchFile[];
  search: string;
  ordinal?: number;
  research: string;
  receipt?: ArchiveImport;
  open: (file: ResearchFile) => void;
  retained?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const latest = receipt?.files[0]?.archive?.id === origin.id;
  const zipFile = !retained && files[0]?.public_source?.archive_file_id;
  const unreadable = files.filter((file) => !file.readable);
  const items = matched ?? [...unreadable, ...files.filter((file) => file.readable)];
  // A match opens the batch without overwriting the reader's earlier expansion.
  const [closedSearch, setClosedSearch] = useState("");
  const shown = matched ? closedSearch !== search : expanded;
  return (
    <>
      <button
        className="file-batch-title"
        aria-expanded={shown}
        onClick={() => (matched ? setClosedSearch(shown ? search : "") : setExpanded(!shown))}
      >
        <DisclosureIcon expanded={shown} size={16} />
        <span>
          <strong>
            {retained ? "单独查看原件" : origin.filename}
            {ordinal && `（第 ${ordinal} 次）`}
          </strong>
          <small>
            {matched ? `匹配 ${matched.length} / ${files.length} 份` : `已导入 ${files.length} 份`}
            {unreadable.length > 0 && (
              <span className="file-attention">　{unreadable.length} 份无法预览</span>
            )}
          </small>
        </span>
      </button>
      {zipFile && (
        <a
          className="file-batch-download"
          href={filesApi.download(research, zipFile)}
          download={origin.filename}
        >
          下载原始 ZIP{origin.skipped_count ? "（含未导入文件）" : ""}
        </a>
      )}
      {!zipFile && !retained && (
        <small className="file-batch-download">这次导入未保留原始 ZIP，只能查看已登记的文件。</small>
      )}
      {!!origin.skipped_count && (
        <SkippedMembers
          archive={origin}
          research={research}
          known={latest ? receipt.skipped : undefined}
          retained={retained}
        />
      )}
      {shown && (
        <ul>
          {items.map((file) => (
            <FileEntry key={file.id} file={file} open={open} />
          ))}
        </ul>
      )}
    </>
  );
}

export function FileShelf({ study }: { study: Study }) {
  const files = study.server.files ?? [];
  const projects = study.server.projects ?? [];
  const selection = useContext(MaterialUpload);
  const shelf = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [receipt, setReceipt] = useState<ArchiveImport>();
  const needle = query.trim().toLocaleLowerCase();
  const groups = groupImports(files, projects, needle);
  const [inspected, setInspected] = useState<ProjectSummary>();
  const [reading, setReading] = useState<ResearchFile | null>(null);
  const open = setReading;
  const handlers = { study, onArchive: setReceipt, onUploaded: () => setQuery("") };
  const chosenFile = selection?.pending?.file;
  const rejected = !chosenFile && !!selection?.error && !selection.notice;
  useEffect(() => {
    const node = shelf.current;
    if (!node || (!chosenFile && !rejected)) return;
    node.scrollTop = 0;
    node
      .querySelector<HTMLElement>(rejected ? ".file-shelf-upload" : ".file-upload-form select")
      ?.focus({ preventScroll: true });
  }, [chosenFile, rejected]);
  return (
    <div className="file-shelf" ref={shelf}>
      {selection ? <FileUploadForm selection={selection} {...handlers} /> : <FileUpload {...handlers} />}
      {!files.length && !projects.length && !chosenFile && !rejected && (
        <p className="bag-empty">上传文件仅用于本研究，不加入公共文献库。</p>
      )}
      {(files.length + projects.length > 5 || files.some((file) => file.archive)) && (
        <input
          type="search"
          className="file-shelf-search"
          aria-label="查找上传文件"
          value={query}
          placeholder="查找项目或原件名称"
          onChange={(event) => setQuery(event.target.value)}
        />
      )}
      {files.length + projects.length > 0 && !groups.length && <p>没有找到匹配的文件。</p>}
      <ul className="file-shelf-list" aria-label="本研究上传的文件">
        {groups.map(({ key, origin, project, files: batch, matched, ordinal }) =>
          origin || project ? (
            <li className="file-batch" key={key}>
              {project && (
                <button type="button" className="file-project" onClick={() => setInspected(project)}>
                  <span className="file-shelf-icon">
                    <Icon name="folder" />
                  </span>
                  <span className="file-shelf-text">
                    <strong>
                      {project.filename}
                      {ordinal && `（第 ${ordinal} 次）`}
                    </strong>
                    <small>
                      项目副本　第 {project.generation} 版　{project.file_count} 个文件
                    </small>
                  </span>
                  <span>
                    打开项目 <Icon name="chevron-right" size={14} />
                  </span>
                </button>
              )}
              {origin && (
                <ArchiveGroup
                  retained={!!project}
                  origin={origin}
                  files={batch}
                  matched={matched}
                  search={needle}
                  ordinal={project ? undefined : ordinal}
                  research={study.server.id}
                  receipt={receipt}
                  open={open}
                />
              )}
            </li>
          ) : (
            <FileEntry key={key} file={batch[0]} open={open} />
          ),
        )}
      </ul>
      {inspected && (
        <ProjectReader
          research={study.server.id}
          project={inspected}
          study={study}
          onOriginal={open}
          close={() => setInspected(undefined)}
        />
      )}
      {reading && (
        <FileReader
          key={reading.id}
          research={study.server.id}
          reading={reading}
          close={() => setReading(null)}
        />
      )}
    </div>
  );
}

// CSV and TSV coordinates count logical rows, including the header.
const rowOffset = (row: number) => Math.floor((row - 2) / 30) * 30;

function MatchingRows({
  research,
  file,
  row,
  column,
  go,
  close,
}: {
  research: string;
  file: string;
  row: number;
  column: number;
  go: (row: number) => void;
  close: () => void;
}) {
  const [offset, setOffset] = useState(0);
  const read = useObjectRead(
    JSON.stringify([research, file, row, column, offset]),
    (signal) =>
      filesApi.sameValues(research, file, row, column, offset, signal),
  );
  const data = read.value;
  const differing = data?.differing_columns ?? [];
  const title = (index: number) =>
    data?.columns?.[index] || "第 " + (index + 1) + " 列";
  return (
    <section className="matching-rows" aria-label="原表同值核查">
      <div>
        {data && (
          <span>
            {title(column)} 与第 {row} 行相同的有 {data.total_rows} 行。
            {data.total_rows === 1
              ? "没有其他同值行。"
              : differing.length
                ? differing.map(title).join("、") + "存在差异。"
                : "各列原值均相同。"}
          </span>
        )}
        <button type="button" className="text-button" onClick={close}>
          结束核对
        </button>
      </div>
      {!data && <ReadFeedback label="原表同值行" {...read} />}
      {data && (
        <div className="matching-list">
          <table>
            <thead>
              <tr>
                <th>原表行</th>
                <th>{title(column)}</th>
                {differing.map((i) => (
                  <th key={i}>{title(i)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rows?.map((cells, i) => {
                const number = data.row_numbers![i];
                return (
                  <tr key={number}>
                    <th scope="row">
                      <button
                        type="button"
                        className="text-button"
                        onClick={() => go(number)}
                      >
                        第 {number} 行
                      </button>
                    </th>
                    <td>{cells[column]}</td>
                    {differing.map((j) => (
                      <td key={j}>
                        {cells[j] === ""
                          ? "（空）"
                          : (cells[j] ?? "（无此列）")}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {data && (offset > 0 || data.next_offset != null) && (
        <nav aria-label="同值行分页">
          <button
            type="button"
            onClick={() => setOffset(offset - 10)}
            disabled={offset === 0}
          >
            上一页
          </button>
          <button
            type="button"
            onClick={() => setOffset(data.next_offset!)}
            disabled={data.next_offset == null}
          >
            下一页
          </button>
        </nav>
      )}
    </section>
  );
}

export function FileReader({
  research,
  reading,
  initialSheet,
  onSelectSheet,
  row,
  expected,
  close,
}: {
  research: string;
  reading: ResearchFile;
  initialSheet?: string;
  onSelectSheet?: (sheet: string) => void;
  row?: number;
  expected?: CitedRow;
  close: () => void;
}) {
  const delimited = reading.media_type !== "text/plain" && /\.(csv|tsv|tab)$/i.test(reading.filename);
  // A cited row opens in its original context. Large standalone tables start
  // as frozen windows so an unusually long field cannot block the other rows.
  const [browse, setBrowse] = useState(() =>
    delimited && !row && !expected && reading.readable && reading.size >= LARGE_TABLE_BYTES);
  const [preview, setPreview] = useState<FilePreview | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [readingPage, setReadingPage] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [target, setTarget] = useState(row);
  const [comparison, setComparison] = useState<{
    row: number;
    column: number;
  }>();
  const [offset, setOffset] = useState(row ? rowOffset(row) : 0);
  const targetRow = useRef<HTMLTableRowElement>(null);
  const [page, setPage] = useState(1);
  const [sheet, setSheet] = useState(initialSheet);
  const [sheets, setSheets] = useState<string[]>([]);
  useEffect(() => {
    if (browse || !reading.readable || preparedPdf(reading)) return;
    let active = true;
    setReadingPage(true);
    setPreviewError("");
    filesApi.preview(research, reading.id, offset, page, sheet).then(
      (value) => {
        if (active) {
          setReadingPage(false);
          if (expected && (
            expected.file_id !== value.file.id || expected.sha256 !== value.file.sha256 ||
            (rowOffset(expected.number) === offset && (
              JSON.stringify(value.columns)!==JSON.stringify(expected.columns) ||
              JSON.stringify(value.rows?.[expected.number - value.offset - 2])!==JSON.stringify(expected.cells)
            ))
          )) {
            setPreviewError("这份原表的版本或行序与当时的记录不一致，无法定位所引行。");
            setPreview(null);
            return;
          }
          setPreview(value);
          setSheets(value.sheets ?? []);
        }
      },
      (cause: Error) => {
        if (active) {
          setReadingPage(false);
          setPreviewError(cause.message);
        }
      },
    );
    return () => {
      active = false;
    };
  }, [reading, research, offset, page, sheet, attempt, expected, browse]);
  const visibleOffset = preview?.offset ?? 0;
  const visiblePage = preview?.page ?? 1;
  const picture = reading.media_type?.startsWith("image/");
  const numbered = preview?.format === "csv" || preview?.format === "tsv";
  const lastRow = (preview?.total_rows ?? 0) + 1;
  function reveal() {
    const tr = targetRow.current;
    const viewport = tr?.closest(".file-table-scroll");
    if (tr && viewport) {
      viewport.scrollTop +=
        tr.getBoundingClientRect().top -
        viewport.getBoundingClientRect().top -
        (viewport.clientHeight - tr.offsetHeight) / 2;
    }
  }
  useLayoutEffect(reveal, [target, preview]);
  return (
    <Modal
      className="file-preview-window"
      title={reading.filename}
      layout="reading"
      close={close}
    >
      <div
        className="file-reading"
        data-tabular={browse || !!preview?.columns || undefined}
      >
        <p className="file-reading-source">
          <span>
            {reading.archive && (
              <small className="file-archive-path">{sourceName(reading)}</small>
            )}
            {reading.public_source ? "从公开网站导入的" : "本研究上传的"}
            {fileKind(reading)}　{fileSize(reading.size)}
            {reading.public_source && (
              <>　<span title={reading.public_source.url}>
                来源 {new URL(reading.public_source.url).hostname}
              </span></>
            )}
          </span>
          {onSelectSheet && !readingPage && !previewError && preview?.sheet && (
            <button type="button" onClick={() => onSelectSheet(preview.sheet!)}>选用这张工作表</button>
          )}
          {!browse && !onSelectSheet && reading.readable && !readingPage && !previewError &&
            (preparedPdf(reading) || (preview?.file.id === reading.id &&
              preview.file.sha256 === reading.sha256)) && (
              <CiteSelection
                researchId={research}
                reference={fileReference(reading, preview?.sheet ?? undefined)}
                label={preview?.sheet ? "引用这张工作表" : "引用整份文件"}
              />
            )}
          {delimited && !onSelectSheet && !expected && !previewError &&
            <button type="button" className="text-button" onClick={() => {
              setComparison(undefined);
              setBrowse(!browse);
            }}>{browse ? reading.readable ? "按行号或同值核对" : "返回文件信息"
              : reading.readable ? "选行与导出" : "尝试按行读取"}</button>}
          {(picture || reading.media_type === "application/pdf") && (
            <PageImageButton
              research={research}
              source={{ kind: "upload", id: reading.id }}
              page={visiblePage}
              label={picture ? "查看图片与授权" : "查看原页与授权"}
            />
          )}
          <a
            href={filesApi.download(research, reading.id)}
            download={reading.filename}
          >
            下载原文件
          </a>
        </p>
        {browse ? <CodeArtifactPreview paged name={reading.filename} mediaType="text/csv"
          upload={{file_id: reading.id, filename: reading.filename, sha256: reading.sha256}}
          researchId={research} url={filesApi.download(research, reading.id)}
          rowIndices={row && row >= 2 ? [row - 2] : undefined} locateSelection /> : <>
        {numbered && preview?.total_rows === 0 && <p>表头下没有数据行。</p>}
        {numbered && preview?.columns && lastRow >= 2 && (
          <form
            className="file-row-locator"
            onSubmit={(event) => {
              event.preventDefault();
              const field = event.currentTarget.elements.namedItem(
                "row",
              ) as HTMLInputElement;
              const next = field.valueAsNumber;
              setComparison(undefined);
              setTarget(next);
              setOffset(rowOffset(next));
              if (next === target) reveal();
            }}
          >
            <label>
              第{" "}
              <input
                type="number"
                name="row"
                required
                min={2}
                max={lastRow}
                key={target}
                defaultValue={target}
                aria-label="原表行号"
              />{" "}
              行
            </label>
            <button type="submit" disabled={readingPage}>
              定位
            </button>
            <span>表头为第 1 行</span>
            {!comparison && <span>点选单元格可核对同列中的相同值</span>}
            {target && target > lastRow && !readingPage && (
              <span role="status">
                原表止于第 {lastRow} 行，无法定位第 {target} 行。
                {visibleOffset > 0 && (
                  <button type="button" onClick={() => setOffset(0)}>
                    查看表首
                  </button>
                )}
              </span>
            )}
          </form>
        )}
        {comparison && (
          <MatchingRows
            key={comparison.row + "-" + comparison.column}
            {...comparison}
            file={reading.id}
            research={research}
            close={() => setComparison(undefined)}
            go={(number) => {
              setTarget(number);
              setOffset(rowOffset(number));
              if (number === target) reveal();
            }}
          />
        )}
        {sheets.length > 1 && (
          <label>
            工作表{" "}
            <select
              aria-label="工作表"
              value={sheet ?? preview?.sheet ?? sheets[0]}
              onChange={(event) => {
                setPreview(null);
                setSheet(event.target.value);
                setOffset(0);
              }}
            >
              {sheets.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        )}
        {previewError && (
          <p role="alert" className="file-read-error">
            {previewError} {preview && "仍显示原页。"}{" "}
            <button type="button" onClick={() => setAttempt((n) => n + 1)}>
              重试读取
            </button>
          </p>
        )}
        {preparedPdf(reading) ? (
          <PdfReading key={reading.id} research={research} file={reading.id} />
        ) : !reading.readable ? (
          <>
            <p>{delimited && !expected
              ? "自动预览未完成，可尝试按行读取或下载原件核对。"
              : "无法预览，原文件已保存。可下载原件核对。"}</p>
            {reading.read_error && (
              <details>
                <summary>查看读取错误</summary>
                {reading.read_error}
              </details>
            )}
          </>
        ) : !preview ? (
          !previewError && <p role="status">正在读取…</p>
        ) : (
          <>
            {picture && <p>可以在原图上选择允许助手查看的区域。</p>}
            {preview.columns && (
              <ReadingTable
                className="file-table-scroll"
                label="原文件数据表"
                page={visibleOffset}
              >
                <thead>
                  <tr>
                    {numbered && (
                      <th className="file-line" scope="col">
                        行号
                      </th>
                    )}
                    {preview.columns.map((column, i) => (
                      <th key={i} scope="col">
                        {column}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.rows?.map((row, i) => (
                    <tr
                      key={i}
                      aria-current={
                        target === visibleOffset + i + 2
                          ? "location"
                          : undefined
                      }
                      ref={
                        target === visibleOffset + i + 2 ? targetRow : undefined
                      }
                    >
                      {numbered && (
                        <th className="file-line" scope="row">
                          {visibleOffset + i + 2}
                        </th>
                      )}
                      {row.map((cell, j) => {
                        const number = visibleOffset + i + 2;
                        const text =
                          cell == null
                            ? ""
                            : typeof cell === "object"
                              ? JSON.stringify(cell)
                              : String(cell);
                        return (
                          <td key={j}>
                            {numbered && text.trim() ? (
                              <button
                                className="file-compare-cell"
                                type="button"
                                title={"核对与第 " + number + " 行这格相同的值"}
                                onClick={() => {
                                  setTarget(number);
                                  setComparison({ row: number, column: j });
                                }}
                              >
                                {text}
                              </button>
                            ) : (
                              text
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </ReadingTable>
            )}
            {preview.visual_gap && (
              <p>
                本页有部分内容未转成文字。{" "}
                <a href={filesApi.original(research, reading.id, visiblePage)} target="_blank" rel="noopener">
                  打开原文件第 {visiblePage} 页
                </a>
              </p>
            )}
            {preview.text != null && (
              <pre className="file-text">{preview.text}</pre>
            )}
            {preview.columns &&
              preview.total_rows != null &&
              preview.total_rows > 30 &&
              visibleOffset < preview.total_rows && (
                <nav aria-label="文件行分页" aria-busy={readingPage}>
                  <button
                    disabled={visibleOffset === 0}
                    onClick={() => setOffset(Math.max(0, visibleOffset - 30))}
                  >
                    上一页
                  </button>{" "}
                  <span aria-live="polite">
                    {numbered
                      ? `第 ${visibleOffset + 2}–${Math.min(visibleOffset + 31, lastRow)} 行，共 ${preview.total_rows} 条数据`
                      : `${visibleOffset + 1}–${Math.min(visibleOffset + 30, preview.total_rows)} / ${preview.total_rows} 行`}
                  </span>{" "}
                  <button
                    disabled={visibleOffset + 30 >= preview.total_rows}
                    onClick={() => setOffset(visibleOffset + 30)}
                  >
                    下一页
                  </button>
                </nav>
              )}
            {!preview.columns &&
              preview.format !== "pdf" &&
              (visibleOffset > 0 || preview.next_offset != null) && (
                <nav aria-label="文件文本分页" aria-busy={readingPage}>
                  <button
                    disabled={visibleOffset === 0}
                    onClick={() => setOffset(Math.max(0, visibleOffset - 30))}
                  >
                    上一段
                  </button>{" "}
                  <span>第 {visibleOffset + 1} 行起</span>{" "}
                  <button
                    disabled={preview.next_offset == null}
                    onClick={() => setOffset(preview.next_offset!)}
                  >
                    下一段
                  </button>
                </nav>
              )}
            {preview.page_count != null && preview.page_count > 1 && (
              <nav aria-label="文件页分页" aria-busy={readingPage}>
                <button
                  disabled={visiblePage === 1}
                  onClick={() => setPage(visiblePage - 1)}
                >
                  上一页
                </button>{" "}
                <span>
                  {visiblePage} / {preview.page_count} 页
                </span>{" "}
                <button
                  disabled={visiblePage >= preview.page_count}
                  onClick={() => setPage(visiblePage + 1)}
                >
                  下一页
                </button>
              </nav>
            )}
          </>
        )}
        </>}
      </div>
    </Modal>
  );
}
