"""Category membership preserves JSON identity and immutable adoption history."""

import hashlib
import json
import sqlite3

import pytest

from grammosaic.data.measurements.models import Adoption, Category
from grammosaic.data.measurements.selection import selected_code, validate_included_codes
from grammosaic.data.measurements.store import MeasurementStore, adoption_reference
from tests.fixtures.measurements import definition


def test_membership_distinguishes_boolean_number_string_and_empty_selection():
    assert selected_code(False, None)
    assert not selected_code("a", [])
    assert selected_code(True, [True])
    assert not selected_code(1, [True])
    assert not selected_code("1", [1])
    assert selected_code({"x": 1, "y": False}, [{"y": False, "x": 1}])


def test_validation_uses_adopted_domain():
    measurement = definition()
    validate_included_codes(measurement, None)
    validate_included_codes(measurement, [])
    validate_included_codes(measurement, ["b", "a"])
    for codes in (["a", "a"], [True], ["unknown"]):
        with pytest.raises(ValueError):
            validate_included_codes(measurement, codes)
    measurement.value_domain.categories = [Category(code=True), Category(code=1)]
    validate_included_codes(measurement, [True, 1])


def test_legacy_hash_selection_revision_and_frozen_input():
    with sqlite3.connect(":memory:") as connection:
        store = MeasurementStore(connection)
        store.create_tables()
        original = Adoption(
            research_id="study",
            material_id="material",
            measurement=store.save_definition(definition()),
        )
        legacy = original.model_dump(mode="json", exclude={"included_codes"})
        expected = hashlib.sha256(
            json.dumps(legacy, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        reference = store.adopt(original)
        assert reference.digest == expected
        frozen = store.freeze_input("study", "execution", ["material"])
        legacy_execution = frozen.model_dump(mode="json")
        assert "included_codes" not in legacy_execution["materials"][0]
        assert store.freeze_input("study", "execution", ["material"]) == frozen
        selected = original.model_copy(update={"included_codes": []})
        assert store.adopt(selected) != reference
        assert store.adoption_content("study", reference).included_codes is None
        assert store.execution_input("study", "execution") == frozen
        assert store.adoption("study", "material").included_codes == []
        assert adoption_reference(selected) != reference
        with pytest.raises(ValueError, match="adopted measurement"):
            store.adopt(original.model_copy(update={"included_codes": ["invalid"]}))
