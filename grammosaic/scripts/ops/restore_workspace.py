"""Snapshot a stopped workspace or recover it after applying current deletion decisions."""

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
from contextlib import ExitStack, closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select, text

from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.platform.database import Database
from grammosaic.research.archives import public_original, validate_project_paths
from grammosaic.research.privacy import (
    apply_decisions,
    journal_path,
    read_decisions,
    write_decisions,
)
from grammosaic.research.upload_jobs import is_literature_pdf, restore_text
from grammosaic.storage.workspace import TABLES, PrivacyDomain
from scripts.ops.initialize_workspace import repair_workspace_schema
from scripts.ops.workspace_maintenance import live_database, maintenance, read_database


def _authority(current):
    if current is None:
        return None
    path = current.resolve(strict=True)
    if path.is_file():
        if path.stat().st_nlink != 1:
            raise ValueError("A linked backup cannot certify current deletion decisions")
        root = path.parent.parent
        if path == root / "privacy/deletions.json" and (root / "state/accounts.sqlite3").is_file():
            # A committed withdrawal may still be waiting for its journal write.
            return root
    return path


@contextmanager
def _recovery_window(current, source=None):
    """Coordinate installed runtimes without writing locks to sealed or off-site media."""
    current = _authority(current)
    roots = set()
    if current is not None and current.is_dir():
        roots.add(current.resolve(strict=True))
    if source is not None and (source / "service.lock").exists():
        roots.add(source.resolve(strict=True))
    with ExitStack() as stack:
        for root in sorted(roots):
            if not (root / "snapshot.json").exists():
                stack.enter_context(maintenance(root, offline=True))
        yield current


def _current_decisions(authority, database=None):
    """Use a stopped installation or an explicitly supplied, independently retained journal."""
    if authority is None:
        raise ValueError("A workspace restore requires current deletion decisions")
    # Another backup from the same installation can have the correct domain
    # and still predate a deletion. Its embedded journal is not an authority.
    resolved = authority.resolve(strict=True)
    installation = resolved.parent.parent if resolved.is_file() else resolved
    if (installation / "snapshot.json").exists():
        raise ValueError("A backup cannot certify current deletion decisions")
    if authority.is_file():
        return read_decisions(authority)
    with read_database(database or authority / "state/accounts.sqlite3") as current:
        current.execute("BEGIN")
        [(domain, started)] = current.execute(
            "SELECT id, journal_started FROM privacy_domain"
        )
        saved = dict(current.execute("SELECT research_id, deleted_at FROM privacy_deletions"))
        saved.update(
            current.execute(
                "SELECT 'knowledge:' || id, deleted_at FROM privacy_knowledge_withdrawals"
            )
        )
    path = journal_path(authority)
    if started or path.exists():
        identity, decisions = read_decisions(path)
        if identity != domain:
            raise ValueError("Deletion journal belongs to a different installation")
        saved.update(decisions)
    return domain, saved


def _apply(database_file, domain, decisions):
    db = Database("sqlite+pysqlite:///" + database_file.as_uri() + "?mode=rw&uri=true")
    try:
        with db.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            repair_workspace_schema(session.connection())
            merged = apply_decisions(session, domain, decisions)
            # A token valid at backup time may since have been revoked. This
            # applies to copies only, never to an in-place software handover.
            session.execute(text("DELETE FROM sessions"))
            # Opening a recovered database as a service requires its current journal.
            session.scalars(select(PrivacyDomain)).one().journal_started = True
            session.commit()
    finally:
        db.dispose()
    # The older snapshot can have private content in released pages, too.
    with closing(sqlite3.connect(database_file)) as conn:
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        if conn.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
            raise ValueError("Could not seal the recovered database")
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Recovery source contains broken database references")
    return merged


def _stage_database(backup, destination, authority, *, require_workspace, authority_database=None):
    with read_database(backup) as source:
        source.execute("BEGIN")
        if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Recovery source failed SQLite integrity check")
        tables = {
            row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        workspace = any(name.startswith("workspace_") for name in tables)
        if require_workspace or workspace:
            required = {"users", "sessions", *(table.name for table in TABLES)}
            if missing := required - tables:
                raise ValueError(
                    f"Incomplete workspace database. Missing tables: {sorted(missing)}"
                )
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        destination.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(destination)) as db:
            source.backup(db)
    if workspace:
        original = _current_decisions(authority, authority_database)
        merged = _apply(destination, *original)
        return original, merged


