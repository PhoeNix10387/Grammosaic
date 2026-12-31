import { formatNumberText } from "../../shared/formatNumberText";
import { ResearchMarkdown } from "./ResearchMarkdown";
import { useContext } from "react";
import type { Study } from "../../shared/study";
import { TraceButton } from "../evidence/EvidenceReader";
import { WebReadings } from "../evidence/WebReadings";
import { ReplyReading } from "./ReplyReading";
import { reportProductLabel } from "../report/reportEdition";
import type { PathTarget } from "../../shared/api/workspace";
import { samplingTableTitle } from "../../shared/samplingArtifacts";
import { Icon } from "../../shared/Icon";
import {
  candidateGroupsForTask,
  readableWorkLabel,
  replyDestination,
  type Task,
} from "./taskState";

/** An answer records a question version. Only the graph knows which findings
 * still apply to that question, including when an analysis is shared. */
export function ReplyEvidence({
  task,
  study,
  text,
  onOpenDirection,
}: {
  task: Task;
  study: Study;
  text?: string;
  onOpenDirection?: (id: string) => void;
}) {
  const workspace = useContext(ReplyReading);
  const inquiry =
    workspace?.research === study.server.id ? workspace.inquiry : undefined;
  const direction = task.result?.direction;
  const item =
    direction &&
    inquiry?.items.find(
      (i) => i.id === direction.id && i.content.kind === "question",
    );
  const updated = item && direction && item.version > direction.version;
  const current =
    item &&
    inquiry?.findings?.some((f) =>
      f.positions.some(
        (p) => p.question_id === item.id && p.status === "current",
      ),
    );
  const label = current ? "查看当前判断" : "在研究图中查看问题";
  const claims = task.result?.claims;
  return (
    <div className="assistant-answer-evidence">
      {updated && (
        <details className="reply-revision">
          <summary>此后研究问题有更新</summary>
          <p>
            答复时为第 {direction.version} 版，现在为第 {item.version} 版。
          </p>
          <p>{direction.text}</p>
          {item.content.kind === "question" &&
            item.content.text !== direction.text && (
              <p>现问的是「{item.content.text}」</p>
            )}
        </details>
      )}
      {direction && onOpenDirection && (!inquiry || item) && (
        <button
          type="button"
          className="assistant-direction"
          title={direction.text}
          aria-label={`${label}　${direction.text}`}
          onClick={() => onOpenDirection(direction.id)}
        >
          <Icon name="locate" size={15} />
          {label}
        </button>
      )}
      {text &&
        (/https?:\/\//i.test(text) ||
          claims?.some((c) => c.basis === "source")) && (
          <WebReadings
            research={study.server.id}
            literature={study.server.literature}
            task={task.id}
            text={text}
            citations={claims?.flatMap((c) => c.evidence_refs)}
          />
        )}
      {text &&
        (task.has_citations ||
          Object.keys(task.reply_links ?? {}).length > 0) && (
          <TraceButton
            research={study.server.id}
            target={{ kind: "task", id: task.id }}
            label="查看答复依据"
          />
        )}
    </div>
  );
}

export function ReplyFindings({
  task,
  answer,
  historical,
  onOpenDelivery,
}: {
  task: Task;
  answer: boolean;
  historical?: boolean;
  onOpenDelivery?: (target: PathTarget) => void;
}) {
  const findings = task.result?.claims?.filter((c) => c.basis !== "operation");
  if (!findings?.length) return null;
  const content = findings.map((claim, index) => (
    <div key={index} className="assistant-claim">
      <ResearchMarkdown
        text={claim.text}
        task={task}
        verbatim={historical}
        onOpenDelivery={onOpenDelivery}
      />
      {claim.qualification && (
        <small>
          {historical
            ? claim.qualification
            : formatNumberText(claim.qualification)}
        </small>
      )}
    </div>
  ));
  return answer && (historical || task.result?.direction) ? (
    <details className="direction-findings">
      <summary>
        {historical ? "当时的判断及适用条件" : "查看判断及适用条件"}
      </summary>
      {content}
    </details>
  ) : (
    <>{content}</>
  );
}

