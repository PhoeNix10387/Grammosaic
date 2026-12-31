# ruff: noqa: F811
from tests.fixtures.workspace import clients, op  # noqa: F401


def test_public_catalog_uses_the_verified_export_and_still_checks_sources(clients, monkeypatch):
    from grammosaic.errors import ConflictError

    client, _, _ = clients
    evidence = client.app.state.research.evidence
    response = client.get("/api/evidence/manifest")
    assert response.status_code == 200
    assert response.content == evidence.manifest_bytes
    assert response.json() == evidence.manifest

    def changed():
        raise ConflictError("Source changed")

    monkeypatch.setattr(evidence, "check", changed)
    assert client.get("/api/evidence/manifest").status_code == 409
    client.cookies.clear()
    assert client.get("/api/evidence/manifest").status_code == 401


def test_question_starts_one_discussion_without_prescribing_variable_discovery(
    clients, monkeypatch
):
    client, _, _ = clients
    submitted = []
    monkeypatch.setattr(client.app.state.assistant, "submit", lambda *args: submitted.append(args))
    question = "How is possession associated with social hierarchy?"
    body = op(question=question, start_discussion=True)
    response = client.post("/api/researches", json=body)
    assert response.status_code == 200, response.text
    research = response.json()
    assert research["question"] == question
    assert research["title"] == "未命名研究"
    assert "title_origin" not in research
    assert research["materials"] == []
    assert research["delegations"] == []
    assert client.post("/api/researches", json=body).json() == research
    tasks = client.get(f"/api/researches/{research['id']}/tasks").json()
    assert len(tasks) == 1
    assert tasks[0]["kind"] == "assistant"
    assert tasks[0]["origin"] == "initial_question"
    assert tasks[0]["question"] == question
    assert tasks[0]["delegation_id"] is None
    assert submitted[0][2]["id"] == submitted[1][2]["id"]


def test_variable_assessment_reference_is_checked_and_frozen(clients, monkeypatch):
    client, _, _ = clients
    monkeypatch.setattr(client.app.state.assistant, "submit", lambda *args: None)
    research = client.post(
        "/api/researches", json=op(question="Does possession vary with hierarchy?")
    ).json()
    card = next(
        c
        for c in client.get("/api/evidence/manifest").json()["cards"]
        if c["id"] == "grambank:GB059"
    )
    reference = {
        "kind": "variable",
        "measurement": {"id": card["id"], "sha256": card["sha256"]},
        "concept": "Alienability",
    }
    body = op(
        expected_version=research["version"],
        question="Assess GB059 as a measurement of alienability with source literature.",
        references=[reference],
    )
    root = f"/api/researches/{research['id']}/tasks"
    bad = {
        **body,
        "operation_id": op()["operation_id"],
        "references": [{**reference, "measurement": {"id": card["id"], "sha256": "stale"}}],
    }
    assert client.post(root, json=bad).status_code == 409
    response = client.post(root, json=body)
    assert response.status_code == 202, response.text
    task = response.json()
    reading = client.app.state.research.source_measurement_reading(card["id"])
    assert task["references"] == [
        {
            "kind": "variable", "request": reference, "value": reference["measurement"],
            "original_definition": reading.measurement_ref.model_dump(),
        }
    ]
    assert task["origin"] == "user"
    assert task["input"]["question"] == research["question"]