def restore(backup: Path, target: Path, *, current=None):
    """Recover a database for inspection. No unfiltered database appears at the target."""
    backup = backup.resolve(strict=True)
    runtime = (backup.parent.parent if backup.parent.name == "state"
               and backup.name == "accounts.sqlite3" else None)
    target = target.absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError("Choose a new destination; existing records are never overwritten")
    target.parent.mkdir(parents=True, exist_ok=True)
    with (
        _recovery_window(current, runtime) as authority,
        TemporaryDirectory(dir=target.parent) as staging,
    ):
        if runtime:
            _check_snapshot(runtime, current)
        staged = Path(staging) / "database.sqlite3"
        decisions = _stage_database(backup, staged, authority, require_workspace=False)
        if decisions and decisions[0] != _current_decisions(authority):
            raise ValueError("Deletion decisions changed during recovery")
        os.link(staged, target)


def _public_archives(uploads, execute, owner, research_id):
    """Each public ZIP registers its original indirectly through its members."""
    members = {item["id"] for item in uploads}
    operations, archives = {}, {}
    for item in uploads:
        source = item.get("public_source") or {}
        archive = item.get("archive")
        key = source.get("archive_file_id")
        if archive is None and key is None:
            continue
        if not archive or not isinstance(archive.get("id"), str) or not archive["id"]:
            raise ValueError("Invalid archive operation")
        operation = archive["id"]
        if operations.setdefault(operation, key) != key:
            raise ValueError("Inconsistent archive references")
        if item.get("public_source") is None:
            continue  # Local originals are registered by their project, never inferred here.
        if not isinstance(key, str) or not key or key in members:
            raise ValueError("Invalid public archive reference")
        record = {"operation": operation, **public_original(item)}
        if type(record["size"]) is not int or not record["sha256"] or not record["filename"]:
            raise ValueError("Incomplete public archive record")
        if archives.setdefault(key, record) != record:
            raise ValueError("Inconsistent public archive records")
    # Losing public_source on every surviving member makes a public import look
    # local. Check only that operation's receipt, never restore files from it.
    for operation, key in operations.items():
        if key is not None:
            continue
        recorded = execute(
            """SELECT f.value ->> '$.id'
               FROM workspace_receipts r, json_each(r.result, '$.archive.files') f
               WHERE r.owner_id = ? AND r.operation_id = ?
                 AND r.result ->> '$.research_id' = ?
                 AND f.value ->> '$.public_source.archive_file_id' IS NOT NULL""",
            (owner, operation, research_id),
        )
        if any(file_id in members for file_id, in recorded):
            raise ValueError("Missing public archive reference recorded at import")
    return archives


def _project_blobs(execute, rid, summaries, uploads, reserved):
    """Follow this study's immutable manifests only, including files absent from the head."""
    from grammosaic.research.projects import ProjectSummary

    materials = {item["id"]: item for item in uploads}
    projects = {}
    for value in summaries:
        project = ProjectSummary.model_validate(value, strict=True)
        if (not re.fullmatch("[a-f0-9]{32}", project.id)
                or project.id in projects or project.id in reserved):
            raise ValueError("Conflicting project identity")
        projects[project.id] = project
        if project.sha256 is not None:
            if not project.archive_id:
                raise ValueError("Missing project archive identity")
            yield "project_archives", project.id, value
        elif project.archive_id is not None or project.size is not None:
            raise ValueError("Incomplete project archive")

    heads, owners = {}, {}
    for key, revision, generation, action, raw in execute(
        "SELECT project_id, id, generation, action, payload -> '$.members' "
        "FROM workspace_project_revisions WHERE research_id = ? ORDER BY project_id, generation",
        (rid,),
    ):
        project = projects.get(key)
        if not project or generation != heads.get(key, (0,))[0] + 1:
            raise ValueError("Missing or unregistered project revision")
        if generation == 1 and action != ("import" if project.sha256 else "copy"):
            raise ValueError("Inconsistent project origin")
        members = json.loads(raw or "null")
        if not isinstance(members, dict) or not members:
            raise ValueError("Missing project directory")
        if any(not isinstance(m, dict) or m.get("kind") not in ("directory", "file")
               for m in members.values()):
            raise ValueError("Invalid project member")
        paths = {path: item["kind"] == "directory" for path, item in members.items()}
        if not project.sha256 and (len(paths) != 1 or any(paths.values())):
            raise ValueError("A project copy must contain only its selected file")
        try:
            validate_project_paths(paths)
        except InvalidInputError as exc:
            raise ValueError("Invalid project recovery path") from exc
        heads[key] = (generation, revision, sum(not directory for directory in paths.values()))
        for item in members.values():
            blob, file_id = item.get("blob_id"), item.get("file_id")
            if item["kind"] == "directory":
                if (blob, file_id, item.get("sha256"), item.get("size")) != (None, None, None, 0):
                    raise ValueError("Unexpected project directory content")
                continue
            if not isinstance(blob, str) or not re.fullmatch("[a-f0-9]{32}", blob):
                raise ValueError("Invalid project file reference")
            if owners.setdefault(blob, key) != key:
                raise ValueError("Invalid cross-project file reference")
            if file_id is not None:
                material = materials.get(blob) or {}
                archive = material.get("archive") or {}
                if (file_id != blob or not project.archive_id or material.get("public_source")
                        or archive.get("id") != project.archive_id
                        or archive.get("sha256") != project.sha256):
                    raise ValueError("Project material belongs to a different archive")
            elif blob in reserved or blob in projects:
                raise ValueError("Project blob aliases a registered upload")
            yield "project_files", blob, item
    if heads != {key: (p.generation, p.revision, p.file_count) for key, p in projects.items()}:
        raise ValueError("Project directory differs from its registered head")


