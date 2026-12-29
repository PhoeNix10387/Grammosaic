"""Owned evidence roots and their JSON locations fail independently."""

from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.research.claims import Claim
from grammosaic.storage.workspace import ArtifactRow
from tests.fixtures.assistant.tools import begin, create, edit
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def start(store, ctx):
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=ctx.research["version"],
            question="Read original owned evidence",
        ),
    )
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    assert store.write(ctx.task_id, ctx.task_generation, "started", {}, status="running")


def artifact(store, ctx, root, tool, value, **fields):
    payload = {
        "status": "ok",
        "tool": tool,
        "result_ref": root,
        "research_id": ctx.research_id,
        "data": {"value": value},
        **fields,
    }
    assert store.write(ctx.task_id, ctx.task_generation, "tool_completed", {}, artifact=payload)
    return payload


def test_saved_root_with_wrong_pointer_can_recover_parent_object_and_scalar(tools, monkeypatch):
    from grammosaic.research import evidence_readings

    ctx = begin(tools)
    task = TaskStore(tools.service, tools.config).command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=ctx.research["version"],
            question="Read original owned evidence",
        ),
    )
    root = "result:owned-original"
    original = {
        "tool": "workspace.reference",
        "status": "ok",
        "result_ref": root,
        "data": {"value": {"value": {"value": {"estimate": {"median": 0.25}}}}},
    }
    with tools.service.database.session() as session:
        session.add(ArtifactRow(task_id=task["id"], ref=root, payload=original))
        session.commit()
    loaded = []
    reader = evidence_readings.read_saved_evidence

    def recorded(service, owner, research_id, reference):
        loaded.append(reference)
        return reader(service, owner, research_id, reference)

    monkeypatch.setattr(evidence_readings, "read_saved_evidence", recorded)
    rejected = tools.call(
        ctx, "evidence.result", {"result_ref": root + "#/data/value/value/estimate"}
    )
    assert rejected.status == "error" and rejected.error.code == "invalid_reference"
    assert "Original tool evidence exists" in rejected.error.message
    assert "parent or root" in rejected.error.message
    assert "application saved-result handles" not in rejected.error.message
    assert loaded == [root]
    assert ctx.results[root] == original
    assert tools.call(ctx, "evidence.result", {"result_ref": root}).data["value"] == original
    actual = root + "#/data/value/value/value/estimate"
    assert tools.call(ctx, "evidence.result", {"result_ref": actual}).data["value"] == {
        "median": 0.25
    }
    assert (
        tools.call(ctx, "evidence.result", {"result_ref": actual + "/median"}).data["value"] == 0.25
    )


@pytest.mark.parametrize(("tool", "body", "location", "correct"), [
    ("variables.read", {"data": {"items": [{"definition": {"name": "example"}}]}},
     "/data/value/items/0/definition", "/data/items/0/definition"),
    ("code.execute", {"data": {"value": {"id": "run"}}, "input": {"code": "print(1)"}},
     "/data/value/code", "/input/code"),
])
def test_envelope_mismatch_points_to_exact_saved_detail(tools, tool, body, location, correct):
    ctx = begin(tools)
    root = "result:source"
    ctx.results[root] = {"status": "ok", "tool": tool, "result_ref": root, **body}
    rejected = tools.call(ctx, "evidence.result", {"result_ref": root + "#" + location})
    assert rejected.error.code == "invalid_reference"
    assert root + "#" + correct in rejected.error.message
    assert tools.call(ctx, "evidence.result", {"result_ref": root + "#" + correct}).status == "ok"


def test_missing_evidence_root_is_not_reported_as_a_pointer_error(tools):
    ctx = begin(tools)
    missing = tools.call(
        ctx, "evidence.result", {"result_ref": "result:does-not-exist#/data/value"}
    )
    assert missing.status == "error" and missing.error.code == "not_found"
    assert "Tool evidence reference not found" in missing.error.message
    assert "Original tool evidence exists" not in missing.error.message


