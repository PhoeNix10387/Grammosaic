"""Account-owned copies have no authority to read the originating research."""

from uuid import uuid4

from sqlalchemy import delete, func, select, text

from grammosaic.errors import (
    ConflictError,
    InvalidAuthorizationError,
    InvalidInputError,
    NotFoundError,
)
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.knowledge import assets, confirmations
from grammosaic.research.knowledge.models import CopyReading, EditNote, Retain, Withdraw
from grammosaic.research.knowledge.store import index_text, local, remember, replay, summary
from grammosaic.research.operation_receipts import request_digest
from grammosaic.storage.workspace import (
    KnowledgeWithdrawal,
    PersonalKnowledgeRow,
    StudyKnowledgeRow,
    TurnChangeRow,
)


def edition(session, owner, identity):
    row = session.scalar(
        select(PersonalKnowledgeRow).where(
            PersonalKnowledgeRow.owner_id == owner,
            PersonalKnowledgeRow.id == identity,
        )
    )
    if row is None:
        raise NotFoundError("没有可访问的该版个人笔记。")
    return row


def user_authority(session, task, instruction):
    """The model selects meaning. The actual words must come from this user turn."""
    if task is None:
        return
    from grammosaic.research.user_messages import bound_user_message

    message = bound_user_message(session, task)
    if not message or not instruction or instruction not in message.text:
        raise InvalidAuthorizationError("此项操作需要研究者的明确决定，请引用本轮相应原话。")


def _project(session, original, include):
    # Use an allowlist. Source study URLs, task identities, messages, receipts
    # and paths never travel with an edition.
    data = original.payload
    sources = [
        {
            k: v
            for k, v in source.items()
            if k in {"key", "address", "label", "citation", "described_by", "rights", "role"}
            or (k == "context" and include != "locations")
            or (k == "excerpt" and include == "excerpts")
        }
        for source in data["sources"]
    ]
    result = {"sources": sources, "retention": include, "recorded_by": data["recorded_by"]}
    if include == "locations":
        if not sources:
            raise InvalidInputError("这条记录没有独立出处，可只保留判据或笔记。")
        result["statement"] = "仅保留出处，未另存原文或判读。"
        return "annotation", sources[0].get("citation") or sources[0]["label"], result
    from grammosaic.research.knowledge.review import extent

    result.update(
        {
            k: data[k]
            for k in ("statement", "scope", "tags", "unresolved", "protocol", "relations")
            if k in data
        }
    )
    result["review"] = extent(session, original).model_dump()
    if include == "excerpts" and not any("excerpt" in source for source in sources):
        raise InvalidInputError("没有可核对的选段。可指定一段原文或单元格，或仅保留笔记。")
    return original.kind, original.title, result


def revision_base(session, owner, identity, kind):
    prev = edition(session, owner, identity)
    current = session.scalar(
        select(func.max(PersonalKnowledgeRow.revision)).filter_by(
            owner_id=owner, series=prev.series
        )
    )
    if current != prev.revision or kind != prev.kind:
        raise ConflictError("个人笔记已有不同版本，请核对本次要修订的对象。")
    return prev


def _retain(session, owner, study, choice, task, prepared):
    original = local(session, study, choice.id)
    kind, title, payload = _project(session, original, choice.include)
    table, files = prepared
    if table:
        payload["table"] = table
    if choice.revises:
        prev = revision_base(session, owner, choice.revises, kind)
        removed = session.scalar(
            select(func.max(KnowledgeWithdrawal.revision)).filter_by(series=prev.series)
        )
        series, revision = prev.series, max(prev.revision, removed or 0) + 1
        payload["revises"] = prev.id
    else:
        series, revision = str(uuid4()), 1
    item = PersonalKnowledgeRow(
        id=str(uuid4()),
        owner_id=owner,
        kind=kind,
        title=title,
        payload=payload,
        search_text=index_text(title, payload),
        created_at=utc_now_iso(),
        series=series,
        revision=revision,
    )
    session.add(item)
    assets.store_bytes(session, item, files)
    if task is not None:
        session.add(
            TurnChangeRow(
                research_id=study,
                task_id=task.id,
                generation=task.generation,
                payload={"personal_edition": item.id},
            )
        )
    return summary(item)


