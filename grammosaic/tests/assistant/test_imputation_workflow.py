"""Verify original-unit estimates, masked comparison and addressed audit on installed data."""

import json
from math import log

import pytest

from grammosaic.assistant.workflows.tool_feedback import compact
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools


def test_imputation_returns_only_supported_estimates_and_traceable_donors(tools):
    ctx = begin(tools)
    measures = ["dplace:EA011", "grambank:GB051"]
    source = call(tools, ctx, "data.connections", kind="coverage", measurement_ids=measures)
    summary = source.data["value"]["summary"]
    ref = (summary.get("matched_sample") or summary["sample"])["sample_ref"]
    args = dict(sample_ref=ref, target_column=measures[0], predictor_columns=measures[1:])
    preview = call(tools, ctx, "exploration.imputation", mode="coverage", **args)
    receipt = call(
        tools,
        ctx,
        "exploration.imputation",
        **args,
        mode="analyze",
        event="EA011-2",
        seed=42,
        sensitivity_log_odds=log(2),
        variance_cluster="family",
    )
    value = receipt.data["value"]
    view = compact(receipt.model_dump())["data"]["value"]
    assert view["population"] == preview.data["value"]["population"]
    preliminary = compact(preview.model_dump())["data"]["value"]
    assert {r["url"] for r in preliminary["method_references"]} >= {
        "https://doi.org/10.1016/j.patter.2023.100804"
    }
    assert preliminary["prediction_input"]["population"] == "eligible"
    assert (
        preliminary["profile_support"]["missing"]["units"] == view["population"]["target_missing"]
    )
    location = preliminary["profile_support"]["profiles_ref"]
    read_profiles = call(tools, ctx, "evidence.result", result_ref=location)
    index = compact(read_profiles.model_dump(), result_lookup=ctx.results.get)["data"]["value"]
    assert index["count"] == view["population"]["eligible"] and len(str(index)) < 900
    assert (
        "nearest"
        in call(tools, ctx, "evidence.result", result_ref=index["first_unit_ref"]).data["value"]
    )
    assert {r["url"] for r in view["method_references"]} >= {
        "https://doi.org/10.1111/j.1751-5823.2010.00103.x",
        "https://doi.org/10.1002/9780470316696",
    }
    pop = view["population"]
    assert pop["target_observed"] + pop["target_missing"] == pop["eligible"]
    assert view["event"]["code"] == "EA011-2"
    assert "details" not in view and "datasets" not in view["scenarios"][0]
    audit = value["details"]
    observed = {
        u: row["records"][0]["value"]
        for u, row in audit["population"]["units"].items()
        if row["target_group"] == "observed"
    }
    missing = {
        u for u, row in audit["population"]["units"].items() if row["target_group"] == "missing"
    }
    positives = sum(v == "EA011-2" for v in observed.values())
    assert view["complete_case"]["estimate"] == pytest.approx(positives / len(observed))
    assert (
        set(audit["support"]["supported_missing_unit_ids"])
        | {u["unit_id"] for u in audit["support"]["unsupported_missing"]}
        == missing
    )
    assert 0 < view["support"]["supported_missing_count"] < len(missing)
    assert view["support"]["unsupported_missing_count"] > 0
    for raw in audit["scenarios"].values():
        for dataset in raw:
            assert {d["unit_id"] for d in dataset["draws"]} == set(
                audit["support"]["supported_missing_unit_ids"]
            )
            assert all(observed[d["donor_unit_id"]] == d["value"] for d in dataset["draws"])
            assigned = sum(d["value"] == "EA011-2" for d in dataset["draws"])
            assert dataset["estimate"] == pytest.approx(
                (positives + assigned) / dataset["unit_count"]
            )
    assert len(view["scenarios"]) == 2
    assert view["scenarios"][1]["pooled"]["estimate"] >= view["scenarios"][0]["pooled"]["estimate"]
    for protocol in view["prediction_check"]["protocols"].values():
        assert protocol["known_target_units"] == len(observed)
        assert 0 < protocol["paired_scored_units"] <= protocol["masked_units"]
        assert protocol["paired_donor"]["units"] == protocol["paired_baseline"]["units"]
        assert "unknown_links" not in protocol
        assert protocol["masked_units"] + protocol["excluded_unknown_link_units"] + protocol[
            "excluded_unknown_group_units"
        ] == len(observed)
    assert view["prediction_check"]["purge_links"] == ["linked_languages", "source_works"]
    lookup = ctx.results.get

    def read(pointer):
        ref = receipt.result_ref + "#/data/value/details/" + pointer
        reading = call(tools, ctx, "evidence.result", result_ref=ref)
        return compact(reading.model_dump(), result_lookup=lookup)["data"]["value"]

    assert read("population/units")["count"] == len(observed) + len(missing)
    page = read("missing_cases/supported/0")
    assert all(row["label"] and row["unit_id"] in missing for row in page["items"])
    assert page["page_count"] >= 1
    assert view["complete_case"]["event_count"] == positives
    draw = read("scenarios/mar/0/draws/0")
    assert draw["unit_id"] in missing
    assert read("population/units/" + draw["donor_unit_id"] + "/records/0/value") == draw["value"]
    assert read("validation/held_out_family/paired_donor/event_reliability/0")["units"] > 0
    print(
        json.dumps(
            {
                "population": pop,
                "support": view["support"],
                "observed_count": positives,
                "complete_case": view["complete_case"],
                "scenarios": view["scenarios"],
                "checks": view["prediction_check"],
            },
            ensure_ascii=False,
        )
    )


