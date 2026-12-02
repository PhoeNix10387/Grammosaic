"""Native prompt/evidence transport with scripted decisions, never an LLM judgment test."""

# ruff: noqa: F401,F811
import json
from copy import deepcopy

from tests.fixtures.assistant.actions import action_lab, artifact, start, step
from tests.fixtures.assistant.relationships import owned
from tests.fixtures.autoresearch import run_observed
from tests.fixtures.modeling.additive_saved import saved
from tests.fixtures.workspace import clients


def test_contrary_scoring_support_and_unknown_diagnostics_reach_native_model(
    action_lab, monkeypatch
):
    """The host preserves conflicting evidence; the decision here is a declared stub."""
    f = action_lab
    row = start(f, "Read this saved comparison; do not calculate anything further.")
    baseline = {
        "result_id": "saved-result",
    }
    alternative = {**baseline, "result_id": "synthetic-alternative"}
    payload = {
        "value": {
            "comparable": True,
            "elpd_new_minus_old": 2.8,
            "paired_se": 1.2,
            "old": {
                "loo": {
                    "status": "complete",
                    "result": {"looic": 48.0, "reliable": True, "bad_pareto_k_count": 0},
                },
                "parameters": [{"estimand": "overall"}],
            },
            "new": {
                "loo": {
                    "status": "complete",
                    "result": {"looic": 42.4, "reliable": False, "bad_pareto_k_count": 1},
                },
                "parameters": [{"estimand": "within_family"}, {"estimand": "between_family"}],
                "family_decomposition": {
                    "support": {"within_rank": 0},
                    "contrasts": [
                        {
                            "estimand": "within_family",
                            "identified_by_design": False,
                            "information_reason": "No within variation",
                        }
                    ],
                },
                "diagnostics": {
                    "posterior_predictive": "not_performed",
                    "prior_sensitivity": "not_performed",
                },
                "input": {"sample": {"languages": 8}},
            },
        }
    }
    payload = {"left": baseline, "right": alternative, **payload}
    read_calls = []

    def read(owner, research_id, args):
        read_calls.append(args.model_dump())
        return deepcopy(payload)

    monkeypatch.setattr(f.service, "comparison", read)
    resolve = f.service.owned_result_reference
    monkeypatch.setattr(
        f.service,
        "owned_result_reference",
        lambda owner, research_id, handle: resolve(
            owner, research_id, "saved-result" if handle == "synthetic-alternative" else handle
        ),
    )
    _, frames, requests = run_observed(
        f,
        row,
        [
            lambda: {"step": {"kind": "skill", "name": "analysis", "part": "binary-results"}},
            lambda: {"step": {"kind": "tools", "names": ["analysis.model_comparison"]}},
            lambda: step("analysis.model_comparison", left=baseline, right=alternative, reading="detail"),
            lambda: {
                "step": {
                    "kind": "answer",
                    "text": "Better LOO has high k, a different estimand and no within support. "
                    "Unperformed checks remain unknown. No further computation is requested.",
                }
            },
        ],
        automatic=False,
    )
    assert any(
        item["id"] == "analysis" and item["part"] == "binary-results"
        for item in frames[-1]["active_skills"]
    )
    assert read_calls == [
        {
            side: {**reference, "input_id": f.input_id, "content_result_id": f.result_id}
            for side, reference in (("left", baseline), ("right", alternative))
        }
    ]
    saved_evidence = artifact(f, row, "analysis.model_comparison")
    assert saved_evidence["data"]["value"] == payload
    # Inspect native tool output, not a separately assembled test prompt.
    outputs = [
        json.loads(item["output"])
        for item in requests[-1]
        if item.get("type") == "function_call_output"
    ]
    observed = next(item for item in outputs if item.get("tool") == "analysis.model_comparison")
    assert observed["data"]["value"] == payload
    assert not f.submitted


def test_continuation_exposes_saved_binding_without_promoting_old_prose():
    from grammosaic.assistant.tasks.autoresearch import frame

    binding = {
        "kind": "result",
        "result_handle": "owned-result",
        "input_id": "frozen-input",
        "content_result_id": "content-result",
    }
    old = {
        "plan": {"id": "original-plan", "objective": {"detail": "overall relation"}},
        "result": binding,
        "feedback": "An old unsupported interpretation",
    }
    current = {
        "id": "continuation",
        "request": "Check the remaining scientific question",
        "deliverable": "research",
        "origin": "user_message",
        "message_event_id": 42,
        "source_task_id": "original-task",
        "plan": old["plan"],
    }
    result = frame(current, {"delegations": [old, current]})
    # A mutable delegation cannot establish any result's scientific identity.
    assert result["existing_analyses"] == []
    assert result["delegation_id"] == "continuation"
    assert set(result) == {"delegation_id", "existing_analyses"}
    assert "unsupported interpretation" not in json.dumps(result)
    assert frame(current)["existing_analyses"] == []
