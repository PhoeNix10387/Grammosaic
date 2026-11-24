"""Backend-only targets and original wide discussion/navigation bindings."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.evidence.data_reviews import position
from grammosaic.app.research.contracts.data_discussions import WideDiscussion
from grammosaic.app.research.discussions import freeze_discussion
from grammosaic.app.storage import ResearchRecord
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.errors import NotFoundError
from tests.fixtures.assistant.frozen_reviews import clients as clients  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import sources as sources
from tests.fixtures.assistant.wide import begin, use_wide


def test_wide_discussion_and_navigation_keep_query(frozen, monkeypatch):
    f = frozen
    reader = use_wide(f, monkeypatch)
    tools, ctx = begin(f)
    command = WideDiscussion(
        preparation_job_id=f.payload["id"],
        read={
            "source_preparation_id": reader.header.id,
            "preparation_id": reader.header.id,
            "expected_generation": 1,
            "query": {"variable_ids": []},
            "offset": 0,
            "limit": 1,
        },
    )
    snapshot, view = freeze_discussion(tools.service, f.owner, f.research["id"], command, {})
    assert snapshot["members"]["value"]["limit"] == 1
    assert view["preparation"]["id"] == f.payload["id"]
    ctx.references = [snapshot]
    from grammosaic.assistant.tasks.actions import read_discussion

    values = read_discussion(tools, ctx)
    assert values[0]["data"]["value"] == snapshot
    read = tools.call(
        ctx,
        "data.wide_page",
        {
            "preparation_job_id": command.preparation_job_id,
            **command.read.model_dump(mode="json", include={"query", "offset", "limit"}),
        },
    )
    assert read.status == "ok", read
    page = read.model_dump(mode="json")
    assert page["data"]["value"] == snapshot["members"]
    with tools.service.database.session() as session:
        returned = position(
            session, f.research["id"], SimpleNamespace(research_id=f.research["id"]), page
        )
    assert returned.request == command
    with pytest.raises(NotFoundError):
        freeze_discussion(tools.service, "other", f.research["id"], command, {})
    tools.close()


def test_new_task_uses_backend_target_not_browsing(frozen, monkeypatch):
    f = frozen
    reader = use_wide(f, monkeypatch)
    command = WideDiscussion(
        preparation_job_id=f.payload["id"],
        read={
            "source_preparation_id": reader.header.id,
            "preparation_id": reader.header.id,
            "expected_generation": 1,
            "query": {"variable_ids": []},
            "offset": 0,
            "limit": 1,
        },
    )
    runtime = f.a.app.state.assistant
    with runtime.store.database.session() as session:
        research = session.get(ResearchRecord, f.research["id"])
        research.view = {**research.view, "center": "candidates", "preparation": None}
        research.view_version += 1
        session.commit()
    task = runtime.store.command(
        f.owner,
        f.research["id"],
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=f.research["version"],
            question="Describe saved data",
            references=[command],
        ),
    )
    # Backend context uses the neutral view; the explicit attachment carries the target.
    assert task["input"]["view"]["center"] == "overview"
    assert task["input"]["view"]["preparation"] is None
    assert "assistant_context" not in task["input"]
    assert task["references"][0]["request"] == command.model_dump(mode="json")
    assert task["references"][0]["members"]["value"]["limit"] == 1
    assert task["references"][0]["value"]["preparation_job_id"] == f.payload["id"]
    assert task["input"]["view"]["continuity"] is None


def test_selected_wide_rows_are_resolved_beyond_current_page_and_preview_is_readonly(
    frozen, monkeypatch
):
    f = frozen
    reader = use_wide(f, monkeypatch)
    tools, ctx = begin(f)
    command = WideDiscussion(
        preparation_job_id=f.payload["id"],
        read={
            "source_preparation_id": reader.header.id,
            "preparation_id": reader.header.id,
            "expected_generation": 1,
            "query": {"variable_ids": []},
            "offset": 0,
            "limit": 1,
        },
    )
    all_rows = reader.page(command.read.query, limit=500).rows
    selected = all_rows[-1]["row_id"]
    command = command.model_copy(update={"row_ids": [selected]})
    root = f"/api/researches/{f.research['id']}"
    before = f.a.get(root).json()
    from grammosaic.app.preparations import wide

    original_read = wide.read
    page_calls = []

    def counted_read(*args):
        if args[-1] == "page":
            page_calls.append((args[-2].offset, args[-2].limit))
        return original_read(*args)

    monkeypatch.setattr(wide, "read", counted_read)
    response = f.a.post(root + "/references/read", json=command.model_dump(mode="json"))
    assert page_calls == [(0, 500)]
    assert response.status_code == 200, response.text
    snapshot = response.json()
    assert snapshot["summary_scope"] == "query"
    assert [row["row_id"] for row in snapshot["members"]["value"]["rows"]] == [selected]
    assert snapshot["members"]["value"]["total"] == 1
    assert f.a.get(root).json() == before
    assert (
        f.b.post(root + "/references/read", json=command.model_dump(mode="json")).status_code == 404
    )
    bad = command.model_copy(update={"row_ids": ["missing-original"]})
    assert f.a.post(root + "/references/read", json=bad.model_dump(mode="json")).status_code == 409
    ctx.references = [snapshot]
    from grammosaic.assistant.tasks.actions import read_discussion

    assert read_discussion(tools, ctx)[0]["data"]["value"] == snapshot
    tools.close()
