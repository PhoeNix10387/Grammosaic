"""Replacing actual dialogue withdraws only work authorized by that input."""

# ruff: noqa: F401,F811
import pytest
from sqlalchemy import select, text

from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage
from grammosaic.errors import ConflictError
from grammosaic.storage.workspace import ResearchActivityRow, TaskRow
from tests.fixtures.assistant.actions import action_lab, clients, start  # noqa: F401
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.research_journey import journey
from tests.fixtures.workspace import op


def edit(lab, event_id, words="修订后继续"):
    return ReplaceUserMessage(**op(event_id=event_id, text=words))


@pytest.mark.parametrize(
    "status", ["queued", "running", "failed", "succeeded", "waiting_for_input"]
)
def test_replace_latest_user_message_in_same_research(action_lab, status):
    lab = action_lab
    store = lab.runtime.store
    original = start(lab, "original")
    earlier = start(lab, "latest", parent_id=original["id"])
    research_id = lab.research["id"]
    with store.database.session() as session:
        row = session.get(TaskRow, earlier["id"])
        row.status = status
        session.commit()
    summaries = {item.id: item for item in store.summaries(lab.owner, research_id)}
    assert summaries[original["id"]].editable_message is None
    edit_body = edit(lab, summaries[earlier["id"]].editable_message.event_id)
    new, retired = replace_message(store, lab.owner, research_id, edit_body)

    assert retired == {earlier["id"]}
    assert new["parent_id"] == original["id"]
    assert new["question"] == edit_body.text
    assert not store.write(earlier["id"], earlier["generation"], "result", {"text": "late"})
    assert replace_message(store, lab.owner, research_id, edit_body) == (new, set())
    assert set(item.id for item in store.summaries(lab.owner, research_id)) == {
        original["id"],
        new["id"],
    }
    with pytest.raises(ConflictError):
        replace_message(store, lab.owner, research_id, edit(lab, edit_body.event_id))


def test_restore_changed_activity_and_preserve_other_manual_work(action_lab):
    lab = action_lab
    store = lab.runtime.store
    research_id = lab.research["id"]
    source = start(lab, "edit a node")
    with store.database.session() as session:
        row = session.get(TaskRow, source["id"])
        row.status = "running"
        session.add(
            ResearchActivityRow(
                id="previous-node",
                research_id=research_id,
                parent_id=None,
                payload={"id": "previous-node", "title": "before", "question": ""},
            )
        )
        session.commit()
    with store.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        store.service.check_task(
            session,
            research_id,
            {"task_id": source["id"], "generation": 1},
        )
        node = session.get(ResearchActivityRow, "previous-node")
        node.payload = {**node.payload, "title": "after"}
        session.add(
            ResearchActivityRow(
                id="new-node",
                research_id=research_id,
                parent_id=None,
                payload={"id": "new-node", "title": "created", "question": ""},
            )
        )
        session.commit()
    with store.database.session() as session:
        node = session.get(ResearchActivityRow, "previous-node")
        node.payload = {**node.payload, "question": "independent manual field"}
        new = session.get(ResearchActivityRow, "new-node")
        new.payload = {**new.payload, "title": "manual retitle of dependent node"}
        session.commit()

    latest = store.summaries(lab.owner, research_id)[0].editable_message
    replace_message(store, lab.owner, research_id, edit(lab, latest.event_id))
    with store.database.session() as session:
        nodes = session.scalars(select(ResearchActivityRow)).all()
        assert len(nodes) == 1
        assert nodes[0].payload["title"] == "before"
        assert nodes[0].payload["question"] == "independent manual field"


def test_http_replaces_initial_question_and_omits_withdrawn_context(action_lab):
    from grammosaic.assistant.tasks.session import recent_history
    from grammosaic.storage.workspace import ResearchRecord

    lab = action_lab
    store = lab.runtime.store
    research_id = lab.research["id"]
    question = "original first question"
    source = start(lab, question, origin="initial_question")
    with store.database.session() as session:
        research = session.get(ResearchRecord, research_id)
        unattributed = {k: v for k, v in research.payload.items() if k != "title_origin"}
        research.payload = {**unattributed, "question": question, "title": question}
        session.commit()
    latest = store.summaries(lab.owner, research_id)[0].editable_message
    assert latest.text == question
    events_path = f"/api/researches/{research_id}/tasks/{source['id']}/events"
    before = lab.a.get(events_path)
    assert before.status_code == 200, before.text
    assert before.json()[0]["data"]["text"] == question
    assert "replacement_tracking" not in before.json()[0]
    response = lab.a.post(
        f"/api/researches/{research_id}/messages/replace",
        json=edit(lab, latest.event_id, "changed first question").model_dump(mode="json"),
    )
    assert response.status_code == 202, response.text
    revised = response.json()
    assert revised["origin"] == "initial_question"
    assert revised["input"]["question"] == "changed first question"
    assert revised["input"]["title"] == "未命名研究"
    assert question not in repr(
        recent_history(store.service, lab.owner, research_id, revised["id"])
    )
    assert lab.submitted[-1]["id"] == revised["id"]
    assert lab.a.get(events_path).status_code == 404


