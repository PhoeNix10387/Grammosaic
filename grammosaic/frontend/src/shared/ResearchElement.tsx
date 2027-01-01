import { createContext, useContext } from "react";
import type { ResearchObjectReference } from "./api/workspace";
import type { components } from "./api/generated";
import "./ResearchElement.css";

/** Presentation stays local. The reference alone is valid on the wire. */
export type ReadingCaption = { label: string; fixed?: boolean };
export type ShowReference = (reference: ResearchObjectReference | null, caption?: ReadingCaption) => void;

/** Wire snapshots include null optional fields that UI-created references may omit. */
export function researchReferenceKey(reference: ResearchObjectReference | components["schemas"]["RecordTarget"]) {
  const location = reference.kind === "exploration" ||
    (reference.kind === "visualization" && "visualization_id" in reference)
    ? {
        ...reference,
        selection_label: undefined,
        object_keys: reference.object_keys?.slice().sort(),
        site_indices: reference.site_indices?.slice().sort((a, b) => a - b),
      }
    : reference;
  return JSON.stringify(location, (name, value) => {
    // Match EvidencePart.location_key across uploads, sources and saved outputs.
    // Sort copies for comparison, leaving the displayed order intact.
    if (Array.isArray(value)) {
      if (name === "selection_ids") return [...value].sort();
      if (name === "row_indices" || name === "reference_rows")
        return [...value].sort((a, b) => a - b);
    }
    if (!value || typeof value !== "object" || Array.isArray(value)) return value;
    return Object.fromEntries(Object.keys(value).sort()
      .filter(key => value[key] != null)
      .map(key => [key, value[key]]));
  });
}

export const RESEARCH_ELEMENT_MIME = "application/x-grammosaic-research-object";
type Transfer = Pick<DataTransfer, "getData" | "types">;
export type ResearchAttachment = {
  researchId: string;
  references: ResearchObjectReference[];
  intent?: "ask";
  /** Change only the discussion, leaving the ordinary draft's evidence intact. */
  continueFrom?: { taskId: string; eventId?: number };
  /** Display name for the first selection in a local draft only. */
  selectionLabel?: string;
};
export function isMessageCitation(reference: ResearchObjectReference) {
  return reference.kind === "activity" && reference.source?.kind === "message";
}
export const RESEARCH_ATTACHMENT_EVENT = "grammosaic:attach-research-object";
export type ComposerTarget = "ordinary" | "edit" | "answer";
export const AttachmentTarget = createContext<ComposerTarget>("ordinary");

/** A single, immutable selection is used by the keyboard, mouse and drag.
 * Keep editor choice and local reading labels out of research references. */
export function CiteSelection({
  researchId, reference, contextReferences = [], selectionLabel, summary, label = "就此提问",
}: {
  researchId: string;
  reference: ResearchObjectReference;
  contextReferences?: ResearchObjectReference[];
  selectionLabel?: string;
  summary?: string;
  label?: string;
}) {
  const target = useContext(AttachmentTarget);
  const references = [reference, ...contextReferences];
  const attach = (button: HTMLButtonElement, ordinary: boolean) => {
    button.dispatchEvent(new CustomEvent<ResearchAttachment>(
      RESEARCH_ATTACHMENT_EVENT, { bubbles: true, detail: {
        researchId, references: structuredClone(references),
        ...(ordinary && { intent: "ask" as const }),
        ...(selectionLabel && { selectionLabel }),
      } },
    ));
  };
  const action = target === "edit" ? "加入修改稿" : target === "answer" ? "加入回答" : label;
  return (
    <span className="cite-selection">
      {summary && <span className="cite-selection-summary" title={summary}>{summary}</span>}
      <button type="button" className="cite-selection-action" draggable
        title={action + "，也可拖入输入区。引用后不会自动发送"}
        onDragStart={e => {
          // A draggable parent row may represent a different, larger selection.
          e.stopPropagation();
          writeResearchElementsDrag(e.dataTransfer, researchId, references, selectionLabel);
        }}
        onClick={event => attach(event.currentTarget, target === "ordinary")}>
        <span aria-hidden="true">⠿</span>{action}
      </button>
      {target !== "ordinary" && <button type="button" className="text-button"
        onClick={event => attach(event.currentTarget, true)}>留给新问题</button>}
    </span>
  );
}

