"""A fixed social link identifies an original, not everyone sharing its Glottocode."""

from collections import Counter, defaultdict
from math import fsum

import pytest

from grammosaic.data.exploration.descriptive import describe
from grammosaic.data.exploration.formation import build_sample_formation
from grammosaic.data.exploration.list_membership import original_member, restrict_to_list
from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.exploration.sampling import select_sample
from grammosaic.data.exploration.selected_sites import positions_for, split_objects
from grammosaic.data.sources.foundation import FoundationData
from grammosaic.errors import InvalidInputError
from grammosaic.research import pairing_scenarios
from grammosaic.research.pairing_projection import scenario_pairs, trial_candidate
from grammosaic.research.sample_diagnosis import _candidate, review_facts, selected_for_review
from grammosaic.research.sample_filters import AuditPosition
from tests.fixtures.data.exploration import exploration as exploration
from tests.fixtures.data.exploration import with_pairs

G, W, S = "grambank:Y1", "wals:Y3", "dplace:X1"
A, B, C = "grambank:l1", "grambank:l4", "wals:w1"
FIRST, SECOND = "dplace:sample:s1", "dplace:sample:s2"


def _sample(assets, cards, rows, anchor=None):
    ids = [card.column_id for card in cards]
    sample = select_sample(cards, rows, ids, assets, matching_language_source=anchor)
    reverse = select_sample(
        cards[::-1], rows[::-1], ids[::-1], assets, matching_language_source=anchor
    )
    for name, original in sample.items():
        expected = original[::-1] if name in ("sample_variables", "sample_column_ids") else original
        assert reverse[name] == expected, name
    return sample


def _crossed(exploration, monkeypatch):
    assets, catalog = exploration
    # Two distinct anchors (one with repeated observations), one WALS observation.
    pop = read_observations(assets, catalog, {"variables": [G, W, S]})
    for row in pop.observations:
        if row.object_key == C:
            row.glottocode = "lang0001"
    with_pairs(monkeypatch, assets, A, {FIRST, SECOND})
    return pop


def test_sibling_is_neither_a_fixed_link_nor_a_second_copy_of_a_foreign_value(
    exploration, monkeypatch
):
    assets, _ = exploration
    pop = _crossed(exploration, monkeypatch)
    sample = _sample(assets, pop.variables, pop.observations)
    linked = [row for row in sample["candidates"] if row["language_key"] == A]
    assert [row["society_key"] for row in linked] == [FIRST, SECOND]
    assert all(row["actual_correspondence"] for row in linked)
    assert all(row["reasons"][W] == "ambiguous_language_identity" for row in linked)
    assert all(W not in row["values"] and row["values"][G] == "Y1-0" for row in linked)
    assert linked[1]["reasons"][S] == "no_observation"
    assert not sample["members"]
    (sibling,) = [site for site in sample["sample_sites"] if site["language_key"] == B]
    assert not sibling["society_key"]
    assert sibling["reasons"][G] == "multiple_observations"
    assert sibling["reasons"]["__link__"] == "no_fixed_pair"
    sites = sample["sample_sites"]
    indices = positions_for(sites, [FIRST])
    (index,) = indices
    assert B not in sites[index]["object_keys"]
    selected, _ = split_objects(sites, indices, pop.observations, [FIRST])
    assert selected == {A, FIRST}
    assert all(sites[i]["society_key"] is None for i in positions_for(sites, [B]))
    _, ledger = build_sample_formation(pop, sample)
    entry = next(r for r in ledger["actual_correspondence"] if r["society_key"] == FIRST)
    assert entry["materials"][G]["object_keys"] == [A]
    assert entry["materials"][S]["records"][0]["observation_time"]["year"] == 1900


def test_inspectable_cross_catalogue_code_cannot_drive_a_contrast_or_a_review(
    exploration, monkeypatch
):
    pop = _crossed(exploration, monkeypatch)
    sample = _sample(exploration[0], pop.variables, pop.observations)
    _, ledger = build_sample_formation(pop, sample)
    entry = next(r for r in ledger["actual_correspondence"] if r["society_key"] == FIRST)
    columns = {v.column_id: {"unit": v.unit} for v in pop.variables}
    endpoints = _endpoints(pop, ledger, monkeypatch).applicable
    (record,) = entry["materials"][W]["records"]
    assert record["status"] == "usable"
    code = str(record["value"])
    for args in [
        {"contrast": {"column_id": W, "codes": [code, "other"]}},
        {"codes": [{"column_id": W, "codes": [code]}]},
        {
            "condition": {"target": W, "negative_codes": [code], "basis": "original code"},
            "condition_state": "observed_negative",
        },
    ]:
        audit = AuditPosition(outcome=W, **args)
        row = _candidate(entry, columns, endpoints, audit)
        assert row["outcome"] is row["arm"] is None
        assert row["values"].get(W) is None and row["condition"] in (None, "no_target")
        assert W in row["unavailable"] and W not in row["missing"]
        assert not selected_for_review(review_facts(entry, columns, endpoints), 0, audit)
        assert row["original"]["materials"][W]["records"] == [record]


