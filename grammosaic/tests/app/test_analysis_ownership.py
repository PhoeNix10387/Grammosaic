"""Actual object ownership stays separate from method edits and reading state."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.errors import ConflictError
from grammosaic.research import analyses, code
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def test_multiple_scripts_and_executions_keep_original_ownership(clients, monkeypatch):
    client, _, _ = clients
    root = "/api/researches/" + create(client)["id"]

    def unavailable(*_):
        raise RuntimeError("Synthetic process unavailable")

    monkeypatch.setattr(code, "_sandbox", unavailable)

    def run(title, **options):
        value = client.post(
            root + "/code-runs",
            json=op(
                title=title,
                language="python",
                code=f"print({title!r})",
                **options,
            ),
        )
        assert value.status_code == 200, value.text
        return value.json()

    first = run("First")
    own = root + "/analyses/" + first["analysis_id"]
    second = run("Different method", analysis_id=first["analysis_id"])
    other = run("Other")
    updated = client.patch(own, json=op(title="Edited A", code_run_ids=[first["id"]]))
    assert updated.status_code == 200
    assert updated.json()["code_run_ids"] == [first["id"], second["id"]]
    assert (
        client.patch(own, json=op(title="Not saved", code_run_ids=[other["id"]])).status_code == 409
    )
    assert client.get(own).json() == updated.json()
    assert client.get(root + "/code-runs/" + first["id"]).json()["title"] == "First"


def test_cross_research_and_reading_are_checked(clients):
    a, _, _ = clients
    first, second = create(a), create(a)
    root = "/api/researches/" + first["id"]
    other = "/api/researches/" + second["id"]
    analysis = a.post(root + "/analyses", json=op(title="Actual method")).json()
    assert (
        a.patch(other + "/analyses/" + analysis["id"], json=op(title="Foreign")).status_code == 404
    )
    assert (
        a.post(
            other + "/analyses", json=op(title="Foreign IDs", code_run_ids=["missing"])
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


@pytest.mark.parametrize(
    ("initial", "expected_title"),
    [({"title": "Study"}, "Study"), ({"question": "农业社会的语言更常有声调吗？"}, "研究分析")],
)
def test_code_without_precreated_analysis_and_comparisons(
    clients, monkeypatch, initial, expected_title
):
    a, _, _ = clients
    research = a.post("/api/researches", json=op(**initial)).json()
    service = a.app.state.actions.research
    from grammosaic.storage.workspace import ResearchRecord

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
    assert analysis["title"] == expected_title
    assert first.title == "Open comparison"
    own = f"/api/researches/{research['id']}/analyses/{analysis['id']}"
    assert a.patch(own, json=op(title="按语言计数")).status_code == 200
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
    assert directory[0]["title"] == "按语言计数"
    assert directory[1]["code_run_ids"] == [third.id]
    assert directory[1]["title"] == expected_title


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
    from grammosaic.storage.workspace import CodeRunRow

    with a.app.state.actions.research.database.session() as session:
        assert session.get(CodeRunRow, run["id"]).payload["analysis_id"] is None
