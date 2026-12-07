"""Saved synthetic v3 contract transport; no preparation, inference or provider calls."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from grammosaic.app.evidence.references import EvidenceHandles as SharedHandles
from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.relationship_versions import (
    contrast_names,
    parse_result_view,
)
from grammosaic.assistant.tools.handlers.analysis import ResultEvidence, ResultReading, result_evidence
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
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
    from grammosaic.assistant.tools.types import Invocation

    invocation = Invocation(
        worker_scope=None,
        owner="owner",
        research_id="research",
        results={result["result_ref"]: result},
        research={"view": {}},
        unknown_operations=set(),
        task_id="synthetic-task",
    )
    tools = EvidenceTools()
    tools.service = SimpleNamespace(proposals=lambda *args: [])
    tools.tools = {}
    return ResearchAgent(tools, invocation, TaskRequirements(
        result_ids=["owned-v3"], controlled_analysis_facts=True
    ))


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


def test_focused_probability_chart_exposes_its_estimand_and_exact_saved_rows(result):
    value = result["data"]["value"]
    term, other = value["input"]["terms"][:2]
    variable_id = term["variable_id"]
    level = term["levels"][0]
    estimate = {
        "variable_id": variable_id,
        "code_id": level["code_id"],
        "posterior": {"median": 0.394, "q025": 0.299, "q975": 0.505},
        "observation_support": {"total": {"languages": 1, "observations": 3}},
    }
    categories = [{**estimate, "variable_id": other["variable_id"]}, estimate]
    value["category_probabilities"] = {
        "status": "complete",
        "result": {"version": "sample-category-probabilities-v1", "categories": categories},
    }
    result["data"]["binding"] = {"analysis_result": "owned-v3"}
    args = ResultReading(result_id="owned-v3", reading="category_probability")
    result["input"] = args.model_dump()
    unselected = compact(result)["data"]
    assert unselected["status"] == "select_variable"
    assert unselected["available_variable_ids"] == [other["variable_id"], variable_id]

    result["input"] = args.model_copy(update={"variable_id": variable_id}).model_dump()
    original = deepcopy(result)
    view = compact(result)["data"]
    assert view["status"] == "complete"
    assert view["event"]["code_id"] == "present"
    assert view["reference_languages"] == 2
    assert view["semantics"]["setting"].endswith("in every contribution.")
    assert "apply logistic, then average languages equally" in view["semantics"]["conditioning"]
    assert view["semantics"]["interval"]["scope"] == "pointwise_not_simultaneous"
    plotted, = view["estimates"]
    assert plotted["label"] == level["label"]
    assert plotted["support"]["languages"] == 1
    assert [plotted[key] for key in ("median", "q025", "q975")] == [0.394, 0.299, 0.505]
    assert resolve({result["result_ref"]: result}, plotted["evidence_ref"]) == estimate
    assert result == original

    result["input"] = args.model_dump()
    categories.pop(0)
    assert compact(result)["data"]["variable_id"] == variable_id
    categories.clear()
    assert compact(result)["data"]["status"] == "unavailable"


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
    ctx = SimpleNamespace(owner="owner", research_id="research", results={source["result_ref"]: source}, worker_scope=None)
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


def test_focused_chart_reads_the_adopted_outcome_from_its_own_input_only(result):
    value = result["data"]["value"]
    frozen = value["input"]
    term = frozen["terms"][0]
    variable_id = term["variable_id"]
    ctx = SimpleNamespace(owner="owner", research_id="study")
    owned = {
        "value": value,
        "id": "result-handle",
        "input_job_id": "original-input-job",
        "plan": {"id": "plan", "revision": 1, "specification": frozen["specification"]},
    }
    measured = Mock(
        return_value={
            "variable": {"definition": "The source includes both prefixes and proclitics."},
            "interpretations": [{"statement": "Use the source coding for the marked noun."}],
        }
    )
    service = SimpleNamespace(
        relationships=SimpleNamespace(
            resolve_result=Mock(return_value=owned),
            measurement=measured,
        )
    )
    args = ResultReading(result_id="result-handle", reading="category_probability")
    assert "outcome_reading" not in result_evidence(service, ctx, args)
    measured.assert_not_called()
    categories = [
        {
            "variable_id": variable_id,
            "code_id": term["levels"][0]["code_id"],
            "posterior": {"mean": 0.4, "sd": 0.1, "median": 0.4, "q025": 0.2, "q975": 0.6},
        }
    ]
    value["category_probabilities"] = {
        "status": "complete",
        "reason": None,
        "result": {
            "input_id": frozen["input_id"],
            "result_id": value["result_id"],
            "draws": 8,
            "seed": 1,
            "categories": categories,
            "differences": [],
            "continuous": [],
            "provenance": {},
            "limitations": [],
        },
    }
    assert "outcome_reading" not in result_evidence(
        service, ctx, args.model_copy(update={"variable_id": "absent"})
    )
    measured.assert_not_called()
    evidence = result_evidence(service, ctx, args)
    ResultEvidence.model_validate(evidence)
    view = compact({**result, "data": evidence, "input": args.model_dump()})["data"]
    assert "prefixes and proclitics" in view["outcome_reading"]["definition"]
    assert view["outcome_reading"]["adopted_interpretations"][0]["statement"] == (
        "Use the source coding for the marked noun."
    )
    measured.assert_called_once_with(
        "owner", "study", "original-input-job", frozen["input_id"], frozen["outcome"]["variable_id"]
    )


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


def test_focused_result_links_to_existing_joint_differences_in_original_receipt(result):
    value = result["data"]["value"]
    term = value["input"]["terms"][0]
    variable = term["variable_id"]
    start, end = [level["code_id"] for level in term["levels"][:2]]
    summary = {"median": 0.21, "q025": -0.28, "q975": 0.46}
    differences = [{"variable_id": variable, "from_code_id": start, "to_code_id": end, "posterior": summary}]
    saved = {"version": "sample-category-probabilities-v1", "differences": differences,
             "categories": [{"variable_id": variable, "code_id": start, "posterior": {"median": 0.39}}]}
    value["category_probabilities"] = {"status": "complete", "result": saved}
    result["data"]["binding"] = {"analysis_result": "owned-v3"}
    for reading in ("findings", "category_probability"):
        result["input"]["reading"] = reading
        result["data"]["findings"] = {"sample": {"languages": 92}}
        locator = compact(result)["data"]["saved_pairwise_differences"]
        assert locator["direction"] == "to_minus_from"
        assert resolve({result["result_ref"]: result}, locator["read"]["arguments"]["result_ref"]) == differences
    saved["differences"] = []
    assert "saved_pairwise_differences" not in compact(result)["data"]