def test_scope_is_a_joint_loss_even_without_a_record_in_the_selected_column(
    exploration, monkeypatch
):
    pop = _crossed(exploration, monkeypatch)
    sample = _sample(exploration[0], pop.variables, pop.observations)
    _, ledger = build_sample_formation(pop, sample)
    entry = next(r for r in ledger["actual_correspondence"] if r["society_key"] == FIRST)
    endpoints = _endpoints(pop, ledger, monkeypatch)
    entry["exclusions"] = [{"column_id": W, "reason": "outside_material_scope"}]
    entry["materials"][W] = {"records": [], "object_keys": []}
    audit = AuditPosition(pattern={"connection": "connected", "unavailable": [W]})
    row = _candidate(entry, endpoints.columns, endpoints.applicable, audit)
    assert not row["usable"] and row["unavailable"] == [W] and not row["missing"]
    assert selected_for_review(
        review_facts(entry, endpoints.columns, endpoints.applicable), 0, audit
    )


def _endpoints(pop, ledger, monkeypatch):
    monkeypatch.setattr(
        pairing_scenarios,
        "formation_rows",
        lambda _, __, ___, stage, col: [r for r in ledger[stage] if r["column_id"] == col],
    )
    columns = {v.column_id: {"unit": v.unit} for v in pop.variables}
    return pairing_scenarios._Endpoints(None, None, {"columns": columns}, ledger["candidate_pairs"])


def test_trial_cannot_resolve_identity_by_restricting_the_list(exploration, monkeypatch):
    assets, _ = exploration
    pop = _crossed(exploration, monkeypatch)
    next(r for r in pop.observations if r.object_key == C).selection_eligible = False
    pair = original_member("exact pair", [A, FIRST], FIRST)
    fixed = restrict_to_list(assets, pop, "test", "配对", [pair])
    assert {o.object_key for o in fixed.observations} == {A, FIRST, C}
    assert not fixed.restricted_sample["members"]
    _, ledger = build_sample_formation(fixed, fixed.restricted_sample)
    endpoints = _endpoints(pop, ledger, monkeypatch)
    status = endpoints.assess(A, FIRST, "grambank", "lang0001")
    assert status[G]["status"] == status[S]["status"] == "usable"
    assert status[W]["status"] == "ambiguous_language_identity"
    assert status[W]["exclusions"] == ["ambiguous_language_identity", "outside_category_selection"]
    assert status[W]["object_keys"] == [C]
    assert status[W]["records"][0]["observation_id"] == "w1"


def test_trial_projects_all_causes_once_and_keeps_the_exact_society(exploration, monkeypatch):
    assets, _ = exploration
    pop = _crossed(exploration, monkeypatch)
    next(r for r in pop.observations if r.object_key == C).selection_eligible = False
    sample = _sample(assets, pop.variables, pop.observations)
    _, ledger = build_sample_formation(pop, sample)
    endpoints = _endpoints(pop, ledger, monkeypatch)
    before = next(r for r in ledger["actual_correspondence"] if r["society_key"] == SECOND)
    after = dict(
        status="unavailable",
        member=None,
        endpoint_availability=endpoints.assess(B, SECOND, "grambank", "lang0001"),
    )
    change = dict(
        before_language_key=A,
        after_language_key=B,
        society_key=SECOND,
        after_language_name="l4",
        society_name="s2",
        after=after,
    )
    (trial,) = scenario_pairs([before], [change], endpoints.columns, "changed")
    assert trial["label"] == "l4 → s2"
    assert trial["materials"][S] == before["materials"][S]
    assert trial["materials"][G]["object_keys"] == [B]
    assert trial["exclusions"] == [
        {"column_id": S, "reason": "no_observation"},
        {"column_id": G, "reason": "multiple_observations"},
        {"column_id": W, "reason": "ambiguous_language_identity"},
        {"column_id": W, "reason": "outside_category_selection"},
    ]
    _, unpaired = pairing_scenarios._alternative(
        endpoints,
        pairing_scenarios.PairingChange(society_key=SECOND, language_key=None, basis="Withhold"),
        None,
        "grambank",
    )
    withheld = trial_candidate(
        before, {**change, "after_language_key": None, "after": unpaired}, endpoints.columns
    )
    assert withheld["label"] == "s2"
    assert withheld["exclusions"] == [
        {"column_id": None, "reason": "unpaired"},
        {"column_id": S, "reason": "no_observation"},
    ]
    with pytest.raises(InvalidInputError, match="frozen assignment"):
        trial_candidate(before, {**change, "society_key": FIRST}, endpoints.columns)


