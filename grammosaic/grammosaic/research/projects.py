"""Research-owned, immutable directory revisions over private, verified file bytes."""

import hashlib
import shutil
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator
from sqlalchemy import func, select, text

from grammosaic.errors import InvalidInputError, NotFoundError, StaleVersionError
from grammosaic.platform.contracts import Model
from grammosaic.platform.time import utc_now_iso
from grammosaic.research import archives
from grammosaic.research.objects import Operation
from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
from grammosaic.research.private_files import (
    original_path,
    private_directory,
    store_original,
    verified_bytes,
    writing,
)
from grammosaic.storage.workspace import ProjectRevisionRow, ReceiptRecord

EDIT_LIMIT = 1024 * 1024


class ProjectSummary(Model):
    """Archive identity never changes. Revision identifies the working directory."""

    id: str
    filename: str
    archive_id: str | None
    sha256: str | None
    size: int | None
    revision: str
    generation: int
    file_count: int
    created_at: str


class ProjectMember(Model):
    path: str
    kind: Literal["file", "directory"]
    size: int
    sha256: str | None
    file_id: str | None
    notice: str | None


class ProjectVersion(Model):
    revision: str
    generation: int
    created_at: str
    action: Literal["import", "rename", "edit", "restore", "copy"]


class ProjectTree(Model):
    project: ProjectSummary
    members: list[ProjectMember]
    versions: list[ProjectVersion]


class ProjectContent(Model):
    project: ProjectSummary
    member: ProjectMember
    text: str | None
    offset: int
    next_offset: int | None


class ProjectChange(Operation):
    base_revision: str = Field(min_length=1)
    action: Literal["rename", "edit", "restore"]
    path: str | None = Field(default=None, min_length=1)
    new_path: str | None = Field(default=None, min_length=1)
    text: str | None = Field(default=None, max_length=EDIT_LIMIT)
    restore_revision: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def one_change(self):
        expected = {
            "rename": {"path", "new_path"},
            "edit": {"path", "text"},
            "restore": {"restore_revision"},
        }
        supplied = {
            key
            for key in ("path", "new_path", "text", "restore_revision")
            if getattr(self, key) is not None
        }
        if supplied != expected[self.action]:
            raise ValueError("请只提供本次操作需要的文件路径、内容或版本。")
        return self


class ProjectCopy(Operation):
    source_research_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    path: str = Field(min_length=1)


def import_member(root, entry, material, targets):
    """A material and its project path share one original, never a mutable filename."""
    folder = entry.data is None
    blob = digest = None
    if material:
        blob, digest = material["id"], material["sha256"]
    elif not folder:
        blob = uuid4().hex
        digest = hashlib.sha256(entry.data).hexdigest()
        store_original(root, blob, entry.data, targets)
    return {
        "kind": "directory" if folder else "file",
        "blob_id": blob,
        "size": 0 if folder else len(entry.data),
        "sha256": digest,
        "file_id": material["id"] if material else None,
        "notice": entry.reason,
    }


def initial(
    research_id,
    project_id,
    filename,
    members,
    *,
    archive_id=None,
    sha256=None,
    size=None,
    source=None,
):
    project = ProjectSummary(
        id=project_id,
        filename=filename,
        archive_id=archive_id,
        sha256=sha256,
        size=size,
        revision=uuid4().hex,
        generation=1,
        created_at=utc_now_iso(),
        file_count=sum(item["kind"] == "file" for item in members.values()),
    )
    row = ProjectRevisionRow(
        id=project.revision,
        research_id=research_id,
        project_id=project.id,
        generation=1,
        created_at=project.created_at,
        action="copy" if source else "import",
        payload={"members": members, **({"source": source} if source else {})},
    )
    return project.model_dump(mode="json"), row


def register(session, record, project, revision):
    record.payload = {**record.payload, "projects": [*record.payload.get("projects", []), project]}
    session.add(revision)


def _head(record, project_id):
    for project in record.payload.get("projects", []):
        if project["id"] == project_id:
            return project
    raise NotFoundError


def _versions(research_id, project_id):
    return select(ProjectRevisionRow).filter_by(research_id=research_id, project_id=project_id)


def _load(session, record, project_id, revision):
    head = _head(record, project_id)
    version = head["revision"] if revision is None else revision
    row = session.scalar(_versions(record.id, project_id).filter_by(id=version))
    if row is None:
        raise NotFoundError
    members = row.payload["members"]
    value = ProjectSummary.model_validate(
        {
            **head,
            "revision": row.id,
            "generation": row.generation,
            "file_count": sum(item["kind"] == "file" for item in members.values()),
        }
    )
    return value, members