export function askAboutSelection(
  researchId: string,
  reference: ResearchObjectReference,
  options?: { context?: ResearchObjectReference; label?: string },
) {
  const references = options?.context ? [reference, options.context] : [reference];
  dispatchResearchAttachment({
    researchId, references: structuredClone(references), intent: "ask",
    ...(options?.label && { selectionLabel: options.label }),
  });
}

export function requestResearchAttachment(
  researchId: string,
  reference: ResearchObjectReference,
  ...context: ResearchObjectReference[]
) {
  dispatchResearchAttachment({ researchId, references: [reference, ...context] });
}

export function dispatchResearchAttachment(detail: ResearchAttachment) {
  window.dispatchEvent(new CustomEvent<ResearchAttachment>(RESEARCH_ATTACHMENT_EVENT, { detail }));
}
const record = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === "object" && !Array.isArray(value);
const text = (value: unknown): value is string =>
  typeof value === "string" && !!value.trim();
const strings = (value: unknown) => Array.isArray(value) && value.every(text);
const selectedRows = (value: unknown, empty = false) =>
  Array.isArray(value) && (empty || value.length > 0) &&
  value.every((index) => Number.isInteger(index) && index >= 0) &&
  new Set(value).size === value.length;
const uploadedFile = (value: unknown) => record(value) && text(value.file_id) &&
  text(value.sha256) && /^[a-f0-9]{64}$/.test(value.sha256);
const memberFocus = (value: unknown) =>
  record(value) && (value.upload == null
    ? text(value.run_id) && text(value.artifact_name)
    : value.run_id == null && value.artifact_name == null &&
      record(value.upload) && uploadedFile(value.upload) && text(value.upload.filename)) &&
  text(value.role) && ["records", "numerator", "denominator", "remainder", "excluded"].includes(value.role) &&
  selectedRows(value.row_indices, value.role === "numerator" || value.role === "remainder") &&
  (value.reference_rows == null || selectedRows(value.reference_rows));
const selectedMembers = (value: unknown) =>
  value == null ||
  (Array.isArray(value) &&
    value.length > 0 &&
    value.every(text) &&
    new Set(value).size === value.length);
const page = (value: Record<string, unknown>) =>
  Number.isInteger(value.offset) &&
  Number(value.offset) >= 0 &&
  Number.isInteger(value.limit) &&
  Number(value.limit) > 0;

