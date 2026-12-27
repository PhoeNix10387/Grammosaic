"""Exercise the comparison tools and exact saved evidence on installed source assets."""

import json
from collections import Counter
from math import fsum

import pytest

from grammosaic.assistant.tools.native_bindings import opening_tools
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.common_samples import materialize
from grammosaic.research.pairing_scenarios import read_scenario
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools


def _coverage(tools, ctx, *columns):
    result = call(tools, ctx, "data.connections", kind="coverage", measurement_ids=list(columns))
    summary = result.data["value"]["summary"]
    return (summary.get("matched_sample") or summary["sample"])["sample_ref"]


def _reread(tools, ctx, receipt, pointer):
    value = call(
        tools, ctx, "evidence.result", result_ref=receipt.result_ref + "#/data/value/" + pointer
    )
    return value.data["value"]


def test_sensitivity_keeps_frozen_values_weights_and_reassignments_addressable(tools):
    ctx = begin(tools)
    comparison_tools = {"exploration.sensitivity", "exploration.masked_prediction"}
    assert not opening_tools(comparison_tools, [])
    assert not opening_tools(comparison_tools, [{"kind": "common_sample"}])
    study = ctx.research_id
    target, other = "grambank:GB020", "dplace:SCCS1"
    society = "dplace:dplace-dataset-sccs:SCCS83"
    ref = _coverage(tools, ctx, target, other)
    reassigned = call(
        tools,
        ctx,
        "exploration.pairing_compare",
        sample_ref=ref,
        changes=[
            {
                "society_key": society,
                "language_key": "grambank:cire1240",
                "basis": "Compare coding at the dialect endpoint.",
            }
        ],
    ).data["value"]["scenario_ref"]
    exact = call(tools, ctx, "exploration.pairing_compare", sample_ref=ref, exact_only=True).data[
        "value"
    ]["scenario_ref"]
    receipt = call(
        tools,
        ctx,
        "exploration.sensitivity",
        question="What changes the share of GB020-1?",
        baseline=dict(label="original", sample_ref=ref),
        alternatives=[
            dict(label="dialect", scenario_ref=reassigned),
            dict(label="exact", scenario_ref=exact),
            dict(label="equal_language", sample_ref=ref, weighting="equal_language"),
        ],
        target_column=target,
        category="GB020-1",
        bootstrap_replicates=25,
        seed=11,
    )
    result = receipt.data["value"]
    members = materialize(tools.service, ctx.owner, study, ref)["members"]

    def proportion(rows, equal_language=False):
        totals = Counter(row["language_key"] for row in rows)
        weights = [1 / totals[row["language_key"]] if equal_language else 1 for row in rows]
        return fsum(
            w for w, row in zip(weights, rows, strict=True) if row["values"][target] == "GB020-1"
        ) / fsum(weights)

    def replay(ref):
        offset, members = 0, []
        while offset is not None:
            page = read_scenario(
                tools.service,
                ctx.owner,
                study,
                dict(scenario_ref=ref, view="members", offset=offset, limit=100),
            )
            members.extend(
                row["scenario"]["member"]
                for row in page["items"]
                if row["scenario"] and row["scenario"]["member"]
            )
            offset = page["next_offset"]
        return members

    assert result["baseline"]["estimate"] == pytest.approx(proportion(members))
    estimates = {
        "dialect": proportion(replay(reassigned)),
        "exact": proportion(replay(exact)),
        "equal_language": proportion(members, equal_language=True),
    }
    assert estimates["dialect"] != estimates["exact"]
    assert all(
        result["alternatives"][label]["estimate"] == pytest.approx(estimate)
        for label, estimate in estimates.items()
    )
    view = compact(receipt.model_dump())["data"]["value"]
    assert "details" not in view
    assert (
        view["details_read"]["arguments"]["result_ref"]
        == receipt.result_ref + "#/data/value/details"
    )
    assert view["alternatives"]["dialect"]["support_counts"]["assignment_changed"] == 1
    assert view["alternatives"]["dialect"]["support_counts"]["language_cluster_changed"] == 1
    assert _reread(tools, ctx, receipt, "details/dialect/assignment_changed/0") == society
    print("GB020-1 proportions", json.dumps({"baseline": proportion(members), **estimates}))


