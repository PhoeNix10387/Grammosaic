"""Full catalog language Area is read, not resampled for a variable request."""

from types import SimpleNamespace

import pytest

from grammosaic.data.samples.language_area import read_language_areas


def test_fixed_assignment_is_independent_of_requested_subset():
    objects = {
        k: dict(
            source="wals",
            geography=dict(latitude=0, longitude=0, area=a),
        )
        for k, a in [("a", "A"), ("b", "B")]
    }
    catalog = SimpleNamespace(
        check=lambda: None,
        select=lambda keys: {k: objects[k] for k in keys},
        _objects=objects,
    )
    all_rows = read_language_areas(catalog, ["a", "b"])
    assert all_rows["a"]["area"] == "A" and all_rows["b"]["area"] == "B"
    assert read_language_areas(catalog, ["b"])["b"] == all_rows["b"]
    objects["b"]["geography"].update(area=None, assignment_method="no_reference_points")
    assert read_language_areas(catalog, ["b"])["b"]["state"] == "no_reference_points"
    objects["b"]["source"] = "dplace"
    with pytest.raises(ValueError, match="language object"):
        read_language_areas(catalog, ["b"])