// Validate the identity-bearing fields at the browser transfer boundary. The
// referenced data itself is still resolved and authorized by the research API.
export function isResearchReference(value: unknown): value is ResearchObjectReference {
  if (!record(value)) return false;
  switch (value.kind) {
    case "activity":
      return (
        (value.activity_id == null || text(value.activity_id)) &&
        (value.source == null ||
          (record(value.source) && text(value.source.kind) && text(value.source.id)))
      );
    case "research_path":
      return (
        (value.node_id == null || text(value.node_id)) &&
        (value.edge_id == null || text(value.edge_id)) &&
        !(value.node_id != null && value.edge_id != null)
      );
    case "literature":
      return value.source_ref != null
        ? text(value.source_ref) &&
            value.work_id == null &&
            value.release == null && value.document_id == null && value.identity == null
        : text(value.work_id) && text(value.release) &&
          ((value.document_id == null && value.identity == null) ||
            (text(value.document_id) && text(value.identity)));
    case "material":
      return text(value.material_id);
    case "variable":
      return (
        record(value.measurement) &&
        text(value.measurement.id) &&
        text(value.measurement.sha256) &&
        (value.concept == null || typeof value.concept === "string")
      );
    case "visualization":
      return (
        text(value.visualization_id) &&
        selectedMembers(value.object_keys) &&
        (value.reading == null ||
          ["linked", "map", "phylogeny", "missing", "sample"].includes(
            String(value.reading),
          ))
      );
    case "code":
      return (
        text(value.run_id) &&
        (value.artifact_name == null || text(value.artifact_name)) &&
        (value.selection_ids == null ||
          (text(value.artifact_name) &&
            selectedMembers(value.selection_ids))) &&
        !(value.selection_ids != null && value.row_indices != null) &&
        (value.member_focus == null ||
          (value.selection_ids != null && memberFocus(value.member_focus))) &&
        (value.row_indices == null ||
          (text(value.artifact_name) && selectedRows(value.row_indices)))
      );
    case "project":
      return text(value.project_id) && text(value.revision);
    case "upload":
      return uploadedFile(value)
        && (value.sheet == null || text(value.sheet))
        && (value.row_indices == null
          ? value.column == null
          : value.sheet == null && selectedRows(value.row_indices) && (value.column == null || text(value.column)));
    case "report":
      return text(value.report_id);
    case "transform":
      return (
        text(value.variable_id) &&
        selectedMembers(value.object_keys) &&
        (value.input_variable_id == null || text(value.input_variable_id))
      );
    case "reduction":
      return (
        text(value.calculation_id) &&
        (value.component_index == null ||
          (Number.isInteger(value.component_index) &&
            Number(value.component_index) > 0))
      );
    case "processing_draft":
      return (
        record(value.draft) &&
        Array.isArray(value.draft.variables) &&
        value.draft.variables.every(
          (item) =>
            record(item) &&
            text(item.id) &&
            text(item.name) &&
            record(item.measurement) &&
            text(item.measurement.id) &&
            text(item.measurement.sha256) &&
            record(item.scope),
        ) &&
        record(value.draft.focus) &&
        strings(value.draft.focus.variable_ids) &&
        (value.draft.focus.sample_variables == null ||
          strings(value.draft.focus.sample_variables)) &&
        (value.draft.transform_draft == null ||
          record(value.draft.transform_draft))
      );
    case "common_sample":
      return text(value.sample_ref);
    case "exploration":
      return (
        (value.reading == null ||
          (record(value.reading) &&
            ["distribution", "missing", "map", "table", "phylogeny"].includes(
              String(value.reading.view),
            ) &&
            (value.reading.variable_id == null ||
              text(value.reading.variable_id)))) &&
        selectedMembers(value.object_keys) &&
        record(value.query) &&
        strings(value.query.variables) &&
        page(value.query) &&
        [value.query.family_roots, value.query.glottocodes].every(
          (v) => v == null || strings(v),
        )
      );
    default:
      return false;
  }
}

export function hasResearchElementDrag(data: Pick<DataTransfer, "types">) {
  return Array.from(data.types).includes(RESEARCH_ELEMENT_MIME);
}
export function writeResearchElementDrag(
  data: DataTransfer,
  researchId: string,
  reference: ResearchObjectReference,
) {
  writeResearchElementsDrag(data, researchId, [reference]);
}
/** SVG marks cannot initiate native HTML drag in Chromium. Arm their HTML
 * container for this gesture only; unrelated gestures still pan the canvas. */
