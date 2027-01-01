"""A work can have several delivered editions. A request can produce several works."""

from typing import Literal
from uuid import uuid4

from pydantic import Field
from sqlalchemy import select, text

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.report_evidence import visible_report
from grammosaic.storage.workspace import ReportRow, ResearchActionRow


class RevisionNotice(Model):
    report_id: str
    reason: str
    paths: list[str]


class ReportEditionRef(Model):
    work_id: str
    number: int = Field(ge=1)
    delivered_at: str | None = None

    @classmethod
    def project(cls, value):
        if not value:
            return None
        return cls.model_validate({k: value[k] for k in cls.model_fields if k in value})


class ReportEdition(ReportEditionRef):
    previous_id: str | None = None
    editor: Literal["assistant", "researcher"] = "assistant"
    changed_paths: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    # No automatic transposition from removed passages to new neighbours.
    removed_paths: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    moved_paths: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    # Text, qualification and caption can be edited independently of citations.
    manual_fields: dict[str, list[str]] = Field(default_factory=dict, exclude_if=lambda v: not v)


class ReportPreference(Model):
    work_id: str
    maintain: bool = False


class SelectReport(Model):
    # Compare against the previous choice even if another tab changed only maintenance.
    expected: ReportPreference | None
    report_id: str | None
    maintain: bool = False


def preference_key(rid):
    return "report-choice:" + rid


def preference(session, rid):
    row = session.get(ResearchActionRow, preference_key(rid))
    if row is not None and row.research_id == rid and row.kind == "report_choice":
        return ReportPreference.model_validate(row.payload)
    return None


def select_primary(service, owner, rid, request):
    """Changing where reading starts never applies an interpretation or delivers a draft."""
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, rid)
        chosen = None
        if request.report_id:
            work = session.scalar(
                select(ReportRow.payload["edition"]["work_id"].as_string()).where(
                    ReportRow.research_id == rid,
                    ReportRow.id == request.report_id,
                    visible_report(),
                )
            )
            if not work:
                raise NotFoundError("研究中找不到这份已交付报告。")
            chosen = ReportPreference(work_id=work, maintain=request.maintain)
        elif request.maintain:
            raise InvalidInputError("请先选择要持续维护的报告。")
        prior = preference(session, rid)
        if prior == chosen:
            return chosen
        if prior != request.expected:
            raise ConflictError("主要报告的选择已改变。请刷新列表后重新选择。")
        if prior and prior.maintain:
            end_suggestions(session, rid, head_id(session, rid, prior.work_id))
        key = preference_key(rid)
        row = session.get(ResearchActionRow, key)
        if not chosen:
            session.delete(row)
        elif row is None:
            session.add(
                ResearchActionRow(
                    id=key, research_id=rid, kind="report_choice", payload=chosen.model_dump()
                )
            )
        else:
            row.payload = chosen.model_dump()
        session.commit()
        return chosen


def head_id(session, rid, work_id):
    """Use the delivery sequence of just this work, never a title or save date."""
    edition = ReportRow.payload["edition"]
    return session.scalar(
        select(ReportRow.id)
        .where(
            ReportRow.research_id == rid,
            edition["work_id"].as_string() == work_id,
            visible_report(),
        )
        .order_by(edition["number"].as_integer().desc())
        .limit(1)
    )


def pending_for(rid, base_id):
    return (
        (ReportRow.research_id == rid)
        & (ReportRow.payload["revision_of"].as_string() == base_id)
        & (ReportRow.payload["publication"].as_string() == "draft")
        & (ReportRow.payload["proposal"]["state"].as_string() == "pending")
    )


def end_suggestions(session, rid, base_id):
    if base_id:
        for row in session.scalars(select(ReportRow).where(pending_for(rid, base_id))):
            row.payload = {
                **row.payload,
                "proposal": {**row.payload["proposal"], "state": "superseded"},
            }


def add_preferences(session, rid, reports):
    """Only the latest delivered edition can carry a currently actionable notice."""
    choice = preference(session, rid)
    if not choice:
        return
    matching = []
    for item in reports:
        if (
            item.publication == "published"
            and item.edition
            and item.edition.work_id == choice.work_id
        ):
            item.primary = choice
            matching.append(item)
    if not matching or not choice.maintain:
        return
    current = head_id(session, rid, choice.work_id)
    for item in matching:
        if item.id == current:
            row = session.execute(
                select(
                    ReportRow.id,
                    ReportRow.payload["proposal"],
                ).where(pending_for(rid, current))
            ).one_or_none()
            if row:
                item.suggestion = RevisionNotice(
                    report_id=row.id,
                    reason=row[1]["reason"],
                    paths=row[1]["paths"],
                )


def selected_reading(service, owner, rid):
    """Read the same current report for explicit workspace lookups."""
    with service.database.session() as session:
        service.require_owner(session, owner, rid)
        return primary_reading(session, rid)


def primary_reading(session, rid):
    """Compact pointer from the caller's owned snapshot, never the full report."""
    choice = preference(session, rid)
    if not choice:
        return None
    identity = head_id(session, rid, choice.work_id)
    if not identity:
        return None
    title, edition = session.execute(
        select(
            ReportRow.payload["title"].as_string(),
            ReportRow.payload["edition"],
        ).where(ReportRow.id == identity, ReportRow.research_id == rid)
    ).one()
    reading = {
        "title": title,
        "edition": edition["number"],
        "maintain": choice.maintain,
        "read": {
            "tool": "workspace.report.read",
            "arguments": {"report_id": identity, "reading": "revision"},
        },
    }
    if choice.maintain:
        reading["scope"] = (
            "If a supported finding materially changes this report, propose local edits "
            "with suggestion. Respect trial-only and no-edit requests. "
            "Maintenance itself does not authorize delivery."
        )
        if session.scalar(select(ReportRow.id).where(pending_for(rid, identity))):
            reading["awaiting_researcher"] = True
    return reading


def require_current(session, rid, edition):
    if head_id(session, rid, edition.work_id) != edition.previous_id:
        raise ConflictError("这份报告已有新版本。原稿未被覆盖，请核对新版中的相应段落。")


def next_edition(session, rid, source_id, *, editor="assistant"):
    """Draft-to-draft edits keep the proposed number until actual delivery."""
    if not source_id:
        return ReportEdition(work_id=str(uuid4()), number=1)
    row = session.execute(
        select(
            ReportRow.payload["edition"],
            ReportRow.payload["publication"].as_string(),
            ReportRow.payload["proposal"]["state"].as_string(),
        ).where(ReportRow.id == source_id, ReportRow.research_id == rid)
    ).one_or_none()
    if row is None or not row[0] or row[1] not in {"published", "draft"}:
        raise InvalidInputError("请选择本研究中有正文的报告作为修订依据。")
    if row[1] == "draft" and row[2]:
        raise ConflictError("待采用的建议不能作为定稿。请从已交付的版本继续修订。")
    base = ReportEdition.model_validate(row[0])
    if editor == "researcher" and row[1] != "published":
        raise InvalidInputError("请选择已交付的版本修改。")
    published = row[1] == "published"
    candidate = ReportEdition(
        work_id=base.work_id,
        number=base.number + int(published),
        previous_id=source_id if published else base.previous_id,
        editor=editor,
        manual_fields=base.manual_fields,
    )
    require_current(session, rid, candidate)
    return candidate
