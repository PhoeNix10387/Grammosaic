"""Recoverable, study-local PDF preparation. Workers open MuPDF in separate processes."""

import hashlib
import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from functools import lru_cache, partial
from pathlib import Path
from uuid import uuid4

from grammosaic.errors import NotFoundError, diagnostic
from grammosaic.platform.handover import dispatching

log = logging.getLogger(__name__)
PREPARED = ("ready", "no_text")


def is_literature_pdf(item):
    return item.get("purpose") == "literature" and item.get("media_type") == "application/pdf"


@lru_cache(maxsize=256)
def _digest(path, *version):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _original_digest(directory):
    original = directory / "original"
    stat = original.stat()
    return _digest(original.resolve(), stat.st_dev, stat.st_ino, stat.st_size, stat.st_ctime_ns)


def original_matches(directory, item):
    try:
        return (
            not directory.is_symlink()
            and not (directory / "original").is_symlink()
            and (directory / "original").stat().st_size == item["size"]
            and _original_digest(directory) == item["sha256"]
        )
    except OSError:
        return False


def _receipt(directory, kind):
    try:
        value = json.loads((directory / f"{kind}.json").read_bytes())
    except FileNotFoundError:
        return {"status": "pending"}
    except ValueError:
        value = None
    if isinstance(value, dict) and isinstance(value.get("status"), str):
        return value
    # A damaged registry receipt cannot authorize another external request.
    return {"status": "pending" if kind == "text" else "failed"}


def load(directory, kind, *, registered_sha256=None):
    value = _receipt(directory, kind)
    if kind == "metadata":
        return value if isinstance(value.get("fields", {}), dict) else {"status": "failed"}
    if value["status"] == "failed":
        return value
    if value["status"] in PREPARED and value.get("anchors_sha256") and value.get("original_sha256"):
        from grammosaic.research.upload_text import checked_state

        try:
            state = checked_state(directory / "passages.sqlite3").copy()
            if all(value.get(k) == v for k, v in state.items()) and value["original_sha256"] == (
                registered_sha256 or _original_digest(directory)
            ):
                state.pop("anchors_sha256")
                return state
        except (OSError, sqlite3.Error, ValueError, TypeError):
            pass
    return {"status": "pending"}


def save(directory, kind, value):
    _replace(directory / f"{kind}.json", json.dumps(value, ensure_ascii=False))


def _replace(path, content):
    temporary = path.with_name(f".{path.name}-{uuid4().hex}.tmp")
    try:
        temporary.write_text(content)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def prepare(kind, *, allow_registry=False, readings=()):
    # The caller sets cwd to the owned upload directory. Deleting the research
    # while a worker runs cannot cause it to recreate the deleted upload path.
    directory = Path(".")
    if kind == "text":
        from grammosaic.research.upload_text import build_index, checked_state

        previous = _receipt(directory, kind)
        index = directory / "passages.sqlite3"
        build_index(
            "original",
            index,
            expected_anchors=previous.get("anchors_sha256") or None,
            readings=readings,
        )
        value = {**checked_state(index), "original_sha256": _original_digest(directory)}
    elif kind == "metadata":
        from grammosaic.research.upload_metadata import lookup_pdf_metadata

        fields = lookup_pdf_metadata("original", "registry-cache", allow_registry=allow_registry)
        value = {"status": fields.pop("metadata_status"), "fields": fields}
        for key in ("metadata_provider", "metadata_provenance"):
            if key in fields:
                value[key] = fields.pop(key)
    else:
        raise ValueError("Unknown preparation job")
    save(directory, kind, value)


def _saved_readings(directory, execute):
    """Check previously issued wording independently of any surviving index or receipt."""
    from grammosaic.research.upload_text import reading_digest

    readings = set()
    rows = execute(
        """SELECT a.payload -> '$.data.value' FROM workspace_task_artifacts a
           JOIN workspace_tasks t ON t.id = a.task_id
           WHERE t.research_id = ? AND json_extract(a.payload, '$.tool') = 'research.files'
             AND json_extract(a.payload, '$.status') = 'ok'
             AND a.payload ->> '$.data.value.source.upload_id' = ?""",
        (directory.parent.name, directory.name),
    )
    for (raw,) in rows:
        value = json.loads(raw)
        blocks = [value["passage"]] if value.get("passage") else value.get("items", [])
        for block in blocks:
            if block.get("passage_id"):
                readings.add(reading_digest(block["passage_id"], block["page"], block["text"]))
    return sorted(readings)