@pytest.mark.parametrize("stage", ["independent", "informed"])
def test_saved_source_policy_is_bounded_without_worker_review_payload(stage):
    from grammosaic.assistant.tools.worker_scope import review_saved_source_allowed

    scope = {"review_stage": stage}
    for tool in ("code.read", "research.history", "workspace.report.read", "code.stop"):
        assert not review_saved_source_allowed(scope, tool)
    for tool in ("measurement.read", "exploration.read", "variables.keyword"):
        assert review_saved_source_allowed(scope, tool)
    for tool in (
        "materials.categories",
        "research.record.save",
        "research.record.read",
        "code.artifact",
        "code.execute",
    ):
        assert review_saved_source_allowed(scope, tool) == (stage == "informed")


@pytest.mark.parametrize(
    "source_tool,field", [("code.artifact", "content"), ("code.execute", "stdout")]
)
def test_informed_reviewer_reads_cited_code_artifact_without_new_code_access(
    tools, source_tool, field
):
    from grammosaic.assistant.tools.worker_scope import check_worker_call

    author = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(store, author)
    root = "result:saved-code-artifact"
    artifact(
        store,
        author,
        root,
        source_tool,
        {
            "run_id": "original-run",
            "name": "split.json",
            field: '{"languages": 164, "rate": 0.5423}',
        },
    )
    worker = tools.begin(author.owner, author.research_id)
    pointer = root + "#/data/value/" + field
    worker.worker_scope = {
        "review": {"facts": {"nodes": {"finding": {"evidence_refs": [pointer]}}}},
        "allowed_tools": ["evidence.result", "code.artifact", "code.read", "code.execute"],
        "review_stage": "independent",
        "allow_computation": True,
    }
    result = tools.call(worker, "evidence.result", {"result_ref": pointer})
    assert result.status == "error" and result.error.code == "invalid_authorization"
    assert not worker.results
    worker.worker_scope["review_stage"] = "informed"
    result = tools.call(worker, "evidence.result", {"result_ref": pointer})
    assert result.status == "ok", result
    assert result.data["value"] == '{"languages": 164, "rate": 0.5423}'
    for ref in (root, root + "#/data/value", root + "#/input", "result:uncited-artifact"):
        result = tools.call(worker, "evidence.result", {"result_ref": ref})
        assert result.status == "error" and result.error.code == "invalid_authorization"
    for name in ("code.artifact", "code.read", "code.execute"):
        with pytest.raises(ToolFailure, match="outside this bounded worker task"):
            check_worker_call(worker, tools.tools, name, {})


def test_wrapped_execution_receipt_preserves_saved_stdout_without_independent_access(tools):
    author = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(store, author)
    root, wrapper = "result:saved-execution", "result:wrapped-execution"
    original = {"id": "saved-run", "stdout": "Original interpretation", "status": "succeeded"}
    artifact(store, author, root, "code.execute", original)
    artifact(
        store,
        author,
        wrapper,
        "evidence.result",
        original,
        input={"result_ref": root + "#/data/value"},
    )
    worker = tools.begin(author.owner, author.research_id)
    worker.worker_scope = {
        "review": {"facts": {"nodes": {"finding": {"evidence_refs": [wrapper]}}}},
        "allowed_tools": ["evidence.result"],
        "review_stage": "independent",
    }
    denied = tools.call(worker, "evidence.result", {"result_ref": wrapper})
    assert denied.status == "error" and denied.error.code == "invalid_authorization"
    assert not worker.results
    worker.worker_scope["review_stage"] = "informed"
    read = tools.call(worker, "evidence.result", {"result_ref": wrapper + "#/data/value"})
    assert read.status == "ok", read
    assert read.data["value"] == original
    assert wrapper in worker.loaded_evidence_refs
    assert read.object_ref == root + "#/data/value"
    assert tools.call(worker, "evidence.result", {"result_ref": read.object_ref}).data == read.data
    denied = tools.call(worker, "evidence.result", {"result_ref": root})
    assert denied.status == "error" and denied.error.code == "invalid_authorization"