def test_untracked_older_messages_are_not_editable(action_lab):
    from grammosaic.storage.workspace import EventRow

    lab = action_lab
    store = lab.runtime.store
    research_id = lab.research["id"]
    source = start(lab, "previous installation input")
    latest = next(
        item.editable_message
        for item in store.summaries(lab.owner, research_id)
        if item.id == source["id"]
    )
    with store.database.session() as session:
        event = session.get(EventRow, latest.event_id)
        event.payload = {
            key: value for key, value in event.payload.items() if key != "replacement_tracking"
        }
        session.commit()
    assert all(item.editable_message is None for item in store.summaries(lab.owner, research_id))
    with pytest.raises(ConflictError, match="无法安全替换"):
        replace_message(store, lab.owner, research_id, edit(lab, latest.event_id))
    assert store.live(source["id"], source["generation"])


def test_replacement_cancels_host_continuation_and_hides_its_reply(action_lab):
    from grammosaic.assistant.tasks.session import recent_history
    from grammosaic.research.discussion import DiscussionUpdate
    from grammosaic.research.inquiry import current_items

    lab = action_lab
    store = lab.runtime.store
    research_id = lab.research["id"]
    source = start(lab, "old request")
    assert store.write(source["id"], 1, "progress", {}, status="running")
    assert store.write(source["id"], 1, "request_scope", {
        "mode": "research", "target": "old request", "products": [], "forbid": [],
    })
    with store.database.session() as session:
        row = session.get(TaskRow, source["id"])
        row.status = "succeeded"
        current = store.service.owned(session, lab.owner, research_id)
        child = lab.actions._continue(
            session,
            current,
            row,
            lab.owner,
            "finished background work",
            resources=row.payload["resources"],
            continuation_reason="background_work",
        )
        session.commit()
    assert store.write(
        child, 1, "result", {"text": "withdrawn result"}, status="succeeded",
        reply_direction=(DiscussionUpdate(action="open", text="Original direction"), {}),
    )
    latest = next(
        item.editable_message
        for item in store.summaries(lab.owner, research_id)
        if item.id == source["id"]
    )
    with store.database.session() as session:
        (item,) = current_items(session, research_id)
        assert item.origin.task_id == child
        assert item.origin.message_event_id == latest.event_id
    new, retired = replace_message(store, lab.owner, research_id, edit(lab, latest.event_id))
    assert retired == {source["id"], child}
    with store.database.session() as session:
        assert current_items(session, research_id) == []
    assert "withdrawn result" not in repr(
        recent_history(store.service, lab.owner, research_id, new["id"])
    )
    assert not store.write(child, 1, "result", {"text": "late reply"}, status="succeeded")




def test_manual_revision_of_turn_figure_is_withdrawn_with_original(action_lab):
    from grammosaic.storage.workspace import VisualizationRow

    lab = action_lab
    store = lab.runtime.store
    research_id = lab.research["id"]
    source = start(lab, "choose a visualization")
    with store.database.session() as session:
        row = session.get(TaskRow, source["id"])
        row.status = "running"
        session.commit()
    with store.database.session() as session:
        store.service.check_task(
            session,
            research_id,
            {"task_id": source["id"], "generation": 1},
        )
        session.add(
            VisualizationRow(
                id="turn-figure",
                research_id=research_id,
                operation_id="assistant-figure",
                payload={"id": "turn-figure", "title": "Original", "replaces": None},
            )
        )
        session.commit()
    with store.database.session() as session:
        session.add_all(
            [
                VisualizationRow(
                    id="retitled-figure",
                    research_id=research_id,
                    operation_id="manual-figure",
                    payload={
                        "id": "retitled-figure",
                        "title": "New title",
                        "replaces": "turn-figure",
                    },
                ),
                VisualizationRow(
                    id="separate-figure",
                    research_id=research_id,
                    operation_id="manual-other-figure",
                    payload={"id": "separate-figure", "title": "Keep", "replaces": None},
                ),
            ]
        )
        session.commit()
    latest = next(
        item.editable_message
        for item in store.summaries(lab.owner, research_id)
        if item.id == source["id"]
    )
    replace_message(store, lab.owner, research_id, edit(lab, latest.event_id))
    with store.database.session() as session:
        assert session.scalars(select(VisualizationRow.id)).all() == ["separate-figure"]


