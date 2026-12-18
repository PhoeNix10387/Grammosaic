"""Explicit object snapshots and task control on an isolated development database."""

import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from grammosaic.app.research.contracts import CreateResearch
from grammosaic.app.research.user_messages import read_user_message
from grammosaic.app.storage import TABLES, TaskRow
from grammosaic.assistant.tasks.actions import read_discussion
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskStore
from grammosaic.assistant.tools.types import Invocation
from grammosaic.config import ResourceConfig
from grammosaic.data.exploration.types import ExplorationResult
from grammosaic.platform.database import Base, Database
from grammosaic.research.activities import SaveActivity, save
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


def activity(w, title, identity=None):
    return save(
        w.service, w.owner, w.research["id"], SaveActivity(**op(title=title, id=identity))
    ).model_dump(mode="json")


def adopted_materials(w, measurements):
    research = w.service.add_variables(w.owner, w.research["id"], measurements)
    return [item for item in research["materials"] if item["id"] in research["bag"]]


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


def test_multiple_attachments_capture_original_semantics_and_user_text(workspace):
    w = workspace
    a, b = activity(w, "A"), activity(w, "B")
    text = "  Compare A and B.\nDo not run.  "
    material = adopted_materials(w, [{"id": "grambank:GB001", "sha256": "one"}])[0]
    refs = [
        {"kind": "activity", "activity_id": a["id"]},
        {"kind": "activity", "activity_id": b["id"]},
        {"kind": "variable", "measurement": {"id": "grambank:GB001", "sha256": "one"}},
        {"kind": "exploration", "query": {"variables": [material["id"]]}},
    ]
    task = start(w, refs, text)
    assert [ref["kind"] for ref in task["references"]] == [
        "activity",
        "activity",
        "variable",
        "exploration",
    ]
    assert [ref["value"]["activity"]["title"] for ref in task["references"][:2]] == ["A", "B"]
    activity(w, "Changed A", a["id"])
    original = w.store.get(w.owner, w.research["id"], task["id"])
    assert original["references"][0]["value"]["activity"]["title"] == "A"
    with w.service.database.session() as session:
        row = session.get(TaskRow, task["id"])
        message = read_user_message(session, row)
        assert message.text == text
        assert len(message.references) == 4


def test_no_attachment_never_infers_only_saved_activity_and_edits_do_not_stale_task(workspace):
    w = workspace
    activity(w, "Only activity")
    task = start(w, text="Read the research state")
    assert task["references"] == []
    w.service.add_variables(w.owner, w.research["id"], [{"id": "dplace:EA001", "sha256": "two"}])
    assert w.store.live(task["id"], task["generation"])
    second = start(w, text="What is the progress?")
    assert second["status"] == "queued"
    assert w.store.get(w.owner, w.research["id"], task["id"])["status"] == "queued"
    assert second["references"] == []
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
            "kind": "activity",
            "request": {"kind": "activity", "activity_id": "A"},
            "value": {"activity": {"id": "A", "title": "Original A"}},
        },
        {
            "kind": "activity",
            "request": {"kind": "activity", "activity_id": "B"},
            "value": {"activity": {"id": "B", "title": "Original B"}},
        },
    ]
    ctx = Invocation("owner", "research", {}, references=references)
    results = read_discussion(None, ctx)
    assert [value["data"]["value"]["value"]["activity"]["title"] for value in results] == [
        "Original A",
        "Original B",
    ]
    assert len(ctx.results) == 2
    assert ctx.references == references


def test_retired_single_target_inputs_are_rejected():
    with pytest.raises(ValidationError):
        StartTask(**op(expected_version=1, question="Read", discussion={"kind": "activity"}))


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


def test_workspace_read_exposes_saved_analysis_and_report_metadata(workspace, monkeypatch):
    from grammosaic.app import reports
    from grammosaic.assistant.tools.handlers.workspace import WorkspaceTools

    w = workspace
    summary = reports.ReportSummary(
        id="saved-report",
        publication="published",
        research_id=w.research["id"],
        title="Original result report",
        created_at="2026-10-17T00:00:00+00:00",
    )
    monkeypatch.setattr(reports, "list_reports", lambda service, owner, rid: [summary])
    tools = WorkspaceTools()
    tools.service = w.service
    ctx = Invocation(w.owner, w.research["id"], w.research)
    result = tools.workspace_read(ctx, None)
    assert result["analyses"] == []
    assert result["reports"] == [summary.model_dump(mode="json")]
    assert result["value"]["analyses"] == [] and "reports" not in result["value"]
    assert "saved-report" in json.dumps(result)


