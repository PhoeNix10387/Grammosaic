"""Preimages of workspace changes authorized by a durable assistant turn."""

from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session

from grammosaic.storage import workspace as rows

# Large executions retain their own origin binding and are retired by their stores.
TRACKED = {
    model.__tablename__: model
    for model in (
        rows.ResearchRecord,
        rows.ResearchActivityRow,
        rows.InquiryRevisionRow,
        rows.JudgmentChangeRow,
        rows.StudyKnowledgeRow,
        rows.KnowledgeReviewRow,
        rows.ProposalRecord,
        rows.ReportRow,
        rows.VisualizationRow,
        rows.ResearchActionRow,
        rows.MemoryRow,
        rows.ReductionRow,
        rows.CodeRunRow,
        rows.CodeFileRevisionRow,
        rows.TransformRow,
    )
}
CREATIONS_ONLY = {
    rows.ReductionRow,
    rows.TransformRow,
}
ENTITY_LISTS = {
    "artifacts",
    "materials",
    "analyses",
    "delegations",
    "requirements",
    "literature",
    "variables",
    "observations",
    "shelf_items",
    "files",
    "reductions",
}
ID_LISTS = {
    "bag",
    "common_sample_refs",
    "code_run_ids",
    "visualization_ids",
}
_MISSING = object()


def record_turn_changes(session, task):
    session.info["workspace_turn_origin"] = (task.research_id, task.id, task.generation)


def _delta(before, after, key=None):
    if isinstance(before, dict) and isinstance(after, dict):
        old, new = {}, {}
        for field in before.keys() | after.keys():
            left, right = before.get(field, _MISSING), after.get(field, _MISSING)
            if left == right:
                continue
            left, right = _delta(left, right, field)
            if left is not _MISSING:
                old[field] = left
            if right is not _MISSING:
                new[field] = right
        return old, new
    if key in ID_LISTS and isinstance(before, list) and isinstance(after, list):
        return (
            [item for item in before if item not in after],
            [item for item in after if item not in before],
        )
    identity_field = {"artifacts": "name", "literature": "work_id"}.get(key, "id")
    if (
        key in ENTITY_LISTS
        and all(isinstance(value, list) for value in (before, after))
        and all(
            isinstance(item, dict) and isinstance(item.get(identity_field), str)
            for values in (before, after)
            for item in values
        )
    ):
        old, new = ({item[identity_field]: item for item in values} for values in (before, after))
        changed = {
            identity
            for identity in old.keys() | new.keys()
            if old.get(identity) != new.get(identity)
        }
        return (
            [item for item in before if item[identity_field] in changed],
            [item for item in after if item[identity_field] in changed],
        )
    return before, after


@event.listens_for(Session, "before_flush")
def _capture(session, _flush_context, _instances):
    origin = session.info.get("workspace_turn_origin")
    if origin is None:
        return
    research_id, task_id, generation = origin
    for value in [*session.new, *session.dirty, *session.deleted]:
        table = getattr(value, "__tablename__", None)
        model = TRACKED.get(table)
        if model is None:
            continue
        identity = value.variable_id if model is rows.TransformRow else value.id
        scope = identity if model is rows.ResearchRecord else value.research_id
        if scope != research_id:
            continue
        change = {"table": table, "id": identity}
        if value in session.new:
            change.update(created=True)
        elif model in CREATIONS_ONLY:
            continue
        elif value in session.deleted:
            # Keep the complete row when the turn intentionally withdrew it.
            change["deleted"] = {
                column.key: getattr(value, column.key) for column in inspect(model).column_attrs
            }
        else:
            changes = {}
            for key in ("payload", "parent_id", "consumed_by"):
                attrs = inspect(value).attrs
                if key in attrs:
                    history = attrs[key].history
                    if history.deleted and history.added and history.deleted[0] != history.added[0]:
                        changes[key] = _delta(history.deleted[0], history.added[0], key)
            if not changes:
                continue
            change["updated"] = changes
        session.add(
            rows.TurnChangeRow(
                research_id=research_id,
                task_id=task_id,
                generation=generation,
                payload=change,
            )
        )


