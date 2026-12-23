"""Reproducible read-only bindings to revocable personal editions.

Store the exact address and digest, not the result of a previous private read.
A normal saved study edition needs none of the machinery in this module.
"""

from __future__ import annotations

import json
from contextlib import ExitStack, contextmanager
from tempfile import TemporaryFile

from sqlalchemy import select

from grammosaic.app.storage import PersonalKnowledgeRow
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research.knowledge import assets
from grammosaic.research.knowledge.models import TablePage


def fingerprint(value):
    return assets.digest(
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
    )


def binding(receipt, location, value):
    """Keep positional selectors for a selected page, never the lookup terms or records."""
    from grammosaic.research.knowledge.access import transient

    if not transient(receipt, {}):
        return None
    body = receipt.get("data", {}).get("value", {})
    tool = receipt["tool"]
    if tool == "knowledge.find" and all(
        item.get("collection") == "study" for item in body.get("items", [])
    ):
        return None
    if tool == "knowledge.recipe" and body.get("mode") == "study":
        return None
    if tool not in {"knowledge.rows", "knowledge.read"} or body.get("collection") != "personal":
        raise InvalidInputError(
            "不能将临时查阅结果写入永久参数。请用 knowledge.read 选择具体版本或使用表的 "
            "complete_file。"
        )
    path = location.partition("#")[2]
    if path != "/data/value" and not path.startswith("/data/value/"):
        raise InvalidInputError("请用 #/data/value 或其中的具体位置引用笔记内容。")
    result = dict(
        edition_id=body["id"], pointer=path.removeprefix("/data/value"), sha256=fingerprint(value)
    )
    if tool == "knowledge.rows":
        result["page"] = dict(
            rows=[item["index"] for item in body["records"]],
            fields=body["columns"],
            total=body["total"],
            next_offset=body["next_offset"],
        )
    elif "statement" not in body:
        raise InvalidInputError("请从公共来源直接取值，或引用该版笔记。")
    return result


def references(run):
    return {r["name"]: r["borrowed"] for r in run.source_refs if r.get("borrowed")}


def identities(run):
    return {
        f.provenance["edition_id"] for f in run.resolved_files if f.provenance.get("borrowed")
    } | {ref["edition_id"] for ref in references(run).values()}


def check(session, owner, ids):
    if ids and ids != set(
        session.scalars(
            select(PersonalKnowledgeRow.id).where(
                PersonalKnowledgeRow.owner_id == owner, PersonalKnowledgeRow.id.in_(ids)
            )
        )
    ):
        raise ConflictError("本次计算需要的个人笔记已不可用，请重新选择输入。")


def register(service, owner, run, task):
    """Inherited file handles are subject to the same withdrawal as a direct read."""
    ids = identities(run)
    if not ids:
        return
    from grammosaic.research.knowledge.access import track

    with service.database.session() as session:
        check(session, owner, ids)
        if task:
            track(session, run.research_id, ids, task)


def _value(service, owner, study, ref):
    from grammosaic.research.code_results import at_pointer
    from grammosaic.research.knowledge import store, tables

    key = ref["edition_id"]
    if page := ref.get("page"):
        indexes = page["rows"]
        selection = TablePage(
            id=key, rows=indexes or None, fields=page["fields"], limit=max(1, len(indexes))
        )
        body = tables.page(service, owner, study, selection)
        if not indexes:
            body["records"] = []
        body.update(total=page["total"], next_offset=page["next_offset"])
    else:
        item = store.read(service, owner, study, key, include_personal=True)
        body = item.model_dump(mode="json", exclude_none=True)
    value = at_pointer(body, ref["pointer"])
    if fingerprint(value) != ref["sha256"]:
        raise ConflictError("借用的内容与计算所指版本不符。")
    return value


def payloads(service, owner, run):
    """Private content exists only for the current invocation. No persistent temp paths."""
    from grammosaic.research.knowledge.personal import edition

    data = {}
    try:
        files = [f for f in run.resolved_files if f.provenance.get("borrowed")]
        if files:
            with service.database.session() as session:
                service.require_owner(session, owner, run.research_id)
                for f in files:
                    row = edition(session, owner, f.provenance["edition_id"])
                    data[f.path] = assets.read_bytes(session, row, "table.csv", f.sha256)
        if refs := references(run):
            inputs = dict(run.inputs)
            for name, ref in refs.items():
                inputs[name] = _value(service, owner, run.research_id, ref)
            data["/work/input.json"] = json.dumps(
                inputs, ensure_ascii=False, allow_nan=False
            ).encode()
    except NotFoundError as exc:
        raise ConflictError("本次计算所用的个人笔记已撤回。") from exc
    return data


@contextmanager
def overlays(args, data):
    """Install anonymous descriptors as read-only mounts before running user code."""
    if not data:
        yield args, ()
        return
    extra, handles = [], []
    with ExitStack() as stack:
        for target, content in data.items():
            stream = stack.enter_context(TemporaryFile(dir="/dev/shm"))
            stream.write(content)
            stream.seek(0)
            handles.append(stream.fileno())
            extra.extend(("--ro-bind-data", str(stream.fileno()), target))
        split = args.index("--chdir")
        yield [*args[:split], *extra, *args[split:]], tuple(handles)
