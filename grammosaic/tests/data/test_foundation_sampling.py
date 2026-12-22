"""Foundation boundary preserves the shared original-record sampling rules."""

from types import SimpleNamespace as NS

import pytest

from grammosaic.data.exploration.sampling import coverage_stages, select_sample
from grammosaic.errors import InvalidInputError


def card(variable, source, unit):
    return NS(
        variable_id=variable,
        column_id=variable,
        unit="original_" + unit + "_record",
        object_binding=NS(source=NS(source=source)),
        collection_id=None,
        scope_object_keys=None,
    )


def observation(variable, key, unit, value=1, usable=True):
    return NS(
        variable_id=variable,
        column_id=variable,
        object_key=key,
        object_id=key.split(":")[-1],
        unit="original_" + unit + "_record",
        value=value,
        unit_usable=usable,
        selection_eligible=True,
        status="usable" if usable else "unknown",
        observation_id=key + variable,
        glottocode=None,
        name=None,
        longitude=None,
        latitude=None,
    )


@pytest.fixture
def assets():
    return NS(
        connections=NS(
            profiles=lambda *_: [dict(collection_id="ea")],
            objects=lambda keys: [dict(object_id=k, collection_id="ea") for k in keys],
            decisions=lambda *_: dict(
                profile=dict(profile_id="saved"),
                matches=[
                    dict(society_object_id=k, language_object_id="gb:l", state="matched")
                    for k in ["dp:s1", "dp:s2"]
                ],
            ),
        )
    )


def test_multiple_societies_require_every_selected_value_and_reweight(assets):
    cards = [
        card("y", "grambank", "language"),
        card("x", "dplace", "society"),
        card("z", "dplace", "society"),
    ]
    rows = [observation("y", "gb:l", "language")]
    rows += [observation(v, key, "society") for v in ["x", "z"] for key in ["dp:s1", "dp:s2"]]
    sample = select_sample(cards, rows, ["y", "x", "z"], assets)
    population = NS(
        variables=[NS(**vars(c), column_name=c.column_id) for c in cards], observations=rows
    )
    for row in rows:
        row.unit_observation_count = 1
    rows[0].observation_id = None
    rows[0].ordinal = 0
    coverage = coverage_stages(population, sample)
    assert coverage["columns"][0]["source_observed_objects"] == 1
    assert coverage["matched_sample"]["unit"] == "language_society_pair"
    assert "language_alignment" not in coverage["matched_sample"]
    assert sample["matching"]["matching_id"] == "saved"
    assert [m["weight"] for m in sample["members"]] == [0.5, 0.5]
    rows.pop()
    sample = select_sample(cards, rows, ["y", "x", "z"], assets)
    assert len(sample["members"]) == 1
    assert sample["members"][0]["weight"] == 1
    assert any(c["reasons"].get("z") == "no_observation" for c in sample["candidates"])
    rows.append(observation("z", "dp:s2", "society", usable=False))
    sample = select_sample(cards, rows, ["y", "x", "z"], assets)
    assert any(c["common_usable"] is None for c in sample["candidates"])
    with pytest.raises(InvalidInputError):
        select_sample(cards, rows, ["y", "x", "z"], assets, society_collection_id="absent")


