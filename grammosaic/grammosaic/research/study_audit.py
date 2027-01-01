"""Paged addresses for the owned study, independent of the current graph projection."""

from typing import Literal

from pydantic import Field, JsonValue
from sqlalchemy import func, select

from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import inquiry, records
from grammosaic.research.analyses import owner_of
from grammosaic.research.memory_contracts import record_reading
from grammosaic.storage.workspace import CodeRunRow, InquiryRevisionRow

AuditKind = Literal["records", "revisions", "runs"]


class AuditRevision(Model):
    subject_id: str = Field(min_length=1)
    version: int = Field(ge=1, le=2**63 - 1)


class AuditPage(Model):
    kind: AuditKind
    items: list[dict[str, JsonValue]]
    next_offset: int | None = None


class AuditOriginal(Model):
    status: Literal["history", "current"]
    original: inquiry.InquiryItem


def _read(tool, **arguments):
    return {"tool": tool, "arguments": arguments}


def study_records(session, study):
    # Use the same correction, reply visibility and local decision projection as
    # research.record.read. A raw slice of memory rows misses scoped withdrawals.
    entries = [e for e in records.read_records(session, study) if e.record_type]
    entries.sort(key=lambda e: (e.created_at or "", e.id))
    return entries


def record_entry(entry):
    return {
        "id": entry.id,
        "kind": entry.record_type,
        "title": entry.title[:160],
        "status": record_reading(entry),
        "action": entry.action,
        "supersedes": entry.supersedes,
        "superseded_by": entry.superseded_by,
        "question_uses": [
            use.model_dump(include={"question_id", "decision", "decision_id", "status"})
            | ({"argument_roles": roles} if (roles := use.argument_roles) else {})
            for use in entry.question_uses
        ],
        "read": _read("research.record.read", record_id=entry.id),
    }


def _records(session, study, offset, count):
    for entry in study_records(session, study)[offset : offset + count]:
        yield record_entry(entry)


def _versions(session, study, offset, count):
    row = InquiryRevisionRow
    latest = func.max(row.version).over(partition_by=row.subject_id).label("latest")
    query = select(row, latest).where(row.research_id == study.id, inquiry.visible_revision())
    query = query.order_by(row.subject_id, row.version).offset(offset).limit(count)
    for saved, current in session.execute(query):
        yield inquiry._item(saved), "current" if saved.version == current else "history"


def _original(session, study, revision):
    row = InquiryRevisionRow
    visible = (
        row.research_id == study.id,
        inquiry.visible_revision(),
        row.subject_id == revision.subject_id,
    )
    latest = select(func.max(row.version)).where(*visible).scalar_subquery()
    match = session.execute(
        select(row, latest).where(*visible, row.version == revision.version)
    ).one_or_none()
    if not match:
        raise NotFoundError("当前研究中找不到该版本。")
    saved, current = match
    return AuditOriginal(
        status="current" if saved.version == current else "history", original=inquiry._item(saved)
    )


def revision_read(item):
    return _read(
        "workspace.read",
        part="audit",
        audit_kind="revisions",
        audit_revision={"subject_id": item.id, "version": item.version},
    )


def _failed_cases(cases):
    return [case["key"] for case in cases or () if case["status"] == "failed"]


def comparison_run_links(session, study_id, items):
    """Read only execution states for the named comparisons, including older revisions."""
    by_revision = {
        (item.id, item.version): dict.fromkeys(
            source.id for source, _ in item.content.sources() if source.kind == "code"
        )
        for item in items if item.content.kind == "comparison"
    }
    ids = {identity for sources in by_revision.values() for identity in sources}
    states, failures = {}, {}
    if ids:
        run = CodeRunRow
        query = select(
            run.id, run.payload["status"].as_string(), run.payload["case_results"]
        ).where(run.research_id == study_id, run.id.in_(ids))
        for identity, status, cases in session.execute(query):
            states[identity] = status
            if failed := _failed_cases(cases):
                failures[identity] = failed
    links = {}
    for key, sources in by_revision.items():
        statuses = {i: states[i] for i in sources if i in states}
        links[key] = {
            "run_status": statuses,
            "run_reads": {i: _read("code.read", run_id=i) for i in statuses},
        }
        if failed := {i: failures[i] for i in sources if i in failures}:
            links[key]["failed_cases"] = failed
    return links


def _revisions(session, study, offset, count):
    versions = list(_versions(session, study, offset, count))
    links = comparison_run_links(session, study.id, (item for item, _ in versions))
    for item, status in versions:
        content = item.content
        result = {
            "id": item.id,
            "version": item.version,
            "kind": content.kind,
            "status": status,
            "title": (content.text if content.kind == "question" else content.name)[:160],
            "read": revision_read(item),
        }
        if content.kind == "comparison":
            result.update(
                question_id=content.question_id,
                compared_question_version=item.compared_question_version,
                **({"selection": content.selection.focus} if content.selection else {}),
                **links[item.id, item.version],
            )
        yield result


def run_directory(session, study, offset=0, count=None):
    row = CodeRunRow
    # Exclude scripts, frozen inputs, manifests and logs from the directory.
    query = (
        select(
            row.id,
            row.payload["title"].as_string(),
            row.payload["status"].as_string(),
            func.json_array_length(row.payload["artifacts"]),
            row.payload["case_results"],
        )
        .where(row.research_id == study.id)
        .order_by(row.payload["created_at"].as_string(), row.id)
    )
    for identity, title, status, files, cases in session.execute(query.offset(offset).limit(count)):
        yield {
            "id": identity,
            "title": title,
            "status": status,
            "artifact_count": files,
            "analysis_id": owner_of(study, "code_run_ids", identity),
            "failed_cases": _failed_cases(cases),
            "read": _read("code.read", run_id=identity),
        }


def read(session, study, kind, offset, limit, revision):
    if revision:
        if kind != "revisions" or offset:
            raise InvalidInputError("按版本回读时请选择 revisions 并省略分页偏移。")
        return _original(session, study, revision)
    reader = {"records": _records, "revisions": _revisions, "runs": run_directory}[kind]
    items = list(reader(session, study, offset, limit + 1))
    return AuditPage(
        kind=kind, items=items[:limit], next_offset=offset + limit if len(items) > limit else None
    )