export function dragSelectedMark(
  event: React.MouseEvent,
  researchId: string | undefined,
  reference: ResearchObjectReference | null,
  selectionLabel?: string,
  contextReferences: ResearchObjectReference[] = [],
) {
  if (!researchId || !reference || event.button !== 0 || !(event.target instanceof Element)) return;
  const mark = event.target.closest(
    'svg [aria-pressed="true"], .comparison-flow-labels [aria-pressed="true"], .missing-pattern-view tr[data-selected="true"], .group-coverage td [aria-pressed="true"]',
  );
  if (!mark) return;
  let host: Element | null = mark;
  while (host && !(host instanceof HTMLElement)) host = host.parentElement;
  if (!(host instanceof HTMLElement)) return;
  const dragHost = host;
  const wasDraggable = dragHost.getAttribute("draggable");
  const gesture = new AbortController();
  const end = () => {
    gesture.abort();
    if (wasDraggable === null) dragHost.removeAttribute("draggable");
    else dragHost.setAttribute("draggable", wasDraggable);
  };
  dragHost.draggable = true;
  dragHost.addEventListener("dragstart", e => {
    if (e.dataTransfer) writeResearchElementsDrag(e.dataTransfer, researchId, [reference, ...contextReferences], selectionLabel);
  }, {signal: gesture.signal});
  for (const name of ["mouseup", "dragend"])
    window.addEventListener(name, end, {capture: true, signal: gesture.signal});
  window.addEventListener("blur", end, {signal: gesture.signal});
  event.stopPropagation();
}
export function writeResearchElementsDrag(
  data: DataTransfer,
  researchId: string,
  references: ResearchObjectReference[],
  selectionLabel?: string,
) {
  data.setData(
    RESEARCH_ELEMENT_MIME,
    JSON.stringify({ researchId, references, selectionLabel }),
  );
  data.effectAllowed = "copy";
}
export function readResearchElementsDrop(data: Transfer): ResearchAttachment | null {
  if (!hasResearchElementDrag(data)) return null;
  try {
    const value: unknown = JSON.parse(data.getData(RESEARCH_ELEMENT_MIME));
    return record(value) &&
      text(value.researchId) &&
      Array.isArray(value.references) &&
      value.references.length > 0 &&
      value.references.every(isResearchReference)
      ? { researchId: value.researchId, references: value.references,
        ...(text(value.selectionLabel) && { selectionLabel: value.selectionLabel }) }
      : null;
  } catch {
    return null;
  }
}

export function dropResearchAttachment(event: React.DragEvent<HTMLElement>) {
  if (!hasResearchElementDrag(event.dataTransfer)) return;
  event.preventDefault();
  const attachment = readResearchElementsDrop(event.dataTransfer);
  if (attachment) window.dispatchEvent(new CustomEvent<ResearchAttachment>(
    RESEARCH_ATTACHMENT_EVENT,
    { detail: attachment },
  ));
}

export function allowResearchAttachmentDrop(event: React.DragEvent<HTMLElement>) {
  if (!hasResearchElementDrag(event.dataTransfer)) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "copy";
}

export function ResearchElement({
  researchId,
  reference,
  label,
  detail,
  contextReferences,
  onOpen,
  controls,
  expanded,
  selected = false,
}: {
  researchId: string;
  reference: ResearchObjectReference | null | undefined;
  label: string;
  detail?: string;
  contextReferences?: ResearchObjectReference[];
  onOpen?: () => void;
  controls?: string;
  expanded?: boolean;
  selected?: boolean;
}) {
  const props = {
    className: "research-element",
    draggable: !!reference,
    "aria-current": selected ? (true as const) : undefined,
    title: detail ? `${label}，${detail}` : label,
    onDragStart: (event: React.DragEvent<HTMLElement>) => {
      if (reference)
        writeResearchElementsDrag(event.dataTransfer, researchId, [reference, ...(contextReferences ?? [])]);
      else event.preventDefault();
    },
  };
  const content = (
    <>
      {reference && (
        <span className="research-element-grip" aria-hidden="true">
          {["research_path", "activity"].includes(reference.kind) ? "◇" : "⠿"}
        </span>
      )}
      <span className="research-element-label">{label}</span>
      {detail && <small>{detail}</small>}
    </>
  );
  return onOpen ? (
    <button
      {...props}
      type="button"
      onClick={onOpen}
      aria-controls={controls}
      aria-expanded={expanded}
    >
      {content}
    </button>
  ) : (
    <span {...props}>{content}</span>
  );
}
