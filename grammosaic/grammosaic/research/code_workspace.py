"""Study-owned script files and immutable revisions."""

import difflib
import re
from pathlib import PurePosixPath
from uuid import uuid4

from pydantic import Field, model_validator
from sqlalchemy import func, select
from sqlalchemy import text as sql_text
from sqlalchemy.orm import defer

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError, StaleVersionError
from grammosaic.platform.contracts import Model
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.archives import project_path
from grammosaic.storage.workspace import CodeFileRevisionRow, CodeRunRow, CodeWorkingRunRow

_MAX_SCRIPT_LENGTH = 100_000


class WorkspaceReplacement(Model):
    old_text: str = Field(min_length=1, max_length=_MAX_SCRIPT_LENGTH)
    new_text: str = Field(max_length=_MAX_SCRIPT_LENGTH)


class ScriptRevision(Model):
    name: str
    generation: int
    text: str


class ScriptComparison(Model):
    name: str
    generation: int
    from_name: str
    from_generation: int
    diff: str


def _difference(parent, row):
    changed = difflib.unified_diff(
        parent.text.splitlines(keepends=True),
        row.text.splitlines(keepends=True),
        fromfile=parent.name,
        tofile=row.name,
    )
    return "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        for line in changed
    )


def read_revision(service, owner, research_id, revision, *, from_revision=None):
    """Resolve the cited edition only. Never substitute the current working file."""
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        requested = {revision} if from_revision is None else {revision, from_revision}
        records = session.scalars(select(CodeFileRevisionRow).where(
            CodeFileRevisionRow.research_id == research_id,
            CodeFileRevisionRow.id.in_(requested),
            CodeFileRevisionRow.withdrawn.is_(False),
        ))
        rows = {record.id: record for record in records}
        if rows.keys() != requested:
            raise NotFoundError("The script revision is unavailable in this study.")
        row = rows[revision]
        if from_revision is not None:
            earlier = rows[from_revision]
            return ScriptComparison(
                name=row.name, generation=row.generation,
                from_name=earlier.name, from_generation=earlier.generation,
                diff=_difference(earlier, row),
            )
        return ScriptRevision(name=row.name, generation=row.generation, text=row.text)


def script_path(name):
    """Only canonical relative script paths may serve as revision and mount keys."""
    if (
        project_path(name) != name
        or not name.endswith((".py", ".R", ".r"))
        or any(
            not re.fullmatch(r"\w[\w. -]*", part) or part.endswith((" ", "."))
            or len(part.encode()) > 255
            for part in name.split("/")
        )
    ):
        raise InvalidInputError("Use a relative Python (.py) or R (.R or .r) script path.")
    return name


def _language(name):
    return "python" if script_path(name).endswith(".py") else "r"


def write_script(directory, name, content):
    """Populate a fresh private tree without following an existing link or overwriting."""
    if directory.is_symlink():
        raise ConflictError("脚本根目录不能是符号链接。")
    target = directory / script_path(name)
    parent = directory
    for part in PurePosixPath(name).parts[:-1]:
        parent /= part
        if parent.is_symlink():
            raise ConflictError("脚本目录中含符号链接。")
        parent.mkdir(exist_ok=True)
    with target.open("xb") as stream:
        stream.write(content)


class WorkspaceSnapshot(Model):
    entry: str
    files: dict[str, str] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_scripts(self):
        if self.entry not in self.files:
            raise ValueError("The entry script must be included in the workspace snapshot.")
        for name, revision in self.files.items():
            try:
                script_path(name)
            except InvalidInputError as error:
                raise ValueError(str(error)) from error
            if any(str(parent) in self.files for parent in PurePosixPath(name).parents):
                raise ValueError("A script cannot also be a directory.")
            if not revision.strip():
                raise ValueError("Each script must specify an immutable revision.")
        return self


def _bindings(session, revisions):
    """Per-entry/analysis heads, ordered by submission, independent of completion order."""
    if not revisions:
        return {}
    binding = CodeWorkingRunRow
    heads = (
        select(func.max(binding.id))
        .where(binding.revision.in_(revisions), binding.ready.is_(True))
        .group_by(binding.revision, binding.analysis_id)
    )
    result = {}
    for item in session.scalars(select(binding).where(binding.id.in_(heads)).order_by(binding.id)):
        result.setdefault(item.revision, {})[item.analysis_id] = item.run_id
    return result


def _metadata(row, bindings=None):
    return {
        "name": row.name,
        "revision": row.id,
        "generation": row.generation,
        "language": _language(row.name),
        "source_run_id": row.source_run_id,
        "working_runs": [
            {"analysis_id": analysis, "run_id": run} for analysis, run in (bindings or {}).items()
        ],
        "parent_name": row.parent_name,
        "parent_revision": row.parent_revision,
        "created_at": row.created_at,
        "total_lines": row.total_lines,
    }