def test_review_report_receipts_keep_exact_selected_report_scope(tools):
    author = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(store, author)
    for report_id in ("selected", "unrelated"):
        artifact(
            store,
            author,
            "result:" + report_id,
            "workspace.report.read",
            {"body": report_id},
            input={"report_id": report_id, "reading": "body"},
        )
    worker = tools.begin(author.owner, author.research_id)
    worker.worker_scope = {
        "review": {
            "facts": {
                "nodes": {
                    "report:selected": {
                        "report_id": "selected",
                        "evidence_refs": ["result:selected", "result:unrelated"],
                    }
                }
            }
        },
        "allowed_tools": ["evidence.result"],
        "review_stage": "independent",
    }
    response = tools.call(worker, "evidence.result", {"result_ref": "result:selected"})
    assert response.status == "error" and response.error.code == "invalid_authorization"
    worker.worker_scope["review_stage"] = "informed"
    response = tools.call(worker, "evidence.result", {"result_ref": "result:selected#/data/value"})
    assert response.status == "ok" and response.data["value"] == {"body": "selected"}
    response = tools.call(worker, "evidence.result", {"result_ref": "result:unrelated"})
    assert response.status == "error" and response.error.code == "invalid_authorization"


def test_later_record_and_answer_cite_original_frozen_result_without_tool_reread(tools):
    from grammosaic.research.records import read_records

    source = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(store, source)
    from grammosaic.research.code import CodeCommand, execute

    run = execute(
        tools.service,
        source.owner,
        source.research_id,
        CodeCommand(
            operation_id=str(uuid4()),
            title="Observed value",
            language="python",
            code='from pathlib import Path\nPath("outputs/values.json").write_text(\'{"estimate":0.25}\')',
        ),
    )
    assert run.status == "succeeded", run.stderr
    saved = tools.call(
        source, "code.artifact", {"run_id": run.id, "name": "values.json", "pointer": "/estimate"}
    )
    assert saved.status == "ok", saved.error
    original = saved.model_dump(mode="json")
    root = saved.result_ref
    assert store.write(
        source.task_id, source.task_generation, "tool_completed", {}, artifact=original
    )
    pointer = root + "#/data/value/part"
    assert store.write(source.task_id, source.task_generation, "result", {}, status="succeeded")

    later = tools.begin(source.owner, source.research_id)
    start(store, later)
    assert root not in later.results
    result = tools.call(
        later,
        "research.record.save",
        {
            "operation_id": str(uuid4()),
            "record_type": "finding",
            "title": "Saved observation",
            "summary": "Estimate in the original analysis.",
            "content": "The saved estimate was 0.25.",
            "basis": "program_fact",
            "evidence_refs": [pointer],
        },
    )
    assert result.status == "ok", result
    assert result.data["value"]["evidence_refs"] == [pointer]
    assert later.results[root] == original
    assert [item["result"]["tool"] for item in later.trace] == ["research.record.save"]

    answer = tools.begin(source.owner, source.research_id)
    claim = Claim(
        text="The original estimate was 0.25.",
        basis="program_fact",
        qualification="Original fit",
        evidence_refs=[pointer],
    )
    tools.validate_claim(answer, claim)
    assert claim.citation_status == "resolved" and not answer.trace
    assert store.write(
        later.task_id,
        later.task_generation,
        "result",
        {"claims": [claim.model_dump(mode="json")]},
        status="succeeded",
    )
    with tools.service.database.session() as session:
        assert session.get(ArtifactRow, (later.task_id, root)) is None
        research = tools.service.owned(session, later.owner, later.research_id)
        records = read_records(session, research)
        from grammosaic.research.records import project_evidence_objects

        project_evidence_objects(session, later.research_id, records)
    entry = next(item for item in records if item.id == f"task:{later.task_id}:claim:0")
    assert [(t.id, t.artifact_name, t.pointer) for t in entry.evidence_objects] == [
        (run.id, "values.json", "/estimate")
    ]


