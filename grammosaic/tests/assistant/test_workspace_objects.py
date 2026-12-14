"""Explicit object snapshots and task control on an isolated development database."""

import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from grammosaic.app.research.contracts import CreateResearch
from grammosaic.app.research.user_messages import read_user_message
from grammosaic.app.storage import TABLES, PreparationRow, ResearchRecord, TaskRow
from grammosaic.assistant.tasks.actions import read_discussion, recognized_start_context
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskStore
from grammosaic.assistant.tools.types import Invocation
from grammosaic.config import ResourceConfig
from grammosaic.data.exploration.types import ExplorationResult
from grammosaic.platform.database import Base, Database
from grammosaic.research.objects import SaveWorkspacePlan
from grammosaic.research.workspace import ResearchService
from tests.fixtures.assistant.native import native_parameters
from tests.fixtures.assistant.native import response as native_response
from tests.fixtures.workspace import op, seed_trial, trial_item


class Evidence:
    cards = {}
    manifest_bytes = b"synthetic"

    def mentioned_ids(self, text):
        return set()

    @property
    def foundation(self):
        return self

    def check(self):
        pass

    def definition(self, identity):
        from tests.fixtures.measurements import definition

        return definition(
            identity,
            name=f"Source name for {identity}",
            kind="society" if identity.startswith("dplace:") else "language",
        )

    def card(self, identity):
        return {"id": identity, "parameter": {"Name": f"Source name for {identity}"}, "codes": []}

    def measurements(self, values):
        for value in values:
            assert value["id"] and value["sha256"]


@pytest.fixture
def workspace(tmp_path):
    config = ResourceConfig(runtime_root=tmp_path)
    database = Database(config.database_url)
    from grammosaic.app.accounts.initialization import initialize_accounts
    from grammosaic.app.accounts.service import AuthService

    initialize_accounts(database)
    user, _, _ = AuthService(database, session_lifetime_hours=1).register(
        "researcher", "isolated-password"
    )
    Base.metadata.create_all(database.engine, tables=TABLES)
    service = ResearchService(database, Evidence())
    from grammosaic.app.relationships.service import RelationshipService

    service.relationships = RelationshipService(service, config, None, None)
    research = service.command(user.id, "create", CreateResearch(**op(title="Research")))
    store = TaskStore(service, config)
    yield SimpleNamespace(service=service, store=store, research=research, owner=user.id)
    database.dispose()


def start(w, references=(), text="Compare the attached objects"):
    current = w.service.get(w.owner, w.research["id"])
    return w.store.command(
        w.owner,
        current["id"],
        "start",
        StartTask(
            **op(
                expected_version=current["version"],
                question=text,
                references=list(references),
            )
        ),
    )


def plan(w, title):
    return w.service.save_plan(w.owner, w.research["id"], SaveWorkspacePlan(**op(title=title)))


def adopted_materials(w, measurements):
    research = w.service.add_variables(w.owner, w.research["id"], measurements)
    return [item for item in research["materials"] if item["id"] in research["bag"]]


def test_native_plan_and_proposal_resolve_exact_adopted_materials(workspace):
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
    from grammosaic.data.measurements.store import adoption_reference
    from grammosaic.errors import ConflictError
    from grammosaic.research.choices import ResolveProposal
    from grammosaic.research.measurement_interpretations import store_for
    from grammosaic.research.objects import SelectMaterialCategories
    from grammosaic.research.preparation_adoptions import freeze_preparation

    w = workspace
    y_id, x_id = "grambank:y", "grambank:x"
    y, x = adopted_materials(w, [{"id": i, "sha256": "test"} for i in (y_id, x_id)])
    alternative = w.service.select_material_categories(
        w.owner,
        w.research["id"],
        SelectMaterialCategories(
            **op(material_id=y["id"], included_codes=["b"], save_as_new=True)
        ),
    )["materials"][0]
    task = start(w)
    w.store.write(task["id"], task["generation"], "progress", {}, status="running")
    registry = ResearchTools(w.service, w.store.config)
    try:
        ctx = registry.begin(w.owner, w.research["id"])
        ctx.task_id, ctx.task_generation = task["id"], task["generation"]
        plan_save = "workspace.plan.save"
        propose = "workspace.proposal.create"
        agent = ResearchAgent(registry, ctx, TaskRequirements(allowed_tools=[plan_save, propose]))
        args = {
            "variables": [y["id"], x_id],
            "objective": {"focus_variable_ids": [y["id"], x_id]},
            "definition": {
                "y_id": y["id"],
                "y_codes": [{"code_id": "a", "value": 1}],
                "terms": [{"variable_id": x["id"], "kind": "nominal", "code_ids": ["a"]}],
            },
        }
        with pytest.raises(ValueError, match="multiple saved materials"):
            agent.trusted_arguments(plan_save, {**args, "variables": [y_id, x_id]})
        with pytest.raises(ValueError, match="only one saved material"):
            agent.trusted_arguments(plan_save, {**args, "variables": [y["id"], alternative["id"]]})
        with pytest.raises(ValueError, match="selected material or its measurement"):
            agent.trusted_arguments(
                plan_save, {**args, "definition": {**args["definition"], "y_id": alternative["id"]}}
            )
        with pytest.raises(ValueError, match="'a'.*original source code") as error:
            agent.trusted_arguments(
                plan_save,
                {
                    **args,
                    "variables": [alternative["id"], x_id],
                    "objective": {"focus_variable_ids": [y_id, x_id]},
                    "definition": {**args["definition"], "y_id": y_id},
                },
            )
        assert alternative["id"] in str(error.value)
        assert "Eligible codes: none" in str(error.value)
        assert "measurement.read" in str(error.value)
        result = registry.call(ctx, plan_save, agent.trusted_arguments(plan_save, args))
        assert result.status == "ok", result
        saved = result.data["value"]
        assert saved["variables"] == [y, x]
        assert saved["objective"]["focus_variable_ids"] == [y_id, x_id]
        assert saved["definition"]["y_id"] == y_id
        assert saved["definition"]["terms"][0]["variable_id"] == x_id
        assert result.data["reading"]["variables"][0]["material_id"] == y["id"]
        with w.service.database.session() as session:
            record = w.service.owned(session, w.owner, w.research["id"])
            frozen, _, _ = freeze_preparation(
                session, record, "native-plan", saved["variables"], {}
            )
            assert [
                adoption_reference(adoption).model_dump(mode="json")
                for adoption in frozen.materials
            ] == [y["adoption"], x["adoption"]]
            later = frozen.materials[0].model_copy(update={"reason": "Later revision"})
            store_for(session).adopt(later)
            with pytest.raises(ConflictError, match="current saved adoption"):
                freeze_preparation(session, record, "stale-plan", saved["variables"], {})
        update_args = {
            "target": {
                "kind": "plan",
                "plan_id": saved["id"],
                "expected_version": saved["version"],
                "updates": [
                    {"field": "variables", "value": [y["id"], x_id]},
                    {"field": "definition.y_id", "value": y["id"]},
                    {"field": "definition.y_codes", "value": [{"code_id": "a", "value": 0}]},
                    {
                        "field": "definition.terms",
                        "variable_id": x["id"],
                        "value": {"kind": "nominal", "variable_id": x_id, "code_ids": ["a"]},
                    },
                    {"field": "objective", "value": {"focus_variable_ids": [y["id"]]}},
                ],
            },
            "rationale": "Revise the same adopted measurements",
        }
        result = registry.call(ctx, propose, agent.trusted_arguments(propose, update_args))
        assert result.status == "ok", result
        proposal = result.data["value"]
        updates = {update["field"]: update for update in proposal["updates"]}
        assert updates["variables"]["value"] == [y, x]
        assert updates["definition.y_id"]["value"] == y_id
        assert updates["definition.y_codes"]["value"] == {"a": 0}
        assert updates["definition.terms"]["variable_id"] == x_id
        assert updates["definition.terms"]["value"]["variable_id"] == x_id
        assert updates["objective"]["value"]["focus_variable_ids"] == [y_id]
        w.service.resolve_proposal(
            w.owner, w.research["id"], proposal["id"], ResolveProposal(**op(outcome="adopt"))
        )
        adopted = w.service.plan(w.owner, w.research["id"], saved["id"])
        assert adopted["variables"] == [y, x]
        assert adopted["definition"]["y_codes"] == {"a": 0}
    finally:
        registry.close()


