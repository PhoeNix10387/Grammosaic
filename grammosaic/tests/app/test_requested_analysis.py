"""Trusted shared start around actual user messages; saved fixtures and manual queues only."""

import shutil
from types import SimpleNamespace

import pytest

from grammosaic.app.relationships.contracts import ReviseSpecification, StopJob
from grammosaic.app.research import action_contracts as c
from grammosaic.app.storage import (
    AttemptRow,
    RelationshipJobRow,
    RelationshipPlanRow,
    ResearchRecord,
    TaskRow,
)
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.modeling.methods import additive_service
from grammosaic.research.objects import SaveWorkspacePlan
from tests.fixtures.modeling.additive_saved import saved as saved  # noqa: F401
from tests.fixtures.relationships import owned as owned  # noqa: F401
from tests.fixtures.requested_analysis import context, task  # noqa: F401
from tests.fixtures.requested_analysis import requested as requested
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def command(o, source, **patch):
    message = o.actions.user_request(o.owner, o.research["id"], context(source))
    return c.StartRequestedAnalysis(
        **op(
            context={
                **context(source).model_dump(),
                "user_message_event_id": message.event_id,
                "workspace_plan_id": o.workspace_plan["id"],
                "workspace_plan_version": o.workspace_plan["version"],
                **patch,
            }
        )
    )


def start(o, request):
    return o.actions.start_requested(o.owner, o.research["id"], request)


@pytest.mark.parametrize("change", [None, "external", "stopped", "other-task", "generation"])
def test_same_turn_saved_design_is_an_exact_start_source(requested, monkeypatch, change):
    from grammosaic.app.storage import PreparationRow

    o = requested
    source = task(o, has_plan=False, question="完善附件方案并运行。")
    other = None
    if change == "other-task":
        original = o.workspace_plan
        other = task(o, attach=False)
        o.workspace_plan = original
    with o.service.database.session() as session:
        session.get(TaskRow, source["id"]).status = "running"
        session.commit()
    design = {**o.workspace_plan["definition"], "intercept_prior": {"center": 0.25, "sd": 1.5}}
    saved = o.actions.research.save_plan(
        o.owner,
        o.research["id"],
        SaveWorkspacePlan(
            **op(
                expected_version=1,
                title=o.workspace_plan["title"],
                variables=o.workspace_plan["variables"],
                definition=design,
            )
        ),
        o.workspace_plan["id"],
        task_context=context(source).model_dump(),
    )
    assert saved["version"] == 2 and saved["analysis_plan_id"] is None
    request = command(o, source, workspace_plan_version=saved["version"])
    if change == "other-task":
        source = other
        request.context.task_id = source["id"]
        request.context.user_message_event_id = o.actions.user_request(
            o.owner, o.research["id"], context(source)
        ).event_id
    elif change:
        with o.service.database.session() as session:
            row = session.get(TaskRow, source["id"])
            if change == "stopped":
                row.status = "stopped"
            elif change == "generation":
                row.payload = {
                    **row.payload,
                    "saved_plans": {
                        saved["id"]: {"generation": 0, "value": saved},
                    },
                }
            else:
                record = session.get(ResearchRecord, o.research["id"])
                record.payload = {
                    **record.payload,
                    "plans": [
                        {
                            **p,
                            "version": p["version"] + 1,
                            "definition": o.workspace_plan["definition"],
                        }
                        for p in record.payload["plans"]
                    ],
                }
            session.commit()
    queued = []
    preparations = o.service.preparations
    # Unrestricted synthetic material scopes need no installed classification or Area data.
    monkeypatch.setattr(preparations.assets, "ready", lambda: SimpleNamespace())

    def prepare(session, owner, rid, command):
        assert command.workspace_plan_id == saved["id"]
        row = session.get(PreparationRow, "preparation-job")
        row.status = "queued"
        row.payload = {**row.payload, "status": "queued"}
        return row.payload, True

    monkeypatch.setattr(preparations, "create_in_session", prepare)
    monkeypatch.setattr(preparations, "dispatch", lambda job: queued.append(job))
    if change:
        with pytest.raises(ConflictError):
            start(o, request)
        assert not queued
    else:
        receipt = start(o, request)
        assert receipt["user_message_event_id"] == request.context.user_message_event_id
        assert receipt["preparation"]["status"] == "queued" and len(queued) == 1
        assert (
            o.actions.research.plan(o.owner, o.research["id"], saved["id"])["preparation_job_id"]
            == queued[0]["id"]
        )


