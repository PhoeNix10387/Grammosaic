"""Use the same outcome alphabet and grouping across design, estimates and sensitivity."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.exploration.sampling import select_population_sample
from grammosaic.data.measurements.models import Category
from grammosaic.data.measurements.semantics import default_interpretation
from grammosaic.errors import InvalidInputError
from grammosaic.research.common_samples import (
    CommonSampleRead,
    CommonSampleView,
    prepared_sample,
    read_sample,
    save_sample,
)
from grammosaic.research.comparison_target import GroupContrast
from grammosaic.research.sample_design import SampleDesign, SampleUse, _use_target
from grammosaic.research.sample_diagnosis import diagnose_sample
from grammosaic.research.sample_filters import AuditQuery
from grammosaic.research.sample_validation import sensitivity
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample

GROUP = dict(column="dplace:Xcat", reference="cat-0", comparison="cat-1")
TARGET = dict(outcome_id="y", category="", contrast=GROUP)


@pytest.fixture
def sample(code_foundation, foundation_app):
    assets, catalog = code_foundation
    client, service = foundation_app
    study = client.post("/api/researches", json={"operation_id": str(uuid4())}).json()["id"]
    with service.database.session() as session:
        owner = session.get(ResearchRecord, study).owner_id
    population = read_observations(
        assets,
        catalog,
        dict(variables=["grambank:Y1", "dplace:Xcat", "dplace:X1"], society_collection_id="sample"),
    )
    card = population.variables[0]
    card.column_id = "y"
    for row in population.observations:
        if row.variable_id == card.variable_id:
            row.column_id = "y"
    # Add an explicit empty code to the synthetic alphabet, initially with no events.
    card.measurement.value_domain.missing_markers = []
    card.measurement.value_domain.categories.append(Category(code="", label="Zero marker"))
    card.interpretation = default_interpretation(card.measurement)

    def freeze(*, nonexact=None):
        selected = select_population_sample(
            assets, population, population.observations, [v.column_id for v in population.variables]
        )
        if nonexact:
            selected["pair_qualifications"][nonexact] = "language_to_dialect"
        pending = prepared_sample(population, selected)
        with service.database.session() as session:
            ref = save_sample(session, study, pending)
            session.commit()
        return ref

    return population, freeze, (service, owner, study)


def design(population, **changes):
    use = SampleUse(label="share", material_ids=["y", GROUP["column"]], **(TARGET | changes))
    return _use_target(use, population, SampleDesign(uses=[use]), None)


def compare(context, ref, *, alternative=None, **changes):
    return sensitivity(
        *context,
        dict(
            question="How common is the event?",
            baseline=dict(sample_ref=ref, label="before"),
            alternatives=[dict(sample_ref=alternative, label="after")] if alternative else [],
            target_column="y",
            category="",
            contrast=GROUP,
            within=dict(by=["family_root"]),
            bootstrap_replicates=0,
        )
        | changes,
    )


def read(context, ref, **changes):
    query = CommonSampleRead(sample_ref=ref, view="members", estimate=TARGET | changes)
    return read_sample(*context, query)


def levels(context, ref, column="y"):
    query = CommonSampleRead(sample_ref=ref, view="levels", column_id=column)
    return read_sample(*context, query)


def test_sccs_levels_show_adopted_restrictions_to_researchers_and_assistants(foundation_app):
    client, _ = foundation_app
    column = "dplace:SCCS1655"
    service, owner, study, ref = saved_sample(foundation_app, ["grambank:GB079", column])
    args = dict(sample_ref=ref, view="levels", column_id=column)
    response = client.post(f"/api/researches/{study}/samples/read", json=args)
    response.raise_for_status()
    screen = response.json()
    value = levels((service, owner, study), ref, column)
    feedback = compact(
        dict(
            tool="exploration.sample",
            input=args,
            status="ok",
            result_ref="result:levels",
            data={"value": value},
        )
    )["data"]["value"]
    expected = {
        "SCCS1655-0": "uncertain",
        "SCCS1655-88": "unknown",
        "SCCS1655-99": "not_applicable",
        "SCCS1655-NA": "source_missing",
    }
    for reading in (screen, feedback):
        assert "no or rare warfare" in reading["levels"]["SCCS1655-99"]
        assert reading["unavailable_codes"] == expected
        assert "unavailable_codes" not in reading["columns"][column]
        assert "unavailable_roles" not in reading
    overview = client.post(f"/api/researches/{study}/samples/read", json={"sample_ref": ref})
    overview.raise_for_status()
    assert "unavailable_codes" not in overview.json()


def test_declared_empty_event_is_stable_from_design_to_stratified_readback(sample):
    population, freeze, context = sample
    target = design(population)
    assert target["category"] == "" and target["quantity"] == "proportion"
    before = freeze()
    assert "unavailable_roles" not in levels(context, before)
    first = read(context, before)
    columns = CommonSampleView.model_validate(first).model_dump()["columns"]
    assert columns["y"]["empty_string_is_category"] is True
    assert "empty_string_is_category" not in columns[GROUP["column"]]
    assert first["estimate"]["event_label"] == "Zero marker"
    assert first["estimate"]["estimate"] == 0
    assert compare(context, before)["baseline"]["estimate"] == 0
    row = next(r for r in population.observations if r.column_id == "y" and r.object_id == "l1")
    row.value = row.raw_code = ""
    after = freeze()
    observed = levels(context, after)
    assert observed["unavailable_roles"] == {"group": "observed_empty_code"}
    assert "" not in observed.get("unavailable_codes", {})
    analysis = compare(context, before, alternative=after)
    assert analysis["estimand"]["category"] == ""
    assert analysis["estimand"]["empty_string_is_category"]
    assert analysis["alternatives"]["after"]["delta"] == 0.5
    assert analysis["within"]["estimates"]["after"]["within_supported"] == 0.5
    suggested = analysis["samples"]["after"]["source_read"]["arguments"]
    assert read_sample(*context, CommonSampleRead(**suggested))["estimate"]["estimate"] == 0.5
    assert [
        r["language_key"] for r in read(context, after, part="comparison_event")["members"]
    ] == [row.object_key]
    assert compare(context, after, category="Y1-1")["baseline"]["estimate"] == 0.5


def test_diagnosis_can_count_an_empty_event_but_cannot_use_it_as_a_contrast_arm(sample):
    population, freeze, context = sample
    row = next(r for r in population.observations if r.column_id == "y" and r.object_id == "l1")
    row.value = row.raw_code = ""
    ref = freeze()
    event = dict(base="joint", outcome="y", codes=[{"column_id": "y", "codes": [""]}])
    diagnosis = diagnose_sample(*context, AuditQuery(sample_ref=ref, audit=event))
    assert diagnosis["outcome"]["observed"] == 1
    for blank in ("", "  "):
        audit = dict(base="joint", contrast={"column_id": "y", "codes": [blank, "Y1-1"]})
        with pytest.raises(InvalidInputError, match="nonempty group"):
            diagnose_sample(*context, AuditQuery(sample_ref=ref, audit=audit))


def test_empty_code_must_be_declared_substantive_and_selected_in_each_sample(sample):
    population, freeze, context = sample
    card = population.variables[0]
    before = freeze()
    card.included_codes = ["Y1-0", "Y1-1"]
    excluded = freeze()
    with pytest.raises(InvalidInputError, match="adopted"):
        design(population)
    with pytest.raises(InvalidInputError, match="empty event"):
        compare(context, before, alternative=excluded)
    card.included_codes = None
    reading = card.interpretation.model_copy(deep=True)
    reading.category_rules[-1].semantic = "unknown"
    card.adopted_interpretations = [reading]
    unknown = freeze()
    assert levels(context, unknown)["unavailable_codes"][""] == "unknown"
    assert (
        read(context, unknown, category="Y1-1")["columns"]["y"]["empty_string_is_category"] is False
    )
    with pytest.raises(InvalidInputError, match="empty event"):
        read(context, unknown)
    with pytest.raises(InvalidInputError, match="empty event"):
        compare(context, unknown)
    card.adopted_interpretations = []
    card.measurement.value_domain.missing_markers = [""]
    card.interpretation = default_interpretation(card.measurement)
    with pytest.raises(InvalidInputError, match="adopted"):
        design(population)
    with pytest.raises(InvalidInputError, match="empty event"):
        read(context, freeze())
    card.measurement.value_domain.missing_markers = []
    card.measurement.value_domain.categories.pop()
    card.interpretation = default_interpretation(card.measurement)
    row = next(r for r in population.observations if r.column_id == "y")
    row.value = row.raw_code = ""
    undeclared = freeze()
    unknown_event = levels(context, undeclared)
    assert unknown_event["unavailable_codes"][""] == "undeclared_empty_code"
    assert unknown_event["unavailable_roles"] == {
        "event": "observed_empty_code",
        "group": "observed_empty_code",
    }
    for category in ("", "Y1-1"):
        with pytest.raises(InvalidInputError, match="empty event"):
            compare(context, undeclared, category=category)
        with pytest.raises(InvalidInputError, match="empty event"):
            read(context, undeclared, category=category)


def test_source_markers_do_not_turn_into_zero_events_or_groups(sample):
    population, freeze, context = sample
    card = population.variables[0]
    markers = {
        "Y1-99": "Not applicable",
        "Y1-0x": "Uncertain",
        "Y1-88": "Unknown",
        "Y1-NA": "Missing data",
    }
    card.measurement.value_domain.categories.extend(
        Category(code=k, label=v) for k, v in {**markers, "Y1-2": "Alternative form"}.items()
    )
    card.interpretation = default_interpretation(card.measurement)
    ref = freeze()
    initial = levels(context, ref)
    assert set(initial["unavailable_codes"]) == markers.keys()
    for code, label in markers.items():
        assert initial["levels"][code] == label
        with pytest.raises(InvalidInputError, match=code):
            design(population, category=code)
        with pytest.raises(InvalidInputError, match=code):
            read(context, ref, category=code)
        with pytest.raises(InvalidInputError, match=code):
            compare(context, ref, category=code)

    group = dict(column="y", reference="Y1-1", comparison="Y1-99")
    swap = dict(outcome_id=GROUP["column"], category="cat-1", contrast=group)
    with pytest.raises(InvalidInputError, match="not_applicable"):
        design(population, **swap)
    with pytest.raises(InvalidInputError, match="not_applicable"):
        read(context, ref, **swap)
    with pytest.raises(InvalidInputError, match="not_applicable"):
        compare(context, ref, target_column=GROUP["column"], category="cat-1", contrast=group)

    # A real category can have no observations on either side of the comparison.
    assert design(population, category="Y1-2")["category"] == "Y1-2"
    assert read(context, ref, category="Y1-2")["estimate"]["estimate"] == 0
    assert compare(context, ref, category="Y1-2")["baseline"]["estimate"] == 0

    # The alternative reading changes only the new sample's event alphabet.
    reading = card.interpretation.model_copy(deep=True)
    next(rule for rule in reading.category_rules if rule.code == "Y1-99").semantic = "substantive"
    card.adopted_interpretations = [reading]
    revised = freeze()
    assert "Y1-99" not in levels(context, revised)["unavailable_codes"]
    assert levels(context, ref)["unavailable_codes"]["Y1-99"] == "not_applicable"
    assert design(population, category="Y1-99")["category"] == "Y1-99"
    assert read(context, revised, category="Y1-99")["estimate"]["estimate"] == 0
    assert compare(context, revised, category="Y1-99")["baseline"]["estimate"] == 0
    with pytest.raises(InvalidInputError, match="not_applicable"):
        read(context, ref, category="Y1-99")

    card.included_codes = ["Y1-0", "Y1-1", "Y1-2"]
    restricted = freeze()
    assert levels(context, restricted)["unavailable_codes"]["Y1-99"] == "outside_selection"
    with pytest.raises(InvalidInputError, match="outside the selected"):
        design(population, category="Y1-99")
    with pytest.raises(InvalidInputError, match="outside the selected"):
        compare(context, revised, alternative=restricted, category="Y1-99")


def test_sensitivity_rejects_self_and_continuous_groups_before_weighting(sample):
    population, freeze, context = sample
    ref = freeze()
    for column in ("y", "grambank:Y1"):
        contrast = dict(column=column, reference="Y1-0", comparison="Y1-1")
        with pytest.raises(InvalidInputError, match="separate"):
            compare(context, ref, category="Y1-1", contrast=contrast)
    continuous = dict(column="dplace:X1", reference="12.5", comparison="3.0")
    with pytest.raises(InvalidInputError, match="categorical grouping"):
        compare(context, ref, contrast=continuous)
    with pytest.raises(InvalidInputError, match="categorical grouping"):
        read(context, ref, contrast=continuous)
    row = next(r for r in population.observations if r.column_id == GROUP["column"])
    row.value = row.raw_code = ""
    blank = freeze()
    with pytest.raises(InvalidInputError, match="nonempty group"):
        compare(context, blank)
    with pytest.raises(InvalidInputError, match="nonempty group"):
        read(context, blank)


def test_exact_levels_keep_parent_method_limits_separate_from_the_selected_codes(sample):
    population, freeze, context = sample
    column = GROUP["column"]
    row = next(r for r in population.observations if r.column_id == column and r.object_id == "s1")
    row.value = row.raw_code = "   "
    parent = freeze(nonexact=row.object_key)
    exact = parent + "/exact_glottocode"
    full = levels(context, parent, column)
    subset = levels(context, exact, column)
    assert full["unavailable_codes"]["   "] == "whitespace_code"
    assert "   " not in subset["levels"]
    assert (
        full["unavailable_roles"]
        == subset["unavailable_roles"]
        == {
            "event": "observed_whitespace_code",
            "group": "observed_whitespace_code",
        }
    )
    with pytest.raises(InvalidInputError, match="whitespace-only"):
        read(context, exact)


def test_empty_event_needs_an_outcome_and_group_identifiers_are_nonempty():
    with pytest.raises(ValidationError, match="Name the outcome"):
        SampleUse(label="missing", material_ids=["y"], category="")
    with pytest.raises(ValidationError, match="whitespace"):
        SampleUse(label="blank", material_ids=["y"], outcome_id="y", category=" ")
    for blank in ("", "  "):
        with pytest.raises(ValidationError):
            GroupContrast.model_validate(GROUP | {"reference": blank})