def _copy_checkpoint(path, target, record):
    from grammosaic.research.code import RecoveryFile
    from grammosaic.research.code_milestones import read_checkpoint

    entry = RecoveryFile.model_validate(record, strict=True)
    name = entry.name
    if (not 0 < len(name.encode()) <= 255 or name in {".", ".."} or "/" in name or "\\" in name
            or not name.isprintable()):
        raise ValueError("Invalid checkpoint name")
    try:
        data = read_checkpoint(path.parent, entry)
    except ConflictError as exc:
        raise ValueError("Missing or changed recovery checkpoint") from exc
    target.write_bytes(data)


def _distributions(path, expected):
    """Check the full package record. The display summary includes at most five packages."""
    from grammosaic.research.project_software import ProjectSoftwareRecord

    report = ProjectSoftwareRecord.model_validate(json.loads(path.read_bytes()).get("record"))
    sources = [item for item in report.packages if item.source != "installed"]
    if [item.model_dump(exclude_none=True) for item in sources] != expected:
        raise ValueError("Software distributions differ from the recorded runtime")
    for package in sources:
        url = package.url or ""
        name = Path(url).name
        if package.language == "python":
            valid = package.source == "PyPI" and re.fullmatch(
                r"https://files\.pythonhosted\.org/packages/[\da-f/]+/[A-Za-z0-9_.+-]+\.whl", url
            )
        else:
            archive = f"{package.name}_{package.version}.tar.gz"
            base = "https://cran.r-project.org/src/contrib"
            valid = package.source == "CRAN" and url in {
                f"{base}/{archive}", f"{base}/Archive/{package.name}/{archive}",
            }
        if not valid or not package.sha256:
            raise ValueError("Invalid source distribution record")
        yield {"name": name, "sha256": package.sha256}


