"""Shared durable choices, checked against isolated stores without execution."""


import pytest

from grammosaic.errors import ConflictError
from grammosaic.research.choices import ProposeMeasurements, SaveRequirement
from grammosaic.research.user_messages import record_user_message
from grammosaic.storage.workspace import ResearchRecord, TaskRow
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.fixture
def choices(clients, monkeypatch):
    a, b, _ = clients
    research = create(a)
    root = f"/api/researches/{research['id']}"
    service = a.app.state.research
    monkeypatch.setattr(service.evidence, "measurements", lambda values: None)
    return a, b, root, service, research


def test_requirements_have_independent_versions_and_persist_across_other_edits(choices):
    a, b, root, service, research = choices
    command = op(text="Explain uncertain evidence")
    saved = a.post(root + "/requirements", json=command)
    assert saved.status_code == 200, saved.text
    assert a.post(root + "/requirements", json=command).json() == saved.json()
    requirement = saved.json()["requirements"][0]
    assert requirement["origin"]["actor"] == "user"
    a.post(
        root + "/proposals/measurements",
        json=op(measurements=[{"id": "grambank:GB059", "sha256": "synthetic"}], rationale="Other"),
    ).raise_for_status()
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


def test_assistant_origins_and_stops_use_same_service_boundary(choices):
    a, _, root, service, research = choices
    owner = a.get("/api/auth/me").json()["id"]
    task_id = op()["operation_id"]
    with service.database.session() as session:
        task = TaskRow(
            id=task_id,
            research_id=research["id"],
            kind="research",
            status="running",
            version=1,
            generation=1,
            payload={},
        )
        session.add(task)
        message = record_user_message(
            session,
            session.get(ResearchRecord, research["id"]),
            task,
            operation_id=task_id,
            text="Describe the selected material.",
        )
        session.commit()
    context = {"task_id": task_id, "generation": 1}
    value = service.save_requirement(
        owner, research["id"], SaveRequirement(**op(text="Keep sources")), task_context=context
    )
    assert a.get(root).json()["requirements"] == value["requirements"]
    proposal = service.propose_measurements(
        owner,
        research["id"],
        ProposeMeasurements(
            **op(
                measurements=[{"id": "grambank:GB059", "sha256": "synthetic"}],
                rationale="Assistant reason",
            )
        ),
        task_context=context,
    )
    assert proposal["origin"] == {
        "actor": "assistant",
        "task_id": task_id,
        "message_event_id": message.event_id,
    }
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
    a, _, root, _, _ = choices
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
    assert a.get(root + "/proposals/" + proposal["id"]).json()["status"] == "dismissed"
    assert choices[1].get(root + "/proposals/" + proposal["id"]).status_code == 404
    assert a.post(route, json=op(outcome="adopt")).status_code == 409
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
    assert "plans" not in adopted.json()


def test_exclusion_invalidates_only_the_overlapping_proposal(choices):
    client, _, root, _, _ = choices
    identities = ["grambank:GB059", "grambank:GB020"]

    def propose(identity):
        response = client.post(
            root + "/proposals/measurements",
            json=op(
                measurements=[{"id": identity, "sha256": "synthetic"}], rationale="Alternative"
            ),
        )
        response.raise_for_status()
        return root + "/proposals/" + response.json()["id"]

    first, second = map(propose, identities)
    client.post(
        root + "/exclusions",
        json=op(kind="measurement", id=identities[0], reason="No longer within the question"),
    ).raise_for_status()
    assert client.get(first).json()["status"] == "outdated"
    assert client.get(second).json()["status"] == "pending"
    assert client.post(first + "/resolve", json=op(outcome="adopt")).status_code == 409
    assert client.post(first + "/resolve", json=op(outcome="dismiss")).status_code == 200
    assert client.get(root).json()["bag"] == []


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

    a, _, root, service, research = choices
    owner = a.get("/api/auth/me").json()["id"]
    task_id = op()["operation_id"]
    # References are frozen by the message boundary; this test exercises their
    # transfer into durable guidance, without rereading a large graphical value.
    with service.database.session() as session:
        task = TaskRow(
            id=task_id,
            research_id=research["id"],
            kind="research",
            status="running",
            version=1,
            generation=1,
            payload={
                "references": [
                    {
                        "kind": reference["kind"],
                        "request": reference,
                        **({"read_query": {**reference["query"], "limit": 7}}
                           if reference["kind"] == "exploration" else {}),
                        "value": {"large": "omitted"},
                    },
                ],
            },
        )
        session.add(task)
        # The explicit task targets are different from the original text event.
        targets = task.payload
        task.payload = {}
        record_user_message(
            session,
            session.get(ResearchRecord, research["id"]),
            task,
            operation_id=task_id,
            text="Describe the selected material.",
        )
        task.payload = {**task.payload, **targets}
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
    if reference["kind"] == "exploration":
        assert selector["query"]["limit"] == 7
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
