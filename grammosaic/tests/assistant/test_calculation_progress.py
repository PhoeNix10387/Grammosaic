"""Progress is a live view, never a new request to the model or the worker."""

import json
import os
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from grammosaic.research import code, code_progress
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_live_log_cursor_resumes_across_exit_and_keeps_owner_boundary(tools):
    ctx = begin(tools)
    setup = call(
        tools,
        ctx,
        "code.execute",
        language="python",
        background=True,
        title="Sampling",
        code="""
import os, time
from pathlib import Path
from grammosaic.research.progress import report
report("sample", 1, 7)
os.write(1, "语系\\n语言".encode()+b"\\xe5")
for _ in range(400):
    if Path("continue").exists():
        break
    time.sleep(0.025)
os.write(1, b"\\x8f\\x8a" + "地区\\n".encode())
report("sample", 7, 7)
report("save")
""",
    ).data["value"]
    rid = setup["id"]
    state = tools.service, ctx.owner, ctx.research_id, rid
    root = code._root(tools.service, ctx.research_id, rid)

    def read(arguments):
        return call(tools, ctx, "code.read", **arguments).data["value"]

    try:
        end = time.monotonic() + 8
        while time.monotonic() < end:
            run = code.read_run(*state)
            if run.progress and run.progress.program and (root / "stdout.txt").stat().st_size:
                break
            time.sleep(0.025)
        assert run.status == "running" and run.progress.program.completed == 1, run.error
        assert read(dict(run_id=rid))["progress"]["program"]["total"] == 7
        first = read(dict(run_id=rid, text=dict(field="stdout", line_count=1)))
        assert first["stream_state"] == "live" and first["text"] == "语系\n"
        second = read(first["next_read"]["arguments"])
        assert second["text"] == "语言"
        latest = second["resume_read"]["arguments"]
        assert latest["text"]["offset_bytes"] == 13
        idle = read(latest)
        assert idle["text"] == "" and idle["stream_state"] == "no_new_output"
        assert idle["resume_read"]["arguments"] == latest
        other = begin(tools)
        assert tools.call(other, "code.read", latest).status == "error"
    finally:
        if (root / "work").is_dir():
            (root / "work" / "continue").touch()
    end = time.monotonic() + 12
    while time.monotonic() < end:
        run = code.read_run(*state)
        if not run.progress:
            break
        time.sleep(0.025)
    assert run.status == "succeeded", run.error
    assert "sample" in run.timing.program_ms
    final = read(latest)
    assert final["stream_state"] == "closed" and final["text"] == "及地区\n"
    assert first["text"] + second["text"] + final["text"] == run.stdout
    assert "resume_read" not in final and "next_read" not in final


@pytest.mark.parametrize(
    "invalid",
    [
        b'{"stage":"fit","completed":6,"total":5}',
        b'{"stage":"fit","secret":"x"}',
        b'{"stage":"fit","total":0}',
        b'{"stage":"predict",',
        b" " * 8193,
    ],
)
def test_progress_never_blocks_or_transmits_unstructured_data(tmp_path, invalid):
    folder = tmp_path / "work"
    folder.mkdir()
    marker = folder / ".calculation-progress.json"
    source = tmp_path / "data"
    source.write_text('{"stage":"fit"}')
    marker.symlink_to(source)
    assert code_progress.reported(tmp_path) is None
    marker.unlink()
    os.mkfifo(marker)
    assert code_progress.reported(tmp_path) is None
    marker.unlink()
    marker.write_bytes(invalid)
    assert code_progress.reported(tmp_path) is None


def test_queue_has_explicit_state_and_no_invented_output(monkeypatch, tmp_path):
    monkeypatch.setattr(code, "_root", lambda *_: tmp_path)
    monkeypatch.setattr(code, "read_run_fields", lambda *_: {"status": "queued", "stderr": ""})
    selection = SimpleNamespace(field="stderr", offset_bytes=None, start_line=1, line_count=10)
    result = code_progress.read_text(None, "owner", "study", "run", selection)
    assert result["stream_state"] == "not_started"
    assert result["resume_read"]["arguments"]["text"]["offset_bytes"] == 0