def test_context_refresh_after_saved_product_reads_current_measurement_definition(
    workspace, monkeypatch
):
    from grammosaic.app.storage import TransformRow
    from grammosaic.assistant.tasks.context import model_research_state
    from grammosaic.research.measurement_interpretations import register_product
    from grammosaic.research.transforms import product_storage
    from tests.fixtures.transforms import product, source_definition

    w = workspace
    source = source_definition("dplace:EA042", "Subsistence Economy", "society")
    saved = product(research_id=w.research["id"], inputs=[source])
    with w.service.database.session() as session:
        record = w.service.owned(session, w.owner, w.research["id"])
        register_product(session, record, saved)
        payload, summary = product_storage(saved, [])
        session.add(
            TransformRow(variable_id=saved.variable_id, research_id=record.id, payload=payload)
        )
        record.payload = {**record.payload, "products": [summary]}
        session.commit()

    reads = []

    def definition(identity):
        reads.append(identity)
        assert identity == source.id
        return source

    def forbidden_card(*args):
        pytest.fail("Context labels must use MeasurementDefinition, not legacy parameter cards")

    monkeypatch.setattr(w.service.evidence.foundation, "definition", definition)
    monkeypatch.setattr(w.service.evidence, "card", forbidden_card)
    current = w.service.get(w.owner, w.research["id"])
    refreshed = model_research_state(w.service, w.owner, current["id"], current)
    assert refreshed["products"][0]["inputs"] == [{"id": source.id, "name": source.name}]
    assert refreshed["products"][0]["measurement"]["name"] == saved.definition.name
    assert reads == [source.id]


def test_ordinary_message_keeps_processing_draft_out_of_discussion_scope(workspace):
    from grammosaic.assistant.tasks.context import worker_context

    w = workspace
    measurement = {"id": "grambank:Y", "sha256": "original-y"}
    originals = adopted_materials(w, [measurement])
    scoped = trial_item(measurement, scope={"kind": "language", "family_roots": ["original-root"]})
    client = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(database=w.service.database))
    )
    trial = seed_trial(
        client,
        w.research["id"],
        variables=[scoped],
        focus={"variable_ids": [scoped["id"]]},
    )
    task = start(w, text="Ask an ordinary question")
    with w.service.database.session() as session:
        message = read_user_message(session, session.get(TaskRow, task["id"]))
    assert message.trial_focus is None
    current = w.service.get(w.owner, w.research["id"])
    assert current["materials"] == originals
    assert current["trial"] == trial
    ctx = Invocation(w.owner, w.research["id"], task["input"])
    frame = worker_context(ctx, task, message.text, message, {}, [])
    assert frame["current_request"]["original_message"]["trial_focus"] is None
    assert recognized_start_context(message, None) is None


def test_multiple_attachments_capture_original_semantics_and_user_text(workspace):
    w = workspace
    a, b = plan(w, "A"), plan(w, "B")
    text = "  Compare A and B.\nDo not run.  "
    material = adopted_materials(w, [{"id": "grambank:GB001", "sha256": "one"}])[0]
    refs = [
        {"kind": "plan", "plan_id": a["id"]},
        {"kind": "plan", "plan_id": b["id"]},
        {"kind": "variable", "measurement": {"id": "grambank:GB001", "sha256": "one"}},
        {"kind": "exploration", "query": {"variables": [material["id"]]}},
    ]
    task = start(w, refs, text)
    assert [ref["kind"] for ref in task["references"]] == [
        "plan",
        "plan",
        "variable",
        "exploration",
    ]
    assert [ref["value"]["title"] for ref in task["references"][:2]] == ["A", "B"]
    w.service.save_plan(
        w.owner,
        w.research["id"],
        SaveWorkspacePlan(**op(title="Changed A", expected_version=a["version"])),
        a["id"],
    )
    with w.service.database.session() as session:
        record = session.get(ResearchRecord, w.research["id"])
        record.view = {**record.view, "active_plan_id": b["id"]}
        session.commit()
    original = w.store.get(w.owner, w.research["id"], task["id"])
    assert original["references"][0]["value"]["title"] == "A"
    with w.service.database.session() as session:
        row = session.get(TaskRow, task["id"])
        message = read_user_message(session, row)
        assert message.text == text
        assert len(message.references) == 4
        assert recognized_start_context(message, None) is None
        assert recognized_start_context(message, b["id"]).workspace_plan_id == b["id"]


def test_no_attachment_never_infers_only_saved_plan_and_edits_do_not_stale_task(workspace):
    w = workspace
    saved = plan(w, "Only plan")
    task = start(w, text="Read the research state")
    assert task["references"] == []
    assert task["input"]["view"]["analysis_plan"] is None
    assert task["input"]["view"]["active_plan_id"] is None
    w.service.add_variables(w.owner, w.research["id"], [{"id": "dplace:EA001", "sha256": "two"}])
    assert w.store.live(task["id"], task["generation"])
    second = start(w, text="What is the progress?")
    assert second["status"] == "queued"
    assert w.store.get(w.owner, w.research["id"], task["id"])["status"] == "queued"
    with w.service.database.session() as session:
        message = read_user_message(session, session.get(TaskRow, second["id"]))
        assert recognized_start_context(message, saved["id"]) is None
    stopped = w.store.command(
        w.owner,
        w.research["id"],
        "stop",
        TaskCommand(**op(expected_version=task["version"])),
        task["id"],
    )
    assert stopped["generation"] > task["generation"]
    assert not w.store.write(task["id"], task["generation"], "result", {}, status="succeeded")
    assert w.store.live(second["id"], second["generation"])


def test_all_attachment_contents_reach_the_model_and_remain_addressable():
    references = [
        {
            "kind": "plan",
            "request": {"kind": "plan", "plan_id": "A"},
            "value": {"id": "A", "title": "Original A"},
        },
        {
            "kind": "plan",
            "request": {"kind": "plan", "plan_id": "B"},
            "value": {"id": "B", "title": "Original B"},
        },
    ]
    ctx = Invocation("owner", "research", {"evidence": None}, references=references)
    results = read_discussion(None, ctx)
    assert [value["data"]["value"]["value"]["title"] for value in results] == [
        "Original A",
        "Original B",
    ]
    assert len(ctx.results) == 2
    assert ctx.references == references


def test_retired_single_target_inputs_are_rejected():
    with pytest.raises(ValidationError):
        StartTask(**op(expected_version=1, question="Read", discussion={"kind": "plan"}))