def _copy_assets(source, root):
    """Only registered owners select files. Never traverse redirected or scratch subtrees."""

    def copy(*parts, checkpoint=None):
        if any(not name or name in {".", ".."} or Path(name).name != name for name in parts):
            raise ValueError("Invalid recovery path")
        path = source.joinpath(*parts)
        try:
            redirected = path.is_symlink() or path.resolve() != path
        except (RuntimeError, OSError) as exc:
            raise ValueError("Missing or external recovery file") from exc
        if redirected:
            raise ValueError("Missing or external recovery file")
        if checkpoint is None and not path.exists():
            return  # Verification below distinguishes empty/failed jobs from missing originals.
        if parts[0] == "uploads" and (not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError("Missing or external recovery file")
        target = root.joinpath(*parts)
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if checkpoint is not None:
            _copy_checkpoint(path, target, checkpoint)
        elif path.is_file():
            shutil.copyfile(path, target)
        else:
            raise ValueError("Unsupported recovery file")

    def verify(path, item):
        if not path.resolve().is_relative_to(root) or not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing or external recovery file: {path.relative_to(root)}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
                raise ValueError(f"Recovery file differs from its record: {path.relative_to(root)}")

    def registered(base, folder, item):
        parts = (*base, *Path(folder).parts, *Path(item["name"]).parts)
        copy(*parts)
        verify(root.joinpath(*parts), item)

    counts = {
        "registered_files": 0, "public_archives": 0, "project_archives": 0, "project_files": 0,
    }

    def upload(rid, key, item, category, checked):
        size = item.get("size")
        if type(size) is not int or size < 0 or not item.get("sha256"):
            raise ValueError("Incomplete recovery file reference")
        path = root / "uploads" / rid / key / "original"
        identity = (item["sha256"], size)
        if key in checked:
            if checked[key] != identity:
                raise ValueError("Recovery file differs between its references")
            return path
        copy("uploads", rid, key, "original")
        verify(path, item)
        if path.stat().st_size != size:
            label = {"registered_files": "registered", "public_archives": "public archive"}
            kind = label.get(category, "project")
            raise ValueError(f"Recovery file differs from its {kind} size")
        path.chmod(0o444)
        checked[key] = identity
        counts[category] += 1
        return path

    with read_database(root / "state/accounts.sqlite3") as db:
        for rid, owner, uploads, projects in db.execute(
            "SELECT id, owner_id, payload -> '$.files', payload -> '$.projects' "
            "FROM workspace_researches"
        ):
            items = json.loads(uploads or "null") or ()
            checked = {}
            for key, archive in _public_archives(items, db.execute, owner, rid).items():
                upload(rid, key, archive, "public_archives", checked)
            for item in items:
                original = upload(rid, item["id"], item, "registered_files", checked)
                if is_literature_pdf(item):
                    for name in ("prepare", "text.json", "metadata.json", "passages.sqlite3"):
                        copy("uploads", rid, item["id"], name)
                    restore_text(original.parent, db.execute)
            for category, key, item in _project_blobs(
                db.execute, rid, json.loads(projects or "null") or (), items, frozenset(checked)
            ):
                upload(rid, key, item, category, checked)
        environments = {}
        for rid, run, inputs, outputs, recovery, environment, pending, checkpoint in db.execute(
            "SELECT r.research_id, r.id, r.payload -> '$.resolved_files', "
            "r.payload -> '$.artifacts', r.payload -> '$.recovery_files', "
            "r.payload -> '$.environment', e.payload -> '$.outputs', "
            "r.payload ->> '$.status' = 'stopped' AND r.payload ->> '$.interrupted_at' = 'running' "
            "AND r.payload ->> '$.recovery_state' = 'checkpoint' FROM workspace_code_runs r "
            "LEFT JOIN workspace_code_exits e ON e.run_id = r.id"
        ):
            base = ("code-runs", rid, run)
            for entry in (
                "script",
                "input.json",
                "cases.json",
                "files.json",
                "command.json",
                "invocation.json",
                "environment.json",
                "stdout.txt",
                "stderr.txt",
            ):
                copy(*base, entry)
            directory = root.joinpath(*base)

            for item in json.loads(inputs or "[]"):
                registered(base, "files", item)
            for item in json.loads(outputs or "[]"):
                folder = "views" if item.get("origin") == "authored_view" else "work/outputs"
                registered(base, folder, item)
            saved = json.loads(recovery or "[]")
            if checkpoint:
                if len(saved) != 1 or saved[0].get("checkpoint") is not True:
                    raise ValueError("Incomplete recovery checkpoint")
                copy(*base, "checkpoint", checkpoint=saved[0])
            else:
                for item in saved:
                    if item.get("checkpoint"):
                        raise ValueError("Unexpected recovery checkpoint")
                    registered(base, "work/outputs", item)
            # A confirmed exit may precede publication in this snapshot. Its exact
            # products are recoverable, arbitrary scratch files and symlinks are not.
            proof = json.loads(pending or "null") or {}
            for collection in ("files", "recovery"):
                for name, digest in proof.get(collection, {}).items():
                    registered(base, "work/outputs", {"name": name, "sha256": digest})
            for case in proof.get("cases", ()):
                if case["status"] != "not_run":
                    copy(*base, "work", "case-status", case["key"] + ".json")
            for stream, digest in proof.get("streams", {}).items():
                verify(directory / (stream + ".txt"), {"sha256": digest})
            manifest = json.loads(environment or "null") or {}
            if key := manifest.get("invocation_sha256"):
                verify(directory / "invocation.json", {"sha256": key})
                _verify_invocation(directory, verify, base, registered)
            runtime = manifest.get("runtime_sha256")
            if runtime and runtime not in environments:
                copy("code-runs", "environments", runtime + ".json")
                path = root / "code-runs/environments" / (runtime + ".json")
                verify(path, {"sha256": runtime})
                environments[runtime] = json.loads(path.read_bytes()).get("distributions")
            distributions = environments.get(runtime)
            if key := manifest.get("software_sha256"):
                copy(*base, "software.json")
                verify(directory / "software.json", {"sha256": key})
                for item in _distributions(directory / "software.json", distributions):
                    registered(base, "distributions", item)
            elif distributions is not None or manifest.get("software"):
                raise ValueError("Missing project software record")
    return counts


def _verify_invocation(directory, verify, base, registered):
    from grammosaic.research.code_workspace import script_path

    invocation = json.loads((directory / "invocation.json").read_bytes())
    for name, field in (("script", "entry_sha256"), ("files.json", "file_manifest_sha256"),
                        ("input.json", "input_json_sha256")):
        verify(directory / name, {"sha256": invocation[field]})
    if invocation.get("entry"):
        for name, digest in invocation["scripts"].items():
            registered(base, "scripts", {"name": script_path(name), "sha256": digest})


def _hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot_runtime(source: Path, target: Path, *, database=None, foundation=None, release=None):
    """Create a private, self-contained copy of the registered study files of a stopped store."""
    if (source / "snapshot.json").exists():
        raise ValueError("Recover the snapshot with current deletion decisions first")
    with maintenance(source, offline=True, database=database):
        return snapshot_stopped(
            source, target, database=database, foundation=foundation, release=release
        )


def snapshot_stopped(source, target, *, database, foundation, release):
    """The caller holds the publication barrier and has shut down all workers."""
    database = database or source / "state/accounts.sqlite3"
    with live_database(database) as watcher:
        original = watcher.execute("PRAGMA data_version").fetchone()
        info = {
            "created_at": datetime.now(UTC).isoformat(),
            "release": release,
            "foundation": foundation,
        }

        def seal(root, counts):
            info["uploads"] = counts
            info["database_sha256"] = _hash(root / "state/accounts.sqlite3")
            (root / "snapshot.json").write_text(json.dumps(info, indent=2))
            if watcher.execute("PRAGMA data_version").fetchone() != original:
                raise ValueError("The installation changed during backup")

        _materialize(source, target, current=source, database=database, seal=seal)
    return info


def _check_snapshot(source, current, foundation=None):
    metadata = source / "snapshot.json"
    if metadata.exists():
        if current is None or current.resolve().is_relative_to(source):
            raise ValueError("A snapshot cannot certify its own current deletion decisions")
        info = json.loads(metadata.read_bytes())
        database = source / "state/accounts.sqlite3"
        wal = database.with_name(database.name + "-wal")
        if (database.resolve() != database or (wal.exists() and wal.stat().st_size)
                or info["database_sha256"] != _hash(database)):
            raise ValueError("Snapshot database differs from its recorded content")
        if foundation is not None and info.get("foundation") not in (None, foundation):
            raise ValueError("Public sources differ from the snapshot")


def restore_runtime(source: Path, target: Path, *, current, foundation=None):
    """Recover a stopped snapshot using decisions from the present installation."""
    source = source.resolve(strict=True)
    with _recovery_window(current, source) as authority:
        _check_snapshot(source, current, foundation)
        _materialize(source, target, current=authority)


def _materialize(source, target, *, current, database=None, seal=None):
    source, target = source.resolve(strict=True), target.absolute()
    if target.exists() or target.is_symlink() or target.resolve().is_relative_to(source):
        raise ValueError("Select a new runtime directory outside the snapshot")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent.resolve()) as staging:
        root = Path(staging) / "runtime"
        root.mkdir(mode=0o700)
        original, decisions = _stage_database(
            database or source / "state/accounts.sqlite3",
            root / "state/accounts.sqlite3",
            current,
            require_workspace=True,
            authority_database=database,
        )
        write_decisions(journal_path(root), original[0], decisions)
        counts = _copy_assets(source, root)
        if seal:
            seal(root, counts)
        if _current_decisions(current, database) != original:
            raise ValueError("Deletion decisions changed during recovery")
        root.rename(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("target", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--runtime", action="store_true", help="restore a stopped snapshot to a new directory"
    )
    mode.add_argument(
        "--snapshot", action="store_true", help="copy a stopped runtime to a new private snapshot"
    )
    parser.add_argument(
        "--research-data-root", type=Path, help="record or verify the prepared public sources"
    )
    parser.add_argument(
        "--current",
        type=Path,
        help="stopped current runtime or latest independent privacy/deletions.json",
    )
    args = parser.parse_args()
    if args.snapshot and args.current:
        parser.error("Use --current for recovery only")
    if not args.snapshot and not args.current:
        parser.error("Recovery requires --current")
    foundation = None
    if args.research_data_root:
        if not (args.runtime or args.snapshot):
            parser.error("--research-data-root requires --runtime or --snapshot")
        from grammosaic.data.sources.foundation import FoundationData

        foundation = FoundationData(args.research_data_root).id
    if args.snapshot:
        info = snapshot_runtime(args.backup, args.target, foundation=foundation)
        print(json.dumps(info))
    elif args.runtime:
        restore_runtime(args.backup, args.target, current=args.current, foundation=foundation)
        print(f"Restored to {args.target}")
    else:
        restore(args.backup, args.target, current=args.current)
        print(f"Restored to {args.target}")
