"""Edit addressed prose in an immutable edition without requesting new science."""

from dataclasses import dataclass
from typing import Literal

from pydantic import Field
from sqlalchemy import select, text

from grammosaic.app.report_rendering import render_report
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.platform.time import utc_now
from grammosaic.research.objects import Operation
from grammosaic.research.operation_receipts import read_receipt, request_digest
from grammosaic.research.report_content import (
    ReportDraft,
    ReportExample,
    ReportHeading,
    ReportParagraph,
    ReportQuotation,
)
from grammosaic.research.report_contracts import editable_report
from grammosaic.research.report_editions import next_edition
from grammosaic.research.report_evidence import report_origin, visible_report
from grammosaic.research.report_judgments import DeliveredCitations
from grammosaic.storage.workspace import ReceiptRecord, ReportRow, TaskRow

FieldKind = Literal[
    "title", "text", "qualification", "caption", "translation", "locator", "transcription_note"
]


@dataclass(frozen=True)
class Wording:
    path: str
    part: object
    field: FieldKind

    @property
    def value(self):
        return getattr(self.part, self.field)


def wording(document: ReportDraft):
    """All editing surfaces use the same paths as scientific references."""
    yield Wording("title", document, "title")
    for block in document.blocks:
        if isinstance(block, ReportHeading):
            yield Wording(block.id, block, "title")
            continue
        for part in block.claims if isinstance(block, ReportParagraph) else (block,):
            if hasattr(part, "caption"):
                yield Wording(part.id, part, "caption")
                continue
            yield Wording(part.id, part, "text")
            yield Wording(part.id, part, "qualification")
            if isinstance(part, ReportQuotation | ReportExample):
                yield Wording(part.id, part, "translation")
                yield Wording(part.id, part, "locator")
            if isinstance(part, ReportExample):
                yield Wording(part.id, part, "transcription_note")


class EditableText(Model):
    path: str
    field: FieldKind
    before: str


class ReplaceText(Operation, EditableText):
    after: str = Field(min_length=1)


def saved_text(service, owner, rid, report_id):
    """Text alone suffices for an edit. Do not send the figures or their inputs."""
    with service.database.session() as session:
        service.require_owner(session, owner, rid)
        materials = ReportRow.payload["materials"]
        saved = session.execute(
            select(
                materials["narrative"], materials["judgment_citations"],
                ReportRow.payload["publication"].as_string(),
            ).where(
                ReportRow.id == report_id, ReportRow.research_id == rid, visible_report()
            )
        ).one_or_none()
        if saved is None or saved[2] == "snapshot":
            raise NotFoundError("找不到这版报告的正文。")
    draft = ReportDraft.from_saved(saved[0], citations=saved[1])
    return [
        EditableText(path=item.path, field=item.field, before=item.value)
        for item in wording(draft)
        if item.value
    ]


def replace_text(service, owner, rid, report_id, command):
    """Bind just one field and the user's exact base. Render outside the write transaction."""
    digest = request_digest("report_text", rid, report_id, command.model_dump())

    def replay(session):
        service.require_owner(session, owner, rid)
        receipt = read_receipt(session, owner, command.operation_id, digest)
        if receipt:
            return receipt["report_id"]

    with service.database.session() as session:
        if prior := replay(session):
            return prior
        value = session.execute(
            select(ReportRow.payload, TaskRow.id)
            .select_from(ReportRow)
            .outerjoin(TaskRow, report_origin())
            .where(
                ReportRow.research_id == rid,
                ReportRow.id == report_id,
                visible_report(),
            )
        ).one_or_none()
        if not value:
            raise NotFoundError("研究中找不到这份已交付的报告。")
        edition = next_edition(session, rid, report_id, editor="researcher")
        payload, origin = value
        report, draft = editable_report(payload)
        materials = report.materials
        materials.judgment_citations = DeliveredCitations(session, rid).read(
            payload["materials"].get("judgment_citations"), origin
        )
    field = next(
        (
            item
            for item in wording(draft)
            if item.path == command.path and item.field == command.field
        ),
        None,
    )
    if field is None or field.value != command.before:
        raise ConflictError("所选文字与原稿不一致，请重新选择。")
    if not command.after.strip() or command.before == command.after:
        raise InvalidInputError("请填写与原稿不同的文字。")
    setattr(field.part, field.field, command.after)
    materials.narrative = draft.model_dump(mode="json")
    revised = render_report(materials)
    manual = edition.manual_fields.setdefault(field.path, [])
    if field.field not in manual:
        manual.append(field.field)
    edition.changed_paths = [field.path]
    revised.edition = edition
    revised.publication = "published"
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        if prior := replay(session):
            return prior
        next_edition(session, rid, report_id, editor="researcher")
        edition.delivered_at = utc_now().isoformat()
        session.add(
            ReportRow(
                id=revised.id,
                research_id=rid,
                payload={
                    **revised.model_dump(mode="json", exclude={"final_for_delegation_id"}),
                    "revision_of": report_id,
                },
            )
        )
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result={"research_id": rid, "report_id": revised.id},
            )
        )
        session.commit()
    return revised.id