@pytest.mark.parametrize("state", ["ready", "changed", "incomplete", "unattached"])
def test_start_uses_the_explicit_original_workspace_plan(requested, state):
    o = requested
    source = task(o, attach=state != "unattached")
    request = command(o, source)
    if state == "unattached":
        request.context.workspace_plan_id = "nonexistent-explicit-plan"
    if state in {"changed", "incomplete"}:
        with o.service.database.session() as session:
            record = session.get(ResearchRecord, o.research["id"])
            record.payload = {
                **record.payload,
                "plans": [
                    {
                        **p,
                        "version": p["version"] + 1,
                        "definition": {}
                        if state == "incomplete"
                        else {
                            **p["definition"],
                            "intercept_prior": {"center": 0.25, "sd": 1.5},
                        },
                    }
                    if p["id"] == o.workspace_plan["id"]
                    else p
                    for p in record.payload["plans"]
                ],
            }
            session.commit()
    if state != "ready":
        with pytest.raises(ConflictError):
            start(o, request)
        assert not o.service.executor.calls
    else:
        receipt = start(o, request)
        assert receipt["plan"]["id"] == o.plan["id"]
        assert start(o, request) == receipt
        assert len(o.service.executor.calls) == 1


def test_requested_start_reuses_plan_runs_once_and_closes_original_generation(
    requested, monkeypatch
):
    o = requested
    source = task(o)
    request = command(o, source)
    # Exercise the path where a compiled design has no ready numerical input yet.
    # Benign title/view and current skill changes never redirect that target.
    with o.service.database.session() as session:
        o.service._update(session.get(RelationshipJobRow, "input-job"), "stopped")
        research = session.get(ResearchRecord, o.research["id"])
        research.version += 1
        research.payload = {**research.payload, "title": "Renamed"}
        research.view = {**research.view, "center": "exploration", "analysis_plan": None}
        session.commit()
    monkeypatch.setattr(o.runtime.store, "resources", lambda: {"skill": "new-version"})
    receipt = start(o, request)
    assert receipt["action"] == "start"
    assert receipt["user_message_event_id"] == request.context.user_message_event_id
    assert receipt["plan"] == o.plan
    job = receipt["job"]
    assert job["status"] == "queued" and job["run_requested"] is True
    assert len(o.service.executor.calls) == 1
    assert not o.submitted
    assert start(o, request) == receipt
    with pytest.raises(ConflictError, match=receipt["id"]):
        start(o, request.model_copy(update={"operation_id": op()["operation_id"]}))
    assert len(o.service.executor.calls) == 1
    assert not o.submitted
    previous = o.runtime.store.get(o.owner, o.research["id"], source["id"])
    assert previous["status"] == "stopped" and previous["generation"] == 2
    assert not o.runtime.store.write(source["id"], 1, "message", {"text": "late"})
    with o.service.database.session() as session:
        job_row = session.get(RelationshipJobRow, job["id"])
        delegation_id = job_row.binding["delegation_id"]
        value = next(
            value
            for value in session.get(ResearchRecord, o.research["id"]).payload["delegations"]
            if value["id"] == delegation_id
        )
        assert value["status"] == "waiting"
        assert value["waiting"] == {"kind": "input", "id": job["id"], "generation": 1}

    monkeypatch.setattr(
        "grammosaic.data.samples.frozen_review.FrozenPreparationReader.open",
        lambda *args, **kwargs: SimpleNamespace(
            binding=lambda: SimpleNamespace(
                catalog_context_id=o.plan["preparation"]["catalog_context_id"]
            )
        ),
    )

    def prepare(source, catalog, specification, directory, **kwargs):
        assert specification == o.plan["specification"]
        shutil.copytree(o.input_dir, directory)

    def fit(source, directory, **kwargs):
        assert (
            kwargs["authorization_note"]
            == f"用户请求开始分析（原消息 {request.context.user_message_event_id}）"
        )
        shutil.copytree(o.run_dir, directory)

    monkeypatch.setattr(additive_service, "prepare_saved", prepare)
    monkeypatch.setattr(additive_service, "fit_saved", fit)
    # This lifecycle test reuses saved numerical files; diagnostic calculation is separate.
    monkeypatch.setattr("grammosaic.modeling.methods.loo.calculate_loo", lambda *a, **k: None)
    monkeypatch.setattr(
        "grammosaic.modeling.methods.category_probabilities.produce_category_probabilities",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(o.service, "calculate_ess", lambda *a: None)
    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_for_run", lambda *a: None
    )
    o.service.work(job["id"], 1)
    ready = o.service.job(o.owner, o.research["id"], job["id"])
    assert ready["status"] == "ready" and ready["run_job_id"]
    # Input completion advances the numerical chain before an explanation is scheduled.
    assert not o.submitted
    with o.service.database.session() as session:
        run = session.get(RelationshipJobRow, ready["run_job_id"])
        assert run.binding["delegation_id"] == delegation_id
    o.service.work(ready["run_job_id"], 1)
    assert o.service.job(o.owner, o.research["id"], ready["run_job_id"])["status"] == "succeeded"
    assert len(o.service.executor.calls) == 2
    assert len(o.submitted) == 1
    child = o.submitted[0]
    assert child["references"][0]["analysis_plan"]["id"] == o.plan["id"]
    assert child["references"][0]["analysis_plan"]["revision"] == 1
    assert child["delegated_request"]["text"] == source["question"]
    with pytest.raises(ConflictError, match="真实用户消息"):
        o.actions.user_request(o.owner, o.research["id"], context(child))

    assert child["delegation_id"] == delegation_id and child["background_delivery"]
    with o.service.database.session() as session:
        value = next(
            value
            for value in session.get(ResearchRecord, o.research["id"]).payload["delegations"]
            if value["id"] == delegation_id
        )
        assert value["status"] == "delivering" and value["task_id"] == child["id"]
        assert value["result"]["input_id"] == ready["input_id"]
    with o.service.database.session() as session:
        assert (
            session.get(RelationshipJobRow, job["id"]).binding["user_message_event_id"]
            == receipt["user_message_event_id"]
        )