def test_masking_keeps_held_out_area_prediction_addressable(tools):
    ctx = begin(tools)
    target, predictor = "grambank:GB079", "grambank:GB080"
    ref = _coverage(tools, ctx, target, predictor)
    receipt = call(
        tools,
        ctx,
        "exploration.masked_prediction",
        sample_ref=ref,
        target_column=target,
        predictor_columns=[predictor],
        seed=11,
    )

    raw = receipt.data["value"]
    view = compact(receipt.model_dump())["data"]["value"]
    assert "details" not in view
    assert (
        view["details_read"]["arguments"]["result_ref"]
        == receipt.result_ref + "#/data/value/details"
    )
    whole = call(tools, ctx, "evidence.result", result_ref=receipt.result_ref)
    whole_view = compact(whole.model_dump(), result_lookup=ctx.results.get)
    assert "details" not in whole_view["data"]["value"]["data"]["value"]
    directory = call(
        tools, ctx, "evidence.result", result_ref=view["details_read"]["arguments"]["result_ref"]
    )
    directory_view = compact(directory.model_dump(), result_lookup=ctx.results.get)["data"]["value"]
    assert "result_ref" in directory_view["held_out_area"]
    held_out = raw["details"]["held_out_area"]["folds"]
    index = next(i for i, fold in enumerate(held_out) if fold["predictions"])
    exact = _reread(tools, ctx, receipt, f"details/held_out_area/folds/{index}/predictions/0")
    assert exact == held_out[index]["predictions"][0]
    observation = _reread(tools, ctx, receipt, "details/target_observations/" + exact["unit_id"])
    assert observation["location"]["ordinal"] is not None
    assert observation["object_key"].startswith("grambank:")
    for record in raw["protocols"].values():
        assert record["known_target_units"] == 2128
        assert record["paired_scored_units"] + record["unsupported_units"] == record["masked_units"]
        assert record["masked_units"] + record["excluded_unknown_group_units"] == 2128
    print(
        "GB079 mask",
        json.dumps(
            {
                "members": raw["source"]["members"],
                "area_folds": len(held_out),
                "example": exact,
            },
            ensure_ascii=False,
        ),
    )


def test_sensitivity_reweights_same_members_when_languages_repeat(tools):
    ctx = begin(tools)
    target, other = "grambank:GB035", "dplace:B013"
    ref = _coverage(tools, ctx, target, other)
    members = materialize(tools.service, ctx.owner, ctx.research_id, ref)["members"]
    languages = Counter(row["language_key"] for row in members)
    ordinary = Counter(row["values"][target] for row in members)
    weighted = {
        code: fsum(
            1 / languages[row["language_key"]] for row in members if row["values"][target] == code
        )
        for code in ordinary
    }
    assert (len(members), len(languages)) == (143, 110)
    code = max(sorted(ordinary), key=lambda c: abs(ordinary[c] / 143 - weighted[c] / 110))
    result = call(
        tools,
        ctx,
        "exploration.sensitivity",
        question="Does equal-language weighting change the category share?",
        baseline=dict(label="members", sample_ref=ref),
        alternatives=[dict(label="languages", sample_ref=ref, weighting="equal_language")],
        target_column=target,
        category=code,
        bootstrap_replicates=25,
        seed=11,
    ).data["value"]
    expected = weighted[code] / 110 - ordinary[code] / 143
    assert expected != 0
    (base_group,) = result["baseline"]["groups"]
    (weighted_group,) = result["alternatives"]["languages"]["groups"]
    assert (
        base_group["observed_event_count"]
        == weighted_group["observed_event_count"]
        == ordinary[code]
    )
    assert base_group["weight_denominator"] == 143 and weighted_group["weight_denominator"] == 110
    for label, group in (("members", base_group), ("languages", weighted_group)):
        read = result["samples"][label]["source_read"]
        replay = call(
            tools, ctx, read["tool"], **read["arguments"], view="members", limit=200
        ).data["value"]
        assert replay["weighting"] == result["samples"][label]["weighting"]
        assert replay["matching"] == result["samples"][label]["matching"]
        assert fsum(c["weight"] for c in replay["members"]) == pytest.approx(
            group["weight_denominator"]
        )
    assert weighted_group["weighted_numerator"] == pytest.approx(weighted[code])
    alternative = result["alternatives"]["languages"]
    assert alternative["decomposition"]["values_and_groups_then_weights"][
        "second_delta"
    ] == pytest.approx(expected)
    assert alternative["decomposition"]["membership_delta"] == 0
    print(f"{code} equal-language adjustment {expected:.8f}, 143 societies, 110 languages")