def summary(service, owner, research_id, project_id, revision):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        return _load(session, record, project_id, revision)[0]


def _public(path, item):
    return ProjectMember(path=path, **{k: v for k, v in item.items() if k != "blob_id"})


def tree(service, owner, research_id, project_id, revision=None):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        project, members = _load(session, record, project_id, revision)
        row = ProjectRevisionRow
        versions = session.execute(
            _versions(research_id, project_id)
            .with_only_columns(row.id.label("revision"), row.generation, row.created_at, row.action)
            .order_by(row.generation.desc())
        ).mappings()
        return ProjectTree(
            project=project,
            members=[_public(path, item) for path, item in members.items()],
            versions=[ProjectVersion.model_validate(v) for v in versions],
        )


def _file(members, path):
    item = members.get(path)
    if not item:
        raise NotFoundError
    if item["kind"] != "file":
        raise InvalidInputError("请选择项目中的一个文件。")
    return item


def _bytes(service, research_id, item):
    path = original_path(service.config.runtime_root, research_id, item["blob_id"])
    return verified_bytes(path, item)


def read_member(service, owner, research_id, project_id, revision, path):
    """Resolve one exact version and path. Neither a basename nor a blob ID grants access."""
    if not revision:
        raise InvalidInputError("请选择项目版本。")
    path = archives.project_path(path)
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        project, members = _load(session, record, project_id, revision)
        item = _file(members, path)
    return project, _public(path, item), _bytes(service, research_id, item)


def _decode(data):
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def textual_member(data, path):
    """Do not turn a ZIP path or a rename into permission to read raw images or PDFs."""
    from grammosaic.research.code_images import classify_upload

    value = _decode(data)
    if value is None:
        return None
    try:
        if classify_upload(data, path):
            return None
    except InvalidInputError:
        return None
    return value


def content(
    service,
    owner,
    research_id,
    project_id,
    revision,
    path,
    offset=0,
    limit=4000,
    *,
    assistant=False,
):
    if offset < 0 or not 1 <= limit <= 20000:
        raise InvalidInputError("文件读取范围无效。")
    project, member, data = read_member(service, owner, research_id, project_id, revision, path)
    value = textual_member(data, member.path) if assistant else _decode(data)
    end = offset + limit
    return ProjectContent(
        project=project,
        member=member,
        text=None if value is None else value[offset:end],
        offset=offset,
        next_offset=end if value is not None and end < len(value) else None,
    )


def _rename(members, old, new):
    old, new = archives.project_path(old), archives.project_path(new)
    if old not in members:
        raise NotFoundError
    if new in members or new.startswith(old + "/"):
        raise InvalidInputError("目标路径已存在或位于原目录内。")
    result = {}
    for path, item in members.items():
        if path == old or path.startswith(old + "/"):
            path = new + path[len(old) :]
        if path in result:
            raise InvalidInputError("目标路径已存在。")
        result[path] = item
    archives.validate_project_paths({k: v["kind"] == "directory" for k, v in result.items()})
    return result


def _edit(service, research_id, members, body, root, targets):
    path = archives.project_path(body.path)
    item = _file(members, path)
    data = body.text.encode("utf-8")
    if item["size"] > EDIT_LIMIT or len(data) > EDIT_LIMIT:
        raise InvalidInputError("在线编辑仅支持不超过 1 MiB 的 UTF-8 文本文件。")
    previous = _bytes(service, research_id, item)
    if data == previous:
        raise InvalidInputError("文件内容没有变化。")
    if _decode(previous) is None or b"\0" in data:
        raise InvalidInputError("在线编辑仅支持 UTF-8 文本文件。")
    total = sum(v["size"] for v in members.values()) - item["size"] + len(data)
    if total > archives.MAX_EXPANDED:
        raise InvalidInputError("编辑后项目总量不能超过 200 MiB。")
    entry = archives.ArchiveEntry(path, data, "工作副本已修改，原件保持不变")
    return {**members, path: import_member(root, entry, None, targets)}


def _require_base(record, project_id, revision):
    head = _head(record, project_id)
    if head["revision"] != revision:
        raise StaleVersionError("项目已有更新。请查看最新版本后再保存，本次没有覆盖任何文件。")
    return head


