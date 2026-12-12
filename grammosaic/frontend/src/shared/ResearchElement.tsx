import type { ResearchObjectReference } from "./api/workspace";
import "./ResearchElement.css";

/** Wire snapshots include null optional fields that UI-created references may omit. */
export function researchReferenceKey(reference: ResearchObjectReference) {
  return JSON.stringify(reference, (_key, value) => {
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
  /** Display name for the first selection in a local draft only. */
  selectionLabel?: string;
};
export const RESEARCH_ATTACHMENT_EVENT = "grammosaic:attach-research-object";

export function askAboutSelection(
  researchId: string,
  reference: ResearchObjectReference,
  options?: { context?: ResearchObjectReference; label?: string },
) {
  const references = options?.context ? [reference, options.context] : [reference];
  window.dispatchEvent(new CustomEvent<ResearchAttachment>(
    RESEARCH_ATTACHMENT_EVENT,
    { detail: {
      researchId, references: structuredClone(references), intent: "ask",
      ...(options?.label && { selectionLabel: options.label }),
    } },
  ));
}

export function requestResearchAttachment(
  researchId: string,
  reference: ResearchObjectReference,
  ...context: ResearchObjectReference[]
) {
  window.dispatchEvent(new CustomEvent<ResearchAttachment>(
    RESEARCH_ATTACHMENT_EVENT,
    { detail: { researchId, references: [reference, ...context] } },
  ));
}
const record = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === "object" && !Array.isArray(value);
const text = (value: unknown): value is string =>
  typeof value === "string" && !!value.trim();
const strings = (value: unknown) => Array.isArray(value) && value.every(text);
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
            value.release == null
        : text(value.work_id) && text(value.release);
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
        (value.row_indices == null ||
          (text(value.artifact_name) &&
            Array.isArray(value.row_indices) &&
            value.row_indices.length > 0 &&
            value.row_indices.every(
              (index) => Number.isInteger(index) && index >= 0,
            ) &&
            new Set(value.row_indices).size === value.row_indices.length))
      );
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
    case "comparison":
      return [value.left, value.right].every(
        (item) =>
          record(item) &&
          text(item.result_id) &&
          text(item.input_id) &&
          text(item.content_result_id),
      );
    case "trial":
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
    case "plan":
      return text(value.plan_id);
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
    case "input":
      return text(value.input_job_id) && text(value.input_id);
    case "result":
      return (
        text(value.result_handle) &&
        text(value.input_id) &&
        text(value.content_result_id) &&
        (value.category_difference_selection == null ||
          (value.contrast_index == null &&
            value.family_comparison == null &&
            record(value.category_difference_selection) &&
            text(value.category_difference_selection.variable_id) &&
            Array.isArray(value.category_difference_selection.cells) &&
            selectedMembers(value.category_difference_selection.cells.map((cell) =>
              record(cell) && text(cell.from_code_id) && text(cell.to_code_id) &&
              cell.from_code_id !== cell.to_code_id
                ? JSON.stringify([cell.from_code_id, cell.to_code_id])
                : null,
            )))) &&
        (value.contrast_index == null ||
          (Number.isInteger(value.contrast_index) &&
            Number(value.contrast_index) >= 0)) &&
        (value.family_comparison == null ||
          (value.contrast_index == null &&
            record(value.family_comparison) &&
            text(value.family_comparison.family_root) &&
            text(value.family_comparison.contrast_id) &&
            (value.family_comparison.comparison_family_root == null ||
              text(value.family_comparison.comparison_family_root))))
      );
    case "predictive":
      return (
        text(value.input_job_id) &&
        text(value.input_id) &&
        ["prior", "posterior"].includes(String(value.prediction_kind)) &&
        (value.prediction_kind !== "posterior" ||
          (text(value.result_handle) && text(value.content_result_id))) &&
        (value.group == null ||
          (record(value.group) &&
            ["overall", "family", "society_area", "nominal_x"].includes(
              String(value.group.dimension),
            )))
      );
    case "wide":
      return (
        selectedMembers(value.row_ids) &&
        text(value.preparation_job_id) &&
        record(value.read) &&
        text(value.read.source_preparation_id) &&
        Number.isInteger(value.read.expected_generation) &&
        page(value.read)
      );
    case "inclusion":
      return (
        text(value.job_id) &&
        record(value.read) &&
        text(value.read.inclusion_input_id) &&
        text(value.read.content_result_id) &&
        page(value.read) &&
        (value.prediction_kind == null ||
          ["prior", "posterior"].includes(String(value.prediction_kind)))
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
    if (e.dataTransfer) writeResearchElementDrag(e.dataTransfer, researchId, reference);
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
) {
  data.setData(
    RESEARCH_ELEMENT_MIME,
    JSON.stringify({ researchId, references }),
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
      ? { researchId: value.researchId, references: value.references }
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
    title: detail ? `${label} · ${detail}` : label,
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