def _revision(session, research_id, name, revision=None, *, metadata_only=False):
    _language(name)
    query = select(CodeFileRevisionRow).where(
        CodeFileRevisionRow.research_id == research_id,
        CodeFileRevisionRow.name == name,
    )
    if metadata_only:
        query = query.options(defer(CodeFileRevisionRow.text))
    if revision is not None:
        query = query.where(CodeFileRevisionRow.id == revision)
    else:
        query = (
            query.where(CodeFileRevisionRow.withdrawn.is_(False))
            .order_by(CodeFileRevisionRow.generation.desc())
            .limit(1)
        )
    return session.scalar(query)


def _require_revision(session, research_id, name, revision=None, *, metadata_only=False):
    row = _revision(session, research_id, name, revision, metadata_only=metadata_only)
    if row is None:
        raise NotFoundError("The script or revision is unavailable in this study.")
    return row


def head_identity(service, owner, research_id, name):
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        row = _require_revision(session, research_id, name, metadata_only=True)
        return _metadata(row, _bindings(session, [row.id]).get(row.id))


def list_files(service, owner, research_id):
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        table = CodeFileRevisionRow
        heads = (
            select(func.max(table.generation).label("generation"), table.name)
            .where(table.research_id == research_id, table.withdrawn.is_(False))
            .group_by(table.name)
            .subquery()
        )
        rows = session.scalars(
            select(table)
            .options(defer(table.text))
            .join(heads, (table.name == heads.c.name) & (table.generation == heads.c.generation))
            .where(table.research_id == research_id)
            .order_by(table.name)
        )
        entries = list(rows)
        bindings = _bindings(session, [row.id for row in entries])
        return [_metadata(row, bindings.get(row.id)) for row in entries]


def read_file(service, owner, research_id, name, revision=None, start_line=1, line_count=None):
    if start_line < 1 or (line_count is not None and line_count < 1):
        raise InvalidInputError("Script line ranges start at 1 and require a positive count.")
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        row = _require_revision(session, research_id, name, revision)
        start = start_line - 1
        end = None if line_count is None else start + line_count
        return {
            **_metadata(row, _bindings(session, [row.id]).get(row.id)),
            "text": "".join(row.text.splitlines(keepends=True)[start:end]),
            "start_line": start_line,
        }


def search_file(service, owner, research_id, name, *, query, revision=None, start_line=1, limit=20):
    if not query or start_line < 1 or not 1 <= limit <= 100:
        raise InvalidInputError(
            "Provide a literal search term, positive start line and valid limit."
        )
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        row = _require_revision(session, research_id, name, revision)
        matches = [
            number
            for number, line in enumerate(row.text.splitlines(), start=1)
            if number >= start_line and query in line
        ]
        return {
            **_metadata(row, _bindings(session, [row.id]).get(row.id)),
            "line_numbers": matches[:limit],
            "next_start_line": matches[limit] if len(matches) > limit else None,
        }


