"""Reports preserve original bindings and saved contents without calculation."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from grammosaic.app.http import create_app
from grammosaic.app.reports import read_report, read_report_preview
from grammosaic.app.storage import (
    MemoryRow,
    RelationshipJobRow,
    RelationshipPlanRow,
    RelationshipRevisionRow,
)
from grammosaic.data.measurements.semantics import default_interpretation
from grammosaic.research.materials import material_for
from grammosaic.research.memory_contracts import MemoryEntry
from tests.fixtures.measurements import adopt_frozen_materials
from tests.fixtures.measurements import definition as measurement_definition
from tests.fixtures.relationships import clients as clients  # noqa: F401
from tests.fixtures.relationships import owned as owned  # noqa: F401
from tests.fixtures.relationships import saved as saved  # noqa: F401
from tests.fixtures.requested_analysis import design_from_specification
from tests.fixtures.workspace import ORIGIN, op


@pytest.fixture
def report_study(owned, monkeypatch):
    o = owned
    research = o.service.research
    monkeypatch.setattr(research.evidence, "measurements", lambda values: None)
    design = design_from_specification(o.plan["specification"])
    design.pop("scope")
    variables = [
        material_for(
            {
                "measurement": {"id": value, "sha256": "synthetic"},
                "name": value,
                "scope": {"kind": "language" if value == design["y_id"] else "society"},
            }
        )
        for value in (design["y_id"], *[term["variable_id"] for term in design["terms"]])
    ]
    monkeypatch.setattr(
        research.evidence,
        "cards",
        {v["measurement"]["id"]: v["measurement"] for v in variables},
    )
    with research.database.session() as session:
        record = research.owned(session, o.owner, o.research["id"])
        input_job = session.get(RelationshipJobRow, "input-job")
        directory = research.config.runtime_root / input_job.binding["directory"]
        metadata = json.loads((directory / "input.json").read_text())
        definitions = {
            value["id"]: value for value in json.loads((directory / "codebooks.json").read_text())
        }
        # Reuse the exact synthetic scientific meanings from the saved analysis.
        adopt_frozen_materials(
            session,
            record,
            variables,
            definitions,
            {
                key: value["interpretations"]
                for key, value in metadata["measurement_readings"].items()
            },
        )
        record.payload = {
            **record.payload,
            "materials": variables,
            "bag": [item["id"] for item in variables],
        }
        session.commit()
    root = f"/api/researches/{o.research['id']}"
    response = o.a.post(
        root + "/plans",
        json=op(
            title="Original adopted choices",
            variables=variables,
            definition=design,
        ),
    )
    assert response.status_code == 200, response.text
    plan = response.json()
    # Attach the already saved synthetic analysis to its adopted workspace content.
    # No preparation, numerical input construction or fitting occurs here.
    with research.database.session() as session:
        record = research.owned(session, o.owner, o.research["id"])
        original = {**plan, "analysis_plan_id": o.plan["id"]}
        research.replace_plan(record, original)
        for row in (
            session.get(RelationshipPlanRow, o.plan["id"]),
            session.get(RelationshipRevisionRow, (o.plan["id"], 1)),
        ):
            row.payload = {**row.payload, "workspace_plan": original}
        session.commit()
    return SimpleNamespace(o=o, root=root, plan=original, research=research)


def note(study, identity, text, *, revision=1, action="note", supersedes=None):
    o = study.o
    value = MemoryEntry(
        id=identity,
        kind="researcher_note",
        text=text,
        content=text,
        action=action,
        supersedes=supersedes,
        bindings=[
            {
                "analysis_plan": o.plan["id"],
                "analysis_revision": 1,
                "analysis_input_job": "input-job",
                "analysis_input_id": o.input_id,
                "analysis_result": "saved-result",
                "analysis_content_result_id": o.result_id,
            }
        ],
    )
    with study.research.database.session() as session:
        session.add(
            MemoryRow(
                id=identity,
                research_id=o.research["id"],
                revision=revision,
                payload=value.model_dump(mode="json"),
            )
        )
        session.commit()


def generate(study):
    response = study.o.a.post(study.root + "/report", json={"plan_id": study.plan["id"]})
    assert response.status_code == 200, response.text
    preview = response.json()
    assert "materials" not in preview
    return read_report(
        study.research, study.o.owner, study.o.research["id"], preview["id"]
    ).model_dump(mode="json")


def test_changed_x_keeps_original_results_and_explanation(report_study):
    f = report_study
    note(f, "original-explanation", "Original result explanation")
    definition = deepcopy(f.plan["definition"])
    original_x = definition["terms"][0]["variable_id"]
    definition["terms"][0]["variable_id"] = "dplace:new-x"
    replacement = material_for(
        {
            "measurement": {"id": "dplace:new-x", "sha256": "new"},
            "name": "Changed X",
            "scope": {"kind": "society"},
        }
    )
    f.research.evidence.cards["dplace:new-x"] = replacement["measurement"]
    with f.research.database.session() as session:
        record = f.research.owned(session, f.o.owner, f.o.research["id"])
        replacement_definition = measurement_definition(
            "dplace:new-x", name="Changed X", kind="society"
        )
        adopt_frozen_materials(
            session,
            record,
            [replacement],
            {replacement_definition.id: replacement_definition},
            {replacement_definition.id: [default_interpretation(replacement_definition)]},
        )
        record.payload = {
            **record.payload,
            "materials": [*record.payload["materials"], replacement],
            "bag": [*record.payload["bag"], replacement["id"]],
        }
        session.commit()
    response = f.o.a.patch(
        f.root + "/plans/" + f.plan["id"],
        json=op(
            expected_version=1,
            title="Changed X, not run",
            definition=definition,
            variables=[
                *[
                    value
                    for value in f.plan["variables"]
                    if value["measurement"]["id"] != original_x
                ],
                replacement,
            ],
        ),
    )
    assert response.status_code == 200, response.text
    assert response.json()["analysis_plan_id"] is None
    report = generate(f)
    materials = report["materials"]
    assert materials["plans"][0]["definition"]["terms"][0]["variable_id"] == "dplace:new-x"
    analysis = materials["analyses"][0]
    assert analysis["plan"]["workspace_plan"] == f.plan
    assert analysis["plan"]["specification"] == f.o.plan["specification"]
    assert {job["input_id"] for job in analysis["jobs"]} == {f.o.input_id}
    assert materials["results"][0]["content_result_id"] == f.o.result_id
    explanation = next(
        item for item in materials["records"] if item["id"] == "original-explanation"
    )
    assert explanation["bindings"][0]["analysis_plan"] == f.o.plan["id"]
    assert explanation["bindings"][0]["analysis_content_result_id"] == f.o.result_id
    assert "Original result explanation" in report["html"]
    assert "当前采用内容尚未执行" in report["html"]
    assert "已保存分析：Original adopted choices" in report["html"]
    assert f.o.input_id not in report["html"]
    assert not f.o.service.executor.calls


def test_report_survives_restart_and_later_research_changes(report_study):
    f = report_study
    note(f, "first", "Original interpretation")
    report = generate(f)
    note(f, "correction", "Later correction", revision=2, action="correct", supersedes="first")
    response = f.o.a.patch(
        f.root + "/plans/" + f.plan["id"],
        json=op(
            expected_version=1,
            title="Later title",
            variables=f.plan["variables"],
            definition=f.plan["definition"],
        ),
    )
    assert response.status_code == 200, response.text
    current = f.o.a.get(f.root).json()
    response = f.o.a.patch(
        f.root,
        json=op(
            expected_version=current["version"],
            title=current["title"],
            question=current["question"],
            notes="Later notes",
        ),
    )
    assert response.status_code == 200, response.text
    app = create_app(f.o.config)
    try:
        with TestClient(app, headers=ORIGIN) as restarted:
            response = restarted.post(
                "/api/auth/login", json={"username": "user_a", "password": "password123"}
            )
            assert response.status_code == 200, response.text
            restored = restarted.get(f.root + "/reports/" + report["id"])
            assert restored.status_code == 404, restored.text
            original = read_report_preview(
                app.state.actions.research,
                f.o.owner,
                f.o.research["id"],
                report["id"],
                include_drafts=True,
            )
            assert original.model_dump() == {
                key: value for key, value in report.items() if key != "materials"
            }
            assert restarted.get(f.root + "/reports").json() == []
    finally:
        app.state.database.dispose()
    assert not f.o.service.executor.calls


def test_saved_reports_are_account_and_research_scoped(report_study):
    f = report_study
    report = generate(f)
    other = f.o.a.post("/api/researches", json=op(title="Other research")).json()
    path = f.root + "/reports/" + report["id"]
    assert f.o.b.get(path).status_code == 404
    assert f.o.b.get(f.root + "/reports").status_code == 404
    assert f.o.b.post(f.root + "/report", json={}).status_code == 404
    assert f.o.a.get(f"/api/researches/{other['id']}/reports/{report['id']}").status_code == 404
    assert f.o.a.get(f"/api/researches/{other['id']}/reports").json() == []
    assert f.o.a.post(f.root + "/report", json={"plan_id": "missing"}).status_code == 404


def test_report_uses_current_corrections_and_retirement_reasons(report_study):
    f = report_study
    note(f, "first", "Superseded original claim")
    note(
        f, "corrected", "Revised supported claim", revision=2, action="correct", supersedes="first"
    )
    report = generate(f)
    records = {item["id"]: item for item in report["materials"]["records"]}
    assert "first" not in records
    assert records["corrected"]["action"] == "correct"
    assert "Superseded original claim" not in report["html"]
    assert "Revised supported claim" in report["html"]
    note(
        f,
        "retired",
        "Insufficient evidence; claim withdrawn",
        revision=3,
        action="retire",
        supersedes="corrected",
    )
    retired = generate(f)
    records = {item["id"]: item for item in retired["materials"]["records"]}
    assert "first" not in records and "corrected" not in records
    assert records["retired"]["action"] == "retire"
    assert "Revised supported claim" not in retired["html"]
    assert "Insufficient evidence; claim withdrawn" in retired["html"]
    assert not f.o.service.executor.calls


def test_assistant_progress_report_replay_and_task_guard(report_study, monkeypatch):
    from unittest.mock import Mock

    from grammosaic.app.reports import generate_report
    from grammosaic.errors import ConflictError

    study = report_study
    check = Mock()
    monkeypatch.setattr(study.research, "check_task", check)
    context = {"task_id": "synthetic-task", "generation": 1}
    kwargs = {"task_context": context, "operation_id": "saved-progress-operation"}
    report = generate_report(
        study.research, study.o.service, study.o.owner, study.o.research["id"], **kwargs
    )
    replay = generate_report(
        study.research, study.o.service, study.o.owner, study.o.research["id"], **kwargs
    )
    assert replay.id == report.id
    assert replay.html == report.html
    assert check.call_count == 3  # initial, commit, replay initial
    check.side_effect = ConflictError("Task stopped")
    with pytest.raises(ConflictError, match="Task stopped"):
        generate_report(
            study.research, study.o.service, study.o.owner, study.o.research["id"], **kwargs
        )


def test_assistant_progress_report_stop_during_render_prevents_save(report_study, monkeypatch):
    from unittest.mock import Mock

    from grammosaic.app.reports import generate_report, list_reports
    from grammosaic.errors import ConflictError

    study = report_study
    monkeypatch.setattr(
        study.research, "check_task", Mock(side_effect=[None, ConflictError("Task stopped")])
    )
    with pytest.raises(ConflictError, match="Task stopped"):
        generate_report(
            study.research,
            study.o.service,
            study.o.owner,
            study.o.research["id"],
            task_context={"task_id": "synthetic", "generation": 1},
            operation_id="stopped-progress-operation",
        )
    assert list_reports(study.research, study.o.owner, study.o.research["id"]) == []
