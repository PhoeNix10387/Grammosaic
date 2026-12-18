"""Category membership preserves JSON identity and immutable adoption history."""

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


def test_empty_selection_and_unrestricted_adoptions_have_different_identities():
    with sqlite3.connect(":memory:") as connection:
        store = MeasurementStore(connection)
        store.create_tables()
        original = Adoption(
            research_id="study",
            material_id="material",
            measurement=store.save_definition(definition()),
        )
        reference = store.adopt(original)
        assert reference == adoption_reference(original)
        selected = original.model_copy(update={"included_codes": []})
        selection = store.adopt(selected)
        assert selection != reference
        assert store.adoption_content("study", reference).included_codes is None
        assert store.adoption_content("study", selection).included_codes == []
        assert adoption_reference(selected) != reference
        with pytest.raises(ValueError, match="adopted measurement"):
            store.adopt(original.model_copy(update={"included_codes": ["invalid"]}))