export function AssistantPageLinks({
  task,
  runsById,
  stageLinks,
  onOpenCandidates,
  onOpenCoverage,
  onOpenDelivery,
  historical = false,
  readingHistory = false,
}: {
  task: Task;
  runsById?: ReadonlyMap<string, { title: string; artifacts?: readonly { name: string }[] }>;
  stageLinks?: Task["reply_links"];
  onOpenCandidates?: (task: Task) => void;
  onOpenCoverage?: (taskId: string) => void;
  onOpenDelivery?: (target: PathTarget) => void;
  historical?: boolean;
  readingHistory?: boolean;
}) {
  const workspace = useContext(ReplyReading);
  const reports = workspace?.research === task.research_id ? workspace?.inquiry?.reports : undefined;
  const openCandidates =
    candidateGroupsForTask(task).length > 0 && onOpenCandidates;
  const openCoverage = task.result?.sample_coverage && onOpenCoverage;
  // Downloading an original does not provide a way to read it in the workbench.
  const readingLinks = (links: Task["reply_links"]) => Object.entries(links ?? {})
    .filter(([href]) => !href.endsWith("#download"))
    .map(([, target]) => replyDestination(target));
  const reply = readingLinks(task.reply_links);
  const linked = [...reply, ...readingLinks(stageLinks)];
  const products = onOpenDelivery
    ? (task.products ?? []).filter(
        ({ target }) => target.kind === "report"
          ? !linked.some(link => link.kind === "report" && link.id === target.id)
          : target.kind !== "code" ||
          target.artifact_name ||
          task.status === "succeeded",
      )
    : [];
  const tables = products.filter(
    (product) => product.artifact_category === "table",
  );
  const tableSet = new Set(tables);
  const otherProducts = products.filter((product) => !tableSet.has(product));
  // Only a whole-file link identifies the corresponding entry. A citation
  // may point at a single cell or a different run.
  const tableOrder = new Map<(typeof tables)[number], number>();
  for (const table of tables) {
    const { target } = table;
    if (target.kind !== "code" || !target.artifact_name) continue;
    const index = linked.findIndex(link =>
      link.kind === "code" && link.id === target.id && link.artifact_name === target.artifact_name &&
      !link.column && !link.pointer && !link.version && !link.sample_reading &&
      !link.row_indices?.length && !link.selection_ids?.length,
    );
    if (index >= 0) tableOrder.set(table, index);
  }
  tables.sort((a, b) => (tableOrder.get(a) ?? linked.length) - (tableOrder.get(b) ?? linked.length));
  const citedInReply = (table: (typeof tables)[number]) =>
    (tableOrder.get(table) ?? linked.length) < reply.length;
  const mixedCitations = tables.some(citedInReply) && tables.some(table => !citedInReply(table));
  // One inline original needs no second link. When several tables belong to
  // the answer, keep their full inventory but never fold a single remaining row.
  const direct = tables.length <= 1 ? tables.length
    : tableOrder.size || otherProducts.length ? 0
    : tables.length === 2 ? 2 : 1;
  const inlineOnly = tables.length === 1 && tableOrder.has(tables[0]) &&
    (!!task.result?.text || !citedInReply(tables[0]));
  const visibleProducts = inlineOnly ? otherProducts : [...otherProducts, ...tables.slice(0, direct)];
  // When the entire inventory is one disclosure, its label already gives the count.
  const productStatus =
    (historical ? task.status === "failed" : task.status === "running" && visibleProducts.length > 0) &&
    readableWorkLabel(task);
  // A calculation may publish a chart and the underlying item reader with the
  // same title. Keep both destinations, scoped to the run and output family.
  const pairs = new Map<string, typeof visibleProducts>();
  for (const product of visibleProducts) {
    const { target, label } = product;
    if (target.kind !== "code") continue;
    const parts = target.artifact_name?.match(/^(.*)\.(view|science)\.json$/);
    if (!parts) continue;
    const key = JSON.stringify([target.id, parts[1], label]);
    const pair = pairs.get(key) ?? [];
    pair.push(product);
    pairs.set(key, pair);
  }
  const readings = new Map<(typeof products)[number], (typeof products)[number]>();
  const nested = new Set<(typeof products)[number]>();
  for (const pair of pairs.values()) {
    if (pair.length !== 2) continue;
    const figure = pair.find((entry) => entry.artifact_category === "figure");
    const result = pair.find((entry) => entry.artifact_category === "work");
    if (figure && result) {
      readings.set(figure, result);
      nested.add(result);
    }
  }
  const runLabel = historical ? "查看本轮计算结果" : "查看最近一次计算结果";
  // Bind a bare filename to its own calculation. Repeated sampling pairs
  // and files from different runs can have the same human-readable title.
  const runsByTitle = new Map<string, Set<string>>();
  const tableLabels = new Map<(typeof tables)[number], string>();
  const labels = new Map<string, number>();
  const fileLabels = new Map<string, number>();
  const fileKey = (id: string, title: string, name: string) =>
    JSON.stringify([id, title, name.split(".").pop()?.toLowerCase()]);
  for (const table of tables) {
    const { target, label } = table;
    if (target.kind !== "code" || !target.artifact_name) continue;
    const run = runsById?.get(target.id);
    const file = target.artifact_name;
    const bare = file.split("/").at(-1)!.replace(/\.[^.]+$/, "").replaceAll("_", " ");
    const title = run && label === bare ? samplingTableTitle(file, run.artifacts) ?? label : label;
    if (run) {
      const ids = runsByTitle.get(run.title) ?? new Set<string>();
      ids.add(target.id);
      runsByTitle.set(run.title, ids);
    }
    tableLabels.set(table, title);
    labels.set(title, (labels.get(title) ?? 0) + 1);
    const key = fileKey(target.id, title, file);
    fileLabels.set(key, (fileLabels.get(key) ?? 0) + 1);
  }
  const productLink = (product: (typeof products)[number], previous?: (typeof products)[number]) => {
    const { target, label, artifact_category } = product;
    let title = target.kind === "code" && !target.artifact_name ? runLabel : label;
    if (target.kind === "report") {
      const edition = reportProductLabel(task.products ?? [], target.id, reports);
      if (edition) title += "　" + edition;
    }
    let calculation: string | undefined;
    if (artifact_category === "table" && target.artifact_name) {
      const run = target.kind === "code" ? runsById?.get(target.id) : undefined;
      title = tableLabels.get(product) ?? label;
      if (run && title !== run.title) {
        const ids = Array.from(runsByTitle.get(run.title) ?? []);
        calculation = ids.length > 1
          ? `${run.title}（同名计算 ${ids.indexOf(target.id) + 1}/${ids.length}）`
          : run.title;
      }
      const format = target.artifact_name.match(/\.([a-z0-9]+)$/i)?.[1].toUpperCase();
      if ((fileLabels.get(fileKey(target.id, title, target.artifact_name)) ?? 0) > 1) {
        title = title === label ? target.artifact_name : `${title}（${target.artifact_name}）`;
      } else if (format && (labels.get(title) ?? 0) > 1) title += ` ${format}`;
      if (mixedCitations && citedInReply(product)) title += "（答复引用）";
    }
    return (
      <PageLink
        key={JSON.stringify(target)}
        icon={target.kind === "report" ? "book" : artifact_category === "table" ? "table" : "chart"}
        label={title}
        calculation={calculation}
        showCalculation={previous?.target.id !== target.id}
        open={() => onOpenDelivery?.(target)}
      />
    );
  };
  if (!openCandidates && !openCoverage && !visibleProducts.length && tables.length <= direct) return null;
  return (
    <nav
      className="assistant-page-links"
      aria-label={historical ? "此前讨论页面" : "当前讨论页面"}
    >
      {(readingHistory || productStatus) && (
        <small className="assistant-product-status">
          {readingHistory && <strong>本轮成果</strong>}
          {productStatus}
        </small>
      )}
      {(openCandidates || openCoverage || visibleProducts.length > 0) && (
        <ul aria-label="本轮成果">
          {openCandidates && (
            <PageLink
              icon="search"
              label="查看候选测量"
              open={() => openCandidates(task)}
            />
          )}
          {openCoverage && (
            <PageLink
              icon="chart"
              label="查看共同样本图"
              open={() => openCoverage(task.id)}
            />
          )}
          {visibleProducts.map((product) => {
            if (nested.has(product)) return null;
            const detail = readings.get(product);
            if (!detail) return productLink(product);
            return (
              <li key={JSON.stringify(product.target)} className="assistant-paired-reading">
                <span>{product.label}</span>
                <button type="button" aria-label={`查看图表　${product.label}`}
                  onClick={() => onOpenDelivery?.(product.target)}>
                  <Icon name="chart" size={15} />查看图表
                </button>
                <button type="button" aria-label={`逐项结果　${product.label}`}
                  onClick={() => onOpenDelivery?.(detail.target)}>
                  <Icon name="table" size={15} />逐项结果
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {tables.length > direct && (
        <details>
          <summary>
            {direct ? "其余 " : "查看 "}
            {tables.length - direct} 张数表
          </summary>
          <ul>{tables.slice(direct).map((table, i) => productLink(table, tables[direct + i - 1]))}</ul>
        </details>
      )}
    </nav>
  );
}

function PageLink({
  icon,
  label,
  calculation,
  showCalculation,
  open,
}: {
  icon: "search" | "chart" | "book" | "table";
  label: string;
  calculation?: string;
  showCalculation?: boolean;
  open: () => void;
}) {
  return (
    <li>
      {showCalculation && calculation && <small className="assistant-table-origin">{calculation}</small>}
      <button type="button" onClick={open} aria-description={calculation} title={calculation}>
        <Icon name={icon} size={15} />
        <span>{label}</span>
        <Icon name="chevron-right" size={14} />
      </button>
    </li>
  );
}
