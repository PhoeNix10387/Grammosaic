"""Saved synthetic v3 contract transport; no preparation, inference or provider calls."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from grammosaic.app.evidence.references import EvidenceHandles as SharedHandles
from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.relationship_versions import (
    contrast_names,
    parse_result_view,
)
from grammosaic.assistant.tools.handlers.analysis import result_evidence
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.result_reading import fact_ids
from grammosaic.assistant.workflows.runner import Report, ResearchAgent, TaskRequirements
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.modeling.methods import additive_contracts as v3
from tests.fixtures.assistant.native import native_parameters


@pytest.fixture
def result():
    value = json.loads(Path("tests/fixtures/modeling/additive-contract-examples.json").read_text())[
        "result_view"
    ]
    # Located facts point at saved fixture values; no scientific computation is performed.
    for pointer in ("/input/sample", "/contrasts/0", "/contrasts/1", "/diagnostics"):
        value["facts"].append(
            dict(
                key=pointer,
                label="Synthetic original " + pointer,
                pointer=pointer,
                value=deepcopy(
                    resolve(
                        {"R": {"status": "ok", "data": {"value": value}}}, "R#/data/value" + pointer
                    )
                ),
            )
        )
    return dict(
        tool="analysis.result",
        status="ok",
        result_ref="result:synthetic-v3",
        input={"result_id": "owned-v3"},
        data={"value": value},
    )


def driver(result):
    instance = ResearchAgent.__new__(ResearchAgent)
    instance.ctx = SimpleNamespace(
        worker_scope=None,
        owner="owner",
        research_id="research",
        results={result["result_ref"]: result},
        research={"view": {}},
        unknown_operations=set(),
        task_id="synthetic-task",
    )
    instance.tools = EvidenceTools()
    instance.tools.service = SimpleNamespace(proposals=lambda *a: [])
    instance.tools.tools = {}
    instance.requirements = TaskRequirements(
        result_ids=["owned-v3"], controlled_analysis_facts=True
    )
    instance.handles, instance.start_request = EvidenceHandles(), None
    instance._native_order = []
    instance.handles.register(result)
    from grammosaic.assistant.skills.registry import SkillRegistry

    instance.skills = SkillRegistry()
    return instance


def test_expanded_result_root_uses_same_overview_without_changing_pointer_reads(result):
    result["data"]["value"]["input"]["design"]["fixed_part_prior_predictive"] = [
        {"point": index} for index in range(200)
    ]
    original = deepcopy(result)
    expanded = {
        "tool": "evidence.result",
        "result_ref": "expanded-root",
        "data": {"value": result},
    }
    presented = compact(expanded)["data"]["value"]
    assert presented == compact(result)
    assert presented["data"]["input"]["design"]["fixed_part_prior_predictive"]["records"] == 200
    pointer = result["result_ref"] + "#/data/value/input/design/fixed_part_prior_predictive"
    exact = resolve({result["result_ref"]: result}, pointer)
    assert len(exact) == 200
    assert compact({**expanded, "data": {"value": exact}})["data"]["value"] == exact
    assert result == original


@pytest.mark.parametrize("explicit_delivery", [True, False])
def test_v3_transport_and_interpretation_preserve_original_definitions_and_facts(
    result, explicit_delivery
):
    original = deepcopy(result)
    value, ref = result["data"]["value"], result["result_ref"]
    assert isinstance(parse_result_view(value), v3.ResultView)
    assert parse_result_view(value).result_id == value["result_id"]
    presented = compact(result)["data"]
    assert presented["contrasts"]["records"] == len(value["contrasts"])
    assert resolve({ref: result}, presented["contrasts"]["evidence_ref"]) == value["contrasts"]
    assert presented["parameters"] == value["parameters"]
    assert presented["contrast_names"] == [
        f"/contrasts/{i}" for i in range(len(value["contrasts"]))
    ]
    assert {v["definition"]["kind"] for v in value["contrasts"]} == {
        "category_comparison",
        "continuous_increment",
    }
    instance = driver(result)
    if not explicit_delivery:
        instance.requirements = TaskRequirements()
    before = instance.requirements.model_dump()
    instance.observed()
    assert instance.requirements.model_dump() == before
    shared = SharedHandles()
    shared.register(result)
    for i, fact in enumerate(value["facts"]):
        canonical = ref + "#/data/value" + fact["pointer"]
        assert (
            instance.handles.decode(f"E1.fact{i + 1}")
            == shared.decode(f"E1.fact{i + 1}")
            == canonical
        )
        assert resolve({ref: result}, canonical) == fact["value"]
    schema = native_parameters(instance, "finish")["$defs"]["ResultInterpretation"]["properties"]
    # The shared native schema is stable; delivery checks membership against the
    # actual read result rather than rebuilding enums for each request.
    assert schema["contrast_names"]["items"]["type"] == "string"
    assert "enum" not in schema["contrast_names"]["items"]
    report = Report(
        result_interpretations=[
            dict(
                result_ref=ref,
                contrast_names=contrast_names(value),
                fact_refs=sorted(fact_ids(value, ref)),
                claims=[
                    dict(
                        text="Synthetic transport interpretation only",
                        basis="inference",
                        qualification="No actual numerical fit",
                        evidence_refs=[],
                        analysis_fact_refs=sorted(fact_ids(value, ref)),
                    )
                ],
                limitations=["Synthetic contract shape only"],
            )
        ]
    )
    instance.complete(report)
    assert instance.delivery.status == "complete"
    interpretation = report.result_interpretations[0]
    original_facts = interpretation.fact_refs
    interpretation.fact_refs = [ref + "#/data/value/not-an-issued-fact"]
    with pytest.raises(ValueError, match="Unknown analysis fact reference"):
        instance.complete(report)
    interpretation.fact_refs = original_facts
    original_claim_facts = interpretation.claims[0].analysis_fact_refs
    interpretation.claims[0].analysis_fact_refs = [ref + "#/data/value/not-an-issued-fact"]
    with pytest.raises(ValueError, match="Every interpretation claim must bind issued"):
        instance.complete(report)
    interpretation.claims[0].analysis_fact_refs = original_claim_facts
    interpretation.contrast_names = ["first"]
    with pytest.raises(ValueError, match="Invented numerical contrast"):
        instance.complete(report)
    assert result == original


def test_v3_fact_alias_refuses_wrong_original_value(result):
    result["data"]["value"]["facts"][0]["value"] = {"languages": 999}
    with pytest.raises(ValueError, match="saved location"):
        SharedHandles().register(result)


def test_result_reading_index_does_not_duplicate_numerical_results(result):
    original = deepcopy(result)
    view = compact(result)
    facts = view["data"]["facts"]
    assert facts["state"] == "not_expanded" and facts["records"] == len(
        original["data"]["value"]["facts"]
    )
    explicit = compact(
        {
            "tool": "evidence.result",
            "status": "ok",
            "input": {"result_ref": facts["evidence_ref"]},
            "data": {"value": resolve({result["result_ref"]: result}, facts["evidence_ref"])},
        }
    )
    assert {f["id"] for f in explicit["data"]["value"]} == fact_ids(
        original["data"]["value"], result["result_ref"]
    )
    assert [f["value"] for f in explicit["data"]["value"]] == [
        f["value"] for f in original["data"]["value"]["facts"]
    ]
    for group in view["data"]["category_comparisons"]:
        assert group["pairs"]["state"] == "not_expanded"
        assert group["pairs"]["records"] == group["pair_count"]
        for reading in group["pairs"]["reads"].values():
            resolve({result["result_ref"]: result}, reading["arguments"]["result_ref"])
            assert "/category_comparisons" not in reading["arguments"]["result_ref"]
    for reading in view["detail_reads"].values():
        resolve({result["result_ref"]: result}, reading["arguments"]["result_ref"])
    assert result == original


@pytest.mark.parametrize("pointer", ["/data/value", "/data/value/value/old"])
def test_result_subtree_reread_keeps_detail_navigation_at_actual_saved_location(result, pointer):
    original_value = deepcopy(result["data"]["value"])
    if pointer.endswith("/old"):
        source = {
            "tool": "analysis.model_comparison",
            "status": "ok",
            "result_ref": "result:comparison",
            "data": {"value": {"value": {"old": original_value}}},
        }
    else:
        source = result
    source_before = deepcopy(source)
    reference = source["result_ref"] + "#" + pointer
    ctx = SimpleNamespace(results={source["result_ref"]: source}, worker_scope=None)
    raw = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "result:subtree",
        "input": {"result_ref": reference},
        "data": EvidenceTools().result(ctx, SimpleNamespace(result_ref=reference)),
    }
    ctx.results[raw["result_ref"]] = raw
    shown = compact(raw)
    assert shown["data"]["value"]["diagnostics"] == original_value["diagnostics"]
    assert shown["data"]["value"]["input"]["sample"] == original_value["input"]["sample"]
    assert shown["reading_note"] and "method_read" not in shown
    for pointer, read in shown["detail_reads"].items():
        actual_ref = read["arguments"]["result_ref"]
        expected = resolve(
            {result["result_ref"]: result}, result["result_ref"] + "#/data/value" + pointer
        )
        assert (
            EvidenceTools().result(ctx, SimpleNamespace(result_ref=actual_ref))["value"] == expected
        )
    # Reading through the new receipt must retain a usable directory too.
    again = {"tool": "evidence.result", "data": {"value": raw}}
    assert compact(again)["data"]["value"] == shown
    assert source == source_before


@pytest.mark.parametrize("reliable", [True, False])
def test_loo_summary_and_reliability_reach_assistant_with_exact_fact(result, reliable):
    """The assistant receives the saved score and warning, not a re-estimated score."""
    value, ref = result["data"]["value"], result["result_ref"]
    value["loo"] = {
        "status": "complete",
        "result": {
            "looic": 42.0,
            "elpd_loo": -21.0,
            "p_loo": 3.0,
            "observations": value["input"]["sample"]["languages"],
            "draws": 2000,
            "seed": 20261021,
            "pareto_k_threshold": 0.6970642492453765,
            "bad_pareto_k_count": 0 if reliable else 1,
            "nonfinite_pareto_k_count": 0,
            "reliable": reliable,
            "mcse_elpd_loo": 0.1 if reliable else None,
            "observation_unit": "language",
            "method": "psis_loo",
            "posterior_approximation": "INLA_joint_configuration_posterior",
            "relative_efficiency": 1,
            "loo_version": "2.10.1",
            "source": {
                "input_id": value["input"]["input_id"],
                "result_id": value["result_id"],
                "artifact": "result",
                "pointer": "/loo",
            },
        },
    }
    value["facts"].append(
        dict(key="loo", label="逐语言预测参考", pointer="/loo", value=deepcopy(value["loo"]))
    )
    original = deepcopy(result)
    assert parse_result_view(value).loo.result.reliable is reliable
    assert compact(result)["data"]["loo"] == value["loo"]
    handles = SharedHandles()
    handles.register(result)
    pointer = ref + "#/data/value/loo"
    assert pointer in fact_ids(value, ref)
    assert resolve({ref: result}, pointer) == value["loo"]
    assert result == original


def test_v3_owned_read_preserves_explicit_owned_value_independent_of_browsing(result):
    ctx = SimpleNamespace(owner="owner", research_id="research", research={"view": {}})
    args = SimpleNamespace(result_id="owned-v3", input_id="input", content_result_id="content")
    observed = []

    def read(*arguments):
        observed.append(arguments)
        return {
            **result["data"],
            "id": "owned-v3",
            "input_job_id": "original-input-job",
            "plan": {
                "id": "original-plan",
                "revision": 3,
                "specification": {
                    "version": v3.CONTRACT,
                    "parameters": {"spatial": {"range_km": 2345, "range_probability": 0.2}},
                },
            },
        }

    service = SimpleNamespace(relationships=SimpleNamespace(resolve_result=read))
    evidence = result_evidence(service, ctx, args)
    assert evidence["value"] == result["data"]["value"]
    assert evidence["method"]["parameters"]["spatial"]["value"]["range_km"] == 2345
    assert any(
        prior["adopted_statement"] == "P(rho_km < 2345) = 0.2"
        for prior in evidence["method"]["pc_priors"]
    )
    original_method = {**result, "data": evidence}
    method_read = compact(original_method)["method_read"]["arguments"]["result_ref"]
    assert resolve({result["result_ref"]: original_method}, method_read) == evidence["method"]
    assert evidence["binding"] == {
        "analysis_contract": v3.CONTRACT,
        "analysis_plan": "original-plan",
        "analysis_revision": 3,
        "analysis_input_job": "original-input-job",
        "analysis_input_id": result["data"]["value"]["input"]["input_id"],
        "analysis_result": "owned-v3",
        "analysis_content_result_id": result["data"]["value"]["result_id"],
    }
    assert observed == [("owner", "research", "owned-v3")]
    result["data"]["value"]["version"] = "unsupported-result"
    with pytest.raises(ValueError):
        result_evidence(service, ctx, args)


def test_explicit_result_delivery_keeps_missing_and_foreign_artifact_checks(result):
    instance = driver(result)
    instance.requirements.background_delivery = True
    instance.observed()
    instance.complete(Report(text="Read the result but did not interpret it"))
    assert instance.delivery.status == "partial"
    assert any(item.description == "result_interpretations" for item in instance.delivery.items)
    instance.requirements.result_ids = ["another-required-result"]
    with pytest.raises(ValueError, match="outside explicit task focus"):
        instance.complete(
            Report(
                result_interpretations=[
                    {
                        "result_ref": result["result_ref"],
                        "contrast_names": contrast_names(result["data"]["value"]),
                        "claims": [
                            {
                                "text": "Wrong result for this task",
                                "basis": "program_fact",
                                "evidence_refs": [result["result_ref"]],
                                "qualification": "Synthetic only",
                            }
                        ],
                        "limitations": [],
                    }
                ]
            )
        )
