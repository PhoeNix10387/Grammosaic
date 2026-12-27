"""Check codebook readings independently of object inclusion and numerical projection."""

from collections import Counter

import pytest

from grammosaic.data.exploration.formation import build_sample_formation
from grammosaic.data.exploration.measurement_reading import observation_value
from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.exploration.sampling import select_sample
from grammosaic.data.measurements.foundation import FoundationMeasurementSource
from grammosaic.data.measurements.models import CategoryInterpretation, Interpretation
from grammosaic.data.measurements.semantics import compile_interpretation, default_interpretation
from grammosaic.data.measurements.store import content_reference
from grammosaic.data.sources.foundation import FoundationData
from tests.fixtures.data import code_foundation


@pytest.fixture(scope="module")
def foundation(public_data_root):
    if not (public_data_root / "associations/language-society/prepared/data.sqlite").exists():
        pytest.skip("saved foundation assets unavailable")
    return FoundationData(public_data_root)


def test_sccs_land_ratings_and_an_alternative_question_retain_originals(foundation):
    column = "dplace:SCCS1655"
    query = {"variables": [column]}
    population = read_observations(foundation, None, query)
    [variable] = population.variables
    assert len({r.object_key for r in population.observations}) == 186
    assert variable.coverage.status_counts == {
        "usable": 70,
        "not_applicable": 54,
        "uncertain": 32,
        "unknown": 30,
    }
    codes = {r["code"]: r for r in variable.source_code_counts}
    for suffix, count, meaning in (
        ("99", 54, "not_applicable"),
        ("0", 32, "uncertain"),
        ("88", 30, "unknown"),
    ):
        code = codes[f"SCCS1655-{suffix}"]
        assert code["semantic_counts"] == {meaning: count}
    rules = {r.code: r for r in variable.interpretation.category_rules}
    assert rules["SCCS1655-NA"].semantic == "source_missing"
    assert rules["SCCS1655-99"].evidence[0].table == "codes"
    assert "rare" in rules["SCCS1655-99"].known_information
    assert rules["SCCS1655-99"].unresolved_information
    assert variable.distribution_kind == "nominal"
    ratings = select_sample(population.variables, population.observations, [column], foundation)
    assert ratings["counts"]["common_units"] == 70
    assert {r["values"][column] for r in ratings["members"]} <= {
        f"SCCS1655-{n}" for n in range(1, 13)
    }
    _, ledger = build_sample_formation(population, ratings)
    assert Counter(r["applicability"] for r in ledger["enumerated_population"]) == {
        "attested": 70,
        "unknown": 62,
        "not_applicable": 54,
    }
    assert Counter(r["status"] for r in ledger["source_records"]) == variable.coverage.status_counts

    alternative = Interpretation(
        id="include-composite",
        measurement=content_reference(variable.measurement),
        author="researcher",
        statement="Report absence or rarity as its own combined category.",
        basis="The codebook cannot distinguish the two alternatives.",
        category_rules=[
            CategoryInterpretation(
                code="SCCS1655-99",
                semantic="substantive",
                support="project_interpreted",
                basis="Keep no or rare warfare as a single category.",
                evidence=rules["SCCS1655-99"].evidence,
            )
        ],
    )
    other = read_observations(foundation, None, query, interpretations={column: [alternative]})
    sample = select_sample(other.variables, other.observations, [column], foundation)
    assert sample["counts"]["common_units"] == 124
    assert other.variables[0].interpretation == variable.interpretation
    for before, after in zip(population.observations, other.observations, strict=True):
        assert before.raw_record == after.raw_record
        assert before.raw_value == after.raw_value == before.raw_record["value_raw"]
        assert before.raw_code == after.raw_code == before.raw_record["code_id"]
        if before.raw_code == "SCCS1655-99":
            assert before.value is None and after.value == "SCCS1655-99"
        else:
            assert before == after