def _restore(before, after, current, key=None):
    if before == after:
        return current
    if current == after:
        return before
    # A first insertion may create an optional collection. If other entries
    # have since been added, undo just the inserted identities.
    if before is _MISSING and (key in ENTITY_LISTS or key in ID_LISTS):
        before = []
    if key in ID_LISTS and all(isinstance(value, list) for value in (before, after, current)):
        return [item for item in current if item not in after] + [
            item for item in before if item not in current
        ]
    if isinstance(before, dict) and isinstance(after, dict) and isinstance(current, dict):
        result = dict(current)
        for field in before.keys() | after.keys():
            value = _restore(
                before.get(field, _MISSING),
                after.get(field, _MISSING),
                current.get(field, _MISSING),
                field,
            )
            if value is _MISSING:
                result.pop(field, None)
            else:
                result[field] = value
        return result
    if key in ENTITY_LISTS and all(isinstance(value, list) for value in (before, after, current)):
        identity_field = {"artifacts": "name", "literature": "work_id"}.get(key, "id")
        if not all(
            isinstance(item, dict) and isinstance(item.get(identity_field), str)
            for values in (before, after, current)
            for item in values
        ):
            return current
        old, new = ({item[identity_field]: item for item in values} for values in (before, after))
        result = []
        for item in current:
            identity = item[identity_field]
            if identity in new and identity not in old:
                continue
            if identity in old and identity in new:
                item = (
                    old[identity]
                    if key == "artifacts"
                    else _restore(
                        old[identity],
                        new[identity],
                        item,
                    )
                )
            result.append(item)
        result.extend(
            item
            for identity, item in old.items()
            if identity not in new and all(saved[identity_field] != identity for saved in result)
        )
        return result
    return current


def restore_changes(session, research, thresholds, resumed=None):
    """Undo affected changes in reverse commit order while preserving later independent fields."""
    attempts = dict(thresholds)
    if resumed:
        attempts[resumed["parent_id"]] = resumed["parent_generation"]
    changes = session.scalars(
        select(rows.TurnChangeRow)
        .where(
            rows.TurnChangeRow.research_id == research.id,
            rows.TurnChangeRow.task_id.in_(attempts),
        )
        .order_by(rows.TurnChangeRow.id.desc())
    ).all()
    created = set()
    created_artifacts = set()
    for row in changes:
        if row.generation < attempts[row.task_id]:
            continue
        # Continuing after an interruption does not create a new researcher message.
        # The saved cursor still separates original work from work based on the reply.
        if resumed and row.task_id == resumed["parent_id"] and row.id <= resumed["through_change"]:
            continue
        change = row.payload
        if retained := change.get("personal_edition"):
            from grammosaic.platform.time import utc_now_iso
            from grammosaic.research.knowledge.personal import remove

            remove(session, retained, utc_now_iso())
            session.info["knowledge_withdrawn"] = True
            session.delete(row)
            continue
        model = TRACKED[change["table"]]
        identity = change["id"]
        target = session.get(model, identity)
        if change.get("created"):
            if model in (rows.StudyKnowledgeRow, rows.KnowledgeReviewRow) and target is not None:
                session.delete(target)
                created.add(identity)
            elif model is rows.CodeFileRevisionRow and target is not None:
                # Hide the withdrawn edit from the working copy. Independent runs
                # keep their frozen references to the exact source they executed.
                target.withdrawn = True
            else:
                created.add(identity)
        elif change.get("deleted") and target is None:
            session.add(model(**change["deleted"]))
        elif target is not None:
            for key, (before, after) in change.get("updated", {}).items():
                if model is rows.ResearchRecord and key == "payload":
                    for collection in ("materials", "analyses", "requirements"):
                        previous = {item["id"] for item in before.get(collection, [])}
                        created.update(
                            item["id"]
                            for item in after.get(collection, [])
                            if item["id"] not in previous
                        )
                if model is rows.CodeRunRow and key == "payload":
                    originals = {item["name"] for item in before.get("artifacts", [])}
                    created_artifacts.update(
                        (identity, item["name"])
                        for item in after.get("artifacts", [])
                        if item["name"] not in originals
                    )
                setattr(target, key, _restore(before, after, getattr(target, key), key))
        session.delete(row)
    return created, created_artifacts
