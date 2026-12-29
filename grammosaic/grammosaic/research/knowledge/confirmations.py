"""One study turn can offer exact, immutable choices. Only a browser action applies one."""

from grammosaic.errors import InvalidInputError, NotFoundError, StaleVersionError
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.knowledge.models import (
    ConfirmationItem,
    CopyReading,
    KnowledgeConfirmation,
    Retain,
    ReviewReadings,
)
from grammosaic.research.operation_receipts import request_digest
from grammosaic.storage.workspace import TaskRow


def _item(row, scope):
    return ConfirmationItem(
        edition_id=row.id, title=row.title, revision=row.revision, scope=scope,
    )


def _location(source):
    address = source["address"]
    rows = address.get("rows")
    if address.get("type") == "upload" and rows:
        # Use the host's actual selection even if the citation mentions a different cell.
        where = f"第 {rows[0] + 1} 条数据" if len(rows) == 1 else f"所选 {len(rows)} 条数据"
        field = address.get("field")
        return f"{source['label']}，{where}" + (f"，{field} 列" if field else "")
    return source.get("citation") or source["label"]


def _transfer(row, choice=None):
    """Describe the actual files selected by assets.selected_files or a full copy."""
    data = row.payload
    include = choice.include if choice else data["retention"]
    if include == "locations":
        if not data["sources"]:
            raise InvalidInputError("这条笔记没有可单独保留的出处。")
        return _item(row, ["仅保留出处"])
    scope = ["保留笔记和出处"]
    if include == "excerpts":
        excerpts = [s for s in data["sources"] if "excerpt" in s]
        if not excerpts:
            raise InvalidInputError("这版笔记没有可另存的原文选段。")
        if len(excerpts) == 1:
            scope.append(f"附 1 处原文或单元格内容（{_location(excerpts[0])}）")
        else:
            scope.append(f"附全部 {len(excerpts)} 处原文或单元格内容")
    table = data.get("table")
    if table:
        scope.append(
            f"完整编码表（{table['rows']} 行）"
            + ("及来源行对应表" if table.get("linked_inputs") else "")
        )
    recipe = (table or {}).get("recipe") or {}
    scripts = choice.scripts if choice else recipe.get("scripts_available")
    parameters = choice.parameters if choice else recipe.get("parameters_available")
    if scripts:
        if not recipe.get("scripts_available"):
            raise InvalidInputError("这版没有可留存的脚本。")
        scope.append("脚本 " + "、".join(recipe["scripts"]))
    if parameters:
        if not recipe.get("parameters_available"):
            raise InvalidInputError("这版没有可留存的内联输入。")
        scope.append("运行参数和内联数据")
    files = recipe.get("inputs", [])
    names = choice.input_files if choice else [f["name"] for f in files if f["available"]]
    if names:
        if not set(names) <= {f["name"] for f in files}:
            raise InvalidInputError("只能保留该脚本实际使用的指定文件。")
        if not set(names) <= {f["name"] for f in files if f["available"]}:
            raise InvalidInputError("这版没有保存所选输入文件，请核对可用的文件。")
        scope.append("输入文件 " + "、".join(names))
    return _item(row, scope)


def retain_items(session, study, command, task):
    from grammosaic.research.knowledge.access import record_use
    from grammosaic.research.knowledge.personal import revision_base
    from grammosaic.research.knowledge.store import local

    rows = [(local(session, study, entry.id), entry) for entry in command.entries]
    if not any(
        c.include == "excerpts" or (c.include != "locations" and row.payload.get("table"))
        or c.scripts or c.parameters or c.input_files
        for row, c in rows
    ):
        return []
    items = []
    for row, entry in rows:
        item = _transfer(row, entry)
        if entry.revises:
            kind = "annotation" if entry.include == "locations" else row.kind
            prev = revision_base(session, task.payload["owner"], entry.revises, kind)
            record_use(session, study, [prev.id], task.id, task.generation)
            target = f"修订个人笔记《{prev.title}》第 {prev.revision} 版，保留原版"
        else:
            target = "另存为独立的个人笔记"
        item.scope[0] = f"{target}。{item.scope[0]}"
        items.append(item)
    return items


def supersede_retention(task, command):
    """An applied scope replaces an earlier offer for that edition and destination."""
    pending = task.payload.get("knowledge_pending") or {}
    if pending.get("generation") != task.generation:
        return
    applied = {(entry.id, entry.revises) for entry in command.entries}
    entries = {}
    for key, offer in pending["entries"].items():
        if offer["choice"]["action"] == "retain" and any(
            (entry["id"], entry.get("revises")) in applied for entry in offer["body"]["entries"]
        ):
            # A grouped decision is indivisible. Never silently amend the other items.
            continue
        entries[key] = offer
    task.payload = {**task.payload, "knowledge_pending": {**pending, "entries": entries}}


