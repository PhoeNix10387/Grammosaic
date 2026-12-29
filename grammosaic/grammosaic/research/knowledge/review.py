"""Attestations concern the specified edition and positions only."""

from uuid import uuid4

from sqlalchemy import select, text

from grammosaic.errors import InvalidInputError
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.knowledge.models import ReviewExtent, ReviewReadings
from grammosaic.research.knowledge.store import local, remember, replay
from grammosaic.research.operation_receipts import request_digest
from grammosaic.storage.workspace import KnowledgeReviewRow, StudyKnowledgeRow


def extent(session, row):
    base = ReviewExtent.model_validate(row.payload.get("review", {}))
    if not isinstance(row, StudyKnowledgeRow):
        return base
    sources, rows = set(base.checked_sources), set(base.checked_rows)
    for data in session.scalars(
        select(KnowledgeReviewRow.payload)
        .where(
            KnowledgeReviewRow.edition_id == row.id,
            KnowledgeReviewRow.research_id == row.research_id,
        )
        .order_by(KnowledgeReviewRow.created_at, KnowledgeReviewRow.id)
    ):
        add = not data.get("undo")
        if data.get("accept_rule"):
            base.rule_accepted = add
        for positions, key in ((sources, "source_indices"), (rows, "row_indices")):
            (positions.update if add else positions.difference_update)(data[key])
    return ReviewExtent(
        rule_accepted=base.rule_accepted, checked_sources=sorted(sources), checked_rows=sorted(rows)
    )


def record(service, owner, study, command: ReviewReadings, *, task_context=None, confirmation=None):
    from grammosaic.research.knowledge import confirmations
    from grammosaic.research.knowledge.personal import user_authority

    digest = request_digest("knowledge.review", study, None, command.model_dump(mode="json"))
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, study)
        task = service.check_task(session, study, task_context)
        user_authority(session, task, command.instruction)
        confirmations.accept(session, study, confirmation, command)
        ids = replay(session, owner, command.operation_id, digest)
        if ids is None:
            ids = []
            proposed = []
            for e in command.entries:
                original = local(session, study, e.id)
                if not (e.accept_rule or e.source_indices or e.row_indices):
                    raise InvalidInputError("请选择实际核读的记录或认可的判据。")
                if e.accept_rule and original.kind not in {"criterion", "coding"}:
                    raise InvalidInputError("仅比较判据和编码可记录规则认可。")
                if max(e.source_indices, default=-1) >= len(original.payload["sources"]):
                    raise InvalidInputError("核读位置超出此版所附的出处。")
                if max(e.row_indices, default=-1) >= original.payload.get("table", {}).get(
                    "rows", 0
                ):
                    raise InvalidInputError("核读位置超出此版的编码行。")
                if task:
                    proposed.append(confirmations.review_item(original, e))
                    continue
                session.add(
                    KnowledgeReviewRow(
                        id=str(uuid4()),
                        research_id=study,
                        edition_id=e.id,
                        created_at=utc_now_iso(),
                        payload={
                            **e.model_dump(exclude={"id"}),
                            "origin": service.choice_origin(session, task).model_dump(
                                mode="json", exclude_none=True
                            ),
                        },
                    )
                )
                if e.id not in ids:
                    ids.append(e.id)
            if proposed:
                return confirmations.propose(session, task, "review", command, proposed)
            remember(session, owner, study, command.operation_id, digest, ids)
            session.flush()
        result = {
            "items": [
                {"id": i, **extent(session, local(session, study, i)).model_dump()} for i in ids
            ]
        }
        session.commit()
        return result
