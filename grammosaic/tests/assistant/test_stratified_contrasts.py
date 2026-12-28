"""Trace both support rules and both aggregation targets on frozen observations."""

from collections import Counter
from math import fsum
from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.sample_validation_feedback import detail_view
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.stratified_comparison import StrataComparison
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools


@pytest.mark.parametrize("options", [{"minimum": True}, {"require_disjoint": 1}])
def test_support_controls_have_distinct_types(options):
    with pytest.raises(ValidationError):
        StrataComparison(by=["family_root"], **options)


def _freeze_recoded_sample(tools, ctx):
    store = TaskStore(tools.service, tools.config)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=ctx.research["version"],
            question="Compare support before and after requiring distinct outcomes.",
        ),
    )
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    assert store.write(ctx.task_id, ctx.task_generation, "started", {}, status="running")
    cards = tools.service.evidence.cards
    variables = [
        {key: cards[ref][key] for key in ("id", "sha256")}
        for ref in ("grambank:GB059", "dplace:EA012")
    ]
    bag = call(tools, ctx, "workspace.bag.add", variables=variables).data["value"]
    original = {item["measurement"]["id"]: item["id"] for item in bag["materials"]}
    target = original["grambank:GB059"]
    group = call(
        tools,
        ctx,
        "materials.transform",
        operation_id=str(uuid4()),
        input_variable_ids=[original["dplace:EA012"]],
        # EA v3.3 includes the former ambi-virilocal records in virilocal.
        method=dict(kind="binary", selected_codes=["EA012-8", "EA012-10"]),
    ).data["value"]["material"]["id"]
    frozen = call(
        tools,
        ctx,
        "exploration.form",
        mode="freeze",
        uses=[dict(label="observed", material_ids=[target, group])],
    ).data["value"]["joint"]
    assert frozen["members"] == 667
    return frozen["sample_ref"], target, group


def test_shared_outcome_support_changes_one_stratum_and_keeps_source_addresses(tools):
    ctx = begin(tools)
    ref, target, group = _freeze_recoded_sample(tools, ctx)

    def run(**rule):
        return call(
            tools,
            ctx,
            "exploration.sensitivity",
            question="How many family and language area strata support this contrast?",
            baseline=dict(label="question/1", sample_ref=ref),
            target_column=target,
            category="GB059-1",
            contrast=dict(column=group, reference="0", comparison="1"),
            within=dict(by=["family_root", "language_area"], weighting="equal", **rule),
            bootstrap_replicates=0,
        )

    strict = run()
    relaxed = run(require_disjoint=False)
    strict_view = compact(strict.model_dump())["data"]["value"]
    assert "details" not in strict_view
    assert strict_view["within"]["require_disjoint"] is True
    assert strict_view["within"]["support_unit"] == "original_outcome_observation"
    assert relaxed.data["value"]["within"]["require_disjoint"] is False
    estimate = strict_view["within"]["estimates"]["question/1"]
    other = relaxed.data["value"]["within"]["estimates"]["question/1"]
    assert (estimate["counts"]["retained"], estimate["counts"]["supported_strata"]) == (446, 40)
    assert (other["counts"]["retained"], other["counts"]["supported_strata"]) == (448, 41)
    assert estimate["within_supported"] == pytest.approx(-0.00235155733797038)
    assert other["within_supported"] == pytest.approx(-0.002294202280946714)
    assert all(
        "rows" not in side and "event_rows" not in side for side in estimate["retained_sides"]
    )
    reason = "insufficient_disjoint_observations"
    assert estimate["excluded_by_reason"][reason] == {"rows": 2, "strata": 1}
    assert reason not in other["excluded_by_reason"]
    base = strict.result_ref + "#/data/value/details/question~11/within/"
    for key in ("strata", "observations", "exclusions"):
        assert estimate[key + "_ref"] == base + key

    def read(path):
        return call(tools, ctx, "evidence.result", result_ref=base + path).data["value"]

    omitted = read("exclusions/" + reason)
    (index,) = omitted["strata"]
    stratum = read(f"strata/{index}")
    assert stratum["exclusion_reason"] == reason
    assert stratum["observations"]["distinct_per_side"] == [1, 1]
    assert stratum["observations"]["shared"] == 1
    retained = strict.data["value"]["details"]["question/1"]["within"]["retained"]
    extended = relaxed.data["value"]["details"]["question/1"]["within"]["retained"]
    assert set(extended) - set(retained) == set(omitted["rows"]) == set(stratum["rows"])
    rows = [read(f"observations/{i}") for i in omitted["rows"]]
    assert {r["language"] for r in rows} == {"grambank:basq1248"}
    assert {r["arm"] for r in rows} == {"0", "1"}
    assert {r["unit"].split(":")[-1] for r in rows} == {"Ce4", "Ce8"}
    assert {r["origins"][target]["observation_id"] for r in rows} == {"GB059-basq1248"}
    parents = [r["origins"][group]["inputs"][0] for r in rows]
    assert {parent["measurement_id"] for parent in parents} == {"dplace:EA012"}
    assert len({parent["location"]["ordinal"] for parent in parents}) == 2
    assert {parent["object_key"] for parent in parents} == {r["unit"] for r in rows}