def save_file(
    service,
    owner,
    research_id,
    name,
    *,
    text=None,
    base_revision=None,
    old_text=None,
    new_text=None,
    replacements=None,
    from_run_id=None,
    from_name=None,
    from_revision=None,
    task_context=None,
):
    language = _language(name)
    editing = base_revision is not None
    if old_text is not None or new_text is not None:
        if replacements is not None or not old_text or new_text is None:
            raise InvalidInputError("Provide one form of literal replacement.")
        replacements = [WorkspaceReplacement(old_text=old_text, new_text=new_text)]
    if (
        sum(value is not None for value in (text, base_revision, from_run_id, from_name)) != 1
        or (editing and not replacements)
        or (not editing and replacements is not None)
        or (from_revision is not None and from_name is None)
    ):
        raise InvalidInputError(
            "Provide new script text, a base revision and literal replacement, or one fork source."
        )

    with service.database.session() as session:
        # Choose the head and append its successor in the same SQLite write transaction.
        session.execute(sql_text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, research_id)
        service.check_task(session, research_id, task_context)
        current = _revision(session, research_id, name)
        parent = source_run_id = imported_snapshot = None
        if editing:
            if current is None or current.id != base_revision:
                observed = _revision(session, research_id, name, base_revision)
                first = observed.text.find(replacements[0].old_text) if observed else -1
                location = ""
                if first >= 0:
                    line = len((observed.text[:first] + " ").splitlines())
                    location = (
                        f" The first replacement targeted line {line} of the observed source. "
                        f"Start near it with start_line={max(1, line - 4)} and line_count=20."
                    )
                raise StaleVersionError(
                    f"{name} changed after the observed revision. Call "
                    f"code.workspace(action='read', name='{name}') without a revision, "
                    f"then update the replacements against that source.{location}"
                )
            text = current.text
            for index, replacement in enumerate(replacements, start=1):
                old_text, new_text = replacement.old_text, replacement.new_text
                first = text.find(old_text)
                if first < 0 or text.find(old_text, first + 1) >= 0:
                    problem = "was not found" if first < 0 else "matches more than once"
                    raise InvalidInputError(
                        f"Edit {index} in {name} {problem}. No edits were saved. "
                        "Read the relevant source lines and use exact text with enough context "
                        "to identify one match."
                    )
                text = text[:first] + new_text + text[first + len(old_text) :]
            parent = current
            source_run_id = current.source_run_id
        elif current is not None:
            raise ConflictError("A script with this filename already exists.")
        elif from_run_id is not None:
            run = session.execute(
                select(
                    CodeRunRow.payload["language"].as_string(),
                    CodeRunRow.payload["code"].as_string(),
                    CodeRunRow.payload["workspace_snapshot"],
                    CodeRunRow.payload["project"],
                ).where(CodeRunRow.id == from_run_id, CodeRunRow.research_id == research_id)
            ).one_or_none()
            if run is None:
                raise NotFoundError("The source code run is unavailable in this study.")
            run_language, text, imported_snapshot, project = run
            if project:
                raise InvalidInputError(
                    "项目命令不是单份脚本，请从该次运行指定的项目版本读取并修改源文件。"
                )
            if run_language != language:
                raise InvalidInputError(
                    "The destination script extension must match the source language."
                )
            source_run_id = from_run_id
            if imported_snapshot:
                entry = imported_snapshot["entry"]
                candidate = _revision(
                    session, research_id, entry, imported_snapshot["files"][entry]
                )
                if candidate is not None and candidate.text == text:
                    parent = candidate
        elif from_name is not None:
            parent = _require_revision(session, research_id, from_name, from_revision)
            if _language(parent.name) != language:
                raise InvalidInputError(
                    "The destination script extension must match the source language."
                )
            text, source_run_id = parent.text, parent.source_run_id

        if len(text) > _MAX_SCRIPT_LENGTH or "\0" in text:
            raise InvalidInputError(
                "Script text must contain at most 100,000 characters and no NUL."
            )
        generation = session.scalar(
            select(func.max(CodeFileRevisionRow.generation)).where(
                CodeFileRevisionRow.research_id == research_id, CodeFileRevisionRow.name == name
            )
        )
        row = CodeFileRevisionRow(
            id=uuid4().hex,
            research_id=research_id,
            name=name,
            generation=(generation or 0) + 1,
            text=text,
            total_lines=len(text.splitlines()),
            source_run_id=source_run_id,
            parent_name=parent.name if parent else None,
            parent_revision=parent.id if parent else None,
            created_at=utc_now_iso(),
        )
        session.add(row)
        session.flush()
        # Copy only links known when editing. Running an old revision later cannot
        # change this successor. An explicit run fork starts at the chosen run.
        bindings = {}
        if parent is not None and from_run_id is None:
            bindings = _bindings(session, [parent.id]).get(parent.id, {})
            for analysis, run_id in bindings.items():
                session.add(
                    CodeWorkingRunRow(
                        revision=row.id, analysis_id=analysis, run_id=run_id, ready=True
                    )
                )
        session.commit()
        receipt = _metadata(row, bindings)
        if from_run_id is not None or from_name is not None:
            # Use the exact committed source. A second read of the working head
            # could return a newer revision and would take another DB session.
            receipt["text"] = text
        if imported_snapshot is not None:
            receipt["workspace_snapshot"] = imported_snapshot
        return receipt


def diff_file(
    service, owner, research_id, name, *, revision=None, from_name=None, from_revision=None
):
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        row = _require_revision(session, research_id, name, revision)
        if from_name is None and from_revision is None:
            from_name, from_revision = row.parent_name, row.parent_revision
            if from_revision is None:
                raise InvalidInputError("Provide a revision to compare with the first saved file.")
        parent = _require_revision(session, research_id, from_name or name, from_revision)
        return {
            "name": name,
            "revision": row.id,
            "from_name": parent.name,
            "from_revision": parent.id,
            "changed": parent.text != row.text,
            "diff": _difference(parent, row),
        }


def resolve_snapshot(service, owner, research_id, snapshot):
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        rows = {
            name: _require_revision(session, research_id, name, revision)
            for name, revision in snapshot.files.items()
        }
        return {name: row.text for name, row in rows.items()}, rows[snapshot.entry].source_run_id
