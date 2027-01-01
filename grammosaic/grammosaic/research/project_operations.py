"""Assistant operations on pinned, owned directory revisions."""

from itertools import islice
from typing import Literal

from pydantic import Field, model_validator

from grammosaic.errors import InvalidAuthorizationError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import archives, projects
from grammosaic.research.objects import Operation
from grammosaic.research.private_files import writing


class ProjectInspect(Model):
    """Read files, compare revisions or inspect the software available to a pinned project."""

    project_id: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    action: Literal["search", "diff", "software", "components"]
    path: str | None = Field(default=None, min_length=1, max_length=1024)
    query: str | None = Field(default=None, min_length=1, max_length=500)
    scope: Literal["both", "path", "text"] = "both"
    base_revision: str | None = Field(default=None, min_length=1)
    offset: int = Field(default=0, ge=0, le=archives.MAX_EXPANDED + archives.MAX_ENTRIES)
    limit: int = Field(default=10, ge=1, le=20)

    @model_validator(mode="after")
    def selection(self):
        if self.action == "search":
            if not self.query or self.base_revision:
                raise ValueError("Search needs query and a single revision.")
        elif self.action in {"software", "components"}:
            if self.base_revision or self.scope != "both" or (
                self.action == "components" and self.path
            ):
                raise ValueError("Inspect one environment or search the component catalog.")
        elif not self.base_revision or self.query or self.scope != "both":
            raise ValueError("Diff needs base_revision and revision, without search filters.")
        return self


class ProjectEdit(Model):
    """Make one change to a working copy. Replace exactly one literal old_text."""

    project_id: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    action: Literal["replace", "create", "rename"]
    path: str = Field(min_length=1, max_length=1024)
    old_text: str | None = Field(default=None, min_length=1, max_length=projects.EDIT_LIMIT)
    new_text: str | None = Field(default=None, max_length=projects.EDIT_LIMIT)
    new_path: str | None = Field(default=None, min_length=1, max_length=1024)

    @model_validator(mode="after")
    def one_edit(self):
        required = {
            "replace": {"old_text", "new_text"},
            "create": {"new_text"},
            "rename": {"new_path"},
        }
        fields = {k for k in ("old_text", "new_text", "new_path") if getattr(self, k) is not None}
        if fields != required[self.action]:
            raise ValueError(f"Supply only {sorted(required[self.action])} for {self.action}.")
        return self


def _excerpt(value, at, length):
    start = max(0, at - 80)
    end = min(len(value), at + length + 80)
    return {
        "offset": start,
        "end": end,
        "text": value[start:end],
        "line": value.count("\n", 0, at) + 1,
    }


def _search(service, research_id, args, members, paths):
    skip = args.offset
    for path in paths:
        item = members[path]
        if args.scope != "text" and args.query in path:
            if skip:
                skip -= 1
            else:
                yield {"kind": "path", "path": path, "member_kind": item["kind"]}
        if args.scope == "path" or item["kind"] != "file":
            continue
        value = projects.textual_member(projects._bytes(service, research_id, item), path)
        if not value:
            continue
        if skip and (count := value.count(args.query)) <= skip:
            skip -= count
            continue
        at = 0
        while (at := value.find(args.query, at)) != -1:
            if skip:
                skip -= 1
            else:
                yield {
                    "kind": "text",
                    "path": path,
                    "sha256": item["sha256"],
                    "match_offset": at,
                    **_excerpt(value, at, len(args.query)),
                }
            at += len(args.query)


def _diff(service, research_id, before, after, paths, skip):
    for path in paths:
        if before.get(path) == after.get(path):
            continue
        if skip:
            skip -= 1
            continue
        row = {
            "kind": "diff",
            "path": path,
            "change": (
                "added" if path not in before else "removed" if path not in after else "modified"
            ),
        }
        texts = {}
        for side, members in (("before", before), ("after", after)):
            item = members.get(path)
            row[side] = None
            if item is None:
                continue
            row[side] = {k: item[k] for k in ("kind", "size", "sha256")}
            if item["kind"] != "file" or item["size"] > projects.EDIT_LIMIT:
                continue
            value = projects.textual_member(projects._bytes(service, research_id, item), path)
            if value is not None:
                texts[side] = value
        old, new = texts.get("before", ""), texts.get("after", "")
        # Bound the comparison even for highly repetitive inputs. Each side
        # points into the exact file, including changes on a single long line.
        at = next(
            (i for i, (a, b) in enumerate(zip(old, new, strict=False)) if a != b),
            min(len(old), len(new)),
        )
        suffix = 0
        while suffix < min(len(old), len(new)) - at and old[-1 - suffix] == new[-1 - suffix]:
            suffix += 1
        for side, value in texts.items():
            end = len(value) - suffix
            excerpt = _excerpt(value, at, min(end - at, 160))
            row[side].update(
                excerpt, change_offset=at, change_end=end, truncated=excerpt["end"] < end
            )
        yield row