def _run_worker(directory, kind, *, registry=False, readings=()):
    module_root = str(Path(__file__).resolve().parents[2])
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([module_root, os.environ.get("PYTHONPATH", "")]),
    }
    command = [sys.executable, "-m", "grammosaic.research.upload_jobs", kind]
    if registry:
        command.append("--registry")
    if readings:
        command.append("--check-readings")
    subprocess.run(
        command,
        cwd=directory,
        env=env,
        input=json.dumps(readings).encode() if readings else None,
        # Parser diagnostics can include excerpts from the uploaded document.
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )


def restore_text(directory, execute):
    """Repair previously prepared local text in staging. Leave queued jobs for startup."""
    if load(directory, "text")["status"] != "pending":
        return
    readings = _saved_readings(directory, execute)
    if not readings and not any(
        (directory / name).exists() for name in ("text.json", "passages.sqlite3")
    ):
        return
    try:
        _run_worker(directory, "text", readings=readings)
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError("Could not recover PDF text or verify passage anchors") from error
    if load(directory, "text")["status"] not in PREPARED:
        raise ValueError("Recovered PDF text could not be read")


def preparation_work(uploads, execute, *, recover=False):
    """Separate work that must drain before handover from local repairs on startup."""
    from grammosaic.research.private_files import private_directory, writer_active

    if not uploads.is_dir():
        return False, []
    uploads = uploads.absolute()
    markers = {p.parent for p in uploads.glob("*/*/prepare")}
    # Check the lock before reading the registry. An uploader that has released
    # its lock must already have committed or rolled back its research revision.
    staging = {
        p.parent
        for p in markers
        if not (p / "text.json").exists() and not (p / "metadata.json").exists()
    }
    writing = {study for study in staging if writer_active(study)}
    unowned = {p for p in markers if p.parent not in writing}
    pending = []
    for rid, files in execute("SELECT id, payload -> '$.files' FROM workspace_researches"):
        items = json.loads(files or "null") or ()
        documents = [item for item in items if is_literature_pdf(item)]
        if not documents:
            continue
        root = private_directory(uploads.parent, uploads.name, rid)
        if not recover and root not in writing and writer_active(root):
            writing.add(root)
        for item in documents:
            key = item["id"]
            if not key or key in {".", ".."} or Path(key).name != key:
                raise ValueError("Invalid PDF upload identity")
            directory = root / key
            unowned.discard(directory)
            if directory.is_symlink():
                raise ValueError("PDF upload directory must not be redirected")
            if recover:
                state = load(directory, "text", registered_sha256=item["sha256"])
                needs_text = state["status"] == "pending"
            else:
                # An idle service may not know about damaged text. Running
                # repairs hold the study lock. Unstarted repairs can be
                # cancelled at shutdown and taken over by the next service.
                needs_text = not any(
                    (directory / name).exists() for name in ("text.json", "passages.sqlite3")
                )
            if not needs_text and load(directory, "metadata")["status"] != "pending":
                continue
            # Hash the registered original only when a worker needs it. Idle
            # checks must not stream every PDF in the installation.
            if not original_matches(directory, item):
                log.warning("Cannot prepare a PDF with an unavailable or changed original")
                continue
            pending.append(directory)
    if unowned:
        log.warning("Unregistered PDF preparation markers retained for review: %d", len(unowned))
    return bool(writing), pending