def test_manual_retitle_of_chart_on_older_code_run_is_withdrawn(action_lab):
    from hashlib import sha256

    from grammosaic.research.code import CodeArtifact, CodeRun
    from grammosaic.storage.workspace import CodeRunRow

    lab = action_lab
    store = lab.runtime.store
    research_id = lab.research["id"]
    source = start(lab, "add a chart")
    body = b"{}"
    name = "turn-chart.json"
    directory = (
        store.service.config.runtime_root
        / "code-runs"
        / research_id
        / "older-run"
        / "work"
        / "outputs"
    )
    directory.mkdir(parents=True)
    (directory / name).write_bytes(body)

    def artifact(name):
        return CodeArtifact(
            name=name,
            media_type="application/json",
            size=len(body),
            sha256=sha256(body).hexdigest(),
            url=f"/files/{name}",
        ).model_dump(mode="json")

    with store.database.session() as session:
        row = session.get(TaskRow, source["id"])
        row.status = "running"
        session.add(
            CodeRunRow(
                id="older-run",
                research_id=research_id,
                operation_id="prior-run",
                payload=CodeRun(
                    id="older-run",
                    research_id=research_id,
                    operation_id="prior-run",
                    created_at="2026-11-19T00:00:00Z",
                    title="Earlier calculation",
                    language="python",
                    code="pass",
                    status="succeeded",
                ).model_dump(mode="json") | {"artifacts": [artifact("older.csv")]},
            )
        )
        session.commit()
    with store.database.session() as session:
        store.service.check_task(session, research_id, {"task_id": source["id"], "generation": 1})
        run = session.get(CodeRunRow, "older-run")
        run.payload = {
            **run.payload,
            "artifacts": [
                *run.payload["artifacts"],
                artifact(name),
            ],
        }
        session.commit()
    with store.database.session() as session:
        run = session.get(CodeRunRow, "older-run")
        revised = {
            **artifact("retitled-chart.json"),
            "view": {
                "title": "Retitled chart",
                "chart": {
                    "kind": "bar",
                    "source": {"artifact_name": "older.csv"},
                    "x": "group",
                    "y": "value",
                },
                "replaces": {
                    "run_id": "older-run",
                    "artifact_name": name,
                }
            },
        }
        run.payload = {
            **run.payload,
            "artifacts": [
                *run.payload["artifacts"],
                revised,
                artifact("independent-chart.json"),
            ],
        }
        session.commit()
    latest = next(
        item.editable_message
        for item in store.summaries(lab.owner, research_id)
        if item.id == source["id"]
    )
    def revised_message(**selection):
        return ReplaceUserMessage(**op(
            event_id=latest.event_id,
            text="Read the earlier calculation",
            references=[{"kind": "code", "run_id": "older-run", **selection}],
        ))

    with pytest.raises(ConflictError, match="即将撤回"):
        replace_message(store, lab.owner, research_id, revised_message(artifact_name=name))
    replacement, _ = replace_message(store, lab.owner, research_id, revised_message())
    kept = ["older.csv", "independent-chart.json"]
    assert [
        item["name"] for item in replacement["references"][0]["value"]["artifacts"]
    ] == kept
    with store.database.session() as session:
        run = session.get(CodeRunRow, "older-run")
        assert [item["name"] for item in run.payload["artifacts"]] == kept