def inspect(service, owner, research_id, args: ProjectInspect) -> dict:
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        _, members = projects._load(session, record, args.project_id, args.revision)
        before = {}
        if args.base_revision:
            _, before = projects._load(session, record, args.project_id, args.base_revision)
    paths = sorted(members.keys() | before.keys())
    if args.path:
        selected = archives.project_path(args.path)
        if selected not in paths:
            raise NotFoundError
        paths = [p for p in paths if p == selected or p.startswith(selected + "/")]
    if args.action == "software":
        from grammosaic.research import project_software

        return project_software.inspect(
            service, research_id, {k: members[k] for k in paths}, args
        )
    if args.action == "components":
        from grammosaic.research.software_components import components

        return {
            **args.model_dump(),
            **components(args.query or "", offset=args.offset, limit=args.limit),
        }
    if args.action == "diff":
        matches = _diff(service, research_id, before, members, paths, args.offset)
    else:
        matches = _search(service, research_id, args, members, paths)
    page = list(islice(matches, args.limit + 1))
    return {
        **args.model_dump(),
        "results": page[: args.limit],
        "next_offset": args.offset + args.limit if len(page) > args.limit else None,
    }


def _parents(members, path, root, targets):
    missing = []
    parent = path.rpartition("/")[0]
    while parent and parent not in members:
        missing.append(parent)
        parent = parent.rpartition("/")[0]
    for parent in reversed(missing):
        entry = archives.ArchiveEntry(parent, None)
        members[parent] = projects.import_member(root, entry, None, targets)


def _replacement(service, research_id, item, path, args):
    if item["size"] > projects.EDIT_LIMIT:
        raise InvalidInputError("在线编辑仅支持不超过 1 MiB 的文本文件。")
    old = projects.textual_member(projects._bytes(service, research_id, item), path)
    if old is None:
        raise InvalidInputError("请选择可读取的 UTF-8 文本文件。")
    at = old.find(args.old_text)
    if at < 0 or old.find(args.old_text, at + 1) >= 0:
        raise InvalidInputError("请提供在这个文件中只出现一次的原文，包括必要的上下文。")
    if args.old_text == args.new_text:
        raise InvalidInputError("文件内容没有变化。")
    return old[:at] + args.new_text + old[at + len(args.old_text) :]


class ProjectWrite(ProjectEdit, Operation):
    """The host supplies operation_id for idempotent retries."""

    def prepare(self, service, owner, research_id, root, targets):
        with service.database.session() as session:
            record = service.owned(session, owner, research_id)
            base, members = projects._load(session, record, self.project_id, self.revision)
        members = members.copy()
        path = archives.project_path(self.path)
        if self.action == "rename":
            new_path = archives.project_path(self.new_path)
            if path not in members:
                raise NotFoundError
            if members[path]["kind"] == "file":
                data = projects._bytes(service, research_id, members[path])
                if any(projects.textual_member(data, p) is None for p in (path, new_path)):
                    raise InvalidInputError("请选择可读取的文本文件和文本路径。")
            _parents(members, new_path, root, targets)
            members = projects._rename(members, path, new_path)
            return projects._revision(research_id, base, members, "rename")
        previous_size = 0
        if self.action == "create":
            if path in members:
                raise InvalidInputError("目标路径已存在。")
            _parents(members, path, root, targets)
            archives.validate_project_paths(
                {
                    **{k: v["kind"] == "directory" for k, v in members.items()},
                    path: False,
                }
            )
            value = self.new_text
        else:
            item = projects._file(members, path)
            previous_size = item["size"]
            value = _replacement(service, research_id, item, path, self)
        data = value.encode("utf-8")
        if len(data) > projects.EDIT_LIMIT or projects.textual_member(data, path) is None:
            raise InvalidInputError("项目写入仅支持不超过 1 MiB 的 UTF-8 纯文本文件。")
        if (
            sum(v["size"] for v in members.values()) - previous_size + len(data)
            > archives.MAX_EXPANDED
        ):
            raise InvalidInputError("编辑后项目总量不能超过 200 MiB。")
        entry = archives.ArchiveEntry(path, data, "助手已写入工作副本，原件保持不变")
        members[path] = projects.import_member(root, entry, None, targets)
        return projects._revision(research_id, base, members, "edit")


def edit(service, owner, research_id, args: ProjectWrite, *, task_context) -> dict:
    if task_context is None:
        raise InvalidAuthorizationError("项目修改需要当前助手任务授权。")
    with writing(service, research_id, "uploads", owner=owner):
        result = projects._write(
            service, owner, research_id, args.project_id, args, task_context=task_context
        )
    return {
        "project_id": result["id"],
        "revision": result["revision"],
        "generation": result["generation"],
        "base_revision": args.revision,
        "action": args.action,
        "path": archives.project_path(args.path),
        "new_path": archives.project_path(args.new_path) if args.new_path else None,
    }
