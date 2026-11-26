"""Actual object ownership stays separate from method edits and reading state."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.errors import ConflictError
from grammosaic.research import analyses, code
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def test_multiple_methods_and_executions_keep_original_ownership(clients):
    a, _, _ = clients
    research = create(a)
    root = "/api/researches/" + research["id"]
    first = a.post(root + "/plans", json=op(title="A")).json()
    directory = a.get(root).json()["analyses"]
    analysis = directory[0]
    second = a.post(
        root + "/plans", json=op(title="A comparison", analysis_id=analysis["id"])
    ).json()
    other = a.post(root + "/plans", json=op(title="B")).json()
    assert (
        a.patch(
            root + "/plans/" + first["id"], json=op(title="Edited A", expected_version=1)
        ).status_code
        == 200
    )
    directory = a.get(root).json()["analyses"]
    own = next(item for item in directory if item["id"] == analysis["id"])
    assert own["workspace_plan_ids"] == [first["id"], second["id"]]
    assert other["id"] not in own["workspace_plan_ids"]
    assert (
        a.patch(
            root + "/plans/" + first["id"],
            json=op(title="Move forbidden", expected_version=2, analysis_id=directory[-1]["id"]),
        ).status_code
        == 409
    )
    # The same replacement path is used by compile and background preparation.
    service = a.app.state.actions.research
    with service.database.session() as session:
        from grammosaic.app.storage import ResearchRecord

        record = session.get(ResearchRecord, research["id"])
        plan = service.plan_from_record(record, first["id"])
        service.replace_plan(record, {**plan, "analysis_plan_id": "execution-old"})
        service.replace_plan(record, {**plan, "analysis_plan_id": None})
        service.replace_plan(record, {**plan, "analysis_plan_id": "execution-new"})
        assert analyses.get(record, analysis["id"])["relationship_plan_ids"] == [
            "execution-old",
            "execution-new",
        ]


def test_cross_research_and_reading_are_checked(clients):
    a, _, _ = clients
    first, second = create(a), create(a)
    root = "/api/researches/" + first["id"]
    other = "/api/researches/" + second["id"]
    plan = a.post(root + "/plans", json=op(title="Actual method")).json()
    analysis = a.get(root).json()["analyses"][0]
    assert (
        a.post(other + "/plans", json=op(title="Foreign", analysis_id=analysis["id"])).status_code
        == 404
    )
    assert (
        a.post(
            other + "/analyses", json=op(title="Foreign IDs", workspace_plan_ids=[plan["id"]])
        ).status_code
        == 404
    )
    view = {
        **second["view"],
        "active_analysis_id": analysis["id"],
        "open_analysis_ids": [analysis["id"]],
    }
    assert (
        a.put(
            other + "/view", json=op(expected_version=second["view_version"], view=view)
        ).status_code
        == 404
    )
    view = {
        **first["view"],
        "active_analysis_id": analysis["id"],
        "open_analysis_ids": [analysis["id"]],
        "analysis_section": "results",
    }
    assert (
        a.put(
            root + "/view", json=op(expected_version=first["view_version"], view=view)
        ).status_code
        == 200
    )


def test_code_without_precreated_analysis_and_comparisons(clients, monkeypatch):
    a, _, _ = clients
    research = create(a)
    service = a.app.state.actions.research
    from grammosaic.app.storage import ResearchRecord

    with service.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id

    # Exercise persistence and ownership without executing any process.
    def unavailable(*args):
        raise RuntimeError("Synthetic process unavailable")

    monkeypatch.setattr(code, "_sandbox", unavailable)

    def run(analysis_id=None):
        return code.execute(
            service,
            owner,
            research["id"],
            code.CodeCommand(
                operation_id=uuid4().hex,
                title="Open comparison",
                language="python",
                code="pass",
                analysis_id=analysis_id,
            ),
        )

    first = run()
    assert first.status == "failed"
    analysis = service.get(owner, research["id"])["analyses"][0]
    assert analysis["title"] == research["title"]
    assert first.title == "Open comparison"
    second = run(analysis["id"])
    third = run()
    directory = service.get(owner, research["id"])["analyses"]
    assert (
        analyses.analysis_for_object(service, owner, research["id"], "code_run_ids", second.id)[
            "id"
        ]
        == analysis["id"]
    )
    assert directory[0]["code_run_ids"] == [first.id, second.id]
    assert directory[1]["code_run_ids"] == [third.id]


def test_independent_work_remains_unassigned_until_explicit_registration():
    record = SimpleNamespace(payload={"analyses": []})
    assert analyses.owner_of(record, "visualization_ids", "exploration") is None
    identity = analyses.register(record, "code_run_ids", "run", title="Actual work")
    analyses.register(record, "visualization_ids", "exploration", identity)
    assert analyses.get(record, identity)["visualization_ids"] == ["exploration"]
    with pytest.raises(ConflictError):
        analyses.register(record, "code_run_ids", "run", "some-other-analysis")


def test_http_code_projects_auto_ownership_without_changing_retry_input(clients, monkeypatch):
    a, _, _ = clients
    research = create(a)
    root = "/api/researches/" + research["id"]

    def unavailable(*args):
        raise RuntimeError("Synthetic process unavailable")

    monkeypatch.setattr(code, "_sandbox", unavailable)
    body = op(title="Direct actual work", language="python", code="pass")
    response = a.post(root + "/code-runs", json=body)
    assert response.status_code == 200
    run = response.json()
    analysis = a.get(root).json()["analyses"][0]
    assert run["analysis_id"] == analysis["id"]
    assert a.get(root + "/code-runs/" + run["id"]).json()["analysis_id"] == analysis["id"]
    assert a.get(root + "/code-runs").json()[0]["analysis_id"] == analysis["id"]
    assert a.post(root + "/code-runs", json=body).json() == run
    assert (
        a.post(root + "/code-runs", json={**body, "analysis_id": analysis["id"]}).status_code == 409
    )
    from grammosaic.app.storage import CodeRunRow

    with a.app.state.actions.research.database.session() as session:
        assert session.get(CodeRunRow, run["id"]).payload["analysis_id"] is None


def test_explicit_method_import_collects_real_past_executions_and_rejects_split(clients):
    from grammosaic.app.storage import RelationshipPlanRow, ResearchRecord

    a, _, _ = clients
    research = create(a)
    root = "/api/researches/" + research["id"]
    plan = a.post(root + "/plans", json=op(title="Actual saved method")).json()
    service = a.app.state.actions.research
    with service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        record.payload = {**record.payload, "analyses": []}
        for identity in ["actual-old", "actual-new"]:
            session.add(
                RelationshipPlanRow(
                    id=identity,
                    research_id=research["id"],
                    revision=1,
                    payload={"workspace_plan": plan},
                )
            )
        session.commit()
    response = a.post(
        root + "/analyses", json=op(title="Actual existing work", workspace_plan_ids=[plan["id"]])
    )
    assert response.status_code == 200
    assert set(response.json()["relationship_plan_ids"]) == {"actual-old", "actual-new"}
    # A new comparison appends; it does not replace earlier saved relationship handles.
    with service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        service.replace_plan(record, {**plan, "analysis_plan_id": "comparison"})
        session.commit()
    assert a.get(root + "/analyses/" + response.json()["id"]).json()["relationship_plan_ids"] == [
        "actual-old",
        "actual-new",
        "comparison",
    ]
    assert (
        a.post(
            root + "/analyses", json=op(title="Wrong split", relationship_plan_ids=["actual-old"])
        ).status_code
        == 409
    )
