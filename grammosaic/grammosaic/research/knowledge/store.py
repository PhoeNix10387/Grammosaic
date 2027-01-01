"""Study-scoped immutable revisions. Catalogues never load another study."""

import unicodedata
from uuid import uuid4

from sqlalchemy import func, select, text, tuple_

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.knowledge.models import (
    FindReadings,
    Reading,
    ReadingPage,
    SaveReadings,
    SourceChoice,
    Summary,
)
from grammosaic.research.knowledge.sources import locate
from grammosaic.research.objects import RecordTarget
from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
from grammosaic.storage.workspace import (
    PersonalKnowledgeRow,
    ReceiptRecord,
    StudyKnowledgeRow,
)


def normalized(value):
    return unicodedata.normalize("NFKC", value).casefold()


def index_text(title, data):
    # Index definitions and conditions, not the individual observations or
    # contents of any input. A private table may have a project-specific title.
    fields = [title, data.get("statement"), data.get("scope"), *data.get("tags", [])]
    for link in data.get("relations", []):
        fields.extend([link["relation"], link["basis"]])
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


def public_source(service, owner, study, identity, index, *, assistant=False, compare=False):
    from grammosaic.research.knowledge import access, public_basis, tables
    from grammosaic.research.knowledge.scope import reread

    with service.database.session() as session:
        service.require_owner(session, owner, study)
        row = tables.accessible(session, owner, study, identity)
        personal = isinstance(row, PersonalKnowledgeRow)
        if index < 0 or index >= len(row.payload["sources"]):
            raise NotFoundError("没有这一处来源。")
        source = row.payload["sources"][index]
        saved = (row.payload.get("public_basis") or {}).get(str(index))
        if personal and assistant:
            access.track(session, study, [identity], assistant)
    return {
        "id": identity,
        "collection": "personal" if personal else "study",
        "source_index": index,
        **(public_basis.compare(service, source, saved)
           if compare else reread(service, source["address"])),
    }


def _has_source(model, anchor, related):
    """One anchor must match all fields. A title or a pasted ID cannot establish lineage."""
    origins = func.json_each(model.payload, "$.sources").table_valued("value")
    record = anchor.address
    fields = ()
    if related:
        if record["type"] == "public":
            fields = ("type", "source", "table", "record") if record.get("record") else (
                "type", "source", "table", "version", "ordinal"
            )
        elif record["type"] == "measurement" and record.get("measurement"):
            fields = ("type", "measurement")
        elif record["type"] == "document":
            fields = (
                "type",
                "source",
                "document_id",
                *(("section_id",) if record.get("section_id") else ()),
            )
    stmt = select(1).select_from(origins).correlate(model)
    if not fields:
        return stmt.where(func.json_extract(origins.c.value, "$.key") == anchor.key).exists()
    return stmt.where(*(
        func.json_extract(origins.c.value, "$.address." + field) == record[field]
        for field in fields
    )).exists()


def catalog(session, model, where, query, anchor, adopted=()):
    if anchor:
        # Pick the newest *matching* reading. A later note may discuss an
        # entirely different source. Earlier live choices must remain visible.
        where = where & _has_source(model, anchor, query.related)
    stmt = select(model).where(where)
    if query.series:
        stmt = stmt.where(model.series == query.series)
    else:
        latest = select(model.series, func.max(model.revision)).where(where).group_by(model.series)
        recent = tuple_(model.series, model.revision).in_(latest)
        stmt = stmt.where(recent | model.id.in_(adopted) if adopted else recent)
    if query.kind:
        stmt = stmt.where(model.kind == query.kind)
    if query.tables_only:
        stmt = stmt.where(model.payload["table"]["rows"].as_integer().is_not(None))
    for term in normalized(query.query).split():
        stmt = stmt.where(model.search_text.contains(term, autoescape=True))
    count = session.scalar(select(func.count()).select_from(stmt.subquery()))
    results = session.scalars(
        stmt.order_by(model.created_at.desc(), model.id.desc()).limit(query.offset + query.limit)
    )
    return count, [summary(row) for row in results]


def find(service, owner, study, query: FindReadings, *, assistant=False):
    from grammosaic.research.knowledge.adoption import current_uses

    anchor = (
        locate((service, owner, study), SourceChoice(target=query.source)) if query.source else None
    )
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        total, items, uses = 0, [], []
        if query.collection != "personal":
            uses = current_uses(session, study)
            total, items = catalog(
                session, StudyKnowledgeRow, StudyKnowledgeRow.research_id == study, query, anchor,
                {use.edition_id for use in uses},
            )
        if query.collection != "study":
            count, retained = catalog(
                session, PersonalKnowledgeRow, PersonalKnowledgeRow.owner_id == owner, query, anchor
            )
            total += count
            items = sorted(items + retained, key=lambda i: (i.created_at, i.id), reverse=True)
        end = query.offset + query.limit
        page = items[query.offset : end]
        newer = {}
        for model, clause, label in (
            (StudyKnowledgeRow, StudyKnowledgeRow.research_id == study, "study"),
            (PersonalKnowledgeRow, PersonalKnowledgeRow.owner_id == owner, "personal"),
        ):
            series = {i.series for i in page if i.collection == label}
            if not series or not (anchor or uses or query.series):
                continue
            highest = dict(session.execute(
                select(model.series, func.max(model.revision))
                .where(clause, model.series.in_(series)).group_by(model.series)
            ).all())
            newer.update({
                i.id: highest[i.series] for i in page
                if i.collection == label and highest[i.series] > i.revision
            })
        if assistant:
            from grammosaic.research.knowledge.access import track

            track(
                session,
                study,
                [item.id for item in page if item.collection == "personal"],
                assistant,
            )
    ids = {item.id for item in page if item.collection == "study"}
    return ReadingPage(
        items=page, total=total, next_offset=end if end < total else None,
        current_uses=[use for use in uses if use.edition_id in ids], newer_revisions=newer,
    )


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


def prepare(ctx, draft):
    """Resolve the selected originals before entering the writer transaction."""
    from grammosaic.research.knowledge import public_basis, tables

    resolved = tables.prepare(ctx, draft, [locate(ctx, source) for source in draft.sources])
    anchors, details, _ = resolved
    if bases := public_basis.capture(ctx[0], anchors):
        details["public_basis"] = bases
    return resolved


def insert(session, ctx, task, draft, resolved, *, changed):
    """Insert a prepared edition in the caller's operation or answer transaction."""
    from grammosaic.research.knowledge import assets, tables

    service, owner, study = ctx
    anchors, details, files = resolved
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
        created_at=utc_now_iso(),
        search_text=index_text(draft.title, payload),
        payload=payload,
    )
    session.add(item)
    assets.store_bytes(session, item, files)
    return summary(item)


def save(service, owner, study, command: SaveReadings, *, task_context=None):
    digest = request_digest("knowledge.save", study, None, command.model_dump(mode="json"))
    ctx = service, owner, study
    # Resolve only the selected inputs. File I/O must not occupy the SQLite writer.
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        if ids := replay(session, owner, command.operation_id, digest):
            return [summary(local(session, study, i)) for i in ids]
    resolved = [prepare(ctx, draft) for draft in command.entries]
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, study)
        task = service.check_task(session, study, task_context)
        if ids := replay(session, owner, command.operation_id, digest):
            return [summary(local(session, study, i)) for i in ids]
        changed = set()
        result = [
            insert(session, ctx, task, draft, selection, changed=changed)
            for draft, selection in zip(command.entries, resolved, strict=True)
        ]
        remember(session, owner, study, command.operation_id, digest, [i.id for i in result])
        session.commit()
        return result