def _family_contrasts(tools, minimum):
    ctx = begin(tools)
    target, group = "grambank:GB043", "dplace:EA076"
    summary = call(
        tools, ctx, "data.connections", kind="coverage", measurement_ids=[target, group]
    ).data["value"]["summary"]
    ref = summary["matched_sample"]["sample_ref"]
    return call(
        tools,
        ctx,
        "exploration.sensitivity",
        question="How does averaging within families change this contrast?",
        baseline=dict(label="language", sample_ref=ref, weighting="equal_language"),
        alternatives=[
            dict(label="by_group", sample_ref=ref, weighting="equal_language_within_group")
        ],
        target_column=target,
        category="GB043-1",
        contrast=dict(column=group, reference="EA076-7", comparison="EA076-1"),
        within=dict(by=["family_root"], weighting="equal", minimum=minimum),
        bootstrap_replicates=0,
    ).data["value"]


def test_no_supported_strata_leave_both_estimates_unavailable(tools):
    result = _family_contrasts(tools, minimum=1000)
    assert result["within"]["fixed_strata_count"] == 0
    for label, estimate in result["within"]["estimates"].items():
        assert estimate["counts"]["retained"] == 0 and estimate["all_pooled"] is not None
        assert estimate["excluded_by_reason"]["insufficient_observations_per_side"]["strata"] > 0
        assert not result["details"][label]["within"]["retained"]
        for path in (estimate, estimate["redistributed_path"]):
            assert path["retained_pooled"] is None and path["within_supported"] is None


def test_equal_counts_can_hide_an_exchange_of_supported_groups():
    def group(code, supported):
        return {
            "stratum": ["family", code],
            "mass": int(supported),
            "estimate": 0 if supported else None,
            "exclusion_reason": None if supported else "insufficient_observations_per_side",
        }

    original = [group("A", True), group("B", False), group("C", True)]
    alternative = [group("C", True), group("B", True)]
    value = {
        "within": {"baseline_label": "base"},
        "details": {
            name: {"within": {"strata": groups}}
            for name, groups in (
                ("base", original),
                ("other", alternative),
                ("same", original[::-1]),
            )
        },
    }

    def changes(label):
        return detail_view(value, f"/details/{label}/within/strata", "R")["support_changes"]

    assert changes("same") == []
    assert changes("other") == [
        {
            "stratum": ["family", "A"],
            "change": "lost",
            "reason": "absent_from_frame",
            "baseline_ref": "R/details/base/within/strata/0",
            "alternative_ref": None,
        },
        {
            "stratum": ["family", "B"],
            "change": "gained",
            "reason": "insufficient_observations_per_side",
            "baseline_ref": "R/details/base/within/strata/1",
            "alternative_ref": "R/details/other/within/strata/1",
        },
    ]