def test_saved_foundation_common_sample_and_authoritative_collection(public_data_root):
    from grammosaic.data.exploration.reader import read_observations
    from grammosaic.data.sources.foundation import FoundationData

    pytest.importorskip("research_data.access")
    root = public_data_root
    if not (root / "associations/language-society/prepared/data.sqlite").exists():
        pytest.skip("saved foundation associations unavailable")
    data = FoundationData(root)
    variables = ["grambank:GB059", "dplace:EA066"]
    population = read_observations(data, None, {"variables": variables})
    sample = select_sample(population.variables, population.observations, variables, data)
    assert sample["counts"]["language_count"] == 507
    assert sample["counts"]["society_count"] == 611
    assert sample["counts"]["total_weight"] == 507
    assert sample["matching"]["society_collection_id"] == "dplace-dataset-ea"
    # Environmental measurement origins do not define a society collection.
    variables = ["grambank:GB059", "dplace:EA066", "dplace:BirdRichness"]
    population = read_observations(
        data, None, {"variables": variables, "society_collection_id": "dplace-dataset-ea"}
    )
    sample = select_sample(
        population.variables,
        population.observations,
        variables,
        data,
        society_collection_id="dplace-dataset-ea",
    )
    assert sample["matching"]["society_collection_id"] == "dplace-dataset-ea"
    assert sample["counts"]["society_count"] <= 611
    for variable in ["grambank:GB059", "dplace:EA066"]:
        population = read_observations(data, None, {"variables": [variable]})
        sample = select_sample(population.variables, population.observations, [variable], data)
        assert sample["matching"] is None
        assert sample["counts"]["common_units"] > 0


@pytest.mark.parametrize("order", [("A", "B", "S"), ("B", "A", "S")])
def test_fixed_pair_survives_language_column_scope_and_order(assets, order):
    cards = [
        card("A", "grambank", "language"),
        card("B", "grambank", "language"),
        card("S", "dplace", "society"),
    ]
    cards[0].scope_object_keys = ["gb:other"]
    rows = [observation("B", "gb:l", "language"), observation("S", "dp:s1", "society")]

    sample = select_sample(cards, rows, order, assets)

    assert sample["counts"]["candidate_units"] == 1
    assert sample["counts"]["common_units"] == 0
    (site,) = sample["sample_sites"]
    assert (site["language_key"], site["society_key"]) == ("gb:l", "dp:s1")
    assert site["reasons"] == {"A": "outside_material_scope"}


def test_cross_source_code_keeps_originals_distinct_across_material_scopes():
    columns = [
        card("A", "grambank", "language"),
        card("B", "grambank", "language"),
        card("W", "wals", "language"),
    ]
    rows = [
        observation("A", "gb:a", "language"),
        observation("B", "gb:b", "language"),
        observation("W", "wals:w", "language"),
    ]
    for variable, row in zip(columns, rows, strict=True):
        variable.scope_object_keys = [row.object_key]
        row.glottocode = "lang0001"

    sample = select_sample(columns, rows, ["W", "B", "A"], None)

    (candidate,) = sample["candidates"]
    assert candidate["actual_correspondence"] is False
    assert candidate["common_usable"] is None
    assert candidate["reasons"] == {
        "A": "ambiguous_language_identity",
        "B": "ambiguous_language_identity",
    }
    assert candidate["object_keys"] == {"W": "wals:w"}
    assert {
        member["object_key"]
        for members in candidate["variable_members"].values()
        for member in members
    } == {"gb:a", "gb:b", "wals:w"}


def test_cross_source_identity_is_evaluated_before_measurement_coverage():
    cards = [card("W", "wals", "language"), card("G", "grambank", "language")]
    rows = [
        observation("W", "wals:first", "language"),
        observation("W", "wals:second", "language", usable=False),
        observation("G", "grambank:third", "language"),
    ]
    for row in rows:
        row.unit_observation_count = 1
        row.glottocode = "lang0001"
    rows[1].status = "no_observation"
    rows[1].observation_id = rows[1].ordinal = None
    rows[1].unit_observation_count = 0
    variables = [NS(**vars(c), column_name=c.column_id) for c in cards]
    sample = select_sample(cards, rows, ["G", "W"], None)
    summary = coverage_stages(NS(variables=variables, observations=rows), sample)
    assert [c["usable_objects"] for c in summary["columns"]] == [1, 1]
    assert summary["matched_sample"]["common_units"] == 0
    assert sample["candidates"][0]["reasons"] == {"W": "ambiguous_language_identity"}
    rule = summary["matched_sample"]["language_alignment"]
    assert rule["key"] == "published_glottocode"
    assert "before filtering" in rule["requires"]
    assert "lacks the measurement" in rule["ambiguous_language_identity"]
