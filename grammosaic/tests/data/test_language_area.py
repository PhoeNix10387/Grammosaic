"""Full catalog language Area is read, not resampled for a variable request."""

from types import SimpleNamespace

import pytest

from grammosaic.data.samples.language_area import read_language_areas


def test_fixed_assignment_is_independent_of_requested_subset():
    objects = {
        k: dict(
            object_role="language",
            analysis_point=dict(state="valid", latitude=0, longitude=0, point_id=k),
            area=dict(method="paper_nearest", state="assigned", area=a, analysis_point_id=k),
        )
        for k, a in [("a", "A"), ("b", "B")]
    }
    catalog = SimpleNamespace(
        check=lambda: None,
        select=lambda keys: {k: objects[k] for k in keys},
        header={"references": {"area_representatives": [{"area": "A"}, {"area": "B"}]}},
    )
    all_rows = read_language_areas(catalog, ["a", "b"])
    assert all_rows["a"]["area"] == "A" and all_rows["b"]["area"] == "B"
    assert read_language_areas(catalog, ["b"])["b"] == all_rows["b"]
    objects["b"]["area"]["analysis_point_id"] = "changed"
    with pytest.raises(ValueError, match="adopted point"):
        read_language_areas(catalog, ["b"])