def test_workspace_tools_have_closed_native_schemas():
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.requirements.allowed_tools += [
        "workspace.read",
        "exploration.form",
        "code.workspace",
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
    saved = activity(w, "Original")
    request = StartTask(
        **op(
            expected_version=w.research["version"],
            question="Read original",
            references=[{"kind": "activity", "activity_id": saved["id"]}],
        )
    )
    first = w.store.command(w.owner, w.research["id"], "start", request)
    activity(w, "Changed", saved["id"])
    retried = w.store.command(w.owner, w.research["id"], "start", request)
    assert retried == first
    assert retried["references"][0]["value"]["activity"]["title"] == "Original"


def test_production_turn_receives_multiple_objects_and_exact_user_text(workspace):
    import json

    from grammosaic.assistant.tasks.runtime import AssistantRuntime
    from tests.fixtures.assistant.native import current_frame, tool_receipts

    w = workspace
    a, b = activity(w, "Original A"), activity(w, "Original B")
    frames = []
    observed = []

    class Client:
        async def respond(self, **kwargs):
            messages = kwargs["input"]
            frame = current_frame(messages)
            frames.append(frame)
            if len(frames) == 1:
                assert {
                    "role": "user",
                    "content": "Compare these two saved activities.",
                } in messages
                reads = [ref["read"] for ref in frame["references"]]
                return {
                    "id": "read-linked-activities",
                    "status": "completed",
                    "output": [
                        {
                            "type": "function_call",
                            "name": call["tool"].replace(".", "__"),
                            "arguments": json.dumps(call["arguments"]),
                            "call_id": f"activity-{i}",
                        }
                        for i, call in enumerate(reads)
                    ],
                }, {}
            observed.extend(tool_receipts(messages))
            return native_response(
                {"step": {"kind": "answer", "text": "Both activity titles are available."}}
            ), {}

        async def close(self):
            pass

    runtime = AssistantRuntime(w.service, w.store.config, Client)
    task = start(
        w,
        [
            {"kind": "activity", "activity_id": a["id"]},
            {"kind": "activity", "activity_id": b["id"]},
        ],
        "Compare these two saved activities.",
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


def test_assistant_requirement_needs_no_proposal(workspace):
    from grammosaic.assistant.tools.handlers.workspace import (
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
    assert tools.workspace_proposals_read(ctx, None)["items"] == []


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
        "tool": "materials.transform",
        "data": {
            "value": {
                "bag": [],
                "materials": [],
                "products": [{"measurement": measurement}],
            }
        },
    }
    # A historical write receipt cannot revive a product removed from current state.
    assert measurement["id"] not in agent.measurement_references()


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
        ProposalResolve,
        ProposeMeasurements,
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
        ProposeMeasurements(
            **op(
                measurements=[
                    {"id": "grambank:Y", "sha256": "original"},
                ],
                rationale="Relevant source measurement",
            )
        ),
    )["value"]
    assert proposal["kind"] == "measurements" and proposal["status"] == "pending"
    before = w.service.get(w.owner, w.research["id"])
    assert not before["bag"]
    result = tools.workspace_proposal_resolve(
        ctx,
        ProposalResolve(**op(proposal_id=proposal["id"], outcome="adopt")),
    )["value"]
    assert len(result["bag"]) == 1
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
        "materials": [{"id": "m1", "name": "First"}, {"id": "m2", "name": "Second"}],
        "bag": ["m1", "m2"],
        "requirements": [{"id": "p", "version": 1, "text": "Unchanged"}],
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
    assert ctx.research["requirements"] == current["requirements"]
    assert ctx.research["materials"] == current["materials"]
    assert host._research_receipt(ctx, current) == {
        "value": {"id": "research", "version": 2, "updated_at": "after"}
    }
