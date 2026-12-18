"""Recoverable, study-local PDF preparation. Workers open MuPDF in separate processes."""

import json
import logging
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

log = logging.getLogger(__name__)


def load(directory, kind):
    try:
        return json.loads((directory / f"{kind}.json").read_text())
    except FileNotFoundError:
        return {"status": "pending"}


def save(directory, kind, value):
    path = directory / f"{kind}.json"
    temporary = directory / f".{kind}-{uuid4().hex}.tmp"
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def prepare(kind, *, allow_registry=False):
    # The caller sets cwd to the owned upload directory. Deleting the research
    # while a worker runs cannot cause it to recreate the deleted upload path.
    directory = Path(".")
    if kind == "text":
        from grammosaic.research.upload_text import build_index

        summary = build_index("original", "passages.sqlite3")
        value = {"status": "ready" if summary["passage_count"] else "no_text", **summary}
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
        for kind, pool in self.pools.items():
            key = directory, kind
            with self.lock:
                if (
                    self.closed
                    or key in self.active
                    or load(directory, kind)["status"] != "pending"
                ):
                    continue
                self.active.add(key)
                pool.submit(self.run, directory, kind)

    def registry_allowed(self, directory):
        # A queued or recovered job may start after the researcher changed the setting.
        from sqlalchemy import select

        from grammosaic.app.storage import ResearchRecord

        if (not self.service.config.web_available
                or (directory / "prepare").read_text() != "registry"):
            return False
        with self.service.database.session() as session:
            return session.scalar(
                select(ResearchRecord.payload["web_search_enabled"].as_boolean())
                .where(ResearchRecord.id == directory.parent.name)
            ) is True

    def run(self, directory, kind):
        from grammosaic.errors import NotFoundError
        from grammosaic.research.private_files import writing

        try:
            with writing(self.service, directory.parent.name, "uploads", owner=None):
                self._prepare(directory, kind)
        except (NotFoundError, FileNotFoundError):
            # The study disappeared between scheduling and admission.
            return
        finally:
            with self.lock:
                self.active.discard((directory, kind))

    def _prepare(self, directory, kind):
        try:
            module_root = str(Path(__file__).resolve().parents[2])
            env = {
                **os.environ,
                "PYTHONPATH": os.pathsep.join([module_root, os.environ.get("PYTHONPATH", "")]),
            }
            command = [sys.executable, "-m", "grammosaic.research.upload_jobs", kind]
            if kind == "metadata" and self.registry_allowed(directory):
                command.append("--registry")
            subprocess.run(
                command,
                cwd=directory,
                env=env,
                # Parser diagnostics can include excerpts from the uploaded document.
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            if directory.is_dir():
                log.warning(
                    "Upload %s preparation failed for %s (%s)",
                    kind, directory.name, type(error).__name__,
                )
                with suppress(FileNotFoundError):
                    save(directory, kind, {"status": "failed"})

    def recover(self, service):
        from grammosaic.app.storage import ResearchRecord
        from grammosaic.errors import NotFoundError
        from grammosaic.research.files import read_file

        root = service.config.runtime_root / "uploads"
        for marker in root.glob("*/*/prepare"):
            directory = marker.parent
            if all((directory / f"{kind}.json").exists() for kind in self.pools):
                continue
            rid = directory.parent.name
            with service.database.session() as session:
                record = session.get(ResearchRecord, rid)
                owner = record.owner_id if record else None
            if owner is not None:
                try:
                    read_file(service, owner, rid, directory.name)
                except NotFoundError:
                    continue
                self.schedule(directory)

    def close(self):
        with self.lock:
            self.closed = True
        for pool in self.pools.values():
            pool.shutdown(wait=True, cancel_futures=True)


if __name__ == "__main__":
    prepare(sys.argv[1], allow_registry="--registry" in sys.argv[2:])
