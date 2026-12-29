"""Historical attachments survive continuation; new sends still check live state."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.actions import read_discussion
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskStore
from grammosaic.assistant.tools.types import Invocation
from grammosaic.errors import ConflictError
from grammosaic.research.objects import SelectMaterialCategories
from grammosaic.research.workbench.state import CreateResearch
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401
from tests.fixtures.measurements import definition, install_definitions


@pytest.fixture
def attached_study(tools, monkeypatch):
    research = tools.service.command(
        "alice", "create", CreateResearch(operation_id=str(uuid4()), question="Original question")
    )
    install_definitions(
        tools.service, monkeypatch, {"dplace:X": definition("dplace:X", kind="society")}
    )
    research = tools.service.add_variables(
        "alice", research["id"], [{"id": "dplace:X", "sha256": "x"}]
    )
    material = research["materials"][0]
    reference = dict(kind="exploration", query=dict(variables=[material["id"]]))

    def change_workspace():
        tools.service.select_material_categories(
            "alice", research["id"],
            SelectMaterialCategories(
                operation_id=str(uuid4()), material_id=material["id"], included_codes=["a"]
            ),
        )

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


def test_editing_message_reuses_exact_material_and_exploration(attached_study):
    from grammosaic.assistant.tasks.replacement import replace_message
    from grammosaic.assistant.tasks.store import ReplaceUserMessage

    study = attached_study
    rid = study.research["id"]
    material = study.research["materials"][0]
    sent = study.store.command(
        "alice", rid, "start",
        StartTask(
            operation_id=str(uuid4()), expected_version=study.research["version"],
            question="Read the original versions",
            references=[dict(kind="material", material_id=material["id"]), study.reference],
        ),
    )
    study.change_workspace()
    summary, = study.store.summaries("alice", rid)
    edit = summary.editable_message
    assert [item.request for item in summary.references] == edit.references
    assert edit.references[0].adoption_digest == material["adoption"]["digest"]
    assert edit.references[1].query.model_dump(mode="json") == sent["references"][1]["read_query"]
    revised, _ = replace_message(
        study.store, "alice", rid, ReplaceUserMessage(
            operation_id=str(uuid4()), event_id=edit.event_id,
            text="Check those same versions again", references=edit.references,
        ),
    )
    assert revised["references"][0]["value"] == sent["references"][0]["value"]
    assert revised["references"][1]["read_query"] == sent["references"][1]["read_query"]
    assert study.service.get("alice", rid)["materials"][0]["included_codes"] == ["a"]


@pytest.mark.parametrize("kind", ["material", "exploration", "processing_draft"])
def test_viewing_pins_reading_only_and_survives_followup(attached_study, kind):
    from grammosaic.assistant.tasks.discussion_scope import previous_subject

    study = attached_study
    rid = study.research["id"]
    material = study.research["materials"][0]
    if kind == "processing_draft":
        view = dict(kind=kind, draft=dict(
            variables=[{**material, "included_codes": ["b"]}],
            focus={"variable_ids": [material["id"]]},
        ))
    elif kind == "exploration":
        view = study.reference
    else:
        view = dict(kind=kind, material_id=material["id"])
    sent = study.store.command(
        "alice", rid, "start",
        StartTask(
            operation_id=str(uuid4()), expected_version=study.research["version"],
            question="Read this view", viewing=view,
        ),
    )
    assert not sent["references"]
    study.change_workspace()
    with study.service.database.session() as session:
        parent = session.get(TaskRow, sent["id"])
        child = SimpleNamespace(research_id=rid, payload={"owner": parent.payload["owner"]})
        reader, = previous_subject(child, parent, session=session)["readers"]
    if kind == "material":
        assert reader["arguments"]["adoption_digest"] == material["adoption"]["digest"]
    else:
        pinned = reader["arguments"]["query"]["input_materials"][0]
        assert pinned["adoption"] == material["adoption"]
        if kind == "processing_draft":
            assert reader["tool"] == "exploration.read"
            assert pinned["included_codes"] == ["b"]


def test_viewing_a_draft_never_drops_unresolved_sample_columns(attached_study):
    from grammosaic.assistant.tasks.discussion_scope import previous_subject, prior_readers

    study = attached_study
    rid = study.research["id"]
    item = study.research["materials"][0]
    other = {**item, "id": "draft:second", "adoption": None}
    sent = study.store.command(
        "alice", rid, "start",
        StartTask(
            operation_id=str(uuid4()), expected_version=study.research["version"],
            question="Discuss the denominator",
            viewing=dict(kind="processing_draft", draft=dict(
                variables=[item, other],
                focus=dict(variable_ids=[item["id"]], sample_variables=[item["id"], other["id"]]),
            )),
        ),
    )
    assert not sent["references"]
    with study.service.database.session() as session:
        parent = session.get(TaskRow, sent["id"])
        child = SimpleNamespace(research_id=rid, payload={"owner": parent.payload["owner"]})
        subject = previous_subject(child, parent, session=session)
        assert [target["id"] for target in subject["targets"]] == [item["id"]]
        assert not prior_readers(subject)


def test_unavailable_view_never_inherits_an_older_reader(attached_study):
    study = attached_study
    parent = start(study)
    rid = study.research["id"]
    task = study.store.command(
        "alice", rid, "start",
        StartTask(
            operation_id=str(uuid4()), expected_version=study.service.get("alice", rid)["version"],
            question="Inspect this page", parent_id=parent["id"],
            viewing=dict(kind="exploration", query=dict(variables=["unavailable"])),
        ),
    )
    assert not task.get("viewing") and not task["references"]
    with study.service.database.session() as session:
        row = session.get(TaskRow, task["id"])
        assert not row.payload["session_context"].get("previous_subject")


def test_draft_without_adoption_reopens_message_only(attached_study):
    from grammosaic.assistant.tasks.discussion_scope import previous_subject

    study = attached_study
    rid = study.research["id"]
    item = {**study.research["materials"][0], "adoption": None}
    task = study.store.command(
        "alice", rid, "start",
        StartTask(
            operation_id=str(uuid4()), expected_version=study.research["version"],
            question="Discuss this unsaved draft",
            references=[dict(kind="processing_draft", draft=dict(
                variables=[item], focus=dict(variable_ids=[item["id"]]),
            ))],
        ),
    )
    assert task["references"][0]["read_query"] is None
    with study.service.database.session() as session:
        parent = session.get(TaskRow, task["id"])
        child = SimpleNamespace(research_id=rid, payload={"owner": parent.payload["owner"]})
        subject = previous_subject(child, parent, session=session)
        assert subject["targets"] == []
        assert subject["readers"] == [{
            "tool": "workspace.activity.source",
            "arguments": {"kind": "message", "id": str(parent.payload["user_message_event_id"])},
        }]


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
            assert row.payload["input"]["materials"][0]["included_codes"] == ["a"]
            assert original[0]["read_query"]["input_materials"][0]["included_codes"] is None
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
