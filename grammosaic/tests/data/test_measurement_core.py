"""Synthetic checks for source content, research adoption and execution history."""

import sqlite3

import pytest

from grammosaic.data.measurements.models import (
    Adoption,
    Derivation,
    Interpretation,
    MeasurementDefinition,
    SourceBinding,
    SourceIdentity,
    ValueDomain,
)
from grammosaic.data.measurements.store import MeasurementStore


def source_definition(identity="synthetic-height"):
    return MeasurementDefinition(
        id=identity,
        name="Reported height",
        definition="Height as reported in the fixed source release.",
        object_kind="society",
        observation_unit="society-period",
        value_domain=ValueDomain(datatype="number", unit="cm"),
        bindings=[
            SourceBinding(
                source=SourceIdentity(source="synthetic", version="release-1"),
                table="observations",
                selector={"measure": "height"},
                object_fields=["society_id"],
                object_table="societies",
                object_key_fields=["id"],
                value_path=["reported_height"],
                condition_paths={"period": ["period"]},
            )
        ],
    )


@pytest.fixture
def store():
    connection = sqlite3.connect(":memory:")
    value = MeasurementStore(connection)
    value.create_tables()
    yield value
    connection.close()


def test_corrected_parsing_preserves_original_definition_content(store):
    original = source_definition()
    first = store.save_definition(original)
    original.bindings[0].value_path = ["corrected_height"]
    revised = store.save_definition(original)

    assert revised.id == first.id
    assert revised.digest != first.digest
    assert store.definition(first).bindings[0].value_path == ["reported_height"]
    assert store.definition(revised).bindings[0].value_path == ["corrected_height"]
    detached = store.definition(first)
    detached.value_domain.unit = "m"
    assert store.definition(first).value_domain.unit == "cm"
    assert store.save_definition(store.definition(first)) == first


def test_shared_revision_and_local_expertise_do_not_rewrite_adoption(store):
    measurement = store.save_definition(source_definition())
    shared = Interpretation(
        id="height-meaning",
        measurement=measurement,
        author="catalogue reviewer",
        statement="Reported height is in centimetres.",
        basis="source documentation",
    )
    initial = store.save_interpretation(shared)
    for research in ("study-a", "study-b"):
        store.adopt(
            Adoption(
                research_id=research,
                material_id="height",
                measurement=measurement,
                interpretations=[initial],
            )
        )
    shared.statement = "Reported height uses the documented period convention."
    revised = store.save_interpretation(shared)
    local = store.save_interpretation(
        Interpretation(
            id="height-meaning",
            measurement=measurement,
            research_id="study-a",
            author="invited expert",
            statement="Use only the recent period here.",
            basis="expert assessment for this question",
        )
    )

    assert store.latest_interpretation("height-meaning") == shared
    assert store.latest_interpretation("height-meaning", research_id="study-a").statement == (
        "Use only the recent period here."
    )
    assert initial != revised != local
    assert store.interpretation(initial).statement == "Reported height is in centimetres."
    assert store.adoption("study-a", "height").interpretations == [initial]
    assert store.adoption("study-b", "height").interpretations == [initial]
    store.adopt(
        Adoption(
            research_id="study-a",
            material_id="height",
            measurement=measurement,
            interpretations=[revised, local],
        )
    )
    assert store.adoption("study-a", "height").interpretations == [revised, local]
    assert store.adoption("study-b", "height").interpretations == [initial]


def test_changed_current_adoption_preserves_actual_execution_input(store):
    measurement = store.save_definition(source_definition())
    original = Adoption(
        research_id="study-a",
        material_id="height",
        measurement=measurement,
        scope={"period": "all"},
        representation={"scale": "continuous"},
    )
    store.adopt(original)
    frozen = store.freeze_input("study-a", "run-1", ["height"], parameters={"seed": 7})
    assert store.freeze_input("study-a", "run-1", ["height"], parameters={"seed": 7}) == frozen
    original.scope = {"period": "recent"}
    original.representation = {"scale": "ordinal"}
    store.adopt(original)
    assert store.adoption("study-a", "height") == original
    assert store.execution_input("study-a", "run-1") == frozen
    assert frozen.materials[0].scope == {"period": "all"}
    assert frozen.materials[0].representation == {"scale": "continuous"}
    with pytest.raises(ValueError, match="fixed"):
        store.freeze_input("study-a", "run-1", ["height"], parameters={"seed": 7})
    assert store.freeze_input("study-a", "run-2", ["height"]).materials == [original]
    with pytest.raises(KeyError):
        store.execution_input("study-b", "run-1")


