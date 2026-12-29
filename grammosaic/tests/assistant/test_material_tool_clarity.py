"""Model-visible contracts distinguish saved adoptions, coverage cells and plan IDs."""

import json

import pytest
from pydantic import ValidationError

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.data.exploration.types import CoverageSelection
from tests.fixtures.assistant.advice import driver


def native_tools():
    agent = driver()
    agent.requirements.allowed_tools = None
    return {item["name"]: item for item in agent.native_surface()[0]}


def test_tool_choices_explain_the_inputs_that_distinguish_their_modes():
    tools = native_tools()
    connection = tools["data__connections"]["description"]
    assert "measurement_ids" in connection and "omit source" in connection
    diagnosis = tools["exploration__diagnose"]["description"]
    assert "view=works" in diagnosis and "audit.contrast" in diagnosis
    assert "view=members" in diagnosis and "arms" in diagnosis
    options = tools["finish"]["parameters"]["properties"]["disposition"]
    assert {"wait_researcher", "blocked"} <= set(options["enum"])
    assert "research.ask" in options["description"] and "pending" in options["description"]


def test_execution_input_limits_are_visible_before_choosing_mounts():
    from grammosaic.assistant.tools.handlers.code import CodeExecute
    from grammosaic.research.code import CodeCommand

    fields = native_tools()["code__execute"]["parameters"]["properties"]
    command = CodeCommand.model_json_schema()["properties"]
    for tool_field, host_field in (("files", "files"), ("input_refs", "source_refs")):
        limit = command[host_field]["maxItems"]
        assert fields[tool_field]["maxItems"] == limit
        assert "inherited" in fields[tool_field]["description"]
        assert str(limit) in fields[tool_field]["description"]
    with pytest.raises(ValidationError) as exc:
        CodeExecute(
            title="Compare fitted samples", language="python", code="pass",
            files=[{"name": f"part_{i}", "kind": "run_input", "run_id": "original"}
                   for i in range(command["files"]["maxItems"] + 1)],
        )
    assert [e["loc"] for e in exc.value.errors()] == [("files",)]


def test_native_material_and_result_descriptions_explain_existing_operations():
    tools = native_tools()
    scope = tools["materials__scope"]["description"]
    assert "full adoption" in scope
    assert "same scope" in scope
    assert "measurement.interpret" in scope
    assert "not category inclusion" in scope
    run = tools["code__read"]
    assert "preview_read" in run["description"] and "workspace_import" in run["description"]
    artifact = tools["code__artifact"]
    assert {"result_keys", "compare_with", "source_pointer"} <= artifact["parameters"][
        "properties"
    ].keys()
    assert "code__execute" in tools


def test_native_coverage_schema_explains_unknown_group_and_column_identity():
    schema = native_tools()["workspace__visualization__read"]["parameters"]
    coverage = schema["properties"]["coverage"]
    assert "overall view" in coverage["description"]
    # Strict native schemas may inline or retain the model definition.
    encoded = json.dumps(schema)
    assert "Null selects the unknown group" in encoded
    assert "Source measurement ID, not an adopted material column ID" in encoded
    assert "distinguishes parallel readings" in encoded


def test_coverage_descriptions_preserve_selection_semantics():
    selection = CoverageSelection(
        dimension="family", group_key=None, status="usable", column_id="material:copy"
    )
    assert selection.group_key is None
    assert selection.column_id == "material:copy"
    assert selection.variable_id is None
    with pytest.raises(ValidationError, match="common column"):
        CoverageSelection(
            dimension="family", group_key=None, status="candidate", column_id="material:copy"
        )


def test_opening_surface_keeps_permissions_and_discovers_full_contracts():
    from grammosaic.assistant.tools.native_bindings import opening_tools

    agent = driver()
    permitted = set(agent.tools.tools)
    opening = opening_tools(permitted)
    assert set(opening) <= permitted
    assert opening == []
    code_readers = {"code.list", "code.read", "code.artifact"}
    assert not code_readers & set(opening)
    assert not {"code.execute", "materials.transform", "research.record.save", "chart.save"} & set(
        opening
    )
    agent.requirements.allowed_tools = opening
    agent.requirements.discoverable_tools = sorted(permitted)
    initial = {item["name"]: item for item in agent.native_surface()[0]}
    agent.open_tools(["code.execute", "materials.transform", "research.record.save", "chart.save"])
    opened = {item["name"]: item for item in agent.native_surface()[0]}
    for name in ("code__execute", "materials__transform", "research__record__save", "chart__save"):
        assert name in opened and name not in initial
    assert not {name.replace(".", "__") for name in code_readers} & opened.keys()
    assert initial["finish"] == opened["finish"]
    assert opening_tools({"evidence.result", "workspace.report.read"}, [{"kind": "report"}]) == [
        "workspace.report.read",
    ]
    assert "workspace.report.read" not in opening_tools({"evidence.result"}, [{"kind": "report"}])