def test_frozen_societies_from_tool_receipt_to_isolated_validation(tools):
    ctx = begin(tools)
    target, predictor = "dplace:EA011", "grambank:GB051"
    ref = _coverage(tools, ctx, predictor, target)
    args = dict(sample_ref=ref, target_column=target, predictor_columns=[predictor])
    preview = call(tools, ctx, "exploration.imputation", mode="coverage", **args)
    support = preview.data["value"]["profile_support"]
    assert (support["observed"]["units"], support["observed"]["complete"]) == (1267, 731)
    assert (support["missing"]["units"], support["missing"]["complete"]) == (24, 17)
    mask = call(tools, ctx, "exploration.masked_prediction", **args)
    summary = compact(mask.model_dump())["data"]["value"]
    assert (
        summary["protocols"]["held_out_area"]["test_units_sharing_training_endpoint"]["language"]
        == 62
    )
    frame = summary["prediction_input"]
    assert frame["population"] == "joint" and frame["sample_ref"] == ref
    key = frame["predictor_columns"][0]
    script = """
from grammosaic.research.prediction_worker import run_worker
def fit(rows,task):
    probabilities=[sum(r['y']==s for r in rows)/len(rows) for s in task['levels']]
    return probabilities,list(task['candidates']),{}
def predict(model,rows,task):
    assert all(set(r)=={'id','x'} for r in rows)
    return {r['id']:model for r in rows}
run_worker(fit,predict)
"""
    run = call(
        tools,
        ctx,
        "code.execute",
        title="Independent validation",
        code=script,
        language="python",
        files=[frame],
        assessment=dict(
            target="target",
            unit="unit_id",
            kind="categorical",
            levels=["EA011-1", "EA011-2", "EA011-3", "EA011-9"],
            strategy="fixed",
            audit=["language"],
            designs=[dict(name="new language", blocks=["language"], folds=2)],
            auxiliaries=[
                dict(
                    name=key,
                    kind="categorical",
                    relation="distinct",
                    available="at_prediction",
                    rationale="predictive test only",
                )
            ],
        ),
    )
    value = run.data["value"]
    assert value["status"] == "succeeded", (value.get("stderr"), value.get("error"))
    feedback = compact(run.model_dump())
    assert feedback["data"]["value"]["assessment_summary"]["nominated"] == 1
    assert "assessment" not in feedback["data"]["value"]
    access = feedback["detail_reads"]["assessment"]
    original = call(tools, ctx, access["tool"], **access["arguments"]).data["value"]
    assert original["auxiliaries"][0]["name"] == key
    assert original["auxiliaries"][0]["relation"] == "distinct"
    result = call(
        tools,
        ctx,
        "code.artifact",
        run_id=value["id"],
        name="assessment.science.json",
        result_keys=["new language"],
    )
    item = result.data["value"]["results"]["items"][0]
    assert item["key"] == "new language"
    assert item["values"]["supported"] == 731 and item["values"]["point"] == 0
    assert item["values"]["shared_0"] == 0


def test_fixed_comparison_separates_coverage_and_stratum_aggregation(tools):
    ctx = begin(tools)
    x, y = "wals:63A", "wals:64A"
    ref = _coverage(tools, ctx, x, y)
    args = dict(
        question="换成同语系同地区的比较，差别主要在哪里？",
        baseline=dict(label="语言/原表", sample_ref=ref),
        target_column=y,
        category="64A-1",
        contrast=dict(column=x, reference="63A-1", comparison="63A-2"),
        within=dict(by=["family_root", "language_area"]),
    )
    response = call(tools, ctx, "exploration.sensitivity", **args)
    full = response.data["value"]
    view = compact(response.model_dump())["data"]["value"]
    result = view["within"]["estimates"]["语言/原表"]
    assert "details" not in view
    assert full["baseline"]["estimate"] == pytest.approx(11 / 30 - 42 / 61)
    assert result["counts"]["all"] == 91 and result["counts"]["retained"] == 18
    assert result["counts"]["supported_strata"] == 5
    assert result["all_pooled"] == pytest.approx(11 / 30 - 42 / 61)
    assert result["retained_pooled"] == pytest.approx(-0.475)
    assert result["within_supported"] == pytest.approx(-0.48)
    assert result["within_baseline_strata"] == pytest.approx(-0.48)
    assert result["observed_path"]["aggregation_at_original_weights"] == pytest.approx(-0.005)
    assert sum(result["observed_path"].values()) == pytest.approx(-0.48 - result["all_pooled"])
    detail = full["details"]["语言/原表"]["within"]
    assert len(detail["retained"]) == 18 and len(detail["observations"]) == 91
    assert result["strata_ref"].endswith("/details/语言~1原表/within/strata")
    groups = call(tools, ctx, "evidence.result", result_ref=result["strata_ref"])
    index = compact(groups.model_dump(), result_lookup=ctx.results.get)["data"]["value"]
    assert len(index["supported"]) == 5
    for field in ("observations", "exclusions"):
        saved = call(tools,ctx,"evidence.result",result_ref=index[field+"_ref"])
        projection = compact(saved.model_dump(),result_lookup=ctx.results.get)["data"]["value"]
        if field=="observations":
            assert projection["count"]==91 and "observation_ref_template" in projection
        else:
            assert set(projection)==set(detail["exclusions"])
            assert all(
                isinstance(item["rows"], int) and "result_ref" in item
                for item in projection.values()
            )
    group = call(
        tools, ctx, "evidence.result", result_ref=index["supported"][0]["result_ref"]
    ).data["value"]
    assert sum(len(side["rows"]) for side in group["groups"]) == len(group["rows"])
    for side in group["groups"]:
        assert all(detail["observations"][i]["arm"] == side["group"] for i in side["rows"])
    args["within"]["minimum"] = 2
    second = call(tools, ctx, "exploration.sensitivity", **args).data["value"]["within"][
        "estimates"
    ]["语言/原表"]
    assert second["counts"]["retained"] == 7 and second["within_supported"] == pytest.approx(-0.4)
