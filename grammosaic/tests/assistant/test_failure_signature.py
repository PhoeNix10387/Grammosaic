"""A failed retry is distinguished by current science and scope."""

from copy import deepcopy
from types import SimpleNamespace

from grammosaic.assistant.tools.types import IssuedObservation
from grammosaic.assistant.workflows import repair
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def signature(ctx, memo, *, arguments=None, tools=None, skills=()):
    return repair.failure_signature(
        {"name": "web.fetch", "arguments": arguments or {"url": "https://example.test/missing"}},
        {"status": "error", "error": {"code": "unavailable", "message": "Missing source"}},
        ctx,
        tools=tools,
        skills=skills,
        observation_fingerprints=memo,
    )


def test_browser_changes_do_not_make_a_failed_read_progress():
    ctx = SimpleNamespace(
        results={},
        research={
            "view": {"center": "overview"},
            "view_version": 1,
            "version": 1,
            "updated_at": "earlier",
            "question": "Current scientific question",
            "requirements": [],
        },
    )
    memo = {}
    original = signature(ctx, memo)
    ctx.research.update(
        view={"center": "exploration"},
        view_version=2,
        version=2,
        updated_at="later",
        discussion_references=["Navigation only"],
    )
    assert signature(ctx, memo) == original
    assert signature(ctx, memo, arguments={"url": "another page"}) != original
    assert signature(ctx, memo, tools=["web.fetch"]) != original
    assert signature(ctx, memo, skills=["literature"]) != original
    ctx.research["requirements"].append({"text": "New scientific guidance"})
    assert signature(ctx, memo) != original


def test_issued_observation_is_hashed_lazily_and_only_once(tools, monkeypatch):
    ctx = begin(tools)
    original_digest = repair.digest
    hashed = []

    def observed(value):
        if len(value) == 4:
            hashed.append(value[0])
        return original_digest(value)

    monkeypatch.setattr(repair, "digest", observed)
    receipt = call(tools, ctx, "research.context")
    saved = ctx.results[receipt.result_ref]
    assert isinstance(saved, IssuedObservation)
    assert hashed == []
    memo = {}
    recorded = signature(ctx, memo)
    receipt.data["value"]["research"]["question"] = "Local presentation edit"
    assert saved["data"]["value"]["research"]["question"] != "Local presentation edit"
    assert signature(ctx, memo) == recorded
    assert hashed == ["research.context"]


def test_same_reference_is_rechecked_on_reload_and_synthetic_edits():
    old = {
        "tool": "analysis.result",
        "status": "ok",
        "input": {"result_id": "stable"},
        "data": {"probabilities": [0.1]},
    }
    ctx = SimpleNamespace(results={"result:stable": IssuedObservation(old)}, research={})
    memo = {}
    original = signature(ctx, memo)

    # A second receipt can have an unrelated identity while carrying the same science.
    ctx.results["result:alias"] = IssuedObservation(deepcopy(old))
    assert signature(ctx, memo) == original

    reloaded = deepcopy(old)
    ctx.results["result:stable"] = reloaded
    assert signature(ctx, memo) == original
    reloaded["data"]["probabilities"][0] = 0.4
    assert signature(ctx, memo) != original
    replacement = deepcopy(old)
    replacement["input"]["result_id"] = "changed"
    ctx.results["result:stable"] = IssuedObservation(replacement)
    assert signature(ctx, memo) != original
    ctx.results["result:stable"] = IssuedObservation(old)
    assert signature(ctx, memo) == original