def test_later_citations_reject_missing_foreign_empty_and_inexact_locations(tools):
    source = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(store, source)
    artifact(store, source, "result:original", "code.artifact", {"estimate": 0.25})
    artifact(store, source, "result:empty", "variables.keyword", None, status="no_matches")
    later = tools.begin(source.owner, source.research_id)
    other = begin(tools)
    bob = tools.begin("bob", create(tools, "bob")["id"])
    for ctx, ref, expected in [
        (other, "result:original#/data/value/estimate", "invalid_reference"),
        (bob, "result:original#/data/value/estimate", "invalid_reference"),
        (later, "result:missing#/data/value/estimate", "invalid_reference"),
        (later, "result:original#//data/value/estimate", "invalid_reference"),
        (later, "result:empty", "insufficient_evidence"),
    ]:
        with pytest.raises(ToolFailure) as error:
            tools.references(ctx, [ref])
        assert error.value.code == expected
        claim = Claim(
            text="An unsupported claim.", basis="inference", qualification="", evidence_refs=[ref]
        )
        tools.validate_claim(ctx, claim)
        assert claim.citation_status == "unresolved"


@pytest.mark.parametrize(
    "author_tool", ["research.record.save", "workspace.reference", "code.read"]
)
def test_independent_reviewer_cannot_cite_or_read_saved_author_interpretation(tools, author_tool):
    author = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(store, author)
    root, wrapper = "result:author", "result:wrapper"
    value = (
        {"science_choices": {"rationale": "Author rationale"}}
        if author_tool == "code.read"
        else {"kind": "report", "interpretation": "Author conclusion"}
    )
    artifact(store, author, root, author_tool, value)
    artifact(
        store,
        author,
        wrapper,
        "evidence.result",
        value,
        input={"result_ref": root + "#/data/value"},
    )
    worker = tools.begin(author.owner, author.research_id)
    worker.worker_scope = {
        "review": {"facts": {"nodes": {"finding": {"evidence_refs": [root, wrapper]}}}},
        "allowed_tools": ["evidence.result"],
    }
    for ref in (root, wrapper + "#/data/value"):
        with pytest.raises(ToolFailure) as error:
            tools.references(worker, [ref])
        assert error.value.code == "invalid_authorization"
        result = tools.call(worker, "evidence.result", {"result_ref": ref})
        assert result.status == "error" and result.error.code == "invalid_authorization"
    assert not worker.results

    if author_tool == "code.read":
        redacted = "result:redacted-code"
        artifact(store, author, redacted, "code.read", {"science_choices": {"method": "saved"}})
        with pytest.raises(ToolFailure) as error:
            tools.references(worker, [redacted])
        assert error.value.code == "invalid_authorization"

    worker.worker_scope["review_stage"] = "informed"
    if author_tool == "research.record.save":
        tools.references(worker, [wrapper])
        assert wrapper in worker.results
    else:
        with pytest.raises(ToolFailure) as error:
            tools.references(worker, [wrapper])
        assert error.value.code == "invalid_authorization"


def test_worker_evidence_lookup_cannot_grant_authority_over_an_earlier_code_run(tools):
    from grammosaic.assistant.tools.worker_scope import check_worker_call

    author = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(store, author)
    root = "result:author-code"
    artifact(
        store,
        author,
        root,
        "code.execute",
        {"id": "author-run", "analysis": {"id": "author-analysis"}},
    )
    worker = tools.begin(author.owner, author.research_id)
    worker.worker_scope = {
        "allow_computation": True,
        "allowed_tools": ["evidence.result", "code.execute", "chart.save"],
    }
    tools.references(worker, [root + "#/data/value/id"])
    read = tools.call(worker, "evidence.result", {"result_ref": root + "#/data/value/id"})
    assert read.status == "ok"
    assert root in worker.loaded_evidence_refs
    for name, arguments in [
        ("code.execute", {"analysis_id": "author-analysis"}),
        ("chart.save", {"run_id": "author-run"}),
    ]:
        with pytest.raises(ToolFailure) as error:
            check_worker_call(worker, tools.tools, name, arguments)
        assert error.value.code == "invalid_authorization"