def _prepare_change(service, owner, research_id, project_id, body, root, targets):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        # Resolve the observed revision, never a moving head. An identical request
        # may have committed since our receipt lookup. The writer orders the
        # receipt check before rejecting a stale base in its transaction.
        base, members = _load(session, record, project_id, body.base_revision)
        revision = body.restore_revision or body.base_revision
        if body.restore_revision:
            _, members = _load(session, record, project_id, body.restore_revision)
    if body.action == "rename":
        members = _rename(members, body.path, body.new_path)
    elif body.action == "edit":
        members = _edit(service, research_id, members, body, root, targets)
    else:
        if revision == body.base_revision:
            raise InvalidInputError("项目已经是这一版。")
        for item in members.values():
            if item["kind"] == "file":
                _bytes(service, research_id, item)
    return _revision(research_id, base, members, body.action, body.restore_revision)


def _revision(research_id, base, members, action, restore_revision=None):
    value = {
        **base.model_dump(mode="json"),
        "revision": uuid4().hex,
        "generation": base.generation + 1,
        "file_count": sum(item["kind"] == "file" for item in members.values()),
    }
    row = ProjectRevisionRow(
        id=value["revision"],
        research_id=research_id,
        project_id=base.id,
        generation=value["generation"],
        action=action,
        created_at=utc_now_iso(),
        payload={
            "members": members,
            "base_revision": base.revision,
            **({"restore_revision": restore_revision} if restore_revision else {}),
        },
    )
    return value, row


def _prepare_copy(service, owner, research_id, body, root, targets):
    _, member, data = read_member(
        service, owner, body.source_research_id, body.project_id, body.revision, body.path
    )
    name = member.path.rsplit("/", 1)[-1]
    entry = archives.ArchiveEntry(name, data, "仅转入所选版本的这个文件")
    # No source blob ID, material key, sibling paths, or original ZIP in the destination.
    return initial(
        research_id,
        uuid4().hex,
        name,
        {name: import_member(root, entry, None, targets)},
        source={
            "research_id": body.source_research_id,
            "project_id": body.project_id,
            "revision": body.revision,
            "path": member.path,
            "sha256": member.sha256,
        },
    )


def _write(service, owner, research_id, project_id, body, *, task_context=None):
    """Stage immutable bytes outside the write transaction. Check the head again at commit."""
    copying = isinstance(body, ProjectCopy)
    action = "copy_project_file" if copying else "change_project"
    if task_context is not None:
        action = "assistant_edit_project"
    digest = request_digest(
        action,
        research_id,
        project_id,
        body.model_dump(mode="json"),
    )
    with service.database.session() as session:
        if task_context is not None:
            _check_edit(service, session, research_id, task_context)
        previous = read_receipt(session, owner, body.operation_id, digest)
        if previous is not None:
            return previous
    root = private_directory(service.config.runtime_root, "uploads", research_id)
    targets = []
    committed = False
    try:
        if task_context is not None:
            value, row = body.prepare(service, owner, research_id, root, targets)
        elif copying:
            value, row = _prepare_copy(service, owner, research_id, body, root, targets)
        else:
            value, row = _prepare_change(
                service, owner, research_id, project_id, body, root, targets
            )
        with service.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            record = service.owned(session, owner, research_id)
            if task_context is not None:
                _check_edit(service, session, research_id, task_context)
            previous = read_receipt(session, owner, body.operation_id, digest)
            if previous is not None:
                return previous
            if copying:
                source = service.owned(session, owner, body.source_research_id)
                _head(source, body.project_id)
                register(session, record, value, row)
            else:
                _require_base(record, project_id, row.payload["base_revision"])
                # Withdrawing a turn can move the head back. Existing, pinned
                # revisions keep their numbers even when no longer current.
                last = session.scalar(
                    _versions(research_id, project_id).with_only_columns(
                        func.max(ProjectRevisionRow.generation)
                    )
                )
                value["generation"] = row.generation = last + 1
                record.payload = {
                    **record.payload,
                    "projects": [
                        value if p["id"] == project_id else p for p in record.payload["projects"]
                    ],
                }
                session.add(row)
            record.version += 1
            record.updated_at = utc_now_iso()
            session.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=body.operation_id,
                    request_hash=digest,
                    result=scoped_result(research_id, value),
                )
            )
            session.commit()
            committed = True
            return value
    finally:
        if not committed:
            for target in targets:
                shutil.rmtree(target, ignore_errors=True)


def _check_edit(service, session, research_id, task_context):
    from grammosaic.research.mandates import check_operation

    task = service.check_task(session, research_id, task_context)
    check_operation(session, task, {"edit"})


def change(service, owner, research_id, project_id, body: ProjectChange):
    with writing(service, research_id, "uploads", owner=owner):
        return _write(service, owner, research_id, project_id, body)


def copy_file(service, owner, research_id, body: ProjectCopy):
    with writing(service, research_id, "uploads", owner=owner):
        return _write(service, owner, research_id, None, body)
