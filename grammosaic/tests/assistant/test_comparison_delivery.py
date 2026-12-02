"""Common-sample delivery continues to require every original branch and pair."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.storage import ArtifactRow, EventRow, ResearchRecord, TaskRow
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.workflows.delivery import Report, ResearchDelivery, TaskRequirements
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.fixture
def comparison():
    branches = [
        {
            "plan": name,
            "role": role,
            "status": "ready",
            "result": {
                "result_handle": name,
                "input_id": f"input-{name}",
                "content_result_id": f"content-{name}",
            },
        }
        for name, role in [("baseline", "baseline"), ("alternative", "alternative")]
    ]
    group = {"sample_id": "original common sample", "branches": branches}
    artifacts = {}
    for branch in branches:
        name = branch["plan"]
        artifacts[f"result:{name}"] = {
            "status": "ok",
            "tool": "analysis.result",
            "data": {
                "value": {"result_id": branch["result"]["content_result_id"]},
                "binding": {
                    "analysis_result": name,
                    "analysis_input_id": branch["result"]["input_id"],
                    "analysis_content_result_id": branch["result"]["content_result_id"],
                },
            },
        }
    artifacts["result:pair"] = {
        "status": "ok",
        "tool": "analysis.model_comparison",
        "data": {
            "value": {
                "left": {
                    "result_id": "baseline",
                    "input_id": "input-baseline",
                    "content_result_id": "content-baseline",
                },
                "right": {
                    "result_id": "alternative",
                    "input_id": "input-alternative",
                    "content_result_id": "content-alternative",
                },
                "value": {"comparable": True},
            }
        },
    }
    claim = {
        "citation_status": "resolved",
        "text": "The two original fits and their paired score estimate.",
        "basis": "program_fact",
        "evidence_refs": list(artifacts),
        "qualification": "",
    }
    return group, artifacts, claim


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "uncited",
        "unread",
        "wrong_binding",
        "wrong_pair",
        "failed_branch",
        "incomparable",
        "unresolved",
        "metadata_only",
    ],
)
def test_final_synthesis_requires_exact_cited_reads(comparison, fault):
    group, artifacts, claim = comparison
    cited = list(artifacts)
    inherited = set()
    if fault == "uncited":
        cited.remove("result:pair")
    if fault == "unread":
        inherited.add("result:alternative")
    if fault == "wrong_binding":
        artifacts["result:alternative"]["data"]["binding"]["analysis_input_id"] = "another input"
    if fault == "wrong_pair":
        artifacts["result:pair"]["data"]["value"]["left"]["content_result_id"] = "another result"
    if fault == "unresolved":
        cited[-1] += "#/missing"
    if fault == "metadata_only":
        cited[-1] += "#/tool"
    if fault == "failed_branch":
        group["branches"][1]["status"] = "failed"
    if fault == "incomparable":
        artifacts["result:pair"]["data"]["value"]["value"]["comparable"] = False

    class DeliveryUnderTest(ResearchDelivery):
        def current_delegation(self):
            return None

    delivery = DeliveryUnderTest()
    delivery.ctx = SimpleNamespace(
        worker_scope=None,
        results=artifacts,
        loaded_evidence_refs=inherited,
        owner="researcher",
        research_id="research",
        task_id=None,
        task_generation=None,
    )
    delivery.tools = EvidenceTools()
    delivery.tools.service = SimpleNamespace()
    delivery.requirements = TaskRequirements(
        background_delivery=True,
        result_ids=["baseline", "alternative"],
        comparison_group=group,
    )
    accepted = delivery.finish_turn(
        Report(text="The comparison is available.", claims=[{**claim, "evidence_refs": cited}]),
        "deliver",
    )["delivery"]
    assert accepted["status"] == ("complete" if fault is None else "partial")
    assert [item["id"] for item in accepted["items"][:3]] == [
        "comparison:branch:0",
        "comparison:branch:1",
        "comparison:pair:1",
    ]


@pytest.mark.parametrize("read_fault", [None, "previous_generation", "different_tool", "failed"])
def test_legacy_projection_preserves_generation_and_original_record(
    clients, monkeypatch, comparison, read_fault
):
    group, artifacts, claim = comparison
    client, _, _ = clients
    research = create(client)
    store = client.app.state.assistant.store
    monkeypatch.setattr(client.app.state.assistant, "submit", lambda *_: None)
    root = f"/api/researches/{research['id']}/tasks"
    task = client.post(
        root, json=op(expected_version=research["version"], question="Compare the group")
    ).json()
    report = {
        "disposition": "deliver",
        "text": claim["text"],
        "claims": [claim],
        "delivery": {
            "status": "partial",
            "items": [
                {"id": "artifact:0", "description": "result_interpretations", "state": "missing"}
            ],
        },
    }
    delegation = {
        "id": "comparison-delegation",
        "request": "Compare the group",
        "origin": "user_action",
        "task_id": task["id"],
        "deliverable": "model_comparison",
        "status": "needs_input",
        "created_at": "2026-11-30T00:00:00Z",
        "updated_at": "2026-11-30T00:00:00Z",
    }
    with store.database.session() as session:
        research_record = session.get(ResearchRecord, research["id"])
        owner = research_record.owner_id
        research_record.payload = {**research_record.payload, "delegations": [delegation]}
        row = session.get(TaskRow, task["id"])
        row.status = "succeeded"
        row.payload = {
            **row.payload,
            "delegation_id": delegation["id"],
            "comparison_delivery": group,
            "result": report,
        }
        for ref, artifact in artifacts.items():
            session.add(ArtifactRow(task_id=row.id, ref=ref, payload=artifact))
            fault = read_fault if ref == "result:alternative" else None
            tool = "analysis.model_comparison" if fault == "different_tool" else artifact["tool"]
            session.add(
                EventRow(
                    task_id=row.id,
                    generation=row.generation - (fault == "previous_generation"),
                    payload={
                        "at": "2026-11-30T00:00:00Z",
                        "kind": "tool_completed",
                        "data": {
                            "tool": tool,
                            "result_ref": ref,
                            "status": "error" if fault == "failed" else "ok",
                        },
                    },
                )
            )
        session.add(
            EventRow(
                task_id=row.id,
                generation=row.generation,
                payload={
                    "at": "2026-11-30T00:00:00Z",
                    "kind": "result",
                    "data": deepcopy(report),
                },
            )
        )
        session.commit()

    status = "partial" if read_fault else "complete"
    assert client.get(root).json()[0]["result"]["delivery"]["status"] == status
    assert client.get(f"{root}/{task['id']}").json()["result"]["delivery"]["status"] == status
    events = client.get(f"{root}/{task['id']}/events").json()
    assert (
        next(event for event in events if event["kind"] == "result")["data"]["delivery"]["status"]
        == status
    )
    study_url = f"/api/researches/{research['id']}"
    projected = client.get(study_url).json()["delegations"][0]
    assert projected["status"] == ("needs_input" if read_fault else "completed")
    assistant_state = store.service.assistant_state(owner, research["id"], normalized=True)
    assert assistant_state["delegations"][0] == projected
    if not read_fault:
        for operation in ("resume", "stop"):
            response = client.post(
                f"{study_url}/delegations/{delegation['id']}/{operation}",
                json=op(),
            )
            assert response.status_code == 409
    with store.database.session() as session:
        assert session.get(TaskRow, task["id"]).payload["result"] == report
        assert session.get(ResearchRecord, research["id"]).payload["delegations"] == [delegation]


def test_synthesis_keeps_signed_original_estimates_and_exact_detail_reads():
    from grammosaic.app.evidence.references import resolve
    from grammosaic.assistant.workflows.comparison_delivery import fit_summary, synthesis_receipt

    def difference(source, target, median, lower, upper):
        return {
            "variable_id": "predictor",
            "from_code_id": source,
            "to_code_id": target,
            "posterior": {"median": median, "q025": lower, "q975": upper},
        }

    differences = [
        difference("A", "B", -0.2, -0.3, -0.1),
        difference("B", "A", 0.2, 0.1, 0.3),
        difference("A", "C", 0.1, 0, 0.2),
    ]
    measurement = {
        "variable_id": "predictor", "role": "predictor", "name": "Predictor",
        "categories": [{"code": "A", "label": "Type A", "description": "Frozen definition"}],
        "definition": "Original definition",
        "adopted_interpretations": [{"statement": "Recorded reading"}],
    }
    fit = {
        "tool": "analysis.result", "status": "ok", "result_ref": "result:fit",
        "data": {
            "findings": {"measurements": [measurement], "category_estimates": []},
            "value": {
                "category_probabilities": {
                    "result": {"differences": differences, "categories": []},
                },
                "quantity_semantics": {"posterior_summary": {"point_statistic": "median"}},
                "parameters": [],
            },
            "method": {},
        },
    }

    summary = fit_summary(fit["data"], fit["result_ref"])
    assert summary["measurements"][0]["categories"] == [{"code": "A", "label": "Type A"}]
    assert resolve({"result:fit": fit}, summary["measurements"][0]["definition_ref"]) == measurement
    estimated, = summary["joint_probability_differences_excluding_zero"]
    assert estimated["median"] == -0.2
    assert summary["joint_category_pairs"] == {
        "with_saved_difference": 2, "interval_includes_zero": 1,
    }
    assert resolve({"result:fit": fit}, estimated["evidence_ref"]) == differences[0]

    receipt = {
        "tool": "evidence.result", "status": "ok",
        "input": {"result_ref": "result:fit"}, "data": {"value": fit},
    }
    group = {"branches": [{"result_ref": "result:fit"}]}
    reread = synthesis_receipt(receipt, group)["data"]["value"]
    assert reread["result_ref"] == "result:fit"
    assert resolve({"result:fit": fit}, reread["detail_refs"]["saved_findings"]) == (
        fit["data"]["findings"]
    )
    assert synthesis_receipt(receipt, {"branches": []}) is None
    assert synthesis_receipt({
        **receipt, "input": {"result_ref": estimated["evidence_ref"]},
        "data": {"value": differences[0]},
    }, group) is None


@pytest.mark.parametrize("probability", [None, {"status": "not_computed", "result": None}])
def test_synthesis_retains_continuous_parameters_without_category_probability(probability):
    from grammosaic.assistant.workflows.comparison_delivery import fit_summary

    summary = fit_summary({
        "findings": {
            "probability": {"status": "not_computed"},
            "measurements": [],
            "category_estimates": [],
            "continuous_contrasts": [{"variable_id": "x", "difference": None}],
        },
        "value": {
            "category_probabilities": probability,
            "parameters": [{
                "variable_id": "x", "role": "continuous_slope", "unit": "log_odds",
                "posterior": {"median": 0.2, "q025": -0.2, "q975": 0.6},
            }],
        },
    }, "result:continuous")

    assert summary["parameters"][0]["role"] == "continuous_slope"
    assert summary["continuous_contrasts"] == [{"variable_id": "x", "difference": None}]
    assert summary["probability"]["status"] == "not_computed"
    assert summary["joint_category_pairs"]["with_saved_difference"] == 0
    assert "joint_probability_differences" not in summary["detail_refs"]


def test_memory_targets_preserve_adopted_material_ids_from_older_preparations():
    from grammosaic.assistant.workflows.comparison_delivery import plan_targets

    binding = {"common_sample": {"plans": [{
        "id": "original-plan",
        "variables": [
            {"material_id": "material:modern"},
            {"adoption": {"id": "material:original"}},
            {"measurement": {"id": "dplace:X"}},
        ],
    }]}}
    assert [(item.kind, item.id) for item in plan_targets(binding)] == [
        ("plan", "original-plan"), ("material", "material:modern"),
        ("material", "material:original"),
    ]
