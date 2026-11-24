"""Only an identical last committed snapshot can be suppressed."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.variables.discovery import publish_candidate_group
from grammosaic.assistant.workflows.contracts import CandidateGroup, QueryBranch
from scripts.check.assistant_snapshots import measure


def group():
    return CandidateGroup(
        branch=QueryBranch(id="a", concept="A", rationale="Research question", queries=["q"]),
        candidates=[],
        status="no_matches",
    )


def test_only_consecutive_same_branch_snapshots_are_suppressed():
    checks, events = [], []
    ctx = SimpleNamespace()
    tools = SimpleNamespace(check=lambda ctx: checks.append("checked"))

    def emit(kind, payload):
        events.append(deepcopy(payload))
        return True

    current = group()
    publish_candidate_group(tools, ctx, emit, current)
    publish_candidate_group(tools, ctx, emit, current)
    for field in ("gaps", "queries", "status"):
        changed = current.model_copy(deep=True)
        if field == "gaps":
            changed.gaps.append("Read failed")
        elif field == "queries":
            changed.branch.queries.append("new source wording")
        else:
            changed.status = "unavailable"
        publish_candidate_group(tools, ctx, emit, changed)
        publish_candidate_group(tools, ctx, emit, current)
    assert len(events) == 7 and len(checks) == 8
    other = current.model_copy(deep=True)
    other.branch.id = "b"
    publish_candidate_group(tools, ctx, emit, other)
    publish_candidate_group(tools, ctx, emit, current)
    assert len(events) == 8  # Other branches do not erase A's last committed snapshot.
    publish_candidate_group(tools, SimpleNamespace(), emit, current)
    assert len(events) == 9  # New execution always publishes its first snapshot.


@pytest.mark.parametrize("accepted", [False, None])
def test_unconfirmed_or_rejected_save_does_not_change_dedup_state(accepted):
    calls = []
    tools, ctx = SimpleNamespace(check=lambda ctx: None), SimpleNamespace()

    def emit(kind, payload):
        calls.append(payload)
        return accepted

    publish_candidate_group(tools, ctx, emit, group())
    publish_candidate_group(tools, ctx, emit, group())
    assert len(calls) == 2


@pytest.mark.parametrize("code", ["cancelled", "stale_version"])
def test_stop_and_version_checks_run_before_suppressing_identical_snapshot(code):
    stopped = False

    def check(ctx):
        if stopped:
            raise ToolFailure(code, "Cannot publish")

    tools, ctx = SimpleNamespace(check=check), SimpleNamespace()
    publish_candidate_group(tools, ctx, lambda kind, payload: True, group())
    stopped = True
    with pytest.raises(ToolFailure, match="Cannot publish"):
        publish_candidate_group(tools, ctx, lambda kind, payload: pytest.fail("Late save"), group())


def test_synthetic_progress_keeps_final_content_and_reduces_event_bytes():
    result = measure(count=12, duplicate_repeats=3)
    assert result["final_payloads_equal"]
    assert result["deduplicated"]["events"] == result["scenario"]["distinct_stages"]
    assert result["deduplicated"]["events"] < result["baseline"]["events"]
    assert result["deduplicated"]["payload_bytes"] < result["baseline"]["payload_bytes"]
    assert result["deduplicated"]["checks"] == result["baseline"]["checks"]
