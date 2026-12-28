"""Small read-only projections for active calculations. Never mount a fold or parse user logs."""

import codecs
import hashlib
import json
import os
import re
import stat
from collections import OrderedDict
from datetime import UTC, datetime
from threading import Lock
from typing import Annotated, Literal

from pydantic import Field, StrictInt, model_validator

from grammosaic.platform.contracts import Model

Stage = Literal[
    "prepare",
    "compile",
    "fit",
    "sample",
    "resample",
    "predict",
    "diagnose",
    "summarize",
    "validate",
    "save",
]
Count = Annotated[StrictInt, Field(ge=0, le=2**53 - 1)]


class ProgramProgress(Model):
    stage: Stage
    completed: Count | None = None
    total: Count | None = None
    elapsed_ms: dict[Stage, Count] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_count(self):
        if (self.completed is None) != (self.total is None):
            raise ValueError("A count requires a denominator")
        if self.total is not None and (self.total == 0 or self.completed > self.total):
            raise ValueError("Invalid progress")
        return self


class RunProgress(Model):
    phase: Literal["preparing", "waiting_files", "queued", "environment", "running", "registering"]
    elapsed_seconds: int | None = None
    waiting_for: list[str] = Field(default_factory=list)
    program: ProgramProgress | None = None
    case_number: int | None = None
    cases: int | None = None
    failed_cases: Count | None = None


def _small_file(root, name):
    """The program controls work/. Never follow a link or block opening a pipe."""
    try:
        fd = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                data = f.read(8193)
                if len(data) <= 8192:
                    return data
    except (ValueError, OSError):
        pass
    return None


def reported(root):
    data = _small_file(root / "work", ".calculation-progress.json")
    if data:
        try:
            return ProgramProgress.model_validate_json(data)
        except ValueError:
            pass
    return None


def update(service, run, *, sealed=False):
    from grammosaic.research.code import _root

    if run.status not in {"queued", "running"}:
        return run
    base = run.started_at or run.queued_at or run.created_at
    elapsed = (datetime.now(UTC) - datetime.fromisoformat(base)).total_seconds()
    progress = RunProgress(phase="preparing", elapsed_seconds=max(0, int(elapsed)))
    if sealed:
        progress.phase = "registering"
    elif run.status == "running":
        root = _root(service, run.research_id, run.id)
        progress.phase = "running"
        progress.program = reported(root)
        if raw := _small_file(root / "work", ".current-case.json"):
            try:
                # Prediction designs only report position. A batch worker also
                # reports failures of earlier cases, never unsealed products.
                key, total, *failures = json.loads(raw)
                if type(key) is int and type(total) is int and 1 <= key <= total <= 10**6:
                    progress.case_number, progress.cases = key, total
                    if len(failures) == 1 and type(failures[0]) is int and 0 <= failures[0] < key:
                        progress.failed_cases = failures[0]
            except (TypeError, ValueError, RecursionError):
                pass
    elif run.queued_at:
        scheduler = service.numerical_executor
        waiting = getattr(scheduler, "waiting_for", None)
        signal = getattr(scheduler, "stop_signal", None)
        progress.waiting_for = waiting(run.id) if waiting else (run.dependency_ids or [])
        if progress.waiting_for:
            progress.phase = "waiting_files"
        elif signal and signal(run.id) is not None:
            progress.phase = "environment"
        else:
            progress.phase = "queued"
    run.progress = progress
    return run


_STREAM_WINDOW = 256 * 1024
# UTF-8 spellings of str.splitlines() boundaries, including console progress
# updates written with just CR. CRLF counts as one even across a block edge.
_BREAK = re.compile(rb"\r\n|[\n\v\f\r\x1c-\x1e]|\xc2\x85|\xe2\x80[\xa8\xa9]")


def _skip_lines(stream, count, size):
    """Seek within the observed prefix, never chasing a still-growing log."""
    while count and stream.tell() < size:
        base = stream.tell()
        block = stream.read(min(65536 + 2, size - base))
        if not block:
            break
        advance = min(len(block), 65536)
        for match in _BREAK.finditer(block):
            if match.start() >= advance:
                break
            count -= 1
            if not count:
                stream.seek(base + match.end())
                return
            advance = max(advance, match.end())
        stream.seek(base + advance)


_log_digests = OrderedDict()
_digest_lock = Lock()


def _log_version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _log_digest(stream, version):
    # Cache only file versions and hashes. Keep no open handles between requests.
    with _digest_lock:
        if version in _log_digests:
            _log_digests.move_to_end(version)
            return _log_digests[version]
    stream.seek(0)
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
    with _digest_lock:
        _log_digests[version] = digest
        if len(_log_digests) > 32:
            _log_digests.popitem(last=False)
    return digest


