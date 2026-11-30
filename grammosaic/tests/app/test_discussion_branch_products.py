"""The workbench keeps all products; assistant reads respect the selected discussion."""

from uuid import uuid4

import pytest

from grammosaic.app.evidence.references import read_saved_evidence
from grammosaic.app.storage import ArtifactRow, ResearchRecord, VisualizationRow
from grammosaic.assistant.tasks.session import initialize_turn, new_turn
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.errors import NotFoundError
from grammosaic.research.activity_organization import ActivityRead, context_summary, read
from grammosaic.research.branch_resources import BranchResources, resource_scope
from grammosaic.research.history_reading import activity_work
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_attaching_one_figure_does_not_open_other_files_or_logs_of_the_same_run():
    scope = BranchResources(
        set(), set(), {"run"}, {"turn"}, "research", None, {"run": {"figure.svg"}}
    )
    assert not scope.hidden({"run_id": "run", "name": "figure.svg"})
    assert scope.hidden({"run_id": "run", "name": "unrelated.csv"})
    assert scope.hidden({"run_id": "run"})
    rows = [
        {"run_id": "run", "artifact_name": "figure.svg", "counts": {"included": 14}},
        {"run_id": "run", "artifact_name": "unrelated.csv", "counts": {"included": 22}},
    ]
    assert scope.project({"saved_pairing_tables": rows})["saved_pairing_tables"] == rows[:1]
    published = scope.project(
        {
            "id": "run",
            "title": "Prior analysis",
            "status": "succeeded",
            "stdout": "Unrelated details",
            "artifacts": [{"name": "figure.svg"}, {"name": "unrelated.csv"}],
        }
    )
    assert published["artifacts"] == [{"name": "figure.svg"}]
    assert "stdout" not in published


def test_products_stay_in_catalog_and_only_exactly_attached_sibling_is_readable(clients):
    client, _, config = clients
    study = create(client)
    group = client.post(
        f"/api/researches/{study['id']}/activities", json=op(title="Shared research activity")
    ).json()
    service = client.app.state.relationships.research
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        owner = record.owner_id
        original = new_turn(
            session,
            record,
            owner=owner,
            resources={},
            question="Original comparison",
            activity_id=group["id"],
        )
        initialize_turn(
            session,
            record,
            original,
            source="user_request",
            message="Original comparison",
            operation_id=uuid4().hex,
        )
        ids = ["visualization:explicit", "visualization:unrelated"]
        for identity in ids:
            session.add(
                VisualizationRow(
                    id=identity,
                    research_id=record.id,
                    operation_id=uuid4().hex,
                    payload={"title": identity, "source_task_id": original.id},
                )
            )
        session.add(ArtifactRow(task_id=original.id, ref="result:old", payload={"tool": "old"}))
        reference = {"kind": "visualization", "visualization_id": ids[0]}
        branch = new_turn(
            session,
            record,
            owner=owner,
            resources={},
            question="Replacement comparison",
            edit_of_task_id=original.id,
            edit_of_event_id=original.payload["user_message_event_id"],
            edit_of_generation=1,
            request={
                "question": "Replacement comparison",
                "references": [reference],
                "viewing": {"kind": "visualization", "visualization_id": ids[1]},
            },
        )
        initialize_turn(
            session,
            record,
            branch,
            source="user_request",
            message="Replacement comparison",
            operation_id=uuid4().hex,
        )
        source, head = original.id, branch.id
        scope = resource_scope(session, record, head)
        assert scope.project([{"id": key, "title": key} for key in ids]) == [
            {"id": ids[0], "title": ids[0]}
        ]
        assert scope.project({"id": ids[0], "source_task_id": original.id})["id"] == ids[0]
        session.commit()

    catalog = activity_work(service, owner, study["id"])
    assert {
        (item.target.id, item.source_task_id, item.source_question) for item in catalog.items
    } == {(key, source, "Original comparison") for key in ids}
    assert [a.id for a in catalog.activities] == [group["id"]]
    assert context_summary(service, owner, study["id"], head)["primary_activity_id"] == group["id"]
    directory = read(
        service,
        owner,
        study["id"],
        ActivityRead(activity_id=group["id"], sources=True),
        task_id=head,
    )
    assert {
        s["ref"]["id"] for s in directory["sources"] if s["ref"]["kind"] == "visualization"
    } == {ids[0]}
    assert directory["total"] == len(directory["sources"])
    tools = ResearchTools(service, config)
    ctx = tools.begin(owner, study["id"])
    ctx.task_id = head
    response = tools.call(ctx, "workspace.visualization.read", {"visualization_id": ids[1]})
    assert response.status == "error"
    assert response.error.code == "invalid_reference"
    with pytest.raises(NotFoundError):
        read_saved_evidence(service, owner, study["id"], "result:old", current_task_id=head)
    assert (
        read_saved_evidence(service, owner, study["id"], "result:old", current_task_id=source)[
            "tool"
        ]
        == "old"
    )