def test_matching_restriction_links_actual_changes_in_within_group_support(tools):
    ctx = begin(tools)
    target, group = "grambank:GB043", "dplace:EA076"
    summary = call(
        tools, ctx, "data.connections", kind="coverage", measurement_ids=[target, group]
    ).data["value"]["summary"]
    ref = summary["matched_sample"]["sample_ref"]
    exact = call(tools, ctx, "exploration.pairing_compare", sample_ref=ref, exact_only=True).data[
        "value"
    ]["scenario_ref"]
    original, restricted = "all~/sources", "direct/~only"
    receipt = call(
        tools,
        ctx,
        "exploration.sensitivity",
        question="Which within-family comparisons survive stricter matching?",
        baseline=dict(label=original, sample_ref=ref),
        alternatives=[dict(label=restricted, scenario_ref=exact)],
        target_column=target,
        category="GB043-1",
        contrast=dict(column=group, reference="EA076-7", comparison="EA076-1"),
        within=dict(by=["family_root", "language_area"]),
        bootstrap_replicates=0,
    )
    value = receipt.data["value"]
    handles = EvidenceHandles()
    handles.register(receipt.model_dump())
    view = handles.encode_receipt(compact(receipt.model_dump()))
    estimates = view["data"]["value"]["within"]["estimates"]
    assert "support_changes" not in estimates[restricted]

    def read_index(label):
        ref = handles.decode(estimates[label]["strata_ref"])
        groups = call(tools, ctx, "evidence.result", result_ref=ref)
        reading = compact(groups.model_dump(), result_lookup=ctx.results.get)
        return handles.encode_receipt(reading)["data"]["value"]

    def groups(label):
        raw = value["details"][label]["within"]["strata"]
        return {tuple(g["stratum"]): g for g in raw}

    before, after = groups(original), groups(restricted)
    lost = {k for k, g in before.items() if g["mass"]} - {k for k, g in after.items() if g["mass"]}
    assert lost and len(lost) == estimates[restricted]["missing_baseline_strata"]
    assert estimates[restricted]["within_baseline_strata"] is None
    assert "support_changes" not in read_index(original)
    changes = read_index(restricted)["support_changes"]
    assert {tuple(c["stratum"]) for c in changes} == lost
    for change in changes:
        assert change["change"] == "lost"
        key = tuple(change["stratum"])
        for field, lookup in (("baseline_ref", before), ("alternative_ref", after)):
            if key in lookup:
                assert change[field].startswith("E1#/data/value/details/")
                item = call(tools, ctx, "evidence.result", result_ref=handles.decode(change[field]))
                assert item.data["value"] == lookup[key]
            else:
                assert change[field] is None
        assert change["reason"] == (
            after[key]["exclusion_reason"] if key in after else "absent_from_frame"
        )


def test_original_and_reallocated_language_weights_are_replayable_on_identical_pairs(tools):
    result = _family_contrasts(tools, minimum=1)
    estimates = result["within"]["estimates"]
    assert estimates["language"]["retained_pooled"] == pytest.approx(0.08698061097402245)
    assert estimates["language"]["within_supported"] == pytest.approx(-0.02093385621423004)
    assert estimates["by_group"]["all_pooled"] == pytest.approx(5 / 48 - 17 / 235)
    for label, estimate in estimates.items():
        details = result["details"][label]["within"]
        counts = estimate["counts"]
        assert (counts["frame"], counts["all"], counts["retained"]) == (530, 329, 163)
        assert counts["supported_strata"] == 12
        assert details["retained"] == result["details"]["language"]["within"]["retained"]
        _replay_estimates(label, details, estimate)


def _replay_estimates(label, details, estimate):
    members = details["observations"]
    kept = [members[i] for i in details["retained"]]

    def axis(row):
        return (row["language"], row["arm"]) if label == "by_group" else row["language"]

    all_counts, retained_counts = Counter(map(axis, members)), Counter(map(axis, kept))
    assert all(r["weight"] == 1 / all_counts[axis(r)] for r in members)
    assert all(r["redistributed_weight"] == 1 / retained_counts[axis(r)] for r in kept)
    assert sum("redistributed_weight" in r for r in members) == 163

    def difference(indices, key):
        def rate(arm):
            rows = [members[i] for i in indices if members[i]["arm"] == arm]
            return fsum(r[key] for r in rows if r["value"] == "GB043-1") / fsum(
                r[key] for r in rows
            )

        return rate("EA076-1") - rate("EA076-7")

    for key, path in [
        ("weight", estimate),
        ("redistributed_weight", estimate["redistributed_path"]),
    ]:
        pooled = difference(details["retained"], key)
        within = [difference(g["rows"], key) for g in details["strata"] if g["mass"]]
        assert path["retained_pooled"] == pytest.approx(pooled)
        assert path["within_supported"] == pytest.approx(fsum(within) / len(within))
