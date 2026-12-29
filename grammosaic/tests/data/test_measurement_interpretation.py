"""Shared semantics keep scientific meaning separate from physical source storage."""

import sqlite3

import pytest

from grammosaic.data.measurements.models import (
    Category,
    CategoryInterpretation,
    MeasurementDefinition,
    Observation,
    SourceBinding,
    SourceIdentity,
    SourceLocation,
    ValueDomain,
)
from grammosaic.data.measurements.semantics import default_interpretation, interpret_observation
from grammosaic.data.measurements.store import MeasurementStore, content_reference


def definition(labels, **domain):
    return MeasurementDefinition(
        id="example",
        name="Example",
        definition="Original measured property",
        object_kind="language",
        observation_unit="language",
        value_domain=ValueDomain(
            categories=[Category(code=str(i), label=label) for i, label in enumerate(labels)],
            **domain,
        ),
        bindings=[
            SourceBinding(
                source=SourceIdentity(source="synthetic", version="1"),
                table="values",
                object_fields=["language"],
                object_table="languages",
                object_key_fields=["id"],
                value_path=["value"],
            )
        ],
    )


def observation(measurement, code, *, value=None, physical="present"):
    return Observation(
        measurement=content_reference(measurement),
        location=SourceLocation(
            source=SourceIdentity(source="synthetic", version="1"), table="values", ordinal=1
        ),
        source_id="row-1",
        object_table="languages",
        object_key={"id": "x"},
        code=code,
        value=value,
        physical_state=physical,
    )


@pytest.mark.parametrize(
    "label,semantic",
    [
        ("Missing /p/", "substantive"),
        ("Agriculture, type unknown", "substantive"),
        ("Child task, no data on sex", "substantive"),
        ("One coder says don't know or not applicable", "substantive"),
        ("Ages 10–15", "substantive"),
        ("0–10% agriculture", "substantive"),
        ("Don't know", "unknown"),
        ("Missing data", "source_missing"),
        ("Insufficient information to code", "unknown"),
        ("Some information, but insufficient to code", "unknown"),
        ("Not applicable", "not_applicable"),
        ("Not coded", "source_missing"),
        ("Insufficient information, or not coded", "mixed"),
        ("Absent or not recorded", "mixed"),
        ("No change / Not applicable", "mixed"),
        ("No marking or missing data", "mixed"),
        ("99", "uninterpreted"),
    ],
)
def test_source_category_meanings(label, semantic):
    item = definition([label])
    result = interpret_observation(item, observation(item, "0", value="original"))
    assert result.semantic == semantic
    assert result.observation.code == "0"
    assert result.observation.value == "original"


def test_numeric_categories_need_declared_meaning_and_null_keeps_reason():
    item = definition(["10"], declared_scale="ratio", unit="years", missing_markers=["missing"])
    assert interpret_observation(item, observation(item, "0")).semantic == "substantive"
    absent = interpret_observation(
        item, observation(item, "other", value="missing", physical="null")
    )
    assert absent.semantic == "source_missing"
    assert absent.observation.physical_state == "null"
    assert (
        interpret_observation(item, observation(item, None, physical="null")).semantic
        == "uninterpreted"
    )


def test_explicit_partial_information_and_exact_definition():
    item = definition(["Agriculture: type unknown"])
    authored = default_interpretation(item).model_copy(
        update={
            "category_rules": [
                CategoryInterpretation(
                    code="0",
                    semantic="mixed",
                    support="project_interpreted",
                    basis="Codebook states presence without type",
                    known_information="Agriculture is present",
                    unresolved_information="Agriculture type",
                )
            ]
        }
    )
    result = interpret_observation(item, observation(item, "0"), interpretations=[authored])
    assert result.semantic == "mixed"
    assert result.known_information == "Agriculture is present"
    changed = item.model_copy(update={"definition": "Different measured property"})
    with pytest.raises(ValueError, match="different measurement"):
        interpret_observation(changed, observation(changed, "0"), interpretations=[authored])


def test_available_interpretations_select_only_the_latest_per_identity_in_one_query():
    store = MeasurementStore(sqlite3.connect(":memory:"))
    store.create_tables()
    item = definition(["99"])
    reference = content_reference(item)
    assert store.interpretations_for(reference) == []
    with pytest.raises(KeyError):
        store.definition(reference)
    store.save_definition(item)
    first = default_interpretation(item)
    second = first.model_copy(update={"id": "other-reading"})
    old = store.save_interpretation(first)
    store.save_interpretation(second)
    revised = first.model_copy(update={"statement": "Revised source interpretation"})
    store.save_interpretation(revised)
    store.save_interpretation(first.model_copy(update={"research_id": "another-study"}))

    statements = []
    store.db.set_trace_callback(statements.append)
    assert store.interpretations_for(reference) == [revised, second]
    store.db.set_trace_callback(None)
    assert len([s for s in statements if "measurement_interpretations" in s]) == 1
    assert store.interpretation(old) == first

    store.db.execute(
        "UPDATE measurement_interpretations SET research_id=NULL WHERE research_id='another-study'"
    )
    with pytest.raises(ValueError, match="scope"):
        store.interpretations_for(reference)