@pytest.mark.parametrize("kind,event,expected", [("continuous", None, 1.5), ("nominal", 1, 0.25)])
def test_native_scalars_keep_numeric_values_and_typed_event(monkeypatch, kind, event, expected):
    from types import SimpleNamespace

    from grammosaic.assistant.workflows.sample_validation_feedback import overview
    from grammosaic.research import imputation as module

    # Category 1 and string "1" are distinct recorded values.
    targets = [0, 1, 2, 3, None] if kind == "continuous" else [0, 1, "1", False, None]
    rows = [
        dict(unit_id=str(i), target=target, predictors={"x": "a"}, family="F", area="A")
        for i, target in enumerate(targets)
    ]
    pop = SimpleNamespace(
        sample_ref="s",
        read_assets_id="r",
        target="y",
        predictors=["x"],
        columns={"x": {"kind": "nominal"}, "y": {"kind": kind, "unit": "original_society_record"}},
        rows=rows,
        summary={
            "validation_links": {"linked_languages": 0, "source_works": 0},
            "source_missing_markers": [],
        },
        details={
            "units": [{"unit_id": r["unit_id"]} for r in rows],
            "source_observed_codes": [v for v in targets if v is not None],
        },
    )
    monkeypatch.setattr(module, "read_imputation_population", lambda *args, **kw: pop)
    result = module.imputation(
        None,
        None,
        None,
        dict(
            sample_ref="s", mode="analyze", target_column="y", predictor_columns=["x"], event=event
        ),
    )
    assert result["complete_case"]["estimate"] == expected
    assert result["support"]["supported_missing_count"] == 1
    assert ("target_levels_read" in overview(result, "receipt")) == (kind != "continuous")
    if event is not None:
        assert result["complete_case"]["event_count"] == 1


