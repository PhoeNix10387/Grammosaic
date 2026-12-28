"""A saved log page can be reused as input, so it must match the sealed bytes."""

import os
from types import SimpleNamespace

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research import code, code_completion, code_environment, code_progress


@pytest.fixture
def saved_log(tmp_path, monkeypatch):
    monkeypatch.setattr(code_environment, "ARTIFACT_LIMIT_BYTES", 4096)
    monkeypatch.setattr(code_progress, "_STREAM_WINDOW", 257)
    path = tmp_path / "stdout.txt"
    path.write_bytes(b"count=1\n" + b"x" * 8192)
    run = SimpleNamespace(environment={}, status="succeeded")
    code_completion._stream(path, run, "stdout")
    monkeypatch.setattr(code, "_root", lambda *_: tmp_path)
    monkeypatch.setattr(code, "read_run_fields", lambda *_: vars(run))

    def read(offset=0):
        page = SimpleNamespace(field="stdout", start_line=1, line_count=1, offset_bytes=offset)
        return code_progress.read_text(None, "owner", "study", "run", page)

    return path, read


def test_restore_between_verification_and_page_read_keeps_verified_bytes(saved_log, monkeypatch):
    path, read = saved_log
    replacement = path.with_suffix(".restore")
    replacement.write_bytes(b"count=2\n" + b"y" * 8192)
    verify = code_progress._log_digest

    def restore(*args):
        digest = verify(*args)
        if replacement.exists():
            replacement.replace(path)
        return digest

    monkeypatch.setattr(code_progress, "_log_digest", restore)
    page = read()
    assert page["text"] == "count=1\n"
    with pytest.raises(InvalidInputError, match="differs"):
        read(page["next_read"]["arguments"]["text"]["offset_bytes"])


def test_in_place_rewrite_after_cached_check_cannot_supply_a_page(saved_log, monkeypatch):
    path, read = saved_log
    assert read()["text"] == "count=1\n"
    verify = code_progress._log_digest
    previous = path.stat().st_mtime_ns

    def rewrite(*args):
        digest = verify(*args)
        path.write_bytes(b"count=2\n" + b"y" * 8192)
        os.utime(path, ns=(previous, previous + 1_000_000_000))
        return digest

    monkeypatch.setattr(code_progress, "_log_digest", rewrite)
    with pytest.raises(InvalidInputError, match="differs"):
        read()


def test_sealed_log_rejects_symlink_even_to_identical_content(saved_log):
    path, read = saved_log
    moved = path.rename(path.with_suffix(".old"))
    path.symlink_to(moved)
    with pytest.raises(InvalidInputError, match="unavailable"):
        read()


def test_continuation_pages_reuse_the_hash_without_retaining_an_open_log(saved_log, monkeypatch):
    _, read = saved_log
    digest = code_progress.hashlib.file_digest
    streams = []

    def observe(stream, algorithm):
        streams.append(stream)
        return digest(stream, algorithm)

    monkeypatch.setattr(code_progress.hashlib, "file_digest", observe)
    first = read()
    assert len(streams) == 1 and streams[0].closed
    next_page = read(first["next_read"]["arguments"]["text"]["offset_bytes"])
    assert next_page["text"] == "x" * 257
    assert len(streams) == 1
