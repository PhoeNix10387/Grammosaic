"""Immutable report snapshots and replay boundaries on the shared research service."""

from types import SimpleNamespace

import pytest

from grammosaic.app.reports import generate_report, read_report
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.storage.workspace import MemoryRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import clients as clients


@pytest.fixture
def report_study(action_lab):
    return SimpleNamespace(o=action_lab, research=action_lab.service, root=action_lab.root)


def generate(study):
    owner = study.o.owner
    rid = study.o.research["id"]
    generated = generate_report(study.research, owner, rid)
    return read_report(study.research, owner, rid, generated.id).model_dump(mode="json")


def test_saved_snapshot_read_after_restart_without_reinterpreting_later_changes(report_study):
    from grammosaic.errors import NotFoundError
    from grammosaic.platform.database import Database
    from grammosaic.research.workspace import ResearchService
    from tests.fixtures.workspace import create

    o = report_study.o
    note(report_study, "first", "Earlier reading")
    original = generate(report_study)
    note(report_study, "later", "Updated reading", revision=2, action="correct", supersedes="first")
    other = create(o.a)
    fresh = Database(str(o.service.database.engine.url))
    try:
        service = ResearchService(fresh, None, config=o.config)
        rid = original["research_id"]
        assert (
            read_report(service, o.owner, rid, original["id"]).model_dump(mode="json") == original
        )
        for user, study in [(o.owner, other["id"]), ("different-owner", rid)]:
            with pytest.raises(NotFoundError):
                read_report(service, user, study, original["id"])
        assert o.a.get(o.root + "/reports").json() == []
        assert o.a.get(o.root + "/reports/" + original["id"]).status_code == 404
        assert o.b.get(o.root + "/reports").status_code == 404
    finally:
        fresh.dispose()


def note(study, identity, text, *, revision=1, action="note", supersedes=None):
    o = study.o
    value = MemoryEntry(
        id=identity,
        kind="researcher_note",
        text=text,
        content=text,
        action=action,
        supersedes=supersedes,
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


def test_assistant_progress_report_replay_and_task_guard(report_study, monkeypatch):
    from unittest.mock import Mock

    from grammosaic.app.reports import generate_report
    from grammosaic.errors import ConflictError

    study = report_study
    task = SimpleNamespace(payload={"request": {"requested_output": "report"}})
    check = Mock(return_value=task)
    monkeypatch.setattr(study.research, "check_task", check)
    context = {"task_id": "synthetic-task", "generation": 1}
    kwargs = {"task_context": context, "operation_id": "saved-progress-operation"}
    report = generate_report(study.research, study.o.owner, study.o.research["id"], **kwargs)
    replay = generate_report(study.research, study.o.owner, study.o.research["id"], **kwargs)
    assert replay.id == report.id
    assert replay.html == report.html
    assert check.call_count == 3  # initial, commit, replay initial
    check.side_effect = ConflictError("Task stopped")
    with pytest.raises(ConflictError, match="Task stopped"):
        generate_report(study.research, study.o.owner, study.o.research["id"], **kwargs)


def test_progress_report_cannot_commit_after_scope_changes_to_read_only(report_study, monkeypatch):
    from unittest.mock import Mock

    from grammosaic.app.reports import list_reports
    from grammosaic.errors import InvalidAuthorizationError

    study = report_study
    initial = SimpleNamespace(payload={"request": {"requested_output": "report"}})
    revised = SimpleNamespace(payload={
        "operation_scope": {"mode": "read", "target": "the table", "products": [], "forbid": []}
    })
    monkeypatch.setattr(study.research, "check_task", Mock(side_effect=[initial, revised]))
    with pytest.raises(InvalidAuthorizationError, match="report"):
        generate_report(
            study.research, study.o.owner, study.o.research["id"],
            task_context={"task_id": "synthetic", "generation": 1},
            operation_id="revised-progress-operation",
        )
    assert list_reports(study.research, study.o.owner, study.o.research["id"]) == []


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
            study.o.owner,
            study.o.research["id"],
            task_context={"task_id": "synthetic", "generation": 1},
            operation_id="stopped-progress-operation",
        )
    assert list_reports(study.research, study.o.owner, study.o.research["id"]) == []