class UploadPreparation:
    def __init__(self, service):
        self.service = service
        self.pools = {
            kind: ThreadPoolExecutor(max_workers=1, thread_name_prefix="upload-" + kind)
            for kind in ("text", "metadata")
        }
        self.lock = threading.Lock()
        self.active = set()
        self.closed = False

    def schedule(self, directory):
        # Even a GET of a pending PDF can request an index repair.
        with dispatching(self.service.config.runtime_root) as admitted:
            if admitted:
                self._schedule(directory)

    def _schedule(self, directory):
        for kind, pool in self.pools.items():
            key = directory, kind
            with self.lock:
                if (
                    self.closed
                    or key in self.active
                    or load(directory, kind)["status"] != "pending"
                ):
                    continue
                future = pool.submit(self.run, directory, kind)
                self.active.add(key)
            # An already completed Future runs its callback synchronously.
            future.add_done_callback(partial(self._done, directory, kind))

    def _done(self, directory, kind, future):
        if not future.cancelled() and (error := future.exception()) is not None:
            log.error(
                "Upload %s worker failed for %s (%s)", kind, directory.name, diagnostic(error)
            )
            if retry := getattr(self.service, "completion_retry", None):
                # Leave this key active so a status read cannot launch it again.
                retry.defer(
                    ("upload_failure", directory, kind), self._record_failure, directory, kind
                )
                return
        with self.lock:
            self.active.discard((directory, kind))

    def _record_failure(self, directory, kind):
        from grammosaic.research.private_files import writing

        with (
            suppress(NotFoundError, FileNotFoundError),
            writing(self.service, directory.parent.name, "uploads", owner=None),
        ):
            if not directory.is_symlink() and load(directory, kind)["status"] == "pending":
                save(directory, kind, {"status": "failed"})
        with self.lock:
            self.active.discard((directory, kind))

    def registry_allowed(self, directory):
        # A queued or recovered job may start after the researcher changed the setting.
        from sqlalchemy import select

        from grammosaic.storage.workspace import ResearchRecord

        marker = directory / "prepare"
        if (
            not self.service.config.web_available
            or marker.is_symlink()
            or not marker.is_file()
            or marker.read_bytes() != b"registry"
        ):
            return False
        with self.service.database.session() as session:
            return (
                session.scalar(
                    select(ResearchRecord.payload["web_search_enabled"].as_boolean()).where(
                        ResearchRecord.id == directory.parent.name
                    )
                )
                is True
            )

    def run(self, directory, kind):
        from grammosaic.research.private_files import writing

        try:
            with writing(self.service, directory.parent.name, "uploads", owner=None):
                self._prepare(directory, kind)
        except (NotFoundError, FileNotFoundError):
            # The study disappeared between scheduling and admission.
            return

    def _prepare(self, directory, kind):
        from sqlalchemy import select

        from grammosaic.storage.workspace import ResearchRecord

        try:
            if load(directory, kind)["status"] != "pending":
                return
            with self.service.database.session() as session:
                files = session.scalar(
                    select(ResearchRecord.payload["files"]).where(
                        ResearchRecord.id == directory.parent.name
                    )
                )
                item = next((v for v in files or () if v["id"] == directory.name), None)
                if not item or not is_literature_pdf(item) or not original_matches(directory, item):
                    return
                readings = (
                    _saved_readings(directory, session.connection().exec_driver_sql)
                    if kind == "text"
                    else ()
                )
            registry = kind == "metadata" and self.registry_allowed(directory)
            if kind == "metadata":
                marker = directory / "prepare"
                if registry:
                    # Consume the one external lookup before dispatch. A crash
                    # without a receipt cannot authorize a second request.
                    _replace(marker, "registry-started")
                elif marker.is_file() and marker.read_bytes() == b"registry-started":
                    save(directory, kind, {"status": "failed"})
                    return
            _run_worker(directory, kind, registry=registry, readings=readings)
        except (OSError, subprocess.CalledProcessError) as error:
            if directory.is_dir():
                log.warning(
                    "Upload %s preparation failed for %s (%s)",
                    kind,
                    directory.name,
                    type(error).__name__,
                )
                with suppress(FileNotFoundError):
                    if load(directory, kind)["status"] == "pending":
                        save(directory, kind, {"status": "failed"})

    def recover(self, service):
        root = service.config.runtime_root / "uploads"
        with service.database.session() as session:
            _, pending = preparation_work(root, session.connection().exec_driver_sql, recover=True)
        for directory in pending:
            self.schedule(directory)

    def close(self):
        with self.lock:
            self.closed = True
        for pool in self.pools.values():
            pool.shutdown(wait=True, cancel_futures=True)


if __name__ == "__main__":
    prepare(
        sys.argv[1],
        allow_registry="--registry" in sys.argv[2:],
        readings=json.load(sys.stdin) if "--check-readings" in sys.argv[2:] else (),
    )
