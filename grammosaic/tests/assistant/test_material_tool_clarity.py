"""Model-visible contracts distinguish saved adoptions, coverage cells and plan IDs."""

import json

import pytest
from pydantic import ValidationError

from grammosaic.data.exploration.types import CoverageSelection
from grammosaic.assistant.workflows.tool_feedback import compact
from tests.fixtures.assistant.advice import driver


def native_tools():
    agent = driver()
    agent.requirements.allowed_tools = None
    return {item["name"]: item for item in agent.native_surface()[0]}


def test_native_material_and_plan_descriptions_explain_existing_operations():
    tools = native_tools()
    scope = tools["materials__scope"]["description"]
    assert "full adoption" in scope
    assert "same scope" in scope
    assert "measurement.interpret" in scope
    assert "not category inclusion" in scope
    workspace = tools["workspace__plan__read"]
    assert "editable workspace plan ID" in workspace["description"]
    assert "workspace.read" in workspace["description"]
    plan_id = workspace["parameters"]["properties"]["plan_id"]
    assert "Editable workspace plan ID" in plan_id["description"]
    numerical = tools["analysis__plan"]["description"]
    assert "saved compiled numerical specification" in numerical
    assert "latest when omitted" in numerical
    assert "does not check sample support" in numerical
    assert "analysis_plan_id" in numerical
    assert "null analysis_plan_id" in numerical
    reference = tools["analysis__plan"]["parameters"]["properties"]
    assert "Compiled numerical plan ID" in reference["plan_id"]["description"]
    assert "reads the latest" in reference["revision"]["description"]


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
    assert {
        "workspace.read", "evidence.result", "research.history", "research.actions", "variables.read"
    } <= set(opening)
    code_readers = {"code.list", "code.read", "code.artifact"}
    assert not code_readers & set(opening)
    assert set(opening_tools(permitted, saved_code=True)) - set(opening) == code_readers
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
    assert {name.replace(".", "__") for name in code_readers} <= opened.keys()
    assert initial["finish"] == opened["finish"]
    assert opening_tools({"evidence.result", "workspace.report.read"}, [{"kind": "report"}]) == [
        "evidence.result",
        "workspace.report.read",
    ]
    assert "workspace.report.read" not in opening_tools({"evidence.result"}, [{"kind": "report"}])


def test_each_explicit_attachment_keeps_its_reader_available():
    from grammosaic.assistant.tools.native_bindings import opening_tools

    agent = driver()
    permitted = set(agent.tools.tools)
    for kind, reader in {
        "report": "workspace.report.read",
        "comparison": "analysis.model_comparison",
        "reduction": "workspace.reduction.read",
        "transform": "workspace.transform.read",
        "literature": "literature.contents",
        "material": "measurement.read",
        "plan": "workspace.plan.read",
        "input": "analysis.input",
        "exploration": "exploration.read",
        "trial": "exploration.read",
        "wide": "data.wide_page",
        "code": "code.artifact",
        "research_path": "workspace.path.read",
        "visualization": "workspace.visualization.read",
        "result": "analysis.result",
        "inclusion": "inclusion.result",
        "predictive": "analysis.predictive",
    }.items():
        assert reader in permitted
        assert reader in opening_tools(permitted, [{"kind": kind}])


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