@pytest.mark.parametrize("changed", ["plan", "revision", "context", "message", "missing"])
def test_requested_start_rejects_changed_or_missing_original_target_without_queue(
    requested, changed
):
    o = requested
    source = task(o, attach=changed != "missing")
    request = command(o, source)
    with o.service.database.session() as session:
        if changed == "plan":
            record = session.get(ResearchRecord, o.research["id"])
            record.payload = {
                **record.payload,
                "plans": [
                    {
                        **p,
                        "version": p["version"] + 1,
                        "definition": {
                            **p["definition"],
                            "intercept_prior": {"center": 0.25, "sd": 1.5},
                        },
                    }
                    if p["id"] == o.workspace_plan["id"]
                    else p
                    for p in record.payload["plans"]
                ],
            }
        elif changed == "revision":
            o.service._update(session.get(RelationshipJobRow, "input-job"), "stopped")
            plan = session.get(RelationshipPlanRow, o.plan["id"])
            plan.revision += 1
            plan.payload = {
                **plan.payload,
                "revision": plan.revision,
                "specification": {
                    **plan.payload["specification"],
                    "intercept_prior": {"center": 0.25, "sd": 1.5},
                },
            }
        session.commit()
    if changed in {"context", "missing"}:
        request.context.workspace_plan_id = "arbitrary-plan"
    elif changed == "message":
        request.context.user_message_event_id += 100
    with pytest.raises(ConflictError):
        start(o, request)
    assert not o.service.executor.calls and not o.submitted
    assert o.runtime.store.get(o.owner, o.research["id"], source["id"])["status"] == "queued"


def test_requested_start_is_owned_and_stop_blocks_late_queue(requested):
    o = requested
    source = task(o)
    request = command(o, source)
    other_owner = o.b.get("/api/auth/me").json()["id"]
    with pytest.raises(NotFoundError):
        o.actions.user_request(other_owner, o.research["id"], context(source))
    with pytest.raises(NotFoundError):
        o.actions.start_requested(other_owner, o.research["id"], request)
    receipt = start(o, request)
    o.service.stop(
        o.owner, o.research["id"], receipt["job"]["id"], StopJob(**op(expected_generation=1))
    )
    o.service.work(receipt["job"]["id"], 1)
    assert o.service.job(o.owner, o.research["id"], receipt["job"]["id"])["status"] == "stopped"
    assert len(o.service.executor.calls) == 1


@pytest.mark.parametrize("outcome", ["free_text", "select"])
def test_formal_free_reply_keeps_raw_message_but_system_selection_has_no_start_authority(
    requested, outcome
):
    o = requested
    source = task(o)
    question = o.actions.publish(
        o.owner,
        o.research["id"],
        c.PublishQuestion(
            **op(
                context=context(source),
                question="下一步？",
                options=[
                    {
                        "id": "read",
                        "label": "读取",
                        "reason": "读取实际资料",
                        "gaps": ["待查看"],
                        "consequence": "仅查看",
                        "action": "read",
                    }
                ],
            )
        ),
    )
    raw = "  请按这个方案开始分析。\n保留原回复。  "
    reply = c.UserChoice(
        **op(
            question_id=question["id"],
            outcome=outcome,
            option_id="read" if outcome == "select" else None,
            text=raw,
        )
    )
    choice = o.actions.reply_user(o.owner, o.research["id"], reply)
    child = o.runtime.store.get(o.owner, o.research["id"], choice["continuation_task_id"])
    if outcome == "select":
        with pytest.raises(ConflictError):
            o.actions.user_request(o.owner, o.research["id"], context(child))
    else:
        message = o.actions.user_request(o.owner, o.research["id"], context(child))
        assert message.text == raw and message.operation_id == reply.operation_id
        assert message.references[0].value.id == o.workspace_plan["id"]
        with o.service.database.session() as session:
            assert (
                session.get(AttemptRow, (child["id"], 1)).payload["user_message_event_id"]
                == message.event_id
            )
        assert start(o, command(o, child))["user_message_event_id"] == message.event_id
    assert len(o.service.executor.calls) == (1 if outcome == "free_text" else 0)