def test_rank_candidates_inside_folds_for_societies(tools):
    ctx = begin(tools)
    measures = ["dplace:EA011", "grambank:GB051", "grambank:GB079"]
    source = call(tools, ctx, "data.connections", kind="coverage", measurement_ids=measures)
    summary = source.data["value"]["summary"]
    ref = (summary.get("matched_sample") or summary["sample"])["sample_ref"]
    reading = call(
        tools,
        ctx,
        "exploration.imputation",
        sample_ref=ref,
        target_column=measures[0],
        predictor_columns=measures[1:],
        mode="analyze",
        event="EA011-2",
        selection="training_ranked",
        seed=42,
        imputations=10,
        variance_cluster="family",
    )
    value = reading.data["value"]
    assert (
        value["prediction_check"]["tested_procedure"] == "reselect_within_each_outer_training_fold"
    )
    audit = value["selection"]
    assert {s["predictor"] for s in audit["candidate_scores"]} == set(measures[1:])
    assert audit["baseline_supported_count"] > 0 and audit["held_out_count"] < 1267
    assert (
        value["population"]["target_observed"] == 1267
        and value["population"]["target_missing"] == 24
    )
    folds = value["details"]["validation"]["held_out_family"]["folds"]
    freq = value["prediction_check"]["protocols"]["held_out_family"]["training_recipes"]
    assert sum(recipe["folds"] for recipe in freq) == len(folds)
    assert all(set(fold["selected_predictors"]) <= set(measures[1:]) for fold in folds)
    # Stable selection across families can be genuine. Independently reconstruct
    # the largest outer training set exclusion and check its chosen recipe.
    from research_methods.imputation import fit_donor_model

    from grammosaic.research.imputation_population import read_imputation_population

    population = read_imputation_population(
        tools.service,
        ctx.owner,
        ctx.research_id,
        sample_ref=ref,
        target_column=measures[0],
        predictor_columns=measures[1:],
    )
    fold = max(folds, key=lambda f: len(f["test_unit_ids"]))
    axes = value["prediction_check"]["purge_links"]
    assert axes == ["linked_languages", "source_works"]
    assert audit["design"]["purge_links"] == axes
    # Every observed EA target cites at least one work. Some of the GB
    # predictors used with these targets have no reference in the original CLDF.
    observed = [u for u in population.details["units"] if u["target_group"] == "observed"]
    assert len(observed) == 1267 and all(u["records"][0]["source_works"] for u in observed)
    incomplete = {
        u["unit_id"]
        for u in observed
        if any(
            not r.get("source_works")
            for aux in u["auxiliary"].values()
            for ep in aux["endpoints"]
            if ep["status"] == "usable"
            for r in ep["records"]
        )
    }
    assert len(incomplete) == 21
    assert population.summary["validation_links"]["source_works"] == len(observed) - len(incomplete)
    assert population.summary["observed_publication_coverage"] == {
        "documented": 1246,
        "partial": 21,
    }
    assert all(
        u["known_source_works"] and not u["source_works"]
        for u in observed
        if u["unit_id"] in incomplete
    )
    assert all(incomplete.isdisjoint(f["test_unit_ids"]) for f in folds)
    assert sum(len(f["purged_unit_ids"]) for f in folds) > 0
    by_id = {r["unit_id"]: r for r in population.rows}
    held = {k: set().union(*(by_id[uid][k] for uid in fold["test_unit_ids"])) for k in axes}
    candidates = [
        r
        for r in population.rows
        if r["target"] is not None
        and r["family"] is not None
        and r["family"] != fold["group"]
        and all(r[k] for k in axes)
    ]
    training = [r for r in candidates if all(held[k].isdisjoint(r[k]) for k in axes)]
    assert set(fold["purged_unit_ids"]) == (
        {r["unit_id"] for r in candidates} - {r["unit_id"] for r in training}
    )
    assert len(training) == fold["train_units"]
    assert {r["unit_id"] for r in training}.isdisjoint(fold["test_unit_ids"])
    model = fit_donor_model(
        training,
        target_kind="categorical",
        predictor_kinds={k: "categorical" for k in measures[1:]},
        selection="training_ranked",
        selection_seed=42,
        selection_design=audit["design"],
    )
    assert model.selection == fold["selection"]
    assert model.selection["selected_predictors"] == fold["selected_predictors"]
    print(
        json.dumps(
            {
                "final_selection": audit,
                "family_fold_recipes": sorted({str(f["selected_predictors"]) for f in folds}),
                "paired": value["prediction_check"]["protocols"]["held_out_family"][
                    "paired_scored_units"
                ],
            }
        )
    )