def test_replacement_of_free_text_reply_uses_the_original_question(action_lab):
    from grammosaic.app.research.action_contracts import ActionContext, PublishQuestion, UserChoice
    from grammosaic.assistant.workflows.runner import Decision
    from tests.fixtures.assistant.native import response as native_response

    lab = action_lab
    store = lab.runtime.store
    research_id = lab.research["id"]
    source = start(lab, "Ask about the material")
    with store.database.session() as session:
        row = session.get(TaskRow, source["id"])
        row.status = "waiting_for_input"
        session.commit()
    question = lab.actions.publish(
        lab.owner,
        research_id,
        PublishQuestion(
            **op(
                context={"task_id": source["id"], "generation": 1},
                question="How should we interpret blank fields?",
                blocking=True,
                options=[],
                gaps=["Source omits the meaning of blank cells"],
            )
        ),
    )
    answered = lab.actions.reply_user(
        lab.owner,
        research_id,
        UserChoice(
            **op(
                question_id=question["id"],
                outcome="free_text",
                text="Exclude these rows",
            )
        ),
    )
    first_answer = answered["continuation_task_id"]
    latest = next(
        item.editable_message
        for item in store.summaries(lab.owner, research_id)
        if item.id == first_answer
    )
    revised, _ = replace_message(
        store,
        lab.owner,
        research_id,
        edit(lab, latest.event_id, "Keep as missing"),
    )
    observed = []

    class Client:
        client = None

        async def respond(self, **kwargs):
            observed.append(kwargs)
            return native_response(
                Decision.model_validate(
                    {
                        "step": {"kind": "answer", "text": "The blanks stay missing."},
                    }
                )
            ), {"source": "synthetic_strict_response"}

        async def close(self):
            pass

    lab.runtime.client_factory = Client
    lab.runtime._execute(lab.owner, research_id, revised)
    assert observed
    value = store.get(lab.owner, research_id, revised["id"])
    assert value["status"] == "succeeded", value.get("error")
    state = lab.actions.state(
        lab.owner,
        research_id,
        ActionContext(
            task_id=revised["id"],
            generation=revised["generation"],
        ),
    )
    assert [item["text"] for item in state["choices"]] == ["Keep as missing"]
    assert not lab.actions.pending_questions(lab.owner, research_id)


def test_edit_message_restores_previous_working_script(action_lab):
    from grammosaic.research.code_workspace import read_file, save_file

    lab = action_lab
    store = lab.runtime.store
    rid = lab.research["id"]
    scope = store.service, lab.owner, rid
    initial = save_file(*scope, "model.py", text="x = 1")
    task = start(lab, "edit script")
    with store.database.session() as session:
        session.get(TaskRow, task["id"]).status = "running"
        session.commit()
    revision = save_file(
        *scope, "model.py", base_revision=initial["revision"], old_text="1", new_text="2",
        task_context={"task_id": task["id"], "generation": task["generation"]},
    )
    latest = next(
        item.editable_message for item in store.summaries(lab.owner, rid) if item.id == task["id"]
    )
    replace_message(store, lab.owner, rid, edit(lab, latest.event_id))
    assert read_file(*scope, "model.py")["revision"] == initial["revision"]
    assert read_file(*scope, "model.py", revision["revision"])["text"] == "x = 2"


@pytest.mark.parametrize(("decision", "next_generation"), [
    ("fulfilled", 2), ("superseded", 3), ("stopped", 3),
])
def test_replacing_resolving_reply_reopens_its_parent_with_new_generation(
    action_lab, decision, next_generation,
):
    lab = action_lab
    store = lab.runtime.store
    parent = start(lab, "核查语序和后置词")
    reply = start(lab, "在核查时一并解释分母")
    assert store.write(reply["id"], 1, "result", {
        "disposition": "answer", "interrupted_work_disposition": decision,
        "text": "两组均已核查。",
    }, status="succeeded")
    rid = lab.research["id"]
    summaries = {item.id: item for item in store.summaries(lab.owner, rid)}
    latest = summaries[reply["id"]].editable_message
    updated, _ = replace_message(store, lab.owner, rid, edit(lab, latest.event_id))
    reopened = store.get(lab.owner, rid, parent["id"])
    assert reopened["status"] == "queued"
    assert not reopened.get("work_resolution")
    assert updated["interrupted_work"] == {"task_id": parent["id"], "generation": next_generation}
    assert not store.write(parent["id"], 1, "result", {"text": "late"}, status="succeeded")


def test_edit_withdraws_its_question_revision_without_rewriting_another_question(action_lab):
    from grammosaic.research.inquiry import SaveInquiry, current_items, save

    lab = action_lab
    store = lab.runtime.store
    research_id = lab.research["id"]

    def ask(wording, context=None, **version):
        return save(
            store.service,
            lab.owner,
            research_id,
            SaveInquiry(**op(content={"kind": "question", "text": wording}, **version)),
            task_context=context,
        )

    original = ask("Original question")
    source = start(lab, "Change this wording")
    with store.database.session() as session:
        session.get(TaskRow, source["id"]).status = "running"
        session.commit()
    context = {"task_id": source["id"], "generation": 1}
    ask("Edited question", context, subject_id=original["id"], expected_version=1)
    ask("Question added in this turn", context)
    independent = ask("A different question")
    message = store.summaries(lab.owner, research_id)[0].editable_message
    replace_message(store, lab.owner, research_id, edit(lab, message.event_id))
    with store.database.session() as session:
        items = current_items(session, research_id)
        assert [i.model_dump(mode="json") for i in items] == [original, independent]