@pytest.mark.parametrize(
    "source_tool",
    [
        "materials.scope",
        "materials.categories",
        "measurement.interpret",
        "workspace.bag.add",
        "workspace.bag.remove",
    ],
)
def test_informed_reviewer_reads_only_supplied_operation_locations(tools, source_tool):
    author = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(store, author)
    root, wrapper, unrelated = "result:operation", "result:wrapped-operation", "result:unrelated"
    value = {"effect": "saved", "materials": [{"id": "material:original"}]}
    for ref in (root, unrelated):
        artifact(
            store,
            author,
            ref,
            source_tool,
            value,
            input={"operation_basis": {"reason": "Author explanation"}},
        )
    artifact(
        store,
        author,
        wrapper,
        "evidence.result",
        value,
        input={"result_ref": root + "#/data/value"},
    )
    worker = tools.begin(author.owner, author.research_id)
    pointer = root + "#/data/value"
    worker.worker_scope = {
        "review": {"facts": {"nodes": {"finding": {"evidence_refs": [pointer, wrapper]}}}},
        "allowed_tools": ["evidence.result", source_tool],
        "informed_evidence_refs": [unrelated + "#/data/value/effect"],
    }
    for ref in (pointer, wrapper, unrelated + "#/data/value/effect"):
        response = tools.call(worker, "evidence.result", {"result_ref": ref})
        assert response.status == "error" and response.error.code == "invalid_authorization"
    assert not worker.results
    worker.worker_scope["review_stage"] = "informed"
    for ref, expected in (
        (pointer, value),
        (wrapper + "#/data/value", value),
        (unrelated + "#/data/value/effect", "saved"),
    ):
        response = tools.call(worker, "evidence.result", {"result_ref": ref})
        assert response.status == "ok", response
        assert response.data["value"] == expected
    for ref in (root, unrelated, unrelated + "#/input", pointer + "/../effect"):
        response = tools.call(worker, "evidence.result", {"result_ref": ref})
        assert response.status == "error"
    from grammosaic.assistant.tools.worker_scope import check_worker_call

    with pytest.raises(ToolFailure, match="outside this bounded worker task"):
        check_worker_call(worker, tools.tools, source_tool, {})


@pytest.mark.parametrize("source_tool", ["exploration.read", "exploration.compare"])
@pytest.mark.parametrize("stage", ["initial", "informed"])
def test_reviewer_can_read_supplied_saved_exploration_without_fresh_exploration(
    tools, source_tool, stage
):
    author = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(store, author)
    root = "result:saved-exploration"
    artifact(store, author, root, source_tool, {"common_count": 12})
    worker = tools.begin(author.owner, author.research_id)
    worker.worker_scope = {
        "review": {"facts": {"nodes": {"finding": {"evidence_refs": [root]}}}},
        "review_stage": stage,
        "allowed_tools": ["evidence.result", source_tool],
    }
    response = tools.call(worker, "evidence.result", {"result_ref": root + "#/data/value"})
    assert response.status == "ok", response
    assert response.data["value"] == {"common_count": 12}
    from grammosaic.assistant.tools.worker_scope import check_worker_call

    with pytest.raises(ToolFailure, match="outside this bounded worker task"):
        check_worker_call(worker, tools.tools, source_tool, {})


def test_earlier_proposal_remains_citable_without_fulfilling_current_proposal_delivery(tools):
    from grammosaic.assistant.workflows.delivery import Report, ResearchDelivery, TaskRequirements

    author = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(store, author)
    root = "result:earlier-proposal"
    artifact(store, author, root, "workspace.proposal.create", {"id": "earlier-proposal"})
    later = tools.begin(author.owner, author.research_id)
    driver = ResearchDelivery()
    driver.ctx = later
    driver.tools = tools
    driver.requirements = TaskRequirements(proposals=True)
    with pytest.raises(ToolFailure, match="proposal receipt for this task"):
        driver.validate_delivery(Report(proposals=[root]))
    tools.references(later, [root + "#/data/value/id"])
    with pytest.raises(ToolFailure, match="proposal receipt for this task"):
        driver.validate_delivery(Report(proposals=[root]))


