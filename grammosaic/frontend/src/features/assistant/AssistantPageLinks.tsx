import { formatNumberText } from "../../shared/formatNumberText";
import { ResearchMarkdown } from "./ResearchMarkdown";
import { useContext } from "react";
import type { Study } from "../../shared/study";
import { TraceButton } from "../evidence/EvidenceReader";
import { WebReadings } from "../evidence/WebReadings";
import { ReplyReading } from "./ReplyReading";
import type { PathTarget } from "../../shared/api/workspace";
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
  stageLinks,
  onOpenCandidates,
  onOpenCoverage,
  onOpenDelivery,
  historical = false,
  readingHistory = false,
}: {
  task: Task;
  stageLinks?: Task["reply_links"];
  onOpenCandidates?: (task: Task) => void;
  onOpenCoverage?: (taskId: string) => void;
  onOpenDelivery?: (target: PathTarget) => void;
  historical?: boolean;
  readingHistory?: boolean;
}) {
  const openCandidates =
    candidateGroupsForTask(task).length > 0 && onOpenCandidates;
  const openCoverage = task.result?.sample_coverage && onOpenCoverage;
  const reply = Object.values(task.reply_links ?? {}).map(replyDestination);
  const linked = [...reply, ...Object.values(stageLinks ?? {}).map(replyDestination)];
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
  // Keep every table. Only a whole-file link identifies the corresponding
  // entry, since a citation may point at a single cell or a different run.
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
  const direct =
    tableOrder.size
      ? 0
      : tables.length <= 1
        ? tables.length
        : otherProducts.length
          ? 0
          : 1;
  const visibleProducts = [...otherProducts, ...tables.slice(0, direct)];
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
  const productLink = (product: (typeof products)[number]) => {
    const { target, label, artifact_category } = product;
    let title = target.kind === "code" && !target.artifact_name ? runLabel : label;
    if (artifact_category === "table" && target.artifact_name) {
      const format = target.artifact_name.match(/\.([a-z0-9]+)$/i)?.[1].toUpperCase();
      if (format && tables.some(other => other !== product && other.label === label))
        title += ` ${format}`;
      if (mixedCitations && citedInReply(product)) title += "（答复引用）";
    }
    return (
      <PageLink
        key={JSON.stringify(target)}
        icon={target.kind === "report" ? "book" : artifact_category === "table" ? "table" : "chart"}
        label={title}
        open={() => onOpenDelivery?.(target)}
      />
    );
  };
  if (!openCandidates && !openCoverage && !products.length) return null;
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
          <ul>{tables.slice(direct).map(productLink)}</ul>
        </details>
      )}
    </nav>
  );
}

function PageLink({
  icon,
  label,
  open,
}: {
  icon: "search" | "chart" | "book" | "table";
  label: string;
  open: () => void;
}) {
  return (
    <li>
      <button type="button" onClick={open}>
        <Icon name={icon} size={15} />
        <span>{label}</span>
        <Icon name="chevron-right" size={14} />
      </button>
    </li>
  );
}