@pytest.mark.parametrize("delete_before_worker_returns", [False, True])
def test_replaced_question_with_same_script_discards_its_working_inputs(
    action_lab, delete_before_worker_returns
):
    from grammosaic.research import code, code_workspace
    from grammosaic.storage.workspace import CodeRunRow
    from tests.fixtures.workspace import ManualExecutor

    lab = action_lab
    store = lab.runtime.store
    rid = lab.research["id"]
    scope = store.service, lab.owner, rid
    queued = ManualExecutor()
    store.service.numerical_executor = queued
    initial = code_workspace.save_file(*scope, "reuse.py", text="print(5)")
    request = dict(
        title="study",
        language="python",
        workspace_snapshot={
            "entry": "reuse.py",
            "files": {"reuse.py": initial["revision"]},
        },
    )
    before = code.execute(*scope, code.CodeCommand(**op(**request, inputs={"n": 5})))
    task = start(lab, "rerun with a different value")
    with store.database.session() as session:
        session.get(TaskRow, task["id"]).status = "running"
        session.commit()
    retry = code.execute(
        *scope,
        code.CodeCommand(
            **op(**request, analysis_id=before.analysis_id, inputs={"n": 7}, background=True)
        ),
        task_context={"task_id": task["id"], "generation": task["generation"]},
    )
    assert code.working_copy_source(*scope, "reuse.py")[1] == retry.id
    latest = next(
        item.editable_message for item in store.summaries(lab.owner, rid) if item.id == task["id"]
    )
    replacement, _ = replace_message(store, lab.owner, rid, edit(lab, latest.event_id))
    if not delete_before_worker_returns:
        queued.run()
    assert code.working_copy_source(*scope, "reuse.py")[1] == before.id
    assert code.read_run(*scope, before.id).inputs == {"n": 5}
    with store.database.session() as session:
        assert session.get(CodeRunRow, retry.id) is None
    # A withdrawn run may no longer be listed but still has frozen inputs on disk.
    root = lab.config.runtime_root / "code-runs" / rid
    assert (root / retry.id / "input.json").is_file()
    assert store.write(
        replacement["id"], replacement["generation"], "result", {}, status="succeeded"
    )
    version = lab.a.get(lab.root).json()["version"]
    lab.a.request("DELETE", lab.root, json=op(expected_version=version)).raise_for_status()
    assert not root.exists()
    if delete_before_worker_returns:
        queued.run()
    assert not root.exists()
    assert lab.a.get(lab.root + "/code-runs/" + before.id).status_code == 404


def test_replacement_cannot_attach_a_variable_created_by_the_withdrawn_turn(journey):
    from grammosaic.research.objects import TransformMaterials
    from tests.fixtures.assistant.actions import finish

    lab = journey
    lab.runtime = lab.a.app.state.assistant
    store = lab.runtime.store
    scope = lab.owner, lab.research["id"]
    source = {"id": "dplace:X1", "sha256": lab.variables.cards["dplace:X1"]["sha256"]}
    bag = lab.a.post(lab.root + "/bag", json={"variables": [source]}).raise_for_status().json()
    task = start(lab, "把这列逐值加 3")
    with store.database.session() as session:
        session.get(TaskRow, task["id"]).status = "running"
        session.commit()
    result = lab.service.transform_materials(
        *scope,
        TransformMaterials(
            **op(
                input_variable_ids=[bag["materials"][0]["id"]],
                method={"kind": "affine", "offset": 3, "unit": "score"},
            )
        ),
        task_context={"task_id": task["id"], "generation": task["generation"]},
    )
    finish(lab, task)
    card = result["product"]["measurement"]
    product = lab.service.transform(*scope, card["id"])
    assert next(r.value for r in product.observations if r.object_id == "s3") == 6
    before = lab.service.get(*scope)
    (original,) = store.summaries(*scope)
    request = op(
        event_id=original.editable_message.event_id,
        text="请解释加工后的变量",
        references=[{"kind": "variable", "measurement": card}],
    )
    response = lab.a.post(lab.root + "/messages/replace", json=request)
    assert response.status_code == 409, response.text
    assert "即将撤回的加工变量" in response.text
    assert not lab.queued
    assert store.summaries(*scope) == [original]
    assert lab.service.get(*scope) == before
    assert lab.service.transform(*scope, card["id"]) == product