def test_direct_readers_only_open_permitted_read_contracts_from_object_receipts():
    from grammosaic.assistant.tools.native_bindings import direct_readers

    completed = {
        "tool": "code.execute",
        "result_ref": "receipt",
        "data": {
            "run_read": {"tool": "code.read", "arguments": {"run_id": "run"}},
            "artifacts": [
                {"read": {"tool": "code.artifact", "arguments": {"run_id": "run", "name": "view"}}},
            ],
            "operation": {"tool": "code.execute", "arguments": {"source": "model generated"}},
            "raw": {"tool": "code.workspace"},
        },
    }
    work = [{"read": {"tool": "code.workspace", "arguments": {"action": "list"}}}]
    allowed = {"code.read", "code.execute", "evidence.result", "code.workspace", "code.list"}
    assert direct_readers(allowed, completed) == ["code.read", "evidence.result"]
    assert direct_readers(allowed, completed, work) == [
        "code.read",
        "code.workspace",
        "evidence.result",
    ]
    assert direct_readers(allowed | {"code.artifact"}, completed) == [
        "code.artifact", "code.read", "evidence.result",
    ]
    assert direct_readers(
        {"exploration.sample", "exploration.diagnose", "exploration.form"}, {"sample_ref": "fixed"}
    ) == ["exploration.diagnose", "exploration.sample"]
    assert direct_readers({"exploration.form"}, {"design_ref": "saved"}) == ["exploration.form"]


@pytest.mark.parametrize("tool", ["literature.keyword", "literature.hybrid"])
def test_projected_search_matches_open_context_reader(tool):
    from grammosaic.assistant.tools.native_bindings import direct_readers

    permitted = {"evidence.result", "literature.read", "literature.contents"}
    data = {"items": []}
    raw = {"tool": tool, "status": "ok", "result_ref": "search", "data": data}
    assert direct_readers(permitted, compact(raw)) == ["evidence.result"]
    hit = {"text": "Published wording about kinship.", "pages": [5]}
    data["items"].append({"hit": hit, "context": {"hit": hit}})
    assert direct_readers(permitted, compact(raw)) == ["evidence.result", "literature.read"]


@pytest.mark.parametrize("tool", ["literature.contents", "web.fetch"])
def test_projected_source_wording_opens_passage_locator(tool):
    from grammosaic.assistant.tools.native_bindings import direct_readers

    permitted = {"evidence.result", "evidence.find_passages", "literature.read"}
    value = (
        {"units": [{"text": "Published wording."}]}
        if tool == "literature.contents"
        else {
            "title": "Published page",
            "url": "https://example.org/page",
            "reading_scope": "returned_page_text",
            "passages": ["Published wording. " * 200],
        }
    )
    receipt = {"tool": tool, "status": "ok", "result_ref": "source", "data": {"value": value}}
    assert direct_readers(permitted, compact(receipt)) == [
        "evidence.find_passages", "evidence.result",
    ]
    if tool == "web.fetch":
        value["passages"] = ["All available wording."]
        assert direct_readers(permitted, compact(receipt)) == ["evidence.result"]


def test_opening_two_outputs_does_not_expose_unrelated_readers():
    from grammosaic.assistant.tools.native_bindings import opening_tools

    known = {
        "code.read",
        "code.artifact",
        "research.history",
        "code.execute",
        "workspace.report.read",
    }
    attached = [
        {"kind": "code", "request": {"run_id": run, "artifact_name": "a.science.json"}}
        for run in ["one", "two"]
    ]
    assert opening_tools(known, attached) == ["code.artifact", "code.read"]


def test_each_explicit_attachment_keeps_its_reader_available():
    from grammosaic.assistant.tools.native_bindings import opening_tools

    agent = driver()
    permitted = set(agent.tools.tools)
    for kind, reader in {
        "report": "workspace.report.read",
        "reduction": "workspace.reduction.read",
        "transform": "workspace.transform.read",
        "literature": "literature.contents",
        "material": "measurement.read",
        "exploration": "exploration.read",
        "processing_draft": "exploration.read",
        "code": "code.read",
        "research_path": "workspace.path.read",
        "visualization": "workspace.visualization.read",
        "common_sample": "exploration.sample",
    }.items():
        assert reader in permitted
        assert reader in opening_tools(permitted, [{"kind": kind}])
    assert "code.artifact" not in opening_tools(permitted, [{"kind": "code"}])
    assert "code.artifact" in opening_tools(
        permitted, [{"kind": "code", "request": {"artifact_name": "selection.csv"}}]
    )


def test_empty_pairing_output_directory_points_to_frozen_run_inputs():
    result = {
        "tool": "code.list", "status": "no_matches",
        "input": {"view": "pairings"}, "data": {"items": []},
    }
    projected = compact(result)
    assert projected["data"] == result["data"]
    assert projected["status"] == "no_matches"
    assert "code.list(view='runs')" in projected["reading_note"]
    assert "resolved_files" in projected["reading_note"]
    assert "matching_file" in projected["reading_note"]

    empty_runs = {**result, "input": {"view": "runs"}}
    assert compact(empty_runs) == empty_runs


def test_report_author_never_supplies_the_host_citation_verdict():
    tools = native_tools()
    fields = tools["workspace__report__generate"]["parameters"]["$defs"]["ReportClaim"]["properties"]
    assert {"source_refs", "evidence_refs", "qualification"} <= fields.keys()
    assert fields.keys().isdisjoint({"citation_status", "citation_issues"})
