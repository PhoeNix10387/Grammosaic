"""Shared durable choices, checked against isolated stores without execution."""

from copy import deepcopy

import pytest

from grammosaic.app.storage import TaskRow
from grammosaic.errors import ConflictError
from grammosaic.research.choices import ProposePlan, SaveRequirement
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.fixture
def choices(clients, monkeypatch):
    a, b, _ = clients
    research = create(a)
    root = f"/api/researches/{research['id']}"
    service = a.app.state.relationships.research
    monkeypatch.setattr(service.evidence, "measurements", lambda values: None)
    plan = a.post(root + "/plans", json=op(title="Original", question="Original question")).json()
    return a, b, root, service, research, plan


def patch_plan(a, root, plan, *, reason="", **changes):
    content = {
        key: deepcopy(plan[key])
        for key in ("title", "question", "objective", "variables", "definition", "outputs")
    }
    response = a.patch(
        root + "/plans/" + plan["id"],
        json=op(expected_version=plan["version"], reason=reason, **{**content, **changes}),
    )
    assert response.status_code == 200, response.text
    return response.json()


def propose(a, root, plan, **extra):
    response = a.post(
        root + "/proposals",
        json=op(
            plan_id=plan["id"],
            expected_version=plan["version"],
            rationale="Explain this choice",
            **extra,
        ),
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_requirements_have_independent_versions_and_persist_across_plan_edits(choices):
    a, b, root, service, research, plan = choices
    command = op(text="Explain uncertain evidence")
    saved = a.post(root + "/requirements", json=command)
    assert saved.status_code == 200, saved.text
    assert a.post(root + "/requirements", json=command).json() == saved.json()
    requirement = saved.json()["requirements"][0]
    assert requirement["origin"]["actor"] == "user"
    patch_plan(a, root, plan, question="Unrelated new question")
    response = a.post(
        root + "/requirements",
        json=op(
            requirement_id=requirement["id"],
            expected_version=1,
            text="Show uncertainty and sources",
        ),
    )
    assert response.status_code == 200, response.text
    updated = response.json()["requirements"][0]
    assert updated["version"] == 2
    assert service.get(a.get("/api/auth/me").json()["id"], research["id"])["requirements"] == [
        updated
    ]
    assert (
        a.post(
            root + "/requirements",
            json=op(requirement_id=requirement["id"], expected_version=1, text="Stale overwrite"),
        ).status_code
        == 409
    )
    remove = root + "/requirements/" + requirement["id"] + "/remove"
    assert b.post(remove, json=op(expected_version=2)).status_code == 404
    assert a.post(remove, json=op(expected_version=1)).status_code == 409
    withdrawn = a.post(remove, json=op(expected_version=2)).json()["requirements"][0]
    assert withdrawn["status"] == "withdrawn" and withdrawn["version"] == 3
    assert [entry["text"] for entry in withdrawn["history"]] == [
        "Explain uncertain evidence",
        "Show uncertainty and sources",
    ]


def test_proposal_adopts_named_choices_preserving_unrelated_current_values(choices):
    a, b, root, service, research, plan = choices
    proposal = propose(
        a, root, plan, updates=[{"field": "question", "value": "Candidate question"}]
    )
    assert a.get(root + "/plans/" + plan["id"]).json() == plan
    current = patch_plan(a, root, plan, title="Independent edit")
    owner = a.get("/api/auth/me").json()["id"]
    assert (
        service.proposal(owner, research["id"], proposal["id"])
        == a.get(root + "/proposals/" + proposal["id"]).json()
    )
    assert b.get(root + "/proposals/" + proposal["id"]).status_code == 404
    route = root + "/proposals/" + proposal["id"] + "/resolve"
    assert b.post(route, json=op(outcome="adopt")).status_code == 404
    command = op(outcome="adopt")
    response = a.post(route, json=command)
    assert response.status_code == 200, response.text
    assert a.post(route, json=command).json() == response.json()
    adopted = response.json()["plans"][0]
    assert adopted["title"] == current["title"] and adopted["question"] == "Candidate question"
    for key in ("objective", "variables", "definition", "outputs"):
        assert adopted[key] == current[key]
    reason = next(r for r in adopted["choice_reasons"] if r["field"] == "question")
    assert reason["reason"] == proposal["rationale"] and reason["origin"] == proposal["origin"]
    resolved = a.get(root + "/proposals/" + proposal["id"]).json()
    assert (
        resolved["status"] == "adopted" and resolved["adopted_plan_version"] == adopted["version"]
    )


def test_relevant_change_marks_proposal_outdated_and_dismiss_keeps_current_plan(choices):
    a, _, root, _, _, plan = choices
    proposal = propose(a, root, plan, updates=[{"field": "question", "value": "Candidate"}])
    current = patch_plan(a, root, plan, question="Reconsidered")
    route = root + "/proposals/" + proposal["id"]
    assert a.get(route).json()["status"] == "outdated"
    assert a.get(root + "/proposals").json()[0]["status"] == "outdated"
    assert a.post(route + "/resolve", json=op(outcome="adopt")).status_code == 409
    assert a.post(route + "/resolve", json=op(outcome="dismiss")).status_code == 200
    assert a.get(route).json()["status"] == "dismissed"
    assert a.get(root + "/plans/" + plan["id"]).json() == current


def test_trial_publication_does_not_adopt_a_plan(choices, monkeypatch):
    from tests.fixtures.measurements import definition, install_definitions
    from tests.fixtures.workspace import publish_trial, seed_trial, trial_item

    a, _, root, service, _, plan = choices
    measurement = {"id": "grambank:Y", "sha256": "synthetic"}
    install_definitions(service, monkeypatch, {"grambank:Y": definition("grambank:Y")})
    monkeypatch.setattr(service.evidence, "card", lambda _: {"parameter": {"Name": "Y"}})
    assert a.post(root + "/bag", json={"variables": [measurement]}).status_code == 200
    trial = seed_trial(a, root, variables=[trial_item(measurement)])
    saved = publish_trial(a, root, trial)
    material = next(item for item in saved["materials"] if item["id"] in saved["bag"])
    assert saved["plans"] == [plan]
    proposal = propose(a, root, plan, updates=[{"field": "variables", "value": [material]}])
    adopted = a.post(root + "/proposals/" + proposal["id"] + "/resolve", json=op(outcome="adopt"))
    assert adopted.status_code == 200, adopted.text
    assert adopted.json()["plans"][0]["variables"] == [material]
    assert adopted.json()["trial"] == saved["trial"]


def test_assistant_origins_and_stops_use_same_service_boundary(choices):
    a, _, root, service, research, plan = choices
    owner = a.get("/api/auth/me").json()["id"]
    task_id = op()["operation_id"]
    with service.database.session() as session:
        session.add(
            TaskRow(
                id=task_id,
                research_id=research["id"],
                kind="research",
                status="running",
                version=1,
                generation=1,
                payload={"user_message_event_id": 17},
            )
        )
        session.commit()
    context = {"task_id": task_id, "generation": 1}
    value = service.save_requirement(
        owner, research["id"], SaveRequirement(**op(text="Keep sources")), task_context=context
    )
    assert a.get(root).json()["requirements"] == value["requirements"]
    proposal = service.propose_plan(
        owner,
        research["id"],
        ProposePlan(
            **op(
                plan_id=plan["id"],
                expected_version=plan["version"],
                rationale="Assistant reason",
                updates=[{"field": "question", "value": "Suggested"}],
            )
        ),
        task_context=context,
    )
    assert proposal["origin"] == {"actor": "assistant", "task_id": task_id, "message_event_id": 17}
    assert a.get(root + "/proposals/" + proposal["id"]).json() == proposal
    with service.database.session() as session:
        row = session.get(TaskRow, task_id)
        row.status = "stopped"
        row.generation += 1
        session.commit()
    with pytest.raises(ConflictError):
        service.save_requirement(
            owner, research["id"], SaveRequirement(**op(text="Late")), task_context=context
        )
    assert len(a.get(root).json()["requirements"]) == 1


def test_measurement_proposal_is_pending_until_adopt_and_dismiss_changes_no_bag(choices):
    a, _, root, _, _, plan = choices
    measurement = {"id": "grambank:GB059", "sha256": "synthetic"}
    response = a.post(
        root + "/proposals/measurements",
        json=op(measurements=[measurement], rationale="Potential explanatory variable"),
    )
    assert response.status_code == 200, response.text
    proposal = response.json()
    assert proposal["status"] == "pending"
    assert a.get(root).json()["bag"] == []
    route = root + "/proposals/" + proposal["id"] + "/resolve"
    assert a.post(route, json=op(outcome="dismiss")).json()["bag"] == []
    assert a.get(root + "/plans/" + plan["id"]).json() == plan
    response = a.post(
        root + "/proposals/measurements",
        json=op(measurements=[measurement], rationale="Keep as a candidate"),
    )
    route = root + "/proposals/" + response.json()["id"] + "/resolve"
    adopted = a.post(route, json=op(outcome="adopt"))
    assert adopted.status_code == 200, adopted.text
    assert [
        m["measurement"] for m in adopted.json()["materials"] if m["id"] in adopted.json()["bag"]
    ] == [measurement]
    assert adopted.json()["plans"] == [plan]


def test_reason_only_save_persists_until_content_changes_and_preserves_unchanged_choice_reason(
    choices,
):
    a, _, root, _, _, plan = choices
    plan = patch_plan(a, root, plan, question="Scoped question", reason="Question rationale")
    question_reason = next(note for note in plan["choice_reasons"] if note["field"] == "question")
    saved = patch_plan(a, root, plan, reason="Overall design rationale")
    assert a.get(root + "/plans/" + saved["id"]).json() == saved
    whole_reason = next(note for note in saved["choice_reasons"] if note["field"] == "plan")
    assert whole_reason["reason"] == "Overall design rationale"
    assert whole_reason["origin"]["actor"] == "user"
    assert question_reason in saved["choice_reasons"]
    edited = patch_plan(a, root, saved, title="Changed title")
    assert all(note["field"] != "plan" for note in edited["choice_reasons"])
    assert question_reason in edited["choice_reasons"]


@pytest.mark.parametrize(
    "reference",
    [
        {
            "kind": "visualization",
            "visualization_id": "original-map",
            "coverage": {
                "dimension": "family",
                "group_key": "family-a",
                "status": "candidate",
                "variable_id": None,
                "column_id": None,
            },
            "object_keys": ["language-a", "language-b"],
            "reading": "map",
        },
        {
            "kind": "exploration",
            "query": {"variables": ["material-a"]},
            "object_keys": ["language-a"],
            "reading": {"view": "phylogeny"},
        },
        {"kind": "research_path", "node_id": "finding-a"},
    ],
)
def test_graphical_expert_guidance_keeps_original_selection_across_revision(choices, reference):
    from grammosaic.research.objects import ResearchRequirement

    a, _, root, service, research, plan = choices
    owner = a.get("/api/auth/me").json()["id"]
    task_id = op()["operation_id"]
    # References are frozen by the message boundary; this test exercises their
    # transfer into durable guidance, without rereading a large graphical value.
    with service.database.session() as session:
        session.add(
            TaskRow(
                id=task_id,
                research_id=research["id"],
                kind="research",
                status="running",
                version=1,
                generation=1,
                payload={
                    "user_message_event_id": 17,
                    "references": [
                        {
                            "kind": reference["kind"],
                            "request": reference,
                            "value": {"large": "omitted"},
                        },
                    ],
                },
            )
        )
        session.commit()
    first = service.save_requirement(
        owner,
        research["id"],
        SaveRequirement(**op(text="Read this group as contact evidence.")),
        task_context={"task_id": task_id, "generation": 1},
    )["requirements"][0]
    selector = ResearchRequirement.model_validate(first).model_dump(mode="json")["references"][0]
    assert selector["kind"] == reference["kind"]
    assert "value" not in selector
    for key, value in reference.items():
        if key not in {"query", "reading"}:
            assert selector[key] == value
    revised = a.post(
        root + "/requirements",
        json=op(
            requirement_id=first["id"],
            expected_version=1,
            text="Keep the selected group separate when interpreting contact.",
        ),
    ).json()["requirements"][0]
    assert revised["references"] == first["references"]
    assert revised["history"][0]["references"] == first["references"]
    assert a.get(root + "/plans/" + plan["id"]).json() == plan
