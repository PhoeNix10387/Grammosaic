"""Verified knowledge packages and current machine-readable skill examples."""

import json
import re

import pytest

from grammosaic.assistant.skills.registry import SkillRegistry

PARTS = {
    "research": {"entry", "delegation"},
    "materials": {
        "entry",
        "discovery",
        "data",
        "transforms",
        "measurement-format",
        "sample-formation",
        "pairing",
        "missingness",
        "sample-sensitivity",
        "prediction-checks",
        "assessment-code",
        "auxiliary-prediction",
        "imputation",
        "uploads",
        "reuse",
    },
    "analysis": {
        "entry",
        "computation",
        "methods",
        "design",
        "regression",
        "interpretation",
        "diagnostics",
        "inclusion",
        "review",
    },
    "workbench": {"entry", "visualization", "chart-format", "operations", "history"},
    "reporting": {"entry", "report"},
    "literature": {"entry"},
}


def test_registry_exposes_verified_parts_with_readable_summaries():
    skills = SkillRegistry()
    assert {item["id"] for item in skills.catalogue()} == set(PARTS)
    for item in skills.catalogue():
        identity = item["id"]
        assert set(skills.parts(identity)) == PARTS[identity]
        assert set(item["part_summaries"]) == PARTS[identity]
        assert all(value.strip() for value in item["part_summaries"].values())
        for part in PARTS[identity]:
            loaded = skills.load(identity, part)
            assert loaded["sha256"] == item["sha256"]
            assert loaded["content"].strip()
            for name, section in re.findall(r"`([a-z]+)/([a-z-]+)`", loaded["content"]):
                if name in PARTS:
                    assert section in skills.parts(name), (identity, part, name, section)
            assert "tools" not in loaded
        with pytest.raises(KeyError):
            skills.load(identity, "unregistered-part")


def test_owned_fact_aliases_preserve_envelope_locations():
    from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
    from grammosaic.research.evidence_readings import resolve

    item = {
        "values": {"point": 7},
        "record_target": {
            "kind": "code",
            "id": "run",
            "pointer": "/items/2",
            "artifact_name": "a.science.json",
        },
    }
    result = {
        "result_ref": "result:subset",
        "tool": "code.artifact",
        "status": "ok",
        "data": {"value": {"results": {"items": [item]}}},
    }
    handles = EvidenceHandles()
    handles.register(result)
    address = handles.decode("E1.item1")
    assert address == "result:subset#/data/value/results/items/0"
    assert resolve({result["result_ref"]: result}, address) == item


def test_native_chart_skill_examples_parse_with_the_current_contract():
    from grammosaic.research.code_views import CodeView

    content = SkillRegistry().load("workbench", "chart-format")["content"]
    examples = [json.loads(block) for block in re.findall(r"```json\s*\n(.*?)```", content, re.S)]
    views = [CodeView.model_validate(example) for example in examples if "chart" in example]
    assert views, "The discoverable format guide must include a usable chart document"
    for view in views:
        for selection in view.selections:
            assert all(
                source.artifact_name == view.chart.source.artifact_name
                for source in selection.sources
            )


def test_measurement_format_examples_parse_with_the_current_declaration_contract():
    from grammosaic.data.exploration.code_measurements import CodeMeasurement

    content = SkillRegistry().load("materials", "measurement-format")["content"]
    examples = [json.loads(block) for block in re.findall(r"```json\s*\n(.*?)```", content, re.S)]
    assert examples
    for example in examples:
        measurement = CodeMeasurement.model_validate(example)
        if measurement.anchor is not None:
            assert any(
                entry.file == measurement.anchor.file
                and measurement.anchor.variable_id in entry.variable_ids
                for entry in measurement.inputs
            )
        else:
            assert measurement.object_source is not None
            assert any(
                entry.file == measurement.object_source["file"]
                and measurement.object_source["field"] in {field.field for field in entry.fields}
                for entry in measurement.inputs
            )
        assert len({value.object_key for value in measurement.values}) == len(measurement.values)


@pytest.mark.parametrize(
    "package, part, methods",
    [
        ("materials", "sample-sensitivity", ("bootstrap", "cluster-variance")),
        ("materials", "missingness", ("stratified-design", "partial-identification")),
        ("analysis", "inclusion", ("missing-mechanism", "selection-bias")),
        ("materials", "prediction-checks", ("blocked-validation", "prediction-leakage")),
        ("materials", "assessment-code", ("ranked-probability", "nested-selection")),
        ("analysis", "regression", ("phylogenetic-bm", "spde")),
        (
            "analysis",
            "diagnostics",
            (
                "mcmc-diagnostics",
                "empirical-quantile",
                "inla",
                "ppc-discrepancy",
                "blocked-validation",
                "prediction-leakage",
                "nested-selection",
                "probability-score",
            ),
        ),
        ("materials", "auxiliary-prediction", ("nested-selection", "probability-score")),
        (
            "materials",
            "imputation",
            ("partial-identification", "beta-binomial", "whole-group-donor"),
        ),
    ],
)
def test_scientific_guides_link_from_entry_with_method_sources(package, part, methods):
    from research_methods.method_references import method_references

    registry = SkillRegistry()
    assert f"{package}/{part}" in registry.load(package)["content"]
    guide = registry.load(package, part)
    assert all(ref in guide["method_references"] for ref in method_references(*methods))
    assert all(
        ref["citation"] and ref["url"] and ref["supports"] for ref in guide["method_references"]
    )