@pytest.mark.parametrize(
    "tool_name,arguments",
    [
        ("code.artifact", {"run_id": "frozen-run", "name": "rows.csv", "row_indices": [4]}),
        ("code.read", {"run_id": "frozen-run", "matching_file": "save", "society_object_id": "society:4"}),
    ],
)
def test_frozen_file_observation_identity_tracks_the_actual_reading(tools, tool_name, arguments):
    from dataclasses import replace

    ctx = begin(tools)
    content = {"original": "row 4"}
    tool = tools.tools[tool_name]
    tools.tools[tool_name] = replace(tool, handler=lambda _ctx, _args: {"value": dict(content)})
    first = tools.call(ctx, tool_name, arguments)
    assert first.status == "ok"
    edit(tools, ctx)
    later = tools.begin(ctx.owner, ctx.research_id)
    assert later.research["version"] != ctx.research["version"]
    second = tools.call(later, tool_name, arguments)
    assert second.result_ref == first.result_ref
    assert second.data == first.data
    content["superseded_by"] = "adopted-run"
    updated = tools.call(later, tool_name, arguments)
    assert updated.status == "ok" and updated.result_ref != first.result_ref
    assert updated.data["value"]["superseded_by"] == "adopted-run"
    assert "superseded_by" not in first.data["value"]
    different = tools.call(later, tool_name, {**arguments, "run_id": "other-run"})
    assert different.result_ref != updated.result_ref


def test_frozen_read_identity_is_stable_across_workspace_edit_but_bound_to_original_input(tools):
    from dataclasses import replace

    original = begin(tools)
    tool = tools.tools["code.read"]
    tools.tools[tool.name] = replace(
        tool, handler=lambda ctx, args: {"value": {"input_file": args.input_file}}
    )
    arguments = {"run_id": "frozen-run", "input_file": "original.csv"}
    first = tools.call(original, tool.name, arguments)
    edit(tools, original)
    later = tools.begin(original.owner, original.research_id)
    assert original.research["version"] != later.research["version"]
    second = tools.call(later, tool.name, arguments)
    changed = tools.call(later, tool.name, {**arguments, "input_file": "different.csv"})
    assert first.status == second.status == changed.status == "ok"
    assert first.result_ref == second.result_ref != changed.result_ref
    assert later.results[first.result_ref]["data"]["value"]["input_file"] == "original.csv"


def test_reading_a_reader_reuses_its_original_fragment_and_identity(tools):
    ctx = begin(tools)
    root = "result:source"
    ctx.results[root] = {
        "tool": "variables.read", "result_ref": root, "status": "ok",
        "data": {"items": ["unaltered", "another"]},
    }
    ref = root + "#/data/items/0"
    first = tools.call(ctx, "evidence.result", {"result_ref": ref})
    assert first.status == "ok"
    reread = tools.call(ctx, "evidence.result", {"result_ref": first.result_ref})
    assert reread.status == "ok"
    assert reread.input == {"result_ref": ref}
    assert reread.data == {"value": "unaltered"}
    assert reread.result_ref == first.result_ref


def test_nested_prediction_read_preserves_exact_original_location(tools):
    ctx = begin(tools)
    groups = [{"score": n, "languages": [str(n)]} for n in range(5)]
    ctx.results["result:check"] = {
        "tool": "code.artifact",
        "status": "ok",
        "result_ref": "result:check",
        "data": {
            "value": {
                "run_id": "run",
                "name": "validation.json",
                "pointer": "/groups",
                "part": groups,
            }
        },
    }
    view = tools.call(ctx, "evidence.result", {"result_ref": "result:check#/data/value/part"})
    assert view.status == "ok"
    scope = tools.call(ctx, "evidence.result", {"result_ref": view.result_ref + "#/data/value/2"})
    assert scope.status == "ok"
    assert scope.data["value"] == groups[2]
    assert scope.object_ref == "result:check#/data/value/part/2"


