"""Exact adoption references survive changes to the current research material."""

import sqlite3

import pytest

from grammosaic.data.measurements.models import Adoption
from grammosaic.data.measurements.store import MeasurementStore, adoption_reference
from tests.fixtures.measurements import definition


@pytest.fixture
def store():
    with sqlite3.connect(":memory:") as connection:
        value = MeasurementStore(connection)
        value.create_tables()
        yield value


def adopted(store):
    return Adoption(
        research_id="study-a",
        material_id="material-a",
        measurement=store.save_definition(definition()),
        scope={"period": "original"},
        reason="Initial expert choice",
    )


def test_exact_adoption_survives_current_revision(store):
    original = adopted(store)
    first = store.adopt(original)
    assert first == adoption_reference(original)
    assert first.id == original.material_id
    revised = original.model_copy(deep=True)
    revised.scope = {"period": "recent"}
    revised.reason = "Corrected scope"
    second = store.adopt(revised)

    assert first != second
    assert store.adoption("study-a", "material-a") == revised
    assert store.adoption_content("study-a", first) == original
    assert store.adoption_content("study-a", second) == revised
    detached = store.adoption_content("study-a", first)
    detached.scope["period"] = "edited"
    assert store.adoption_content("study-a", first) == original
    assert store.adopt(revised) == second


def test_exact_adoption_cannot_cross_research(store):
    original = adopted(store)
    first = store.adopt(original)
    other = original.model_copy(update={"research_id": "study-b"})
    second = store.adopt(other)

    assert first != second
    with pytest.raises(KeyError, match="this research"):
        store.adoption_content("study-b", first)
    assert store.adoption_content("study-b", second) == other


def test_revising_current_preserves_frozen_execution(store):
    original = adopted(store)
    first = store.adopt(original)
    frozen = store.freeze_input("study-a", "execution-a", ["material-a"])
    store.adopt(original.model_copy(update={"scope": {"period": "recent"}}))

    assert store.execution_input("study-a", "execution-a") == frozen
    assert frozen.materials == [store.adoption_content("study-a", first)]
    with pytest.raises(ValueError, match="input is fixed"):
        store.freeze_input("study-a", "execution-a", ["material-a"])


def test_replacing_legacy_current_preserves_its_content(store):
    original = adopted(store)
    store.db.execute(
        "INSERT INTO measurement_adoptions VALUES (?, ?, ?)",
        (original.research_id, original.material_id, original.model_dump_json()),
    )
    store.adopt(original.model_copy(update={"reason": "Revised choice"}))

    assert store.adoption_content("study-a", adoption_reference(original)) == original


def test_exact_adoption_checks_stored_content(store):
    original = adopted(store)
    reference = store.adopt(original)
    changed = original.model_copy(update={"reason": "Untracked change"})
    store.db.execute(
        "UPDATE measurement_adoption_contents SET payload=?",
        (changed.model_dump_json(),),
    )
    with pytest.raises(ValueError, match="disagrees"):
        store.adoption_content("study-a", reference)
