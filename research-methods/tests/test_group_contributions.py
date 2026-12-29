"""Group definitions can change an equal-group mean on the same original entries."""

import pytest

from research_methods import WeightedContingency
from research_methods.contributions import allocate_contributions


def test_reclassification_keeps_original_entries_ties_and_zero_events():
    rows = [
        dict(unit_key=k, original=g, alternative=h, value=v)
        for k, g, h, v in [
            ("a", "A", "X", 1),
            ("b", "A", "Y", 0),
            ("c", "B", "Y", 0),
            ("d", "C", None, 1),
        ]
    ]
    positions = [i for i, r in enumerate(rows) if r["alternative"] is not None]
    for field, mean, majorities in [("original", 1 / 4, 0), ("alternative", 1 / 2, 1)]:
        allocated = allocate_contributions(rows, unit=field, positions=positions)
        assert allocated["rows"] == [0, 1, 2] and allocated["excluded_rows"] == [3]
        members = allocated["members"]
        assert [r["unit_key"] for r in members] == ["a", "b", "c"]
        table = WeightedContingency((r[field], r["value"], r["weight"]) for r in members)
        assert table.column_totals[1] / table.total == mean
        rates = [table.cell(g, 1)["row_proportion"] for g in table.row_totals]
        assert sum(r > 0.5 for r in rates) == majorities
        assert rates.count(0) == 1
        empty = "B" if field == "original" else "Y"
        assert not table.indices(row=empty, column=1)
        assert table.indices(row=empty) == ((2,) if field == "original" else (1, 2))
        assert table.cell("unobserved", 1)["row_proportion"] is None
    with pytest.raises(ValueError):
        allocate_contributions(rows, unit="alternative")
