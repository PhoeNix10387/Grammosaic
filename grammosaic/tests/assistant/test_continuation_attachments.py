"""Historical attachments survive continuation; new sends still check live state."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.research.contracts import CreateResearch
from grammosaic.app.storage import ResearchRecord, TaskRow
from grammosaic.assistant.tasks.actions import read_discussion
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskStore
from grammosaic.assistant.tools.types import Invocation
from grammosaic.errors import ConflictError
from grammosaic.research.objects import ResearchTrial, WorkspacePlan
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


@pytest.fixture(params=["plan", "exploration"])
def attached_study(tools, request):
    research = tools.service.command(
        "alice", "create", CreateResearch(operation_id=str(uuid4()), question="Original question")
    )
    with tools.service.database.session() as session:
        record = session.get(ResearchRecord, research["id"])
        plan = WorkspacePlan(id="plan", version=1, scope=None, question="Original question")
        trial = ResearchTrial.model_validate(
            dict(
                id="trial",
                version=1,
                variables=[
                    dict(
                        id="draft:x",
                        name="X",
                        measurement=dict(id="dplace:X", sha256="x"),
                        scope=dict(kind="society"),
                    )
                ],
                focus=dict(variable_ids=["draft:x"], sample_variables=None),
            )
        )
        record.payload = {
            **record.payload,
            "plans": [plan.model_dump(mode="json")],
            "trial": trial.model_dump(mode="json"),
        }
        session.commit()
    reference = (
        dict(kind="plan", plan_id="plan")
        if request.param == "plan"
        else dict(kind="exploration", query=dict(variables=["draft:x"]))
    )

    def change_workspace():
        with tools.service.database.session() as session:
            record = session.get(ResearchRecord, research["id"])
            payload = deepcopy(record.payload)
            payload["plans"][0].update(version=2, question="Changed question")
            payload["trial"]["version"] += 1
            payload["trial"]["variables"][0]["scope"]["society_areas"] = ["Changed area"]
            record.payload = payload
            session.commit()

    return SimpleNamespace(
        service=tools.service,
        store=TaskStore(tools.service, tools.config),
        research=research,
        reference=reference,
        change_workspace=change_workspace,
    )


def start(study):
    return study.store.command(
        "alice",
        study.research["id"],
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=study.research["version"],
            question="Discuss the attached original",
            references=[study.reference],
        ),
    )


def waiting(study, task):
    assert study.store.write(
        task["id"],
        task["generation"],
        "result",
        {"status": "needs_clarification", "question": "Continue?"},
        status="waiting_for_input",
    )
    return study.store.get("alice", study.research["id"], task["id"])


@pytest.mark.parametrize("action", ["reply", "continue"])
def test_inherited_attachments_keep_original_values_after_workspace_changes(attached_study, action):
    study = attached_study
    task = waiting(study, start(study))
    original = deepcopy(task["references"])
    study.change_workspace()
    resumed = study.store.command(
        "alice",
        study.research["id"],
        action,
        TaskCommand(
            operation_id=str(uuid4()),
            expected_version=task["version"],
            reply="Continue with the current workspace" if action == "reply" else "",
        ),
        task["id"],
    )
    assert resumed["generation"] == task["generation"] + 1
    assert resumed["references"] == original
    with study.service.database.session() as session:
        row = session.get(TaskRow, task["id"])
        assert row.payload["session_context"]["references"] == original
        # A reply refreshes live workspace independently of the historical attachment.
        if action == "reply":
            assert row.payload["input"]["plans"][0]["question"] == "Changed question"
    ctx = Invocation(
        "alice", study.research["id"], resumed["input"], references=resumed["references"]
    )
    evidence = read_discussion(None, ctx)
    assert evidence[0]["data"]["value"] == original[0]


@pytest.mark.parametrize("action", ["start", "reply"])
def test_new_attachments_changed_between_freeze_and_send_are_rejected(
    attached_study, monkeypatch, action
):
    from grammosaic.app.research import discussions

    study = attached_study
    task = waiting(study, start(study)) if action == "reply" else None
    freeze = discussions.freeze_reference

    def freeze_then_change(*args, **kwargs):
        snapshot = freeze(*args, **kwargs)
        study.change_workspace()
        return snapshot

    monkeypatch.setattr(discussions, "freeze_reference", freeze_then_change)
    with pytest.raises(ConflictError, match="附件.*变化"):
        if action == "start":
            start(study)
        else:
            study.store.command(
                "alice",
                study.research["id"],
                "reply",
                TaskCommand(
                    operation_id=str(uuid4()),
                    expected_version=task["version"],
                    reply="Discuss this newly attached object",
                    references=[study.reference],
                ),
                task["id"],
            )
    if task is not None:
        unchanged = study.store.get("alice", study.research["id"], task["id"])
        assert unchanged["generation"] == task["generation"]
        assert unchanged["status"] == "waiting_for_input"
        assert unchanged["references"] == task["references"]
