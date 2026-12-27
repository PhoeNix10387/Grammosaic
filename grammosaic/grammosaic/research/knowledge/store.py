"""Study-scoped immutable revisions. Catalogues never load another study."""

import unicodedata
from uuid import uuid4

from sqlalchemy import func, select, text, tuple_

from grammosaic.app.storage import (
    PersonalKnowledgeRow,
    ReceiptRecord,
    StudyKnowledgeRow,
)
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research.knowledge.models import (
    FindReadings,
    Reading,
    ReadingPage,
    SaveReadings,
    Summary,
)
from grammosaic.research.knowledge.sources import locate, source_key
from grammosaic.research.objects import RecordTarget
from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
from grammosaic.research.workspace import now


def normalized(value):
    return unicodedata.normalize("NFKC", value).casefold()


def index_text(title, data):
    # Index definitions and conditions, not the individual observations or
    # contents of any input. A private table may have a project-specific title.
    fields = [title, data.get("statement"), data.get("scope"), *data.get("tags", [])]
    if table := data.get("table"):
        fields.extend(table["fields"])
        fields.extend(table["fields"].values())
        fields.extend(item["label"] for item in table.get("labels", []))
    for source in data["sources"]:
        fields.extend(
            [source["key"], source["label"], source.get("citation"), source.get("described_by")]
        )
        for value in (source.get("context") or {}).values():
            fields.extend(value if isinstance(value, list) else [value])
    return normalized("\n".join(v for v in fields if v))


def summary(row):
    local = isinstance(row, StudyKnowledgeRow)
    return Summary(
        id=row.id,
        series=row.series,
        revision=row.revision,
        kind=row.kind,
        title=row.title,
        created_at=row.created_at,
        collection="study" if local else "personal",
        scope=row.payload.get("scope"),
        tags=row.payload.get("tags", []),
        source_count=len(row.payload["sources"]),
        row_count=row.payload.get("table", {}).get("rows"),
        retention=row.payload.get("retention"),
        target=RecordTarget(kind="knowledge", id=row.id) if local else None,
    )


def reading(session, row):
    from grammosaic.research.knowledge.review import extent

    fields = summary(row).model_dump()
    fields["review"] = extent(session, row)
    entry = Reading(
        **fields,
        **{k: v for k, v in row.payload.items() if k in Reading.model_fields and k not in fields},
    )
    if entry.table:
        from grammosaic.research.knowledge.assets import table_file

        entry.table.complete_file = table_file(entry.id)
    return entry


def local(session, study, identity):
    row = session.scalar(
        select(StudyKnowledgeRow).where(
            StudyKnowledgeRow.id == identity, StudyKnowledgeRow.research_id == study
        )
    )
    if row is None:
        raise NotFoundError("这项研究没有可用的该版记录。")
    return row


def available(service, owner, study):
    """Advertise a reader, never names, old chat excerpts or a personal inventory."""
    with service.database.session() as session:
        return bool(
            session.scalar(
                select(
                    select(StudyKnowledgeRow.id).filter_by(research_id=study).exists()
                    | select(PersonalKnowledgeRow.id).filter_by(owner_id=owner).exists()
                )
            )
        )


def read(service, owner, study, identity, *, include_personal=False, assistant=False):
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        try:
            return reading(session, local(session, study, identity))
        except NotFoundError:
            if not include_personal:
                raise
        from grammosaic.research.knowledge.personal import edition

        result = reading(session, edition(session, owner, identity))
        if assistant:
            from grammosaic.research.knowledge.access import track

            track(session, study, [identity], assistant)
        return result


def public_source(service, owner, study, identity, index, *, assistant=False):
    from grammosaic.research.knowledge.scope import reread

    item = read(service, owner, study, identity, include_personal=True, assistant=assistant)
    if index < 0 or index >= len(item.sources):
        raise NotFoundError("没有这一处来源。")
    return {
        "id": identity,
        "collection": item.collection,
        "source_index": index,
        **reread(service, item.sources[index].address),
    }


def catalog(session, model, where, query, key):
    stmt = select(model).where(where)
    if query.series:
        stmt = stmt.where(model.series == query.series)
    else:
        latest = select(model.series, func.max(model.revision)).where(where).group_by(model.series)
        stmt = stmt.where(tuple_(model.series, model.revision).in_(latest))
    if query.kind:
        stmt = stmt.where(model.kind == query.kind)
    if query.tables_only:
        stmt = stmt.where(model.payload["table"]["rows"].as_integer().is_not(None))
    for term in normalized(query.query).split():
        stmt = stmt.where(model.search_text.contains(term, autoescape=True))
    if key:
        stmt = stmt.where(model.search_text.contains(key))
    count = session.scalar(select(func.count()).select_from(stmt.subquery()))
    results = session.scalars(
        stmt.order_by(model.created_at.desc(), model.id.desc()).limit(query.offset + query.limit)
    )
    return count, [summary(row) for row in results]