def test_language_targets_only_return_coverage_even_if_analyze_was_requested(tools, monkeypatch):
    from grammosaic.research import imputation as module

    monkeypatch.setattr(module, "multiple_imputation", lambda *a, **kw: pytest.fail("no draws"))
    ctx = begin(tools)
    measures = ["grambank:GB079", "grambank:GB080"]
    result = call(tools, ctx, "data.connections", kind="coverage", measurement_ids=measures)
    summary = result.data["value"]["summary"]
    ref = (summary.get("matched_sample") or summary["sample"])["sample_ref"]
    for arguments in ({}, {"mode": "analyze", "event": "GB079-1"}):
        receipt = call(
            tools,
            ctx,
            "exploration.imputation",
            sample_ref=ref,
            target_column=measures[0],
            predictor_columns=measures[1:],
            **arguments,
        )
        view = compact(receipt.model_dump())["data"]["value"]
        assert view["mode"] == "coverage" and not view["completion_available"]
        assert view["population"]["target_missing"] == 294
        assert "No imputation was run" in view["limitation"]
        assert "scenarios" not in receipt.data["value"]


def test_coding_notes_and_definition_reads_preserve_both_directions(tools):
    """Review cross-inference in the frozen coding comments, including unknown outcomes."""
    ctx = begin(tools)
    measures = ["dplace:EA074", "dplace:EA043"]
    summary = call(tools, ctx, "data.connections", kind="coverage", measurement_ids=measures).data[
        "value"
    ]["summary"]
    ref = (summary.get("matched_sample") or summary["sample"])["sample_ref"]
    saved = call(
        tools,
        ctx,
        "exploration.imputation",
        sample_ref=ref,
        target_column=measures[0],
        predictor_columns=measures[1:],
    )
    value = compact(saved.model_dump(), result_lookup=ctx.results.get)["data"]["value"]

    def read(pointer, **kwargs):
        receipt = call(tools, ctx, pointer["tool"], **(pointer["arguments"] | kwargs))
        return compact(receipt.model_dump(), result_lookup=ctx.results.get)["data"]

    assert value["population"]["source_missing_markers"] == ["EA074-NA"]
    definitions = read(value["definitions_read"])
    for code in ("EA017", "EA019", "EA021"):
        assert code in str(definitions)
    notes = value["coding_notes_read"]
    first_page = read(notes)["value"]["observation_evidence"]
    assert isinstance(first_page["matches"], list)
    assert first_page["matches"][0]["notes"]
    assert len(first_page["matches"]) < first_page["total"]
    assert first_page["next_offset"] == len(first_page["matches"])
    page = read(notes, note_terms=["inferred from", "INHERITANCE AND SUCCESSION"], limit=1)
    hits = {}
    while True:
        audit = page["value"]["observation_evidence"]
        assert len(audit["matches"]) == 1
        match = audit["matches"][0]
        hits[match["object_key"].rsplit(":", 1)[-1], match["measurement_id"]] = match
        if audit["next_offset"] is None:
            break
        page = read(notes, note_terms=audit["note_terms"], limit=1, offset=audit["next_offset"])
    assert "inferred from that for descent" in hits["Ag18", measures[0]]["notes"]["comment"]
    assert "EA019" in hits["Cd11", measures[1]]["notes"]["comment"]
    for key, year in [(("Cd11", measures[1]), 1500), (("Ag18", measures[0]), 1930)]:
        evidence = read(hits[key]["original_read"])["value"]["observation_evidence"]
        (item,) = evidence["observations"]
        assert item["observation_time"]["year"] == year
        assert item["source_notes"]["comment"] == hits[key]["notes"]["comment"]
        assert item["source_works"]
    no_hits = read(notes, note_terms=["no such coding comment xyz"])
    assert no_hits["value"]["observation_evidence"]["total"] == 0
    coverage = value["population"]["auxiliary_coverage"][measures[1]]
    for cohort in ("observed", "missing"):
        item = coverage[cohort]
        for distribution in item["evidence_on_available"].values():
            assert sum(distribution.values()) == item["available"]
