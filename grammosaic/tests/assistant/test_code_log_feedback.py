"""Large log tails stay distinct from complete printed inputs and paged readings."""

import pytest

from grammosaic.assistant.workflows.code_feedback import code_run_feedback
from grammosaic.assistant.workflows.evidence_directory import evidence_reading
from grammosaic.assistant.workflows.tool_feedback import compact
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools


@pytest.mark.parametrize("name", ["code.execute", "code.read"])
@pytest.mark.parametrize("status", ["succeeded", "failed"])
def test_diagnostic_preview_keeps_both_ends_and_a_reader_without_a_workspace(name, status):
    original = "early warning\n" + ("details\n" * 100_000) + "last message"
    value = {"id": "numerical", "status": status, "stderr": original}
    feedback = code_run_feedback({"result_ref": "E9"}, name, {}, value)
    shown = feedback["data"]["value"]["stderr"]
    assert shown.startswith("early warning") and shown.endswith("last message")
    assert "omitted" in shown and len(shown) < 8200
    details = feedback["detail_reads"]["stderr"]
    assert details["characters"] == len(original) and value["stderr"] == original
    assert details["arguments"]["result_ref"] == "E9#/data/value/stderr"
    assert details["first_page"]["arguments"] == {
        "run_id": "numerical", "text": {"field": "stderr", "offset_bytes": 0},
    }


def test_large_log_readers_start_at_zero_and_tail_cannot_replace_original(tools, monkeypatch):
    monkeypatch.setattr("grammosaic.research.code_environment.ARTIFACT_LIMIT_BYTES", 5000)
    monkeypatch.setattr("grammosaic.research.code_progress._STREAM_WINDOW", 3600)
    ctx = begin(tools)
    run = call(
        tools, ctx, "code.execute", title="Logs", language="python", return_stdout=True,
        code="import sys\nfor f in (sys.stdout, sys.stderr):\n"
        "    print('first', 'language' * 800, 'last', file=f)",
    )
    run_id = run.data["value"]["id"]
    saved = call(tools, ctx, "code.read", run_id=run_id, return_stdout=True)
    for event in (run, saved):
        record = event.model_dump()
        feedback = compact(record)
        assert "stdout" not in feedback["data"]["value"]
        entry = evidence_reading(record, ctx.results)
        for field in ("stdout", "stderr"):
            detail = feedback["detail_reads"][field]
            assert detail["overview"] == "tail_only" and not detail["inline"]
            assert detail["bytes"] == len("first " + "language" * 800 + " last\n")
            assert detail["tool"] == "code.read"
            assert detail["arguments"]["text"] == {"field": field, "offset_bytes": 0}
            first = call(tools, ctx, detail["tool"], **detail["arguments"])
            page = first.data["value"]
            following = page["next_read"]
            rest = call(tools, ctx, following["tool"], **following["arguments"]).data["value"]
            assert page["text"] + rest["text"] == "first " + "language" * 800 + " last\n"
            if field == "stdout":
                assert entry["stdout_read"]["arguments"] == detail["arguments"]
            ref = event.result_ref + "#/data/value/" + field
            tail = call(tools, ctx, "evidence.result", result_ref=ref)
            assert "first" not in tail.data["value"] and "last" in tail.data["value"]
            located = evidence_reading(tail.model_dump(), ctx.results)
            assert "tail" in located["answers"]
            assert located[field + "_read"]["arguments"] == detail["arguments"]
            for reference in (ref, tail.result_ref + "#/data/value"):
                rejected = tools.call(ctx, "code.execute", dict(
                    title="Incomplete", language="python", code="print('unexpected')",
                    input_refs=[{"name": "printed", "reference": reference}],
                ))
                assert rejected.status == "error" and "tail" in rejected.error.message
    # Explicitly selected text on a log page is still reusable as that page.
    reuse = call(
        tools, ctx, "code.execute", title="Read page", language="python",
        code="import json\nprint(len(json.load(open('/work/input.json'))['page']))",
        input_refs=[{"name": "page", "reference": first.result_ref + "#/data/value/text"}],
    )
    assert reuse.data["value"]["stdout"].strip() == "3600"


def test_short_stdout_reference_still_supplies_the_whole_text(tools):
    ctx = begin(tools)
    run = call(
        tools, ctx, "code.execute", title="Small log", language="python",
        code="print('language 2')", return_stdout=True,
    )
    feedback = compact(run.model_dump())
    assert feedback["data"]["value"]["stdout"] == "language 2\n"
    detail = feedback["detail_reads"]["stdout"]
    assert detail["inline"] and detail["tool"] == "evidence.result"
    ref = detail["arguments"]["result_ref"]
    assert call(tools, ctx, "evidence.result", result_ref=ref).data["value"] == "language 2\n"
    reuse = call(
        tools, ctx, "code.execute", title="Reuse", language="python",
        code="import json\nprint(repr(json.load(open('/work/input.json'))['printed']))",
        input_refs=[{"name": "printed", "reference": ref}],
    )
    assert reuse.data["value"]["stdout"].strip() == repr("language 2\n")