@pytest.mark.parametrize("marker,failed", [
    ([4, 11, 3], 3), ([4, 11, 0], 0), ([4, 11], None),
    ([4, 11, 4], None), ([1, 11, -1], None), ([2, 3, True], None),
])
def test_a_batch_reports_only_failures_in_prior_groups(tmp_path, monkeypatch, marker, failed):
    monkeypatch.setattr(code, "_root", lambda *_: tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    (work / ".current-case.json").write_text(json.dumps(marker))
    current = SimpleNamespace(
        status="running", started_at=datetime.now(UTC).isoformat(), research_id="s", id="x",
    )
    progress = code_progress.update(None, current).progress
    assert progress.case_number == marker[0] and progress.cases == marker[1]
    assert progress.failed_cases == failed


def test_long_log_reads_do_not_copy_entire_file_and_resume_at_raw_boundaries(monkeypatch, tmp_path):
    from grammosaic.errors import InvalidInputError
    from grammosaic.research import code_completion

    monkeypatch.setattr("grammosaic.research.code_environment.ARTIFACT_LIMIT_BYTES", 5000)
    monkeypatch.setattr(code_progress, "_STREAM_WINDOW", 257)
    monkeypatch.setattr(code, "_root", lambda *_: tmp_path)
    current = {"status": "running", "stdout": ""}
    monkeypatch.setattr(code, "read_run_fields", lambda *_: current)
    path = tmp_path / "stdout.txt"
    raw = ("第一件事\n" + "语言" * 1100 + "\n抽样结束\n").encode()
    path.write_bytes(raw)
    run = SimpleNamespace(environment={})

    def read(**kw):
        selection = SimpleNamespace(**{
            "field": "stdout", "offset_bytes": None, "start_line": 1, "line_count": 20, **kw,
        })
        return code_progress.read_text(None, "owner", "study", "run", selection)

    part = read()
    assert part["stream_state"] == "live" and "total_lines" not in part
    assert len(part["text"].encode()) <= 257
    digest = code_completion._stream(path, run, "stdout")
    assert "code.read" in run.stdout and "抽样结束" in run.stdout
    assert run.environment["log_files"]["stdout"]["sha256"] == digest
    current.update(status="succeeded", stdout=run.stdout, environment=run.environment)
    text = part["text"]
    while "next_read" in part:
        part = read(**part["next_read"]["arguments"]["text"])
        text += part["text"]
    assert text.encode() == raw
    assert read(start_line=3)["text"] == "抽样结束\n"
    path.write_bytes(b"different")
    with pytest.raises(InvalidInputError, match="differs"):
        read()


@pytest.mark.parametrize("boundary", ["\r", "\r\n", "\n", "\v", "\x1e", "\x85", "\u2028", "\u2029"])
def test_long_logs_use_the_same_line_boundaries_as_saved_text(tmp_path, monkeypatch, boundary):
    raw = ("x" * 65535 + boundary + "二" + boundary + "三" + boundary).encode()
    path = tmp_path / "stdout.txt"
    path.write_bytes(raw)
    monkeypatch.setattr(code_progress, "_STREAM_WINDOW", 65536)
    for start in (1, 2, 3, 4):
        text, more, base, skip = code_progress._log_window(path, None, start, None)
        expected = "".join(raw.decode().splitlines(keepends=True)[start:])
        assert (text, more, base, skip) == (expected, False, len(raw) - len(expected.encode()), 0)
    first, more, *_ = code_progress._log_window(path, None, 0, None)
    assert more
    if boundary == "\r\n":
        assert not first.endswith("\r")
    with path.open("rb") as stream:
        code_progress._skip_lines(stream, 10, 100)
        assert stream.tell() == 100


def test_cursor_preserves_raw_byte_positions_across_invalid_utf8(monkeypatch, tmp_path):
    monkeypatch.setattr(code, "_root", lambda *_: tmp_path)
    current = {"status": "running", "stdout": ""}
    monkeypatch.setattr(code, "read_run_fields", lambda *_: current)
    selection = SimpleNamespace(field="stdout", offset_bytes=None, start_line=1, line_count=10)
    path = tmp_path / "stdout.txt"
    path.write_bytes(b"x\xff\n\xe5")
    first = code_progress.read_text(None, "owner", "study", "run", selection)
    assert first["text"] == "x\ufffd\n"
    selection.offset_bytes = first["resume_read"]["arguments"]["text"]["offset_bytes"]
    assert selection.offset_bytes == 3
    path.write_bytes(b"x\xff\n" + "地区".encode())
    current.update(status="succeeded", stdout="x\ufffd\n地区")
    assert code_progress.read_text(None, "owner", "study", "run", selection)["text"] == "地区"