def find(service, owner, study, query: FindReadings, *, assistant=False):
    key = source_key((service, owner, study), query.source) if query.source else None
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        total, items = 0, []
        if query.collection != "personal":
            total, items = catalog(
                session, StudyKnowledgeRow, StudyKnowledgeRow.research_id == study, query, key
            )
        if query.collection != "study":
            count, retained = catalog(
                session, PersonalKnowledgeRow, PersonalKnowledgeRow.owner_id == owner, query, key
            )
            total += count
            items = sorted(items + retained, key=lambda i: (i.created_at, i.id), reverse=True)
        end = query.offset + query.limit
        page = items[query.offset : end]
        if assistant:
            from grammosaic.research.knowledge.access import track

            track(
                session,
                study,
                [item.id for item in page if item.collection == "personal"],
                assistant,
            )
    return ReadingPage(items=page, total=total, next_offset=end if end < total else None)


def replay(session, owner, operation_id, digest):
    result = read_receipt(session, owner, operation_id, digest)
    return result["editions"] if result is not None else None


def remember(session, owner, study, operation_id, digest, ids):
    session.add(
        ReceiptRecord(
            owner_id=owner,
            operation_id=operation_id,
            request_hash=digest,
            result=scoped_result(study, {"editions": ids}),
        )
    )


def predecessor(session, study, kind, revises):
    if not revises:
        return str(uuid4()), 1
    prev = local(session, study, revises)
    if prev.kind != kind:
        raise InvalidInputError("不同类型请另存为一项成果。")
    if session.scalar(
        select(StudyKnowledgeRow.id)
        .where(
            StudyKnowledgeRow.series == prev.series,
            StudyKnowledgeRow.research_id == study,
            StudyKnowledgeRow.revision > prev.revision,
        )
        .limit(1)
    ):
        raise ConflictError("这一项已有新版本。可读取新版本或另存一种解释。")
    return prev.series, prev.revision + 1


def save(service, owner, study, command: SaveReadings, *, task_context=None):
    digest = request_digest("knowledge.save", study, None, command.model_dump(mode="json"))
    ctx = service, owner, study
    # Resolve only the selected inputs. File I/O must not occupy the SQLite writer.
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        if ids := replay(session, owner, command.operation_id, digest):
            return [summary(local(session, study, i)) for i in ids]
    from grammosaic.research.knowledge import assets, tables

    resolved = [
        tables.prepare(ctx, draft, [locate(ctx, source) for source in draft.sources])
        for draft in command.entries
    ]
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, study)
        task = service.check_task(session, study, task_context)
        if ids := replay(session, owner, command.operation_id, digest):
            return [summary(local(session, study, i)) for i in ids]
        result = []
        changed = set()
        for draft, (anchors, details, files) in zip(command.entries, resolved, strict=True):
            series, revision = predecessor(session, study, draft.kind, draft.revises)
            if series in changed:
                raise ConflictError("请将对同一版本的修改合在一起，或分别保存为不同解释。")
            changed.add(series)
            for anchor in anchors:
                if anchor.target.kind == "knowledge":
                    local(session, study, anchor.target.id)
            payload = draft.model_dump(
                mode="json", exclude={"kind", "title", "sources", "table"}, exclude_none=True
            )
            payload.update(details)
            tables.finalize(session, service, owner, study, draft, payload)
            payload.update(
                sources=[a.model_dump(mode="json", exclude_none=True) for a in anchors],
                recorded_by="assistant" if task else "user",
                origin=service.choice_origin(session, task).model_dump(
                    mode="json", exclude_none=True
                ),
            )
            item = StudyKnowledgeRow(
                id=str(uuid4()),
                research_id=study,
                series=series,
                revision=revision,
                kind=draft.kind,
                title=draft.title,
                created_at=now(),
                search_text=index_text(draft.title, payload),
                payload=payload,
            )
            session.add(item)
            assets.store_bytes(session, item, files)
            result.append(summary(item))
        remember(session, owner, study, command.operation_id, digest, [i.id for i in result])
        session.commit()
        return result
