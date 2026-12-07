"""Small, explicit links from completed research work to its frozen reasons."""

from copy import deepcopy

from pydantic import Field

from grammosaic.platform.contracts import Model


class OperationBasis(Model):
    reason: str = Field(default="", description="Why this operation is appropriate for the researcher's request.")
    guidance_ids: list[str] = Field(default_factory=list, description=(
        "Exact saved requirement:<id>:<version> references for expert guidance applied here. "
        "Leave empty when none is cited."
    ))
    record_ids: list[str] = Field(default_factory=list, description=(
        "IDs of saved study findings or reasons applied here. Tool receipts identify observations separately. "
        "Leave empty when no such record is cited."
    ))


def resolve_basis(session, record, basis):
    """Resolve exact saved identities in this research before any work starts."""
    from grammosaic.app.storage import MemoryRow
    from grammosaic.errors import NotFoundError
    from grammosaic.research.memory_contracts import MemoryEntry
    from grammosaic.research.records import _guidance, read_records

    basis = OperationBasis.model_validate(basis or {})
    guidance = {item.id: item for item in _guidance(record)} if basis.guidance_ids else {}
    records = {}
    for identity in dict.fromkeys(basis.record_ids):
        row = session.get(MemoryRow, identity)
        if row is not None and row.research_id == record.id:
            records[identity] = MemoryEntry.from_saved(row.payload)
    unresolved = set(basis.record_ids) - records.keys()
    if unresolved:
        records.update(
            (item.id, item) for item in read_records(session, record) if item.id in unresolved
        )
    result = {"reason": basis.reason, "guidance": [], "records": []}
    for identity in dict.fromkeys(basis.guidance_ids):
        item = guidance.get(identity)
        if item is None:
            raise NotFoundError("指导引用需要本研究中确切的 requirement:<id>:<version>。")
        result["guidance"].append(
            item.model_dump(
                mode="json",
                include={
                    "id",
                    "content",
                    "origin",
                    "recorder",
                    "source_message_event_id",
                    "targets",
                    "action",
                    "status",
                },
            )
        )
    for identity in dict.fromkeys(basis.record_ids):
        item = records.get(identity)
        if item is None or item.record_type not in {"finding", "reason"}:
            raise NotFoundError("依据需要本研究已保存的发现或理由记录。")
        result["records"].append(
            item.model_dump(
                mode="json",
                include={
                    "id",
                    "record_type",
                    "summary",
                    "origin",
                    "action",
                },
            )
        )
    return deepcopy(result)


def record_operation(
    session,
    record,
    *,
    operation_id,
    operation,
    basis,
    inputs=None,
    outputs=None,
    targets=None,
    before=None,
    after=None,
    origin=None,
    outcome="succeeded",
):
    """Retain actual work and append its explicit scientific reason when supplied."""
    from grammosaic.app.storage import MemoryRow
    from grammosaic.errors import ConflictError
    from grammosaic.research.activities import record_operation_sources
    from grammosaic.research.memory_contracts import MemoryEntry
    from grammosaic.research.records import revision

    if outcome not in {"succeeded", "submitted"}:
        raise ValueError("Only successful changes or actual submissions can be recorded")

    def retain_sources():
        record_operation_sources(
            session,
            record,
            operation_id=operation_id,
            operation=operation,
            origin=origin,
            inputs=inputs or [],
            outputs=outputs or [],
            targets=targets or [],
            outcome=outcome,
        )

    if not basis or not any(basis.get(key) for key in ("reason", "guidance", "records")):
        retain_sources()
        return None
    identity = f"operation:{record.id}:{operation_id}:{operation}"
    details = deepcopy(
        dict(
            name=operation,
            operation_id=operation_id,
            outcome=outcome,
            basis=basis,
            inputs=inputs or [],
            outputs=outputs or [],
            before=before,
            after=after,
        )
    )
    label = {
        "working_materials_saved": "已保存加工材料",
        "analysis_configuration_saved": "已保存分析配置",
        "material_scope_saved": "已保存材料范围",
        "material_categories_saved": "已更新材料纳入类别",
        "transform_materials": "已完成材料加工",
        "select_material_reduction_components": "已保存降维分量材料",
        "execute_code": "已执行开放代码",
        "interpretation_updated": "已修正材料解释",
        "save_code_measurement": "已保存代码测量",
        "preparation_requested": "已提交资料准备",
        "analysis_requested": "已提交分析",
    }.get(operation, "已提交研究操作" if outcome == "submitted" else "已完成研究操作")
    explanation = basis.get("reason") or label
    item = MemoryEntry(
        id=identity,
        kind="decision",
        record_type="reason",
        title=label,
        text=explanation,
        content=explanation,
        summary=explanation,
        origin=origin,
        source_task=(
            origin.get("task_id") if isinstance(origin, dict) else getattr(origin, "task_id", None)
        ),
        created_at=record.updated_at,
        targets=targets or [],
        related_record_ids=[
            entry["id"] for entry in [*basis.get("guidance", []), *basis.get("records", [])]
        ],
        operation=details,
    )
    prior = session.get(MemoryRow, identity)
    if prior:
        if prior.research_id != record.id or prior.payload.get("operation") != details:
            raise ConflictError("操作身份已用于其他实际操作。")
        retain_sources()
        return MemoryEntry.from_saved(prior.payload)
    retain_sources()
    session.add(
        MemoryRow(
            id=identity,
            research_id=record.id,
            revision=revision(session, record.id) + 1,
            payload=item.model_dump(mode="json"),
        )
    )
    session.flush()
    return item