@pytest.mark.parametrize(
    ("status", "fields", "message"),
    [
        ("error", {"error": {"code": "page_unavailable"}}, "web.fetch failed (page_unavailable)"),
        ("no_matches", {}, "web.fetch returned no matches within that query"),
    ],
)
def test_missing_source_evidence_keeps_the_actual_read_outcome(tools, status, fields, message):
    ctx = begin(tools)
    root = "result:original-source-read"
    ctx.results[root] = {"tool": "web.fetch", "status": status, "result_ref": root, **fields}
    for read in (
        lambda: tools.references(ctx, [root]),
        lambda: tools._resolve_reference(ctx, root),
    ):
        with pytest.raises(ToolFailure) as raised:
            read()
        assert raised.value.code == "insufficient_evidence"
        assert message in raised.value.message


@pytest.mark.parametrize(("source_tool", "data", "pointer", "sibling"), [
    ("variables.read", {"items": [{"definition": "Presence"}, {"definition": "Presence"}]},
     "/data/items/0", "/data/items/1"),
    ("data.connections", {"value": {"items": [{"observations": [{"id": "a"}, {"id": "a"}]}]}},
     "/data/value/items/0/observations/0", "/data/value/items/0/observations/1"),
    ("literature.keyword", {"items": [{"context": {"hit": "Original text."}}] * 2},
     "/data/items/0", "/data/items/1"),
    ("code.artifact", {"value": {"selection": {"rows": [[7, 7]], "row_indices": [12], "columns": ["a", "b"]}}},
     "/data/value/selection/rows/0/0", "/data/value/selection/rows/0/1"),
    ("code.artifact", {"value": {"rows": [{"A/B": 7, "A~B": 7}]}},
     "/data/value/rows/0/A~1B", "/data/value/rows/0/A~0B"),
])
def test_reopening_an_object_uses_its_edition_and_selection(tools, source_tool, data, pointer, sibling):
    from grammosaic.assistant.workflows.evidence_directory import evidence_reading
    from grammosaic.research.evidence_readings import resolve

    ctx = begin(tools)
    for root in ("result:first", "result:revised"):
        ctx.results[root] = {"tool": source_tool, "result_ref": root, "status": "ok", "data": data}
    target = "result:first#" + pointer

    def read(ref):
        return tools.call(ctx, "evidence.result", {"result_ref": ref})

    first = read(target)
    for suffix in ("", "#/data", "#/data/value"):
        other = read(first.result_ref + suffix)
        assert other.status == "ok"
        assert other.result_ref == first.result_ref
        assert other.object_ref == other.input["result_ref"] == target
        assert other.data == {"value": resolve(ctx.results, target)}
    assert read("result:first#" + sibling).object_ref != target
    assert read("result:revised#" + pointer).result_ref != first.result_ref
    assert read(first.result_ref + "#/input/result_ref").data == {"value": target}
    assert read(first.result_ref + "#/input/result_ref").object_ref == first.result_ref + "#/input/result_ref"
    denied = read(first.result_ref + "#/data/value/absent")
    assert denied.status == "error" and denied.object_ref is None
    assert read(first.object_ref).data == first.data
    if source_tool == "code.artifact":
        assert evidence_reading(first.model_dump(), ctx.results)["original_ref"] == target


def test_nested_field_resembling_a_reader_remains_the_source_value(tools):
    ctx = begin(tools)
    root = "result:table"
    looks_like_a_reader = {"tool": "evidence.result", "status": "ok", "result_ref": root,
                           "input": {"result_ref": "result:other"}, "data": {"value": "different"}}
    ctx.results[root] = {"tool": "code.artifact", "status": "ok", "result_ref": root,
                         "data": {"value": {"payload": looks_like_a_reader}}}
    ref = root + "#/data/value/payload"
    for _ in range(3):
        read = tools.call(ctx, "evidence.result", {"result_ref": ref})
        assert read.object_ref == root + "#/data/value/payload"
        assert read.data == {"value": looks_like_a_reader}
        ref = read.result_ref + "#/data"