def retain(service, owner, study, command: Retain, *, task_context=None, confirmation=None):
    previous = [item.revises for item in command.entries if item.revises]
    if len(set(previous)) != len(previous):
        raise ConflictError("一次只能为同一个人版本保存一份修订。")
    digest = request_digest("knowledge.retain", study, None, command.model_dump(mode="json"))
    with service.database.session() as session:
        if task_context:
            session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, study)
        task = service.check_task(session, study, task_context)
        user_authority(session, task, command.instruction)
        if task and (items := confirmations.retain_items(session, study, command, task)):
            return confirmations.propose(session, task, "retain", command, items)
        if ids := replay(session, owner, command.operation_id, digest):
            return [summary(edition(session, owner, i)) for i in ids]
        prepared = [
            assets.selected_files(session, local(session, study, c.id), c, service)
            for c in command.entries
        ]
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, study)
        task = service.check_task(session, study, task_context)
        user_authority(session, task, command.instruction)
        confirmations.accept(session, study, confirmation, command)
        if ids := replay(session, owner, command.operation_id, digest):
            return [summary(edition(session, owner, i)) for i in ids]
        if task:
            confirmations.supersede_retention(task, command)
        result = [
            _retain(session, owner, study, item, task, contents)
            for item, contents in zip(command.entries, prepared, strict=True)
        ]
        remember(session, owner, study, command.operation_id, digest, [i.id for i in result])
        session.commit()
        return result


def copy_to_study(
    service, owner, study, command: CopyReading | EditNote, *, task_context=None, confirmation=None,
):
    """An independent copy is an explicit decision, not a side effect of opening a note."""
    from grammosaic.research.knowledge.store import predecessor

    edit = isinstance(command, EditNote)
    digest = request_digest(
        "knowledge.edit" if edit else "knowledge.copy", study, None, command.model_dump(mode="json")
    )
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, study)
        task = service.check_task(session, study, task_context)
        confirmations.accept(session, study, confirmation, command)
        if ids := replay(session, owner, command.operation_id, digest):
            return summary(local(session, study, ids[0]))
        if edit:
            original = local(session, study, command.id)
            if original.kind == "coding":
                raise InvalidInputError("修改编码须另存新的计算或判读结果。")
            series, revision = predecessor(session, study, original.kind, original.id)
            title = command.title
            payload = {
                **original.payload,
                "revises": original.id,
                "recorded_by": "user",
                **command.model_dump(exclude={"id", "title", "operation_id", "keep_relations"}),
            }
            payload.pop("review", None)
            # A new interpretation can change how these same sources relate to each other.
            if not command.keep_relations:
                payload.pop("relations", None)
            # A researcher's own written interpretation is a new local edition.
            # It never changes what the personal collection is allowed to retain.
            if (
                payload.get("retention") == "locations"
                and payload["statement"] != original.payload["statement"]
            ):
                payload.pop("retention")
        else:
            user_authority(session, task, command.instruction)
            original = edition(session, owner, command.id)
            if task and (items := confirmations.copy_items(original)):
                from grammosaic.research.knowledge.access import record_use

                record_use(session, study, [original.id], task.id, task.generation)
                return confirmations.propose(session, task, "copy", command, items)
            series, revision = str(uuid4()), 1
            title = original.title
            payload = {
                **original.payload,
                "retained_from": original.id,
                "personal_revision": original.revision,
            }
            payload.pop("revises", None)
        payload["origin"] = service.choice_origin(session, task).model_dump(
            mode="json", exclude_none=True
        )
        item = StudyKnowledgeRow(
            id=str(uuid4()),
            research_id=study,
            series=series,
            revision=revision,
            kind=original.kind,
            title=title,
            created_at=utc_now_iso(),
            search_text=index_text(title, payload),
            payload=payload,
        )
        session.add(item)
        if not edit:
            assets.copy_bytes(session, original, item)
        result = summary(item)
        remember(session, owner, study, command.operation_id, digest, [item.id])
        session.commit()
        return result


def remove(session, identity, at):
    """Revoke within the same transaction as replacement, withdrawal or restore."""
    if session.get(KnowledgeWithdrawal, identity) is None:
        original = session.get(PersonalKnowledgeRow, identity)
        session.add(
            KnowledgeWithdrawal(
                id=identity,
                deleted_at=at,
                series=original.series if original else None,
                revision=original.revision if original else None,
            )
        )
    from grammosaic.research.knowledge.access import revoke

    revoke(session, identity, at)
    session.execute(delete(PersonalKnowledgeRow).where(PersonalKnowledgeRow.id == identity))


def withdraw(service, owner, study, command: Withdraw):
    digest = request_digest("knowledge.withdraw", study, None, command.model_dump(mode="json"))
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, study)
        if replay(session, owner, command.operation_id, digest) is None:
            edition(session, owner, command.id)
            remove(session, command.id, utc_now_iso())
            remember(session, owner, study, command.operation_id, digest, [])
            session.commit()
    finish_withdrawal(service)
    return {"withdrawn": command.id}


def finish_withdrawal(service):
    from grammosaic.research.knowledge.access import cleanup
    from grammosaic.research.privacy import synchronize

    synchronize(service.database, service.config.runtime_root)
    cleanup(service.database, service.config.runtime_root, service=service)
