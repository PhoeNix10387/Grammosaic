"""Unfinished processing work is independent of both navigation and published results."""

from sqlalchemy import select, text

from grammosaic.app.research.contracts.views import SaveProcessingDraft
from grammosaic.app.storage import ProcessingDraftRow, ReceiptRecord, ResearchRecord
from grammosaic.data.measurements.semantics import code_key
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research.materials import saved_materials
from grammosaic.research.operation_receipts import read_receipt, request_digest


class ProcessingDraftConflict(ConflictError):
    code = "processing_draft_conflict"
    user_message = "这份加工草稿已在其他窗口修改或放弃。"


def processing_drafts(session, research_id):
    """Only a browser opening the owned study needs these working copies."""
    rows = session.scalars(
        select(ProcessingDraftRow)
        .where(
            ProcessingDraftRow.research_id == research_id,
            ProcessingDraftRow.payload.is_not(None),
        )
        .order_by(ProcessingDraftRow.page_id)
    )
    return [dict(row.payload, id=row.page_id, revision=row.revision) for row in rows]


def _check_inputs(session, research_id, page, previous):
    # Allow unfinished rules and earlier scopes. Applying a rule has its own
    # scientific checks. Here only the references on this one page matter.
    inputs = page.draft.input_materials
    if inputs is not None and [item.id for item in inputs] != page.material_ids:
        raise InvalidInputError("草稿中的材料与所选材料不一致。")
    prior = previous.get("draft", {})
    changed = set(page.material_ids).difference(previous.get("material_ids", ()))
    changed.update(
        set(page.draft.component_material_ids).difference(prior.get("component_material_ids", ()))
    )
    output = page.draft.output_material_id
    if output and output != prior.get("output_material_id"):
        changed.add(output)
    if changed:
        materials = session.scalar(
            select(ResearchRecord.payload["materials"]).where(ResearchRecord.id == research_id)
        )
        saved_materials({"materials": materials}, changed)
    calculation = page.draft.reductionId
    selected = page.draft.selected_components
    if selected and not calculation:
        raise InvalidInputError("请从已完成的降维计算中选择成分。")
    if calculation and (selected or calculation != prior.get("reductionId")):
        reductions = session.scalar(
            select(ResearchRecord.payload["reductions"]).where(ResearchRecord.id == research_id)
        )
        fit = next((item for item in reductions or () if item["id"] == calculation), None)
        if not fit:
            raise NotFoundError("本研究中没有该降维计算")
        if selected:
            if len(set(selected)) != len(selected) or any(
                i < 1 or i > fit["component_count"] for i in selected
            ):
                raise InvalidInputError("所选成分不在本次计算中或重复选择了同一成分。")
            # Only the saved computation can define its axes. Material names
            # can change without changing the observations used by the fit.
            rule = page.draft.transform
            inputs_at_fit = fit["input_materials"]
            current = [
                item.model_dump(mode="json", exclude={"id", "reference_only", "name"})
                for item in inputs or ()
            ]
            original = [{k: v for k, v in item.items() if k != "name"} for item in inputs_at_fit]
            if (
                rule is None or rule.method.model_dump(mode="json") != fit["method"]
                or code_key(current) != code_key(original)
            ):
                raise InvalidInputError("所选成分的计算方法或输入与当前加工不一致。")


def _edit_identity(payload):
    # The same edit can arrive from the scope tab or from the coding tab.
    # The route back to an exploration belongs to its window.
    if payload is None:
        return None
    return code_key({
        k: v for k, v in payload.items() if k not in {"mode", "source_exploration_id"}
    })


def save_processing_draft(service, owner, research_id, command: SaveProcessingDraft):
    page = command.page
    digest = request_digest(
        "processing_draft", research_id, page.id, command.model_dump(mode="json")
    )
    payload = None if command.discard else page.model_dump(mode="json", exclude={"revision", "id"})
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, research_id)
        prior = read_receipt(session, owner, command.operation_id, digest)
        if prior is not None:
            revision = prior["revision"]
        else:
            row = session.get(ProcessingDraftRow, (research_id, page.id))
            revision = row.revision if row is not None else 0
            if page.revision > revision:
                raise ProcessingDraftConflict
            # Equality of Python dicts would silently equate true, 1 and 1.0
            # in raw category selections. A repeated edit must match its types.
            if row is None or _edit_identity(row.payload) != _edit_identity(payload):
                if revision != page.revision or (row is not None and row.payload is None):
                    raise ProcessingDraftConflict
                if not command.discard:
                    _check_inputs(session, research_id, page, row.payload if row else {})
                if row is None:
                    row = ProcessingDraftRow(research_id=research_id, page_id=page.id)
                    session.add(row)
                revision += 1
                row.revision = revision
                row.payload = payload
            # The digest binds the exact request. Rebuild its response without
            # retaining a second copy of every keystroke after discard.
            session.add(ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result={"research_id": research_id, "revision": revision},
            ))
            session.commit()
    return {
        "research_id": research_id,
        "page": page.model_copy(update={"revision": revision}),
        "discarded": command.discard,
    }