def copy_items(row):
    if row.payload.get("table") or row.payload.get("retention") == "excerpts":
        return [_transfer(row)]
    return []


def review_item(row, entry):
    prefix = "撤销" if entry.undo else ""
    scope = []
    if entry.accept_rule:
        scope.append(prefix + "认可这版判据")
    for i in sorted(set(entry.source_indices)):
        src = row.payload["sources"][i]
        scope.append(f"{prefix}本人已核读第 {i+1} 处依据（{_location(src)}）")
    if entry.row_indices:
        ranges = []
        for i in sorted(set(entry.row_indices)):
            if ranges and ranges[-1][1] == i:
                ranges[-1][1] += 1
            else:
                ranges.append([i+1, i+1])
        rows = "、".join(f"{a}–{b}" if a != b else str(a) for a, b in ranges)
        scope.append(f"{prefix}本人已核读编码表第 {rows} 行（不计表头）")
    return _item(row, scope)


def propose(session, task, action, command, items):
    """Keep the proposed command outside the transcript, bound to this task attempt."""
    body = command.model_dump(mode="json", exclude={"instruction", "operation_id"})
    key = request_digest(action, task.id, task.generation, body)
    choice = KnowledgeConfirmation(id=key, action=action, items=items, confirmed=False)
    pending = task.payload.get("knowledge_pending") or {}
    if pending.get("generation") != task.generation:
        pending = {"generation": task.generation, "entries": {}}
    entries = {**pending["entries"], key: {"choice": choice.model_dump(), "body": body}}
    task.payload = {**task.payload, "knowledge_pending": {**pending, "entries": entries}}
    session.commit()
    return choice


def present(task, data):
    """Only the host can attach proposals, including after resuming the same attempt."""
    pending = task.payload.get("knowledge_pending") or {}
    visible = {k: v for k, v in data.items() if k != "knowledge_confirmations"}
    if pending.get("generation") == task.generation and pending.get("entries"):
        visible["knowledge_confirmations"] = [s["choice"] for s in pending["entries"].values()]
    return visible


def _active(session, study, request):
    task = session.get(TaskRow, request.task_id)
    if task is None or task.research_id != study or task.payload.get("withdrawn"):
        raise NotFoundError("找不到这条答复。")
    if task.generation != request.generation or task.status not in {
        "succeeded",
        "waiting_for_input",
    }:
        raise StaleVersionError("这轮请求已改变，请查看当前答复。")
    for choice in (task.payload.get("result") or {}).get("knowledge_confirmations", ()):
        if request.id == choice["id"]:
            return task, choice
    raise NotFoundError("此项操作不在这条答复中。")


def accept(session, study, request, command):
    """Publish a click in the very same transaction as its effect. Never call the model."""
    if request is None:
        return
    task, choice = _active(session, study, request)
    if choice["confirmed"]:
        return
    pending = task.payload["knowledge_pending"]
    stored = pending["entries"][request.id]
    body = command.model_dump(mode="json", exclude={"instruction", "operation_id"})
    if (
        pending["generation"] != task.generation
        or stored["body"] != body
        or stored["choice"] != choice
    ):
        raise StaleVersionError("操作范围已改变。")
    result = task.payload["result"]
    items = [{**x, "confirmed": True} if x["id"] == request.id else x
             for x in result["knowledge_confirmations"]]
    rest = {k: v for k, v in pending["entries"].items() if k != request.id}
    task.payload = {
        **task.payload, "result": {**result, "knowledge_confirmations": items},
        "knowledge_pending": {**pending, "entries": rest}, "updated_at": utc_now_iso(),
    }
    task.version += 1


def confirm(service, owner, study, request):
    from grammosaic.research.knowledge import personal, review

    with service.database.session() as session:
        service.require_owner(session, owner, study)
        task, choice = _active(session, study, request)
        if choice["confirmed"]:
            return {"confirmed": True}
        body = task.payload["knowledge_pending"]["entries"][request.id]["body"]
    model, apply = {
        "retain": (Retain, personal.retain),
        "copy": (CopyReading, personal.copy_to_study),
        "review": (ReviewReadings, review.record),
    }[choice["action"]]
    apply(service, owner, study, model(**body, operation_id=request.id), confirmation=request)
    return {"confirmed": True}