def test_unrelated_content_and_other_research_interpretations_are_rejected(store):
    measurement = store.save_definition(source_definition())
    other = store.save_definition(source_definition("other-measure"))
    mismatch = store.save_interpretation(
        Interpretation(
            id="other-meaning",
            measurement=other,
            author="reviewer",
            statement="A different measurement.",
            basis="source documentation",
        )
    )
    local = store.save_interpretation(
        Interpretation(
            id="local-meaning",
            measurement=measurement,
            research_id="study-a",
            author="expert",
            statement="Local interpretation.",
            basis="expert judgement",
        )
    )
    for reference, message in ((mismatch, "different measurement"), (local, "another research")):
        with pytest.raises(ValueError, match=message):
            store.adopt(
                Adoption(
                    research_id="study-b",
                    material_id="height",
                    measurement=measurement,
                    interpretations=[reference],
                )
            )
    with pytest.raises(KeyError):
        store.adoption("study-b", "height")


def test_derived_identity_is_independent_of_source_prefix_and_research_owned(store):
    source = store.save_definition(source_definition())
    derived = MeasurementDefinition(
        id="expert-centred-height",
        name="Centred height",
        research_id="study-a",
        object_kind="society",
        observation_unit="society-period",
        value_domain=ValueDomain(datatype="number", unit="cm"),
        derivation=Derivation(
            inputs=[source],
            execution_ref="code-run-1",
            operation="subtract",
            parameters={"constant": 150},
        ),
    )
    reference = store.save_definition(derived)
    assert reference.id == "expert-centred-height"
    assert store.definition(reference).derivation.inputs == [source]
    store.adopt(Adoption(research_id="study-a", material_id="centred", measurement=reference))
    with pytest.raises(ValueError, match="another research"):
        store.adopt(Adoption(research_id="study-b", material_id="centred", measurement=reference))


def test_caller_controls_commit_rollback_and_reopen(tmp_path):
    path = tmp_path / "synthetic.sqlite"
    connection = sqlite3.connect(path)
    store = MeasurementStore(connection)
    store.create_tables()
    connection.commit()
    measurement = store.save_definition(source_definition())
    store.adopt(Adoption(research_id="study-a", material_id="height", measurement=measurement))
    frozen = store.freeze_input("study-a", "run-1", ["height"])
    connection.commit()
    connection.close()

    connection = sqlite3.connect(path)
    store = MeasurementStore(connection)
    assert store.definition(measurement) == source_definition()
    assert store.execution_input("study-a", "run-1") == frozen
    changed = store.adoption("study-a", "height")
    changed.scope = {"period": "recent"}
    store.adopt(changed)
    transient = store.save_definition(source_definition("rolled-back-measure"))
    store.freeze_input("study-a", "rolled-back-run", ["height"])
    connection.rollback()
    assert store.adoption("study-a", "height").scope == {}
    with pytest.raises(KeyError):
        store.definition(transient)
    with pytest.raises(KeyError):
        store.execution_input("study-a", "rolled-back-run")
    assert store.execution_input("study-a", "run-1") == frozen
    connection.close()


def test_latest_interpretation_does_not_hide_modified_saved_content(store):
    import json

    measurement = store.save_definition(source_definition())
    reference = store.save_interpretation(
        Interpretation(
            id="meaning",
            measurement=measurement,
            author="curator",
            statement="Documented meaning",
            basis="source definition",
        )
    )
    tampered = store.interpretation(reference).model_dump(mode="json")
    tampered["statement"] = "Changed without a new content reference"
    store.db.execute(
        "UPDATE measurement_interpretations SET payload=? WHERE id=? AND digest=?",
        (json.dumps(tampered), reference.id, reference.digest),
    )
    with pytest.raises(ValueError, match="disagrees"):
        store.latest_interpretation("meaning")
    with pytest.raises(ValueError, match="disagrees"):
        store.interpretation(reference)


def test_derived_input_interpretations_require_exact_saved_input_and_scope(store):
    from grammosaic.data.measurements.derived import derived_definition

    original = source_definition()
    original_ref = store.save_definition(original)
    reading = Interpretation(
        id="local-input-reading",
        measurement=original_ref,
        research_id="study-a",
        author="expert",
        statement="Actual input reading",
        basis="Synthetic evidence",
    )
    reading_ref = store.save_interpretation(reading)
    output = derived_definition(
        identifier="derived:independent",
        name="Converted height",
        description="Fixed conversion",
        anchor=original,
        domain=ValueDomain(declared_scale="continuous", unit="m"),
        inputs=[original],
        input_interpretations={original.id: [reading]},
        execution_ref="run-a",
        operation="affine",
        parameters={"multiplier": 0.01},
        research_id="study-a",
    )
    saved = store.save_definition(output)
    assert store.definition(saved).derivation.input_interpretations == {original.id: [reading_ref]}
    output.research_id = "study-b"
    with pytest.raises(ValueError, match="another research"):
        store.save_definition(output)
    output.research_id = "study-a"
    other = source_definition("different-input")
    other_ref = store.save_definition(other)
    output.derivation.inputs = [other_ref]
    with pytest.raises(ValueError, match="actual input"):
        store.save_definition(output)
    revised = original.model_copy(deep=True)
    revised.value_domain.unit = "another-unit"
    output.derivation.inputs = [store.save_definition(revised)]
    with pytest.raises(ValueError, match="different measurement content"):
        store.save_definition(output)