def test_natural_language_named_plan_can_start_without_an_attachment(requested):
    from grammosaic.assistant.tasks.actions import recognized_start_context

    o = requested
    source = task(o, attach=False, question="请运行 Explicit saved plan 方案。")
    message = o.actions.user_request(o.owner, o.research["id"], context(source))
    assert message.references == []
    assert "Explicit saved plan" in message.text
    assert recognized_start_context(message, None, source["input"]["plans"]) is None
    bound = recognized_start_context(message, o.workspace_plan["id"], source["input"]["plans"])
    receipt = start(o, c.StartRequestedAnalysis(**op(context=bound)))
    assert receipt["plan"]["id"] == o.plan["id"]
    assert receipt["user_message_event_id"] == message.event_id
    assert len(o.service.executor.calls) == 1


@pytest.mark.parametrize("target", ["attached-input", "attached-plan"])
def test_authorized_start_binds_original_frozen_input_after_unrelated_changes(
    requested, monkeypatch, target
):
    from grammosaic.assistant.tasks.actions import check_start_binding, recognized_start_context
    from grammosaic.assistant.tasks.store import StartTask

    o = requested
    source = task(o, attach=target == "attached-plan")
    if target == "attached-input":
        record = o.a.get(f"/api/researches/{o.research['id']}").json()
        source = o.runtime.store.command(
            o.owner,
            record["id"],
            "start",
            StartTask(
                **op(
                    expected_version=record["version"],
                    question="请按所附的冻结输入开始拟合。",
                    references=[
                        {"kind": "input", "input_job_id": "input-job", "input_id": o.input_id}
                    ],
                )
            ),
        )

    message = o.actions.user_request(o.owner, o.research["id"], context(source))
    start_context = recognized_start_context(message, None)
    assert start_context is not None
    check_start_binding(
        SimpleNamespace(references=source["references"], research=source["input"], results={}),
        start_context,
    )
    request = c.StartRequestedAnalysis(**op(context=start_context))

    o.service.save(
        o.owner,
        o.research["id"],
        ReviseSpecification(
            **{
                **o.command,
                **op(expected_revision=1),
                "specification": {
                    **o.plan["specification"],
                    "scope": {"family_roots": [], "society_areas": None},
                },
            }
        ),
        o.plan["id"],
    )
    with o.service.database.session() as session:
        research = session.get(ResearchRecord, o.research["id"])
        research.payload = {
            **research.payload,
            "title": "Renamed study",
            "evidence": "changed unrelated study evidence",
            "plans": [
                {
                    **plan,
                    "title": "Renamed plan",
                    "version": plan["version"] + 1,
                    **(
                        {"analysis_plan_id": None, "preparation_job_id": None}
                        if target == "attached-input"
                        else {}
                    ),
                }
                for plan in research.payload["plans"]
            ],
        }
        session.commit()

    monkeypatch.setattr(
        additive_service, "prepare_saved", lambda *a, **kw: pytest.fail("Rebuilt frozen input")
    )

    def fit(source_dir, output_dir, **kwargs):
        assert source_dir == o.input_dir
        assert kwargs["authorization_note"] == f"用户请求开始分析（原消息 {message.event_id}）"
        shutil.copytree(o.run_dir, output_dir)

    monkeypatch.setattr(additive_service, "fit_saved", fit)
    monkeypatch.setattr("grammosaic.modeling.methods.loo.calculate_loo", lambda *a, **kw: None)
    monkeypatch.setattr(
        "grammosaic.modeling.methods.category_probabilities.produce_category_probabilities",
        lambda *a, **kw: None,
    )
    monkeypatch.setattr(o.service, "calculate_ess", lambda *a: None)
    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_for_run", lambda *a: None
    )
    receipt = start(o, request)
    assert receipt["plan"] == o.plan
    run = receipt["job"]
    assert (run["kind"], run["revision"], run["input_job_id"], run["input_id"]) == (
        "run",
        1,
        "input-job",
        o.input_id,
    )
    assert start(o, request) == receipt
    assert len(o.service.executor.calls) == 1
    o.service.work(run["id"], run["generation"])
    assert o.service.job(o.owner, o.research["id"], run["id"])["status"] == "succeeded"
    assert o.submitted[0]["background_delivery"]
