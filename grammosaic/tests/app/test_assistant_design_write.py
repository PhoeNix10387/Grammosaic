"""Task-bound writes target editable plans without starting scientific work."""

import pytest

from grammosaic.app.storage import ResearchRecord, TaskRow
from grammosaic.errors import ConflictError
from grammosaic.research.objects import SaveWorkspacePlan
from tests.fixtures.measurements import source_materials
from tests.fixtures.modeling.additive_saved import saved as saved  # noqa: F401
from tests.fixtures.relationships import owned as owned  # noqa: F401
from tests.fixtures.requested_analysis import context, task
from tests.fixtures.requested_analysis import requested as requested  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


@pytest.mark.parametrize("change", [None, "stopped", "bag", "edited"])
def test_assistant_saves_specified_plan_and_preserves_unrelated_work(requested, change):
    o = requested
    source = task(o, has_plan=False)
    response_id = o.workspace_plan["definition"]["y_id"]
    with o.service.database.session() as session:
        session.get(TaskRow, source["id"]).status = "running"
        record = session.get(ResearchRecord, o.research["id"])
        materials = source_materials(
            session,
            record,
            [value["measurement"]["id"] for value in o.workspace_plan["variables"]],
            y_id=response_id,
            sha256="synthetic",
        )
        session.commit()
    root = f"/api/researches/{o.research['id']}"
    body = op(
        expected_version=o.workspace_plan["version"],
        variables=materials,
        definition={"y_id": response_id},
        question="Discuss choices",
    )
    if change:
        with o.service.database.session() as session:
            record = session.get(ResearchRecord, o.research["id"])
            if change == "stopped":
                row = session.get(TaskRow, source["id"])
                row.status = "stopped"
                row.generation += 1
            elif change == "bag":
                record.payload = {**record.payload, "bag": [{"id": "dplace:other", "sha256": "x"}]}
            else:
                record.payload = {
                    **record.payload,
                    "plans": [
                        {**p, "version": p["version"] + 1}
                        if p["id"] == o.workspace_plan["id"]
                        else p
                        for p in record.payload["plans"]
                    ],
                }
            session.commit()
    command = SaveWorkspacePlan(**body)

    def save():
        return o.actions.research.save_plan(
            o.owner,
            o.research["id"],
            command,
            o.workspace_plan["id"],
            task_context=context(source).model_dump(),
        )

    if change in {"stopped", "edited"}:
        with pytest.raises(ConflictError):
            save()
    else:
        result = save()
        assert result["id"] == o.workspace_plan["id"] and result["version"] == 2
        assert result["definition"]["y_id"] == body["definition"]["y_id"]
        assert result["definition"]["intercept_prior"] == {
            "version": "independent-gaussian-v1",
            "center": 0.0,
            "sd": 1.5,
        }
        assert save() == result
        with o.service.database.session() as session:
            row = session.get(TaskRow, source["id"])
            assert row.payload["saved_plans"][result["id"]] == {
                "generation": source["generation"],
                "value": result,
            }
    assert not o.service.executor.calls and not o.submitted
    assert o.b.patch(root + "/plans/" + o.workspace_plan["id"], json=body).status_code == 404
    assert o.a.get(root + "/actions/design-defaults").status_code == 200
    assert o.b.get(root + "/actions/design-defaults").status_code == 404