def test_scope_and_identity_are_evaluated_before_filtering_same_code_siblings(
    exploration, monkeypatch
):
    assets, _ = exploration
    pop = _crossed(exploration, monkeypatch)
    g, w, s = pop.variables
    g.scope_object_keys = [A]
    other = g.model_copy(update={"column_id": "sibling", "scope_object_keys": [B]})
    rows = [
        row.model_copy(update={"column_id": other.column_id}) if row.object_key == B else row
        for row in pop.observations
        if row.column_id != G or row.object_key in {A, B}
    ]
    sample = _sample(assets, [g, other, w, s], rows)
    site = next(r for r in sample["sample_sites"] if r["society_key"] == FIRST)
    assert site["reasons"] == {
        "sibling": "outside_material_scope",
        W: "ambiguous_language_identity",
    }
    assert set(site["object_keys"]) == {A, FIRST, C}
    # Neither same-code original has a correspondence when the WALS anchor is absent.
    rows = [row for row in rows if row.object_key != C]
    orphaned = _sample(assets, [g, other, w, s], rows, "wals")
    unmatched = [
        r
        for r in orphaned["sample_sites"]
        if r["reasons"].get("__link__") == "matching_language_record_unavailable"
    ]
    assert [(r["language_key"], r["object_keys"]) for r in unmatched] == [(A, [A]), (B, [B])]


def test_grouping_uses_the_endpoint_or_an_agreed_annotation(exploration, monkeypatch):
    assets, _ = exploration
    pop = _crossed(exploration, monkeypatch)
    rows = [r for r in pop.observations if r.object_key in {A, FIRST, C}]
    foreign = next(r for r in rows if r.object_key == C)
    foreign.family_root = "disputed"
    for paired in (False, True):
        for reverse in (False, True):
            step = -1 if reverse else 1
            variables = [G, W, S] if paired else [G, W]
            cards = [v for v in pop.variables if v.column_id in variables][::step]
            observations = [r for r in rows if r.column_id in variables][::step]
            query = pop.query.model_copy(update={"variables": variables[::step]})
            desc = describe(cards, observations, query, assets)
            (family,) = desc.family_composition
            assert family.root == ("fami0001" if paired else None)
            assert desc.grouped_coverage[0].rows[0].key == family.root
            assert desc.common_units == 1


def test_native_anchor_population_and_weighted_links_are_preserved(public_data_root):
    if not (public_data_root / "associations/language-society/prepared/data.sqlite").exists():
        pytest.skip("saved foundation associations unavailable")
    assets = FoundationData(public_data_root)
    cols = ["wals:81A", "grambank:GB059", "dplace:EA066"]
    pop = read_observations(assets, None, {"variables": cols})
    originals = defaultdict(dict)
    by_code = defaultdict(lambda: defaultdict(set))
    for row in pop.observations:
        originals[row.source][row.object_key] = row
        if row.glottocode:
            by_code[row.source][row.glottocode].add(row.object_key)
    for anchor, other in (("wals", "grambank"), ("grambank", "wals")):
        sample = _sample(assets, pop.variables, pop.observations, anchor)
        links = assets.connections.decisions(anchor, "dplace-dataset-ea")["matches"]
        assigned = {
            r["society_object_id"]: r["language_object_id"]
            for r in links
            if r["language_object_id"] in originals[anchor]
        }
        expected = set()
        for society, key in assigned.items():
            row = originals[anchor][key]
            code = row.glottocode
            if len(by_code[anchor][code]) == len(by_code[other][code]) == 1:
                (target,) = by_code[other][code]
                if all(
                    r.unit_usable
                    for r in (row, originals[other][target], originals["dplace"][society])
                ):
                    expected.add((key, society))
        candidate_keys = set()
        for site in sample["sample_sites"]:
            keys = set(site["object_keys"]) & originals[anchor].keys()
            if keys:
                assert keys == {site["language_key"]}
                candidate_keys.update(keys)
            if site["society_key"] in assigned:
                assert site["language_key"] == assigned[site["society_key"]]
        assert candidate_keys == originals[anchor].keys()
        assert expected == {(p["language_key"], p["society_key"]) for p in sample["members"]}
        counts = Counter(key for key, _ in expected)
        assert max(counts.values()) > 1
        assert all(p["weight"] == 1 / counts[p["language_key"]] for p in sample["members"])
        assert fsum(p["weight"] for p in sample["members"]) == len(counts)