def test_codebook_exceptions_are_bound_to_source_declarations(foundation):
    expected = {
        "SCCS1656-0": ("uncertain", 41),
        "SCCS1656-88": ("unknown", 25),
        "SCCS1656-99": ("not_applicable", 49),
        "SCCS1658-0": ("uncertain", 33),
        "SCCS1658-88": ("unknown", 25),
        "SCCS1658-99": ("not_applicable", 53),
        "SCCS1659-0": ("uncertain", 34),
        "SCCS1659-88": ("unknown", 20),
        "SCCS1659-99": ("not_applicable", 49),
        "SCCS1195-4": ("not_applicable", 3),
        "EA042-NA": ("source_missing", 1),
        "SCCS246-NA": ("source_missing", 0),
        "EA042-9": ("substantive", 86),
        "EA066-NA": ("source_missing", 182),
        "WNAI434-NA": ("mixed", 104),
    }
    with foundation.open("dplace") as reader:
        source = FoundationMeasurementSource(reader)
        for code, (meaning, count) in expected.items():
            definition = source.definition(code.split("-")[0])
            rules = {r.code: r for r in default_interpretation(definition).category_rules}
            assert rules[code].semantic == meaning
            assert source.read_location(rules[code].evidence[0])["code_id"] == code
            interpret = compile_interpretation(definition)
            statuses = Counter(
                interpret(row).semantic
                for row in source.observations(definition)
                if row.code == code
            )
            assert statuses == Counter({meaning: count})
        definition = source.definition("SCCS1655")
        marker = next(x for x in definition.value_domain.categories if x.code == "SCCS1655-99")

        def reading():
            rules = default_interpretation(definition).category_rules
            return next(rule for rule in rules if rule.code == marker.code)

        original = marker.evidence
        marker.evidence = []
        assert reading().support != "source_declared"
        marker.evidence = original
        marker.label = marker.description = "War outcome reported"
        assert reading().semantic == "substantive"


@pytest.mark.parametrize(
    "spec, error",
    [
        ('{"datatype": {"base": "decimal", "maximum": 1}}', "violates maximum=1"),
        ('{"datatype": {"base": "decimal", "maximum": 2}}', None),
        ("{invalid", "invalid ColumnSpec JSON"),
    ],
)
def test_numeric_constraint_is_preserved_through_exploration(tmp_path, monkeypatch, spec, error):
    cldf = code_foundation.cldf

    def with_limit(directory, tables):
        if "variables.csv" in tables:
            variable = tables["variables.csv"][1][0]
            variable[-2:] = ["Continuous", spec]
            tables["data.csv"][1][0][3] = "0001.2300"
        return cldf(directory, tables)

    monkeypatch.setattr(code_foundation, "cldf", with_limit)
    data, catalog = code_foundation.make_sources(tmp_path)
    with data.open("dplace") as reader:
        source = FoundationMeasurementSource(reader)
        definition = source.definition("X1")
        observation = next(source.observations(definition))
        observed = next(reader.observations(["X1"], columns=["value_number", "number_error"]))
        assert source.read_location(definition.evidence[0])["column_spec"] == spec
        assert observation.conditions.get("number_error") == observed["number_error"] == error
        assert source.read_location(observation.location) == "0001.2300"
        meaning = compile_interpretation(definition)(observation)
        assert observation_value(definition, meaning) == observed["value_number"]
        if observed["number_error"]:
            claimed = meaning.model_copy(update={"semantic": "substantive"})
            assert observation_value(definition, claimed) is None
    population = read_observations(data, catalog, {"variables": ["dplace:X1"]})
    row = next(r for r in population.observations if r.observation_id == "x1")
    assert row.raw_record["value_raw"] == row.raw_value == "0001.2300"
    assert "number_error" not in row.raw_record
    if error:
        assert row.status == "undetermined"
        assert row.value is None and not row.unit_usable
        assert observed["number_error"] in row.semantic_reason
        assert row.unresolved_information
    else:
        assert row.status == "usable"
        assert row.value == 1.23