def test_store_scopes_revisions_and_adoptions_remain_exact():
    store = MeasurementStore(sqlite3.connect(":memory:"))
    store.create_tables()
    item = definition(["99"])
    reference = store.save_definition(item)
    shared = default_interpretation(item)
    old = store.save_interpretation(shared)
    local = shared.model_copy(
        update={
            "research_id": "r1",
            "category_rules": [
                CategoryInterpretation(
                    code="0",
                    semantic="substantive",
                    support="project_interpreted",
                    basis="Expert source verification",
                )
            ],
        }
    )
    local_ref = store.save_interpretation(local)
    assert store.interpretations_for(reference) == [shared]
    assert store.interpretations_for(reference, research_id="r1") == [local]
    assert store.interpretations_for(reference, research_id="r2") == []
    assert store.interpretation(old).category_rules[0].semantic == "uninterpreted"
    assert store.interpretation(local_ref).category_rules[0].semantic == "substantive"
    invalid = local.model_copy(
        update={
            "category_rules": [
                CategoryInterpretation(
                    code="undeclared",
                    semantic="unknown",
                    support="source_declared",
                    basis="Invalid code",
                )
            ]
        }
    )
    with pytest.raises(ValueError, match="not declared"):
        store.save_interpretation(invalid)


@pytest.mark.parametrize(
    "label,description,semantic",
    [
        ("Present", "Unknown", "mixed"),
        ("Absent or not recorded", None, "mixed"),
        ("Some information but insufficient to code", None, "unknown"),
        ("N/A", None, "uninterpreted"),
        ("NA", None, "uninterpreted"),
        ("NA", "Missing data", "source_missing"),
        ("NA", "Not applicable", "not_applicable"),
        ("?", None, "uninterpreted"),
        ("None missing", None, "substantive"),
        ("Good", "Coder quality; missing observations were checked", "substantive"),
    ],
)
def test_whole_category_meanings_and_conflicts(label, description, semantic):
    item = definition([label])
    item.value_domain.categories[0].description = description
    assert interpret_observation(item, observation(item, "0")).semantic == semantic


def test_duplicate_code_conflict_and_value_marker_scope():
    item = definition(["Present"], missing_markers=["0"])
    # The marker applies to the source value, never to its independent Code_ID.
    assert (
        interpret_observation(item, observation(item, "0", value="present")).semantic
        == "substantive"
    )
    item.value_domain.categories.extend(
        [
            Category(code="0", label="Unknown"),
            Category(code="0", label="Unknown"),
        ]
    )
    result = interpret_observation(item, observation(item, "0", value="present"))
    assert result.semantic == "mixed"
    assert result.support == "conflicting"


def test_finite_numeric_value_uses_declared_numeric_datatype():
    item = definition([], datatype="number")
    assert (
        interpret_observation(item, observation(item, None, value=12.3)).semantic == "substantive"
    )
    assert (
        interpret_observation(item, observation(item, None, value="nonsense")).semantic
        == "uninterpreted"
    )


def test_compiled_reading_builds_rules_once_and_checks_each_observation(monkeypatch):
    from grammosaic.data.measurements import semantics

    item = definition(["Present", "Unknown"])
    original = semantics.default_interpretation
    calls = []

    def counted(definition):
        calls.append(definition.id)
        return original(definition)

    monkeypatch.setattr(semantics, "default_interpretation", counted)
    read = semantics.compile_interpretation(item)
    for _ in range(20):
        assert read(observation(item, "0")).semantic == "substantive"
    assert calls == [item.id]
    changed = item.model_copy(update={"definition": "Changed measurement meaning"})
    with pytest.raises(ValueError, match="different measurement"):
        read(observation(changed, "0"))


def test_ordinal_scale_and_generic_definition_do_not_explain_bare_code():
    item = definition(["99"], declared_scale="ordinal")
    assert interpret_observation(item, observation(item, "0")).semantic == "uninterpreted"
    authored = default_interpretation(item).model_copy(
        update={
            "category_rules": [
                CategoryInterpretation(
                    code="0",
                    semantic="substantive",
                    support="project_interpreted",
                    basis="Explicit source codebook verifies code 99 as the upper age band",
                    known_information="Age at least 60 years",
                )
            ],
        }
    )
    result = interpret_observation(item, observation(item, "0"), interpretations=[authored])
    assert result.semantic == "substantive"
    assert result.known_information == "Age at least 60 years"


def test_explicit_continuous_measurement_with_only_missing_codebook_uses_raw_quantity():
    from grammosaic.data.exploration.measurement_reading import observation_value
    from grammosaic.data.measurements.semantics import numeric_measurement

    item = definition(["Unknown"], declared_scale="continuous", datatype="decimal", unit="cm")
    assert numeric_measurement(item)
    actual = observation(item, None, value=12.5)
    meaning = interpret_observation(item, actual)
    assert meaning.semantic == "substantive"
    assert observation_value(item, meaning) == 12.5
    missing = interpret_observation(item, observation(item, "0", value=999))
    assert missing.semantic == "unknown"
    assert observation_value(item, missing) is None
    # An unexplained numeric category is not scientific evidence for a quantity.
    bare = definition(["99"], declared_scale="continuous", datatype="decimal")
    assert not numeric_measurement(bare)
    assert interpret_observation(bare, observation(bare, "0", value=99)).semantic == "uninterpreted"