def _log_page(stream, offset, start, size):
    stream.seek(min(offset or 0, size))
    if size > _STREAM_WINDOW and start:
        _skip_lines(stream, start, size)
        start = 0
    base = stream.tell()
    raw = stream.read(min(_STREAM_WINDOW, size - base))
    if raw.endswith(b"\r") and stream.tell() < size and stream.read(1) == b"\n":
        raw = raw[:-1]
    return raw, base, start


def _log_window(path, offset, start, sealed):
    from grammosaic.errors import InvalidInputError

    def open_log(name, flags):
        return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)

    try:
        # A replacement can change the open inode's ctime. Recheck it once
        # on the same handle, without reusing a buffer from an earlier version.
        with open(path, "rb", buffering=0, opener=open_log) as stream:
            for _ in range(2):
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise InvalidInputError("Original log unavailable.")
                version = _log_version(info)
                if sealed and _log_digest(stream, version) != sealed["sha256"]:
                    raise InvalidInputError("Original log differs from the saved run.")
                raw, base, skip = _log_page(stream, offset, start, info.st_size)
                if not sealed or _log_version(os.fstat(stream.fileno())) == version:
                    break
            else:
                raise InvalidInputError("Original log differs from the saved run.")
    except FileNotFoundError:
        raise  # A live run may not have created its streams yet.
    except OSError as error:
        raise InvalidInputError("Original log unavailable.") from error
    more = base + len(raw) < info.st_size
    decoder = codecs.getincrementaldecoder("utf-8")("surrogateescape")
    return decoder.decode(raw, final=bool(sealed) and not more), more, base, skip


def read_text(service, owner, research_id, identity, selection):
    """Line pages for source or saved logs. Byte cursors can follow unterminated live output."""
    from grammosaic.errors import InvalidInputError
    from grammosaic.research.code import _root, read_run_fields

    field = selection.field
    offset = selection.offset_bytes
    if offset is not None and (selection.start_line != 1 or field == "code"):
        raise InvalidInputError("Use offset_bytes alone for a stream or start_line for text.")
    saved = read_run_fields(service, owner, research_id, identity, "status", field, "environment")
    active = saved["status"] in {"queued", "running"}
    content = saved[field] or ""
    start = selection.start_line - 1
    count = selection.line_count
    # Cursors refer to the original bytes. Keep invalid bytes round-trippable
    # until the page boundary is known, then present the same text as collect().
    sealed = ((saved.get("environment") or {}).get("log_files") or {}).get(field)
    more, base = False, offset or 0
    if (saved["status"] == "running" or sealed) and field != "code":
        path = _root(service, research_id, identity) / (field + ".txt")
        try:
            content, more, base, start = _log_window(path, offset, start, sealed)
        except FileNotFoundError:
            if sealed:
                raise InvalidInputError("Original log unavailable.") from None
            content = ""
    elif offset is not None:
        raw = content.encode("utf-8")
        if "\ufffd" in content:
            original = _root(service, research_id, identity) / (field + ".txt")
            if not original.is_file() or original.is_symlink():
                raise InvalidInputError("Original stream unavailable. Read the saved text by line.")
            raw = original.read_bytes()
            if raw.decode("utf-8", errors="replace") != content:
                raise InvalidInputError("Stream differs from its saved text. Read by line.")
        content = raw[offset:].decode("utf-8", errors="surrogateescape")
    lines = content.splitlines(keepends=True)
    end = min(len(lines), start + count)
    page = "".join(lines[start:end]).encode("utf-8", "surrogateescape")
    text = page.decode("utf-8", errors="replace")
    value = {
        "run_id": identity,
        "run_status": saved["status"],
        "text_field": field,
        "text": text,
        "start_line": selection.start_line,
        "total_lines": len(lines),
    }
    if offset is not None:
        value.pop("start_line")
        value["offset_bytes"] = offset
        value["lines_from_offset"] = value.pop("total_lines")
    if more or base and offset is None:
        value.pop("total_lines", None)
        value.pop("lines_from_offset", None)
        value["page_lines"] = end - min(start, end)

    def reader(**kwargs):
        return {
            "tool": "code.read",
            "arguments": {
                "run_id": identity,
                "text": {"field": field, "line_count": count, **kwargs},
            },
        }

    if field != "code":
        value["stream_state"] = (
            "not_started"
            if saved["status"] == "queued"
            else "live"
            if active and text
            else "no_new_output"
            if active
            else "closed"
        )
    if field != "code" and (active or sealed or offset is not None):
        skipped = "".join(lines[:start]).encode("utf-8", "surrogateescape") if start else b""
        next_offset = base + len(skipped) + len(page)
        if more or end < len(lines):
            value["next_read"] = reader(offset_bytes=next_offset)
        elif active:
            value["resume_read"] = reader(offset_bytes=next_offset)
    elif end < len(lines):
        value["next_read"] = reader(start_line=end + 1)
    return value
