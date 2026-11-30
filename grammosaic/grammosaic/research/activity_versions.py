"""Read the activity fields authored along one conversation from durable save receipts."""

from sqlalchemy import select

from grammosaic.app import storage as s

FIELDS = ("title", "question", "parent_id", "relations")


def for_discussion(session, record, activities, scope):
    from grammosaic.research.activities import Activity

    current = {item.id: item for item in activities if item.id not in scope.hidden_ids}
    if not current:
        return []
    receipt = s.ReceiptRecord
    snapshot = receipt.result["activity"]
    revisions = session.execute(
        select(receipt.operation_id, receipt.result)
        .where(receipt.owner_id == record.owner_id,
               receipt.result["research_id"].as_string() == record.id,
               snapshot["id"].as_string().in_(current))
        .order_by(snapshot["updated_at"].as_string(), receipt.operation_id)
    ).all()
    # Old receipts have the complete saved card but do not name the editor. An
    # original tool invocation can recover the editor for those historical writes.
    legacy_ops = [op for op, r in revisions if "activity_edit" not in r and
                  "current_turn" in r and r["activity"]["created_at"] != r["activity"]["updated_at"]]
    editors = {}
    if legacy_ops:
        artifact = s.ArtifactRow
        operation = artifact.payload["input"]["operation_id"].as_string()
        for op, task in session.execute(
            select(operation, artifact.task_id).join(s.TaskRow)
            .where(s.TaskRow.research_id == record.id, operation.in_(legacy_ops),
                   artifact.payload["tool"].as_string() == "workspace.activity.update")
            .order_by(s.TaskRow.payload["created_at"].as_string(), s.TaskRow.id)
        ):
            editors.setdefault(op, task)

    projected, previous = {}, {}
    for op, result in revisions:
        saved = result["activity"]
        identity = saved["id"]
        prior = previous.get(identity, {})
        previous[identity] = saved
        if not prior:
            # Existing stores without a full journal retain their oldest known state.
            projected[identity] = dict(saved)
            continue
        edit = result.get("activity_edit")
        if edit is None:
            editor = editors.get(op)
            if editor is None and "current_turn" in result:
                continue
            fields = [key for key in FIELDS if prior.get(key) != saved.get(key)]
        else:
            editor, fields = edit["task_id"], edit["fields"]
        if scope.includes_write(editor, saved["updated_at"]):
            for key in fields:
                projected[identity][key] = saved[key]
            projected[identity]["updated_at"] = saved["updated_at"]

    result = []
    for identity, latest in current.items():
        item = Activity.model_validate(projected[identity]) if identity in projected else latest
        result.append(item.model_copy(update={
            "reviewed_change": None, "source_task_id": None,
            "parent_id": None if item.parent_id in scope.hidden_ids else item.parent_id,
            "relations": [r for r in item.relations if r.target_id not in scope.hidden_ids
                          and r.record_id not in scope.hidden_ids],
        }))
    return result