def test_workspace_write_uses_shared_service_and_stop_generation(workspace):
    from grammosaic.assistant.tools.handlers.workspace import BagAdd, WorkspaceTools
    from grammosaic.errors import ConflictError

    w = workspace
    row = start(w, text="Add this variable")
    tools = WorkspaceTools()
    tools.service = w.service
    ctx = Invocation(
        w.owner,
        w.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    args = BagAdd(variables=[{"id": "dplace:EA001", "sha256": "one"}])
    value = tools.bag_add(ctx, args)["value"]
    assert value["bag"] == [value["materials"][0]["id"]]
    assert value["materials"][0]["measurement"] == {"id": "dplace:EA001", "sha256": "one"}
    w.store.command(
        w.owner,
        w.research["id"],
        "stop",
        TaskCommand(
            **op(expected_version=w.store.get(w.owner, w.research["id"], row["id"])["version"])
        ),
        row["id"],
    )
    with pytest.raises(ConflictError):
        tools.bag_add(ctx, BagAdd(variables=[{"id": "dplace:EA002", "sha256": "two"}]))
    assert w.service.get(w.owner, w.research["id"])["bag"] == value["bag"]


def test_assistant_prepares_an_incomplete_plan_and_respects_stop(workspace):
    from unittest.mock import Mock

    from grammosaic.assistant.tools.handlers.workspace import PlanPrepare, WorkspaceTools
    from grammosaic.errors import ConflictError

    w = workspace
    variables = [
        {"id": "grambank:GB001", "sha256": "one"},
        {"id": "dplace:EA001", "sha256": "two"},
    ]
    w.service.preparations = SimpleNamespace(
        assets=SimpleNamespace(
            ready=lambda: SimpleNamespace(
                variables=lambda identities: [
                    SimpleNamespace(
                        id=identity, value_semantics={}, values=SimpleNamespace(codes=[])
                    )
                    for identity in identities
                ]
            )
        )
    )
    saved = w.service.save_plan(
        w.owner,
        w.research["id"],
        SaveWorkspacePlan(
            **op(
                title="Data first",
                variables=adopted_materials(w, variables),
                definition={"y_id": "grambank:GB001", "society_collection_id": "dplace-dataset-ea"},
            )
        ),
    )
    row = start(w, text="Prepare these data, do not fit")
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    ctx = Invocation(
        w.owner,
        w.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    preparation = {
        "id": "prepared-from-original-variables",
        "status": "queued",
        "input": {"society_collection_id": "dplace-dataset-ea"},
    }

    def create_preparation(session, owner, research_id, request, **kwargs):
        session.add(
            PreparationRow(
                id=preparation["id"],
                owner_id=owner,
                research_id=research_id,
                status="queued",
                generation=1,
                payload=preparation,
                binding={},
            )
        )
        session.flush()
        return preparation, True

    w.service.preparations = SimpleNamespace(
        assets=SimpleNamespace(ready=Mock()),
        create_in_session=Mock(side_effect=create_preparation),
        dispatch=Mock(),
        stop_in_session=Mock(),
    )
    tools = WorkspaceTools()
    tools.service = w.service
    command = PlanPrepare(
        **op(
            plan_id=saved["id"],
            expected_version=saved["version"],
        )
    )
    assert tools.workspace_prepare_plan(ctx, command)["value"] == preparation
    actual = w.service.plan(w.owner, w.research["id"], saved["id"])
    assert actual["preparation_job_id"] == preparation["id"]
    assert actual["definition"] == saved["definition"]
    assert actual["definition"]["y_codes"] == {}
    assert actual["analysis_plan_id"] is None
    w.service.preparations.dispatch.assert_called_once_with(preparation)
    queued = w.service.preparations.create_in_session.call_args.args[-1]
    assert queued.variables == [variable["id"] for variable in variables]
    assert queued.workspace_plan_id == saved["id"]
    w.store.command(
        w.owner,
        w.research["id"],
        "stop",
        TaskCommand(
            **op(
                expected_version=w.store.get(w.owner, w.research["id"], row["id"])["version"],
            )
        ),
        row["id"],
    )
    with pytest.raises(ConflictError):
        tools.workspace_prepare_plan(
            ctx, command.model_copy(update={"operation_id": op()["operation_id"]})
        )
    assert w.service.preparations.create_in_session.call_count == 1


def test_workspace_tools_and_context_never_return_browser_state(workspace, monkeypatch):
    from grammosaic.assistant.tools.handlers.context import ContextTools
    from grammosaic.assistant.tools.handlers.workspace import (
        BagAdd,
        BagRemove,
        ExplorationRead,
        PlanRead,
        PlanSave,
        WorkspaceTools,
    )

    w = workspace
    saved = plan(w, "Shared research plan")
    marker = "private-browser-layout-sentinel"
    with w.service.database.session() as session:
        record = session.get(ResearchRecord, w.research["id"])
        record.view = {**record.view, "active_plan_id": marker}
        session.commit()
    row = start(w)
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    current = w.service.get(w.owner, w.research["id"])
    assert marker in json.dumps(current)
    ctx = Invocation(
        w.owner, w.research["id"], current, task_id=row["id"], task_generation=row["generation"]
    )
    tools = WorkspaceTools()
    tools.service = w.service
    monkeypatch.setattr(
        w.service,
        "read_exploration",
        lambda owner, rid, query: ExplorationResult.model_validate(
            {
                "read_assets_id": "synthetic",
                "query": query.model_dump(exclude={"input_materials"}),
                "scope_basis": "original sources",
                "variables": [],
                "observations": [],
                "total": 0,
                "offset": 0,
                "limit": 100,
                "has_more": False,
                "conditions": [],
                "descriptive": {
                    "variables": [],
                    "sample_variables": [],
                    "basis": "society_equal",
                    "candidate_unit": "original_society",
                    "missing_pattern_unit": "original_society",
                    "candidate_units": 0,
                    "common_units": 0,
                    "language_count": 0,
                    "society_count": 0,
                    "contribution_count": 0,
                    "total_weight": 0,
                    "missing_patterns": [],
                    "common_member_keys": [],
                },
                "topology": {
                    "read_assets_id": "synthetic",
                    "glottolog_source": None,
                    "glottolog_table_content_id": None,
                    "language_count": 0,
                    "unknown_language_count": 0,
                    "nodes": [],
                    "edges": [],
                    "display_root_ids": [],
                    "missing_node_ids": [],
                    "languages": [],
                },
            }
        ),
    )
    outputs = [tools.workspace_read(ctx, None)]
    assert outputs[0]["analyses"] == current["analyses"]
    assert outputs[0]["reports"] == []
    outputs.append(tools.bag_add(ctx, BagAdd(variables=[{"id": "dplace:X", "sha256": "one"}])))
    outputs.append(tools.bag_remove(ctx, BagRemove(material_id=outputs[-1]["value"]["bag"][-1])))
    outputs.append(tools.workspace_plan(ctx, PlanRead(plan_id=saved["id"])))
    outputs.append(tools.workspace_save_plan(ctx, PlanSave(**op(title="Second plan"))))
    outputs.append(tools.exploration_read(ctx, ExplorationRead(query={"variables": ["dplace:X"]})))
    context_tools = ContextTools()
    context_tools._literature_pointer = None
    context_tools.service = w.service
    outputs.append(context_tools.context(ctx, None))
    assert marker not in json.dumps(outputs)
    for output in outputs[:3]:
        assert "view" not in output["value"] and "view_version" not in output["value"]
    content = outputs[-1]["value"]
    assert "preparation" not in content and "review_preparation" not in content
    assert "discussion_target" not in content["research"]


def test_workspace_read_exposes_saved_analysis_and_report_metadata(workspace, monkeypatch):
    from grammosaic.app import reports
    from grammosaic.assistant.tools.handlers.workspace import WorkspaceTools

    w = workspace
    summary = reports.ReportSummary(
        id="saved-report",
        research_id=w.research["id"],
        plan_id="original-plan",
        title="Original result report",
        created_at="2026-10-17T00:00:00+00:00",
    )
    analyses = [{"id": "original-analysis", "workspace_plan": {"id": "original-plan"}}]
    monkeypatch.setattr(w.service.relationships, "plans", lambda *args, **kwargs: [{**plan, "jobs": []} for plan in analyses])
    monkeypatch.setattr(reports, "list_reports", lambda service, owner, rid: [summary])
    tools = WorkspaceTools()
    tools.service = w.service
    ctx = Invocation(w.owner, w.research["id"], w.research)
    result = tools.workspace_read(ctx, None)
    assert result["relationship_plans"] == [{**analyses[0], "jobs": []}]
    assert result["analyses"] == []
    assert result["reports"] == [summary.model_dump(mode="json")]
    assert result["value"]["analyses"] == [] and "reports" not in result["value"]
    assert "saved-report" in json.dumps(result)


def test_workspace_tools_have_closed_native_schemas():
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.requirements.allowed_tools += [
        "workspace.read",
        "workspace.plan.read",
        "workspace.plan.save",
        "workspace.bag.add",
        "workspace.bag.remove",
        "materials.transform",
        "materials.scope",
        "materials.reduction.select",
        "workspace.transform.read",
        "exploration.read",
    ]
    functions, _, _ = agent.native_surface()
    offered = {function["name"] for function in functions}
    assert {name.replace(".", "__") for name in agent.requirements.allowed_tools} <= offered
    for function in functions:
        assert function["parameters"]["additionalProperties"] is False


def test_task_receipt_retry_does_not_rebind_changed_attachments(workspace):
    w = workspace
    saved = plan(w, "Original")
    request = StartTask(
        **op(
            expected_version=w.research["version"],
            question="Read original",
            references=[{"kind": "plan", "plan_id": saved["id"]}],
        )
    )
    first = w.store.command(w.owner, w.research["id"], "start", request)
    w.service.save_plan(
        w.owner,
        w.research["id"],
        SaveWorkspacePlan(**op(title="Changed", expected_version=saved["version"])),
        saved["id"],
    )
    retried = w.store.command(w.owner, w.research["id"], "start", request)
    assert retried == first
    assert retried["references"][0]["value"]["title"] == "Original"


def test_production_turn_receives_multiple_objects_and_exact_user_text(workspace):
    import json

    from grammosaic.assistant.tasks.runtime import AssistantRuntime
    from tests.fixtures.assistant.native import current_frame, tool_receipts

    w = workspace
    a, b = plan(w, "Original A"), plan(w, "Original B")
    frames = []
    observed = []

    class Client:
        async def respond(self, **kwargs):
            messages = kwargs["input"]
            frame = current_frame(messages)
            frames.append(frame)
            if len(frames) == 1:
                assert {"role": "user", "content": "Compare these two saved plans."} in messages
                reads = [ref["read"] for ref in frame["references"]]
                return {"id": "read-linked-plans", "status": "completed", "output": [
                    {"type": "function_call", "name": call["tool"].replace(".", "__"),
                     "arguments": json.dumps(call["arguments"]), "call_id": f"plan-{i}"}
                    for i, call in enumerate(reads)
                ]}, {}
            observed.extend(tool_receipts(messages))
            return native_response(
                {"step": {"kind": "answer", "text": "Both plan titles are available."}}
            ), {}

        async def close(self):
            pass

    runtime = AssistantRuntime(w.service, w.store.config, Client)
    task = start(
        w,
        [{"kind": "plan", "plan_id": a["id"]}, {"kind": "plan", "plan_id": b["id"]}],
        "Compare these two saved plans.",
    )
    try:
        runtime._execute(w.owner, w.research["id"], task)
        final = runtime.store.get(w.owner, w.research["id"], task["id"])
        assert final["status"] == "succeeded", [
            e["data"]
            for e in runtime.store.events(w.owner, w.research["id"], task["id"])
            if e["kind"] == "error"
        ]
        assert len(frames[0]["requested_reads"]) == 2
        assert [item["status"] for item in observed] == ["ok", "ok"]
        assert all(title in json.dumps(observed, ensure_ascii=False)
                   for title in ["Original A", "Original B"])
    finally:
        runtime.close()


def test_workspace_save_round_trips_full_adopted_content_and_receipt(workspace):
    from grammosaic.app.relationships.defaults import design_defaults
    from grammosaic.assistant.tools.handlers.context import ContextTools
    from grammosaic.assistant.tools.handlers.workspace import PlanRead, PlanSave, WorkspaceTools
    from grammosaic.errors import ConflictError

    w = workspace
    saved = plan(w, "Editable")
    row = start(w, [{"kind": "plan", "plan_id": saved["id"]}])
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    tools = WorkspaceTools()
    tools.service = w.service
    ctx = Invocation(w.owner, w.research["id"], row["input"], task_id=row["id"], task_generation=1)
    command = PlanSave(
        **op(
            plan_id=saved["id"],
            expected_version=1,
            title="Adopted partial plan",
            question="A real question",
            variables=adopted_materials(w, [{"id": "grambank:Y", "sha256": "Y"}]),
            definition={
                "y_id": "grambank:Y",
                "y_codes": {"one": 1},
                "intercept_prior": design_defaults().intercept_prior.model_dump(mode="json"),
                "parameters": design_defaults().parameters.model_dump(mode="json"),
            },
            objective={
                "kind": "description",
                "focus_variable_ids": ["grambank:Y"],
                "detail": "Describe observed categories",
            },
            outputs={"interpretation_scale": "log_odds", "ess": False},
        )
    )
    result = tools.workspace_save_plan(ctx, command)["value"]
    assert tools.workspace_save_plan(ctx, command)["value"] == result
    assert w.service.plan(w.owner, w.research["id"], saved["id"]) == result
    assert tools.workspace_plan(ctx, PlanRead(plan_id=saved["id"]))["value"] == result
    assert tools.workspace_read(ctx, None)["value"]["plans"] == [result]
    context = ContextTools()
    context.service = w.service
    context._literature_pointer = None
    ctx.research = w.service.get(w.owner, w.research["id"])
    assert context.context(ctx, None)["value"]["research"]["plans"] == [result]
    for field in ("title", "question", "variables", "definition", "objective", "outputs"):
        assert result[field] == command.model_dump(mode="json")[field]
    assert "form" not in result and "design" not in result
    with pytest.raises(ConflictError):
        tools.workspace_save_plan(
            ctx, command.model_copy(update={"operation_id": op()["operation_id"]})
        )
    shared_edit = SaveWorkspacePlan.model_validate(
        {
            **command.model_dump(exclude={"plan_id"}),
            **op(expected_version=result["version"]),
            "question": "Edited in the workbench",
        }
    )
    result = w.service.save_plan(w.owner, w.research["id"], shared_edit, saved["id"])
    assert tools.workspace_plan(ctx, PlanRead(plan_id=saved["id"]))["value"] == result
    assert tools.workspace_read(ctx, None)["value"]["plans"] == [result]
    assert (
        context.context(ctx, None)["value"]["research"]["plans"][0]["question"]
        == "Edited in the workbench"
    )
    w.store.command(
        w.owner,
        w.research["id"],
        "stop",
        TaskCommand(
            **op(expected_version=w.store.get(w.owner, w.research["id"], row["id"])["version"])
        ),
        row["id"],
    )
    with pytest.raises(ConflictError):
        tools.workspace_save_plan(
            ctx,
            command.model_copy(
                update={"operation_id": op()["operation_id"], "expected_version": result["version"]}
            ),
        )
    assert w.service.plan(w.owner, w.research["id"], saved["id"]) == result


def test_source_exploration_tool_keeps_facts_without_visualization_arrays(workspace, monkeypatch):
    from copy import deepcopy

    from grammosaic.assistant.tools.handlers.workspace import ExplorationRead, WorkspaceTools

    original = {
        "read_assets_id": "source-assets",
        "query": {"variables": ["grambank:GB001"]},
        "scope_basis": "Original source scope",
        "variables": [],
        "observations": [],
        "total": 0,
        "offset": 0,
        "limit": 100,
        "has_more": False,
        "conditions": ["source-only population, not a modeling sample"],
        "descriptive": {
            "variables": [],
            "sample_variables": ["grambank:GB001"],
            "basis": "language_equal",
            "candidate_unit": "original_language",
            "missing_pattern_unit": "original_language",
            "candidate_units": 2,
            "common_units": 1,
            "language_count": 1,
            "society_count": 0,
            "contribution_count": 1,
            "total_weight": 1,
            "missing_patterns": [{"reasons": {"grambank:GB001": "missing"}, "units": 1}],
            "common_member_keys": ["original:member"],
            "conditions": ["Full scoped population, independent of observation pagination"],
        },
        "topology": {
            "read_assets_id": "source-assets",
            "glottolog_source": None,
            "glottolog_table_content_id": "original-content",
            "language_count": 2,
            "unknown_language_count": 1,
            "nodes": [
                {
                    "id": "root",
                    "glottocode": "indo1319",
                    "name": "Indo-European",
                    "parent_id": None,
                    "level": "family",
                    "ancestor_only": True,
                },
                {
                    "id": "child",
                    "glottocode": "germ1287",
                    "name": "Germanic",
                    "parent_id": "root",
                    "level": "family",
                    "ancestor_only": True,
                },
            ],
            "edges": [],
            "languages": [],
            "display_root_ids": ["root"],
            "missing_node_ids": [],
        },
    }
    original = ExplorationResult.model_validate(original)
    snapshot = deepcopy(original.model_dump(mode="json"))
    monkeypatch.setattr(workspace.service, "read_exploration", lambda *args: original)
    tools = WorkspaceTools()
    tools.service = workspace.service
    ctx = Invocation(workspace.owner, workspace.research["id"], workspace.research)
    result = tools.exploration_read(ctx, ExplorationRead(query={"variables": ["grambank:GB001"]}))[
        "value"
    ]
    assert original.model_dump(mode="json") == snapshot
    for key in ("query", "variables", "observations", "conditions", "descriptive"):
        assert result[key] == snapshot[key]
    from grammosaic.assistant.tools.dispatcher import ResearchTools

    dispatched = ResearchTools(workspace.service, workspace.store.config).call(
        ctx, "exploration.read", {"query": {"variables": ["grambank:GB001"]}}
    )
    assert dispatched.status == "ok", dispatched.error
    assert dispatched.data["value"] == result
    from grammosaic.assistant.workflows.tool_feedback import compact

    descriptive = compact(
        {
            "tool": "exploration.read",
            "status": "ok",
            "data": dispatched.data,
            "result_ref": "saved-read",
        }
    )["data"]["value"]["descriptive"]
    deferred = {"common_member_keys", "sample_sites", "family_composition", "area_composition"}
    assert {key: descriptive[key] for key in snapshot["descriptive"]
            if key not in deferred} == {
        key: value
        for key, value in snapshot["descriptive"].items()
        if key not in deferred
    }
    assert result["topology"]["glottolog_table_content_id"] == "original-content"
    assert result["topology"]["language_count"] == 2
    assert result["topology"]["unknown_language_count"] == 1
    assert result["topology"]["node_count"] == 2
    assert result["topology"]["roots"] == [{"glottocode": "indo1319", "name": "Indo-European"}]
    assert "languages" not in result["topology"]
    assert "edges" not in result["topology"]
    assert "nodes" not in result["topology"]


def test_assistant_shared_plan_proposal_is_partial_and_never_adopts_on_creation(workspace):
    from grammosaic.assistant.tools.handlers.workspace import (
        ProposalCreate,
        ProposalResolve,
        WorkspaceTools,
    )
    from grammosaic.errors import ConflictError

    w = workspace
    saved = plan(w, "Original")
    row = start(w, text="Suggest a clearer question")
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    tools = WorkspaceTools()
    tools.service = w.service
    ctx = Invocation(
        w.owner,
        w.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    proposal = tools.workspace_proposal_create(
        ctx,
        ProposalCreate(
            **op(
                target={
                    "kind": "plan",
                    "plan_id": saved["id"],
                    "expected_version": saved["version"],
                    "updates": [{"field": "question", "value": "A specific question"}],
                },
                rationale="Clarify the question",
            )
        ),
    )["value"]
    assert w.service.plan(w.owner, w.research["id"], saved["id"])["question"] == saved["question"]
    assert proposal in tools.workspace_proposals_read(ctx, None)["items"]
    # A separate ordinary edit is preserved when adopting a suggestion to another field.
    current = w.service.save_plan(
        w.owner,
        w.research["id"],
        SaveWorkspacePlan(
            **op(
                **{
                    k: saved[k]
                    for k in ("question", "objective", "variables", "definition", "outputs")
                },
                title="Changed independently",
                expected_version=saved["version"],
            )
        ),
        saved["id"],
    )
    result = tools.workspace_proposal_resolve(
        ctx,
        ProposalResolve(
            **op(
                proposal_id=proposal["id"],
                outcome="adopt",
            )
        ),
    )["value"]
    adopted = next(p for p in result["plans"] if p["id"] == saved["id"])
    assert adopted["title"] == current["title"]
    assert adopted["question"] == "A specific question"
    assert tools.workspace_proposals_read(ctx, None)["items"][0]["status"] == "adopted"
    # This completed proposal cannot be applied again with another operation identity.
    with pytest.raises(ConflictError):
        tools.workspace_proposal_resolve(
            ctx, ProposalResolve(**op(proposal_id=proposal["id"], outcome="adopt"))
        )


def test_assistant_requirement_and_direct_reason_save_need_no_proposal(workspace):
    from grammosaic.assistant.tools.handlers.workspace import (
        PlanSave,
        SaveRequirement,
        WorkspaceTools,
    )

    w = workspace
    row = start(w, text="Keep this research requirement and save the question")
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    ctx = Invocation(
        w.owner,
        w.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    tools = WorkspaceTools()
    tools.service = w.service
    state = tools.workspace_requirement_save(
        ctx, SaveRequirement(**op(text="Compare original sources"))
    )["value"]
    assert state["requirements"][0]["text"] == "Compare original sources"
    saved = tools.workspace_save_plan(
        ctx, PlanSave(**op(question="Question", reason="Researcher selected this scope"))
    )["value"]
    assert saved["question"] == "Question"
    assert saved["choice_reasons"]
    assert tools.workspace_proposals_read(ctx, None)["items"] == []


def test_assistant_choices_reject_changed_target_and_stopped_task(workspace):
    from grammosaic.assistant.tools.handlers.workspace import (
        ProposalCreate,
        ProposalResolve,
        SaveRequirement,
        WorkspaceTools,
    )
    from grammosaic.errors import ConflictError

    w = workspace
    saved = plan(w, "Original")
    row = start(w, text="Suggest a question")
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    ctx = Invocation(
        w.owner,
        w.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    tools = WorkspaceTools()
    tools.service = w.service
    proposal = tools.workspace_proposal_create(
        ctx,
        ProposalCreate(
            **op(
                target={
                    "kind": "plan",
                    "plan_id": saved["id"],
                    "expected_version": saved["version"],
                    "updates": [{"field": "question", "value": "Suggested"}],
                },
                rationale="Question",
            )
        ),
    )["value"]
    w.service.save_plan(
        w.owner,
        w.research["id"],
        SaveWorkspacePlan(
            **op(
                question="Changed",
                expected_version=saved["version"],
            )
        ),
        saved["id"],
    )
    assert tools.workspace_proposals_read(ctx, None)["items"][0]["status"] == "outdated"
    with pytest.raises(ConflictError):
        tools.workspace_proposal_resolve(
            ctx, ProposalResolve(**op(proposal_id=proposal["id"], outcome="adopt"))
        )
    w.store.command(
        w.owner,
        w.research["id"],
        "stop",
        TaskCommand(
            **op(
                expected_version=w.store.get(w.owner, w.research["id"], row["id"])["version"],
            )
        ),
        row["id"],
    )
    before = w.service.get(w.owner, w.research["id"])["requirements"]
    with pytest.raises(ConflictError):
        tools.workspace_requirement_save(ctx, SaveRequirement(**op(text="Late requirement")))
    assert w.service.get(w.owner, w.research["id"])["requirements"] == before


@pytest.mark.parametrize("all_event", [True, False])
def test_dispatched_plan_save_and_read_validate_method_readiness(workspace, all_event):
    from grammosaic.app.relationships.defaults import design_defaults
    from grammosaic.assistant.tools.dispatcher import ResearchTools

    w = workspace
    row = start(w, text="Save the adopted method without running")
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    ctx = Invocation(
        w.owner,
        w.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    defaults = design_defaults().model_dump(mode="json")
    definition = {
        "y_id": "wals:44A",
        "society_collection_id": "EA",
        "y_codes": {f"44A-{i}": 1 for i in range(6)} if all_event else {"44A-0": 0, "44A-1": 1},
        "terms": [
            {
                "variable_id": "dplace:X",
                "kind": "nominal",
                "code_ids": ["X-a", "X-b"],
                "representation_reason": "Original source categories",
                "prior": defaults["category_prior"],
            }
        ],
        "intercept_prior": defaults["intercept_prior"],
        "parameters": defaults["parameters"],
    }
    tools = ResearchTools(w.service, w.store.config)
    saved = tools.call(
        ctx,
        "workspace.plan.save",
        op(
            title="Method readiness",
            definition=definition,
            variables=adopted_materials(
                w, [{"id": "wals:44A", "sha256": "y"}, {"id": "dplace:X", "sha256": "x"}]
            ),
        ),
    )
    assert saved.status == "ok", saved.error
    assert saved.data["method_readiness"]["complete"] is not all_event
    identity = saved.data["value"]["id"]
    read = tools.call(ctx, "workspace.plan.read", {"plan_id": identity})
    assert read.status == "ok", read.error
    assert read.data == saved.data
    assert w.service.plan(w.owner, w.research["id"], identity) == saved.data["value"]

    from copy import deepcopy

    from grammosaic.assistant.workflows.tool_feedback import compact

    original = saved.model_dump(mode="json")
    before = deepcopy(original)
    projected = compact(original)
    assert original == before
    assert projected["data"] == compact(read.model_dump(mode="json"))["data"]
    assert projected["projection"]["kind"] == "saved_plan_overview"
    assert projected["data"]["value"]["objective"] == saved.data["value"]["objective"]
    assert projected["data"]["value"]["variables"][1]["role"] == "x"
    method = tools.call(ctx, "workspace.plan.read", {"plan_id": identity, "part": "method"})
    assert method.status == "ok", method.error
    method_view = compact(method.model_dump(mode="json"))["data"]["method"]
    assert method_view["fixed_priors"]["saved_intercept_prior"] == definition["intercept_prior"]
    assert method_view["fixed_priors"]["saved_terms"][0]["kind"] == "nominal"
    assert projected["data"]["value"]["planned_outputs"] == saved.data["value"]["outputs"]
    assert "definition" not in projected["data"]["value"]
    assert projected["data"]["value"]["scope"] == saved.data["value"]["scope"]
    assert w.store.write(
        row["id"],
        row["generation"],
        "tool_completed",
        {"tool": original["tool"], "result_ref": original["result_ref"], "status": "ok"},
        artifact=original,
    )
    fresh = Invocation(
        w.owner,
        w.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    expanded = tools.call(fresh, "evidence.result", projected["expand"]["arguments"])
    assert expanded.status == "ok", expanded.error
    assert expanded.data["value"] == original["data"]["value"]
    assert expanded.data["value"]["definition"] == saved.data["value"]["definition"]


@pytest.mark.parametrize("description", [False, True])
def test_plan_reading_names_original_and_derived_choices_without_rewriting_the_plan(
    workspace, monkeypatch, description
):
    from copy import deepcopy

    from grammosaic.app.relationships.defaults import design_defaults
    from grammosaic.app.storage import TransformRow
    from grammosaic.assistant.tools.contracts import PlanOutput
    from grammosaic.assistant.tools.handlers.workspace import PlanRead, PlanSave, WorkspaceTools
    from grammosaic.data.exploration.types import TransformCommand
    from grammosaic.data.measurements.derived import derived_definition, derived_interpretation
    from grammosaic.data.measurements.models import Category, ValueDomain
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.research.measurement_interpretations import register_product
    from grammosaic.research.objects import Material
    from grammosaic.research.transforms import product_storage
    from tests.fixtures.measurements import adopt_frozen_materials
    from tests.fixtures.transforms import product, source_definition

    w = workspace
    research_id = w.research["id"]
    y = source_definition("grambank:Y", "Original language feature", "language")
    y.value_domain = ValueDomain(
        declared_scale="nominal",
        categories=[
            Category(code="absent", label="Absent"),
            Category(code="present", label="Present"),
        ],
    )
    parent = source_definition("dplace:source_codes", "Source categories")
    parent.value_domain = ValueDomain(
        declared_scale="nominal",
        categories=[
            Category(code="original-a", label="Original A"),
            Category(code="original-b", label="Original B"),
        ],
    )
    parent_readings = {parent.id: [default_interpretation(parent)]}
    mapping = [
        {"from_code": "original-a", "to_code": "a", "label": "Merged A"},
        {"from_code": "original-b", "to_code": "b", "label": "Retained B"},
    ]
    x = derived_definition(
        identifier="derived:merged_categories",
        name="Researcher's merged categories",
        description="Explicit synthetic category merge",
        anchor=parent,
        domain=ValueDomain(
            declared_scale="nominal",
            categories=[
                Category(code="a", label="Merged A"),
                Category(code="b", label="Retained B"),
            ],
        ),
        inputs=[parent],
        input_interpretations=parent_readings,
        execution_ref="synthetic-merge",
        operation="category_merge",
        parameters={"mapping": mapping},
        research_id=research_id,
    )
    categorical = product(x.id, research_id=research_id, inputs=[parent]).model_copy(
        update={
            "definition": x,
            "interpretation": derived_interpretation(x),
            "input_interpretations": parent_readings,
            "command": TransformCommand(
                input_variable_ids=[parent.id],
                output_variable_id=x.id,
                method={"kind": "category_merge", "mapping": mapping},
            ),
            "fixed_parameters": {"mapping": mapping},
        }
    )
    numeric = product("derived:numeric_measurement", research_id=research_id)
    materials = [
        Material(
            id="adopted-y",
            name=y.name,
            measurement={"id": y.id, "sha256": "original"},
            scope={"kind": "language"},
        ).model_dump(mode="json")
    ]
    products = []
    with w.service.database.session() as session:
        record = w.service.owned(session, w.owner, research_id)
        for value in (categorical, numeric):
            register_product(session, record, value)
            payload, summary = product_storage(value, [])
            session.add(
                TransformRow(
                    variable_id=value.variable_id, research_id=research_id, payload=payload
                )
            )
            products.append(summary)
            materials.append(
                Material(
                    id="adopted-" + value.variable_id,
                    name=value.definition.name,
                    measurement=summary["measurement"],
                    scope={"kind": "society"},
                ).model_dump(mode="json")
            )
        record.payload = {
            **record.payload,
            "products": products,
            "materials": materials,
            "bag": [material["id"] for material in materials],
        }
        definitions = {y.id: y, x.id: x, numeric.variable_id: numeric.definition}
        interpretations = {
            y.id: [default_interpretation(y)],
            x.id: [categorical.interpretation],
            numeric.variable_id: [numeric.interpretation],
        }
        adopt_frozen_materials(session, record, materials, definitions, interpretations)
        session.commit()

    def forbidden(*args, **kwargs):
        pytest.fail(
            "Plan reading must use its actual adopted definitions, not current source cards"
        )

    monkeypatch.setattr(w.service.evidence, "card", forbidden)
    defaults = design_defaults().model_dump(mode="json")
    row = start(w, text="Save the adopted measurements as a research plan")
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    ctx = Invocation(
        w.owner, research_id, row["input"], task_id=row["id"], task_generation=row["generation"]
    )
    tools = WorkspaceTools()
    tools.service = w.service
    command = PlanSave(
        **op(
            title="Description" if description else "Adopted design",
            variables=materials,
            objective={
                "kind": "description" if description else "association",
                "focus_variable_ids": [x.id, numeric.variable_id],
            },
            definition={}
            if description
            else {
                "y_id": y.id,
                "y_codes": {"absent": 0, "present": 1},
                "society_collection_id": "EA",
                "terms": [
                    {
                        "variable_id": x.id,
                        "kind": "nominal",
                        "code_ids": ["a", "b"],
                        "prior": defaults["category_prior"],
                    }
                ],
                "intercept_prior": defaults["intercept_prior"],
                "parameters": defaults["parameters"],
            },
        )
    )
    result = tools.workspace_save_plan(ctx, command)
    saved = result["value"]
    original = deepcopy(saved)
    assert tools.workspace_save_plan(ctx, command) == result
    assert tools.workspace_plan(ctx, PlanRead(plan_id=saved["id"])) == result
    PlanOutput.model_validate(result)
    reading = result["reading"]
    assert [value["name"] for value in reading["variables"]] == [
        "Original language feature",
        "Researcher's merged categories",
        "Saved log X",
    ]
    assert [value["numeric"] for value in reading["variables"]] == [False, False, True]
    assert reading["variables"][0]["categories"] == [
        {"code_id": "absent", "label": "Absent", "event": None if description else 0},
        {"code_id": "present", "label": "Present", "event": None if description else 1},
    ]
    assert reading["variables"][1]["categories"] == [
        {"code_id": "a", "label": "Merged A", "event": None},
        {"code_id": "b", "label": "Retained B", "event": None},
    ]
    assert reading["objective"]["kind"] == ("description" if description else "association")
    assert reading["preparation"] is None
    assert result["value"] == original == w.service.plan(w.owner, research_id, saved["id"])


def test_transform_reader_returns_saved_product_without_write_or_recalculation():
    from grammosaic.assistant.tools.handlers.workspace import TransformRead, WorkspaceTools
    from grammosaic.platform.contracts import Model

    class SavedProduct(Model):
        variable_id: str
        values: list[float | None]
        input_sha256: str

    product = SavedProduct(
        variable_id="derived:saved", values=[0.0, None, -1.0], input_sha256="source"
    )
    calls = []

    def read(owner, research_id, variable_id):
        calls.append((owner, research_id, variable_id))
        return product

    tools = WorkspaceTools()
    tools.service = SimpleNamespace(transform=read)
    ctx = SimpleNamespace(owner="owner", research_id="research")
    request = TransformRead(variable_id=product.variable_id, reading="product")
    first = tools.workspace_transform_read(ctx, request)
    second = tools.workspace_transform_read(ctx, request)
    assert first == second == {"value": product.model_dump(mode="json")}
    assert calls == [("owner", "research", "derived:saved")] * 2


def test_product_summaries_supply_original_saved_measurement_identity():
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    measurement = {"id": "derived:saved", "sha256": "saved-product-hash"}
    agent.ctx.research["products"] = [{"measurement": measurement}]
    assert agent.measurement_references()[measurement["id"]] == measurement
    agent.ctx.research["products"] = []
    agent.ctx.results["transform-call"] = {
        "status": "ok",
        "tool": "workspace.trial.transform",
        "data": {
            "value": {
                "bag": [],
                "materials": [],
                "plans": [],
                "products": [{"measurement": measurement}],
            }
        },
    }
    # A historical write receipt cannot revive a product removed from current state.
    assert measurement["id"] not in agent.measurement_references()


def test_material_directory_and_plan_mapping_survive_every_default_projection(
    workspace, monkeypatch
):
    from copy import deepcopy

    from grammosaic.assistant.tasks.context import model_research_state, worker_context
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.workflows.tool_feedback import compact
    from grammosaic.research.objects import ScopeMaterials

    w = workspace
    w.service.preparations = SimpleNamespace(assets=SimpleNamespace(ready=lambda: object()))
    monkeypatch.setattr(
        "grammosaic.research.material_scope.classification_nodes",
        lambda _: {
            "family-a": {"ancestors": []},
        },
    )
    measurement = {"id": "grambank:Y", "sha256": "exact-source"}
    initial = w.service.add_variables(w.owner, w.research["id"], [measurement])
    broad = next(item for item in initial["materials"] if item["id"] == initial["bag"][0])
    scoped = w.service.scope_materials(
        w.owner,
        w.research["id"],
        ScopeMaterials(
            **op(
                material_ids=[broad["id"]],
                scope={"kind": "language", "family_roots": ["family-a"]},
            )
        ),
    )
    narrow = scoped["materials"][0]
    plan = w.service.save_plan(
        w.owner, w.research["id"], SaveWorkspacePlan(**op(title="Scoped plan", variables=[narrow]))
    )
    # Removing from the shelf does not remove the original material used by the plan.
    w.service.remove_variable(w.owner, w.research["id"], narrow["id"])
    research = w.service.get(w.owner, w.research["id"])
    original = deepcopy(research)
    overview = model_research_state(w.service, w.owner, research["id"], research)
    assert overview["materials"] == [{
        **{key: narrow[key] for key in ("id", "name", "measurement", "scope")},
        "in_bag": False,
    }]
    mapped = overview["plans"][0]["variables"][0]
    assert mapped["material_id"] == narrow["id"]
    assert mapped["measurement"] == measurement
    assert mapped["scope"] == narrow["scope"]
    assert mapped["name"] == narrow["name"]
    assert "definition" not in overview["plans"][0]
    assert research == original

    row = start(w, text="Explain the two material scopes without running")
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    ctx = Invocation(
        w.owner, research["id"], research, task_id=row["id"], task_generation=row["generation"]
    )
    ctx.research = overview
    frame = worker_context(
        ctx, row, "Explain the two material scopes without running", None, {}, []
    )
    assert frame["research_state"]["materials"] == overview["materials"]
    ctx.research = research
    tools = ResearchTools(w.service, w.store.config)
    try:
        for name in ("workspace.read", "research.context"):
            read = tools.call(ctx, name, {})
            assert read.status == "ok", read.error
            projected = compact(read.model_dump(mode="json"))["data"]
            directory = projected["research" if name == "research.context" else "value"]
            assert directory["materials"] == overview["materials"]
            # Browser/tool directories keep their contract; the model additionally
            # names the complete frozen adoption for exact-content sharing.
            actual = directory["plans"][0]["variables"][0]
            for key in ("id", "material_id", "measurement", "scope", "name", "adoption"):
                assert actual[key] == mapped[key]
            assert actual["categories"] == mapped["categories"]
        # A repeated write returns only actual changes, keeping the complete state locally.
        receipt = tools.call(ctx, "workspace.bag.add", {"variables": [measurement]})
        assert receipt.status == "ok", receipt.error
        assert "reading" not in receipt.data
        assert "plans" not in receipt.data["value"]
        assert all(
            material["measurement"] == measurement
            for material in receipt.data["value"]["materials"]
        )
        repeated = tools.call(ctx, "workspace.bag.add", {"variables": [measurement]})
        assert repeated.status == "ok", repeated.error
        assert "materials" not in repeated.data["value"]
        refs = repeated.data["value"]["adopted_materials"]
        assert refs == receipt.data["value"]["adopted_materials"]
        assert refs[0]["reference"] == {
            "kind": "material",
            "material_id": refs[0]["record_target"]["id"],
        }
        assert ctx.research["plans"][0] == plan
        assert ctx.research["materials"] == w.service.get(w.owner, research["id"])["materials"]
    finally:
        tools.close()


def test_saved_draft_overview_exposes_unset_roles_from_original_readiness(workspace):
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.workflows.tool_feedback import compact

    w = workspace
    row = start(w, text="Save the draft without running")
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    ctx = Invocation(
        w.owner,
        w.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    tools = ResearchTools(w.service, w.store.config)
    saved = tools.call(ctx, "workspace.plan.save", op(title="Draft"))
    assert saved.status == "ok", saved.error
    view = compact(saved.model_dump(mode="json"))
    assert view["data"]["value"]["variables"] == []
    assert saved.data["method"]["fixed_priors"]["saved_intercept_prior"] is not None
    assert saved.data["reading"]["method"]["saved_parameter_fields"] == [
        key
        for key, value in saved.data["value"]["definition"]["parameters"].items()
        if value is not None
    ]
    assert view["data"]["method_readiness"] == saved.data["method_readiness"]
    assert view["data"]["method_readiness"]["complete"] is False
    assert view["data"]["method_readiness"]["issues"]
    assert view["data"]["value"]["planned_outputs"] == saved.data["value"]["outputs"]


def test_dependence_revision_is_small_and_explicit_null_clears_only_its_block(workspace):
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
    from grammosaic.assistant.workflows.tool_feedback import compact

    w = workspace
    saved = w.service.save_plan(
        w.owner,
        w.research["id"],
        SaveWorkspacePlan(
            **op(
                title="Original title",
                question="Original question",
                outputs={"prior_predictive": True},
                definition={
                    "parameters": {
                        "phylogeny": {"sigma": 1, "probability": 0.05},
                        "spatial": {
                            "range_km": 1000,
                            "range_probability": 0.5,
                            "sigma": 1,
                            "sigma_probability": 0.05,
                            "mesh_globe": 32,
                        },
                    }
                },
            )
        ),
    )
    other = plan(w, "Another plan")
    task = start(w)
    w.store.write(task["id"], task["generation"], "progress", {}, status="running")
    ctx = Invocation(
        w.owner,
        w.research["id"],
        task["input"],
        task_id=task["id"],
        task_generation=task["generation"],
    )
    name = "workspace.plan.update_dependence"
    tools = ResearchTools(w.service, w.store.config)
    try:
        agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=[name]))
        schema = native_parameters(agent, name)
        assert set(schema["required"]) == {"plan_id", "expected_version", "updates", "rationale"}
        args = op(
            plan_id=saved["id"],
            expected_version=saved["version"],
            rationale=None,
            updates=[
                {"field": "phylogeny", "value": None},
                {"field": "family_heterogeneity", "value": None},
            ],
        )
        forbidden = tools.call(ctx, name, {**args, "title": "Overwrite title"})
        assert forbidden.status == "error"
        receipt = tools.call(ctx, name, args)
        assert receipt.status == "ok", receipt.error
        expected = {
            "id": saved["id"],
            "version": saved["version"] + 1,
            "changes": [
                {
                    "field": "phylogeny",
                    "before": {"sigma": 1, "probability": 0.05},
                    "after": None,
                }
            ],
            "previous_frozen_binding": {"preparation_job_id": None, "analysis_plan_id": None},
        }
        assert compact(receipt.model_dump(mode="json"))["data"] == {"value": expected}
        repeat = tools.call(ctx, name, args)
        assert repeat.data["value"] == expected
        read = tools.call(
            ctx, "workspace.plan.read", {"plan_id": saved["id"], "part": "definition"}
        )
        assert read.status == "ok", read.error
        actual = read.data["value"]
        assert actual == {
            **saved,
            "version": expected["version"],
            "definition": {
                **saved["definition"],
                "parameters": {**saved["definition"]["parameters"], "phylogeny": None},
            },
        }
        assert w.service.plan(w.owner, w.research["id"], other["id"]) == other
        same = tools.call(
            ctx,
            name,
            op(
                plan_id=saved["id"],
                expected_version=actual["version"],
                updates=args["updates"],
            ),
        )
        assert same.data["value"] == {**expected, "changes": []}
    finally:
        tools.close()


def test_all_research_reads_and_writes_share_named_objects_and_exact_method(workspace):
    from grammosaic.assistant.tasks.context import model_research_state
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.workflows.tool_feedback import compact

    w = workspace
    row = start(w, text="Save the chosen prior; do not run")
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    tools = ResearchTools(w.service, w.store.config)
    ctx = Invocation(
        w.owner,
        w.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    try:
        saved = tools.call(
            ctx,
            "workspace.plan.save",
            op(
                title="Adopted choices",
                definition={"parameters": {"phylogeny": {"sigma": 2.5, "probability": 0.2}}},
            ),
        )
        assert saved.status == "ok", saved.error
        plan = saved.data["value"]
        ctx.research = w.service.get(w.owner, w.research["id"])
        whole = tools.call(ctx, "workspace.read", {})
        current = tools.call(ctx, "research.context", {})
        assert whole.status == current.status == "ok"
        expected = compact(saved.model_dump(mode="json"))["data"]["value"]
        expected.pop("choice_reasons", None)
        for reading in (
            compact(whole.model_dump(mode="json"))["data"]["value"],
            compact(current.model_dump(mode="json"))["data"]["research"],
            model_research_state(w.service, w.owner, w.research["id"], ctx.research),
        ):
            assert reading["plans"][0] == expected
            assert "definition" not in reading["plans"][0]
        method = tools.call(ctx, "workspace.plan.read", {"plan_id": plan["id"], "part": "method"})
        assert method.status == "ok", method.error
        meaning = compact(method.model_dump(mode="json"))["data"]["method"]
        assert meaning["values_source"] == "saved_definition"
        assert meaning["pc_priors"][0]["adopted_statement"] == "P(sigma_g > 2.5) = 0.2"
        definition = tools.call(
            ctx, "workspace.plan.read", {"plan_id": plan["id"], "part": "definition"}
        )
        assert method.result_ref != definition.result_ref
        assert ctx.results[method.result_ref]["input"]["part"] == "method"
        assert compact(definition.model_dump(mode="json"))["data"]["value"] == plan
        expanded = tools.call(
            ctx, "evidence.result", {"result_ref": whole.result_ref + "#/data/value/plans/0"}
        )
        assert expanded.data["value"] == plan
        added = tools.call(
            ctx, "workspace.bag.add", {"variables": [{"id": "dplace:X", "sha256": "source"}]}
        )
        assert added.status == "ok", added.error
        projected = compact(added.model_dump(mode="json"))["data"]["value"]
        assert projected["materials"][0]["name"] == "Source name for dplace:X"
        assert projected["bag"] == [projected["materials"][0]["id"]]
        assert "plans" not in projected
        assert "plans" not in added.data["value"]
        assert ctx.research["plans"][0]["definition"] == plan["definition"]
    finally:
        tools.close()


@pytest.mark.parametrize("readable", [True, False])
def test_literature_tools_share_metadata_and_respect_stop(workspace, monkeypatch, readable):
    from grammosaic.assistant.tasks.context import model_research_state
    from grammosaic.assistant.tools.handlers.context import ContextTools
    from grammosaic.assistant.tools.handlers.workspace import (
        AddLiterature,
        LiteratureRemove,
        WorkspaceTools,
    )
    from grammosaic.errors import ConflictError

    w = workspace
    material = {
        "work_id": "original-work",
        "release": "original-release",
        "title": "Original title",
        "authors": [{"family": "Author"}],
        "year": 2025,
        "doi": None,
        "document_id": "original-document" if readable else None,
        "file_sha256": "a" * 64 if readable else None,
        "readable": readable,
    }
    # Stub the external catalogue only. The application binds its release to a
    # catalogue position and projects that position into the assistant's directory.
    monkeypatch.setattr(
        "research_literature.search.knowledge_base.material_metadata",
        lambda *args: dict(material),
    )
    row = start(w, text="Keep this literature")
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    tools = WorkspaceTools()
    tools.service = w.service
    ctx = Invocation(
        w.owner,
        w.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    command = AddLiterature(work_id=material["work_id"], release=material["release"])
    receipt = tools.literature_add(ctx, command)
    saved, = receipt["value"]["literature"]
    assert {key: saved.get(key) for key in material} == material
    assert saved["readings"][0]["scope"] == "catalogue"
    assert saved["readings"][0]["library_work_id"] == material["work_id"]
    current = w.service.get(w.owner, w.research["id"])
    assert current["literature"][0]["readings"][0]["release"] == material["release"]
    directory = model_research_state(w.service, w.owner, w.research["id"], current)
    assert directory["literature"][0]["body_read"] is False
    reader = directory["literature"][0]["read"]
    assert reader == (
        {"tool": "literature.contents", "arguments": {"document_id": "original-document"}}
        if readable
        else None
    )
    ctx.research = current
    tools._literature_pointer = None
    context = ContextTools.context(tools, ctx, None)
    assert context["value"]["research"]["literature"] == [saved]
    assert tools.workspace_read(ctx, None)["reading"]["literature"] == directory["literature"]
    # Attachment snapshot preserves the original document after shelf removal.
    reference = {
        "kind": "literature",
        "work_id": material["work_id"],
        "release": material["release"],
    }
    from grammosaic.app.research.discussion_contracts import LiteratureReference
    from grammosaic.app.research.discussions import freeze_reference

    frozen = freeze_reference(
        w.service, w.owner, w.research["id"], LiteratureReference.model_validate(reference)
    )
    tools.literature_remove(ctx, LiteratureRemove(work_id=material["work_id"]))
    assert frozen["value"]["document_id"] == material["document_id"]
    tools.literature_add(ctx, command)
    w.store.command(
        w.owner,
        w.research["id"],
        "stop",
        TaskCommand(
            **op(expected_version=w.store.get(w.owner, w.research["id"], row["id"])["version"])
        ),
        row["id"],
    )
    with pytest.raises(ConflictError):
        tools.literature_remove(ctx, LiteratureRemove(work_id=material["work_id"]))
    with pytest.raises(ConflictError):
        tools.literature_add(ctx, command)
    assert w.service.get(w.owner, w.research["id"])["literature"] == current["literature"]


def test_native_transform_schema_uses_saved_material_ids_and_supported_methods():
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.requirements.allowed_tools.append("materials.transform")
    schema = native_parameters(agent, "materials.transform")
    assert {"input_variable_ids", "method"} <= set(schema["required"])
    assert "expected_trial_version" not in schema["properties"]
    retired = {"ScaleMethod", "WinsorizeMethod"}
    assert not any(name.rsplit("_", 1)[-1] in retired for name in schema["$defs"])
    numeric = schema["$defs"]["NumericMethod"]["properties"]
    assert numeric["function"]["enum"] == ["ln", "log10"]
    assert "exponent" not in numeric
    binning = schema["$defs"]["BinMethod"]["properties"]
    assert set(binning) == {"kind", "cutpoints"}
    assert "cutpoints" in schema["$defs"]["BinMethod"]["required"]
    assert binning["cutpoints"]["minItems"] == 1


def test_native_reduction_tools_and_selected_product_references():
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    names = ["materials.transform", "workspace.reduction.read", "materials.reduction.select"]
    agent.requirements.allowed_tools.extend(names)
    schema = native_parameters(agent, "materials.transform")
    branches = {name: native_parameters(agent, name) for name in names}
    assert set(branches["workspace.reduction.read"]["properties"]) == {"calculation_id"}
    assert set(branches["materials.reduction.select"]["properties"]) == {
        "calculation_id",
        "components",
        "operation_basis",
    }
    assert "reduction" in json.dumps(schema["$defs"])
    measurement = {"id": "derived:axis", "sha256": "fixed-axis"}
    agent.ctx.research["products"] = [{"measurement": measurement}]
    agent.ctx.results["select"] = {
        "status": "ok",
        "tool": "materials.reduction.select",
        "data": {
            "value": {
                "bag": [],
                "materials": [],
                "plans": [],
                "products": [{"measurement": measurement}],
            }
        },
    }
    assert agent.measurement_references()[measurement["id"]] == measurement


@pytest.mark.parametrize("components", [[0], [1, 1], [True], [1.0], []])
def test_reduction_selection_rejects_invalid_axis_numbers(components):
    from grammosaic.assistant.tools.handlers.materials import MaterialReductionSelect

    with pytest.raises(ValidationError):
        MaterialReductionSelect(calculation_id="saved", **op(components=components))


def test_unified_measurement_proposal_preserves_pending_state_and_adopts_only_its_material(
    workspace,
):
    from grammosaic.assistant.tools.handlers.workspace import (
        ProposalCreate,
        ProposalResolve,
        WorkspaceTools,
    )

    w = workspace
    row = start(w, text="Suggest a measurement")
    w.store.write(row["id"], row["generation"], "progress", {}, status="running")
    tools = WorkspaceTools()
    tools.service = w.service
    ctx = Invocation(
        w.owner,
        w.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
    )
    proposal = tools.workspace_proposal_create(
        ctx,
        ProposalCreate(
            **op(
                target={
                    "kind": "measurements",
                    "measurements": [
                        {"id": "grambank:Y", "sha256": "original"},
                    ],
                },
                rationale="Relevant source measurement",
            )
        ),
    )["value"]
    assert proposal["kind"] == "measurements" and proposal["status"] == "pending"
    before = w.service.get(w.owner, w.research["id"])
    assert not before["bag"] and not before["plans"]
    result = tools.workspace_proposal_resolve(
        ctx,
        ProposalResolve(**op(proposal_id=proposal["id"], outcome="adopt")),
    )["value"]
    assert len(result["bag"]) == 1 and "plans" not in result
    assert ctx.research["plans"] == []
    material = next(item for item in result["materials"] if item["id"] == result["bag"][0])
    assert material["measurement"] == {"id": "grambank:Y", "sha256": "original"}
    assert tools.workspace_proposals_read(ctx, None)["items"][0]["status"] == "adopted"


def test_write_receipt_contains_only_changed_objects_and_removals_and_updates_context(monkeypatch):
    from copy import deepcopy

    from grammosaic.assistant.tools.handlers.workspace import WorkspaceTools

    previous = {
        "id": "research",
        "version": 1,
        "updated_at": "before",
        "evidence": None,
        "materials": [{"id": "m1", "name": "First"}, {"id": "m2", "name": "Second"}],
        "bag": ["m1", "m2"],
        "plans": [{"id": "p", "title": "Unchanged"}],
    }
    current = {
        **deepcopy(previous),
        "version": 2,
        "updated_at": "after",
        "materials": [{"id": "m1", "name": "Renamed"}, {"id": "m3", "name": "New"}],
        "bag": ["m1", "m3"],
    }
    host = WorkspaceTools()
    host.service = SimpleNamespace()
    ctx = SimpleNamespace(owner="owner", research_id="research", research=previous)
    monkeypatch.setattr(
        "grammosaic.assistant.tools.handlers.workspace.model_research_state",
        lambda *a: pytest.fail("Writes must not rebuild the research directory"),
    )
    receipt = host._research_receipt(ctx, current)
    assert receipt == {
        "value": {
            "id": "research",
            "version": 2,
            "updated_at": "after",
            "materials": current["materials"],
            "bag": ["m3"],
            "removed": {"materials": ["m2"], "bag": ["m2"]},
        }
    }
    assert ctx.research["plans"] == current["plans"]
    assert ctx.research["materials"] == current["materials"]
    assert host._research_receipt(ctx, current) == {
        "value": {"id": "research", "version": 2, "updated_at": "after"}
    }
