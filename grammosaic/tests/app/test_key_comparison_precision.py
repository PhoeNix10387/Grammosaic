"""Member totals, stored summary text and displayed percentages have separate roles."""

from decimal import Decimal
from fractions import Fraction

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research.code_views import read_view, save_chart
from grammosaic.research.comparison_members import checked_units, read_members
from grammosaic.research.key_comparisons import (
    KeyComparison,
    ResolvedKeyComparison,
    resolve_key_comparisons,
)
from grammosaic.research.objects import CodeTableSelection
from tests.fixtures.saved_chart import command
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients

COLUMNS = ["id", "group", "event", "weight"]
FIELDS = {name: i for i, name in enumerate(COLUMNS)}
# Decimal sums of the original contributions. 12361/84 is their rational counterpart.
A, B, C, D = map(
    Decimal,
    (
        "147.15476190476190458",
        "348.79761904761904702",
        "87.84523809523809496",
        "164.20238095238095190",
    ),
)
ROWS = [
    ["p", "a", "yes", str(A)],
    ["q", "a", "no", str(B - A)],
    ["r", "b", "yes", str(C)],
    ["s", "b", "no", str(D - C)],
]


def contrast(*, weighted=True):
    def group(label, index):
        address = dict(run_id="run", artifact_name="totals.csv", row_index=index)
        return dict(
            label=label,
            numerator=[dict(**address, column="positive")],
            denominator=[dict(**address, column="total")],
        )

    return KeyComparison(
        kind="group_contrast",
        scope="Both groups",
        outcome="Observed",
        weighting="Saved contribution per pair" if weighted else None,
        member_source=dict(
            run_id="run",
            artifact_name="pairs.csv",
            target="Event within each group",
            unit="Pair",
            keys=["id"],
            event=dict(column="event", value="yes"),
            focal=dict(column="group", value="a"),
            reference=dict(column="group", value="b"),
            weight_column="weight" if weighted else None,
        ),
        focal=group("A", 0),
        reference=group("B", 1),
    )


def resolve(summary, *, rows=ROWS, spec=None):
    reads = []

    def table(run, name, indices):
        assert run == "run"
        reads.append(name)
        if name == "pairs.csv":
            assert indices is None
            return CodeTableSelection(
                columns=COLUMNS, row_indices=list(range(len(rows))), rows=rows
            )
        assert name == "totals.csv"
        return CodeTableSelection(
            columns=["positive", "total"], row_indices=indices, rows=[summary[i] for i in indices]
        )

    item = spec or contrast()
    result, repeated = resolve_key_comparisons([item, item], table)
    assert result == repeated
    assert sorted(reads) == (["pairs.csv", "totals.csv"] if item.member_source else ["totals.csv"])
    return ResolvedKeyComparison.model_validate_json(result.model_dump_json())


@pytest.mark.parametrize("places", [(8, 8, 8, 8), (12, 12, 12, 12), (2, 11, 3, 6)])
def test_display_precision_does_not_change_member_estimates_or_addresses(places):
    cells = [f"{v:.{n}f}" for v, n in zip((A, B, C, D), places, strict=True)]
    result = resolve([cells[:2], cells[2:]])
    assert round(Fraction(12361, 84), 8) == Fraction("147.15476190")
    assert (result.focal.numerator_weight, result.focal.denominator_weight) == (A, B)
    assert (result.reference.numerator_weight, result.reference.denominator_weight) == (C, D)
    assert result.focal.rate == float(Fraction(A) / Fraction(B))
    assert result.difference == float(Fraction(A) / Fraction(B) - Fraction(C) / Fraction(D))
    assert "-11.3 个百分点" in result.caption
    (cell,) = result.focal.numerator
    assert cell.value == cells[0]
    assert cell.identity() == ("run", "totals.csv", 0, "positive")
    assert result.member_source.artifact_name == "pairs.csv"
    units = checked_units(result, FIELDS, dict(enumerate(ROWS)))
    assert units[("p",)].index == 0 and units[("p",)].weight == str(A)
    changed = [*ROWS[:3], [*ROWS[3][:3], str(D - C + Decimal("0.001"))]]
    with pytest.raises(InvalidInputError, match="reference denominator"):
        checked_units(result, FIELDS, dict(enumerate(changed)))


def test_summary_only_uses_its_saved_values_without_inventing_members():
    spec = contrast()
    spec.member_source = None
    result = resolve([["147.15", "348.80"], ["87.85", "164.20"]], spec=spec)
    assert result.focal.numerator_weight == Decimal("147.15")
    assert result.reference.denominator_weight == Decimal("164.20")
    assert result.member_source is None


@pytest.mark.parametrize(
    ("index", "value", "role"),
    [
        (0, "147", "focal numerator"),
        (1, "348.79761904", "focal denominator"),
        (2, "87.844", "reference numerator"),
        (3, "164.203380952381", "reference denominator"),
    ],
)
def test_stored_precision_cannot_hide_a_real_discrepancy(index, value, role):
    cells = [str(x) for x in (A, B, C, D)]
    cells[index] = value
    with pytest.raises(InvalidInputError, match=role):
        resolve([cells[:2], cells[2:]])


def test_rounded_partial_sums_have_no_per_cell_member_allocation():
    spec = contrast()
    cells = spec.focal.numerator
    cells.append(cells[0].model_copy(update={"row_index": 2}))
    summary = [["100", str(B)], [str(C), str(D)], ["47.15476190", ""]]
    with pytest.raises(InvalidInputError, match="focal numerator"):
        resolve(summary, spec=spec)
    summary[2][0] = str(A - 100)
    assert resolve(summary, spec=spec).focal.numerator_weight == A


@pytest.mark.parametrize("weighted", [True, False])
def test_zero_event_in_both_groups_is_distinct_from_unknown_or_zero_denominator(weighted):
    rows = [["x", "a", "no", "0.345"], ["y", "b", "no", "0.9"]]
    spec = contrast(weighted=weighted)
    summary = [["0", "0.35"], ["0.00", "0.90"]] if weighted else [["0", "1"], ["0", "1"]]
    item = resolve(summary, rows=rows, spec=spec)
    assert item.focal.rate == item.reference.rate == item.difference == 0
    assert "+0.0 个百分点" in item.caption
    with pytest.raises(InvalidInputError, match="reference denominator"):
        resolve(summary, rows=rows[:1], spec=spec)
    with pytest.raises(InvalidInputError, match="denominator > 0"):
        resolve([summary[0], ["0", "0"]], rows=rows[:1], spec=spec)
    with pytest.raises(InvalidInputError, match="focal numerator"):
        resolve([["0.001" if weighted else "1", summary[0][1]], summary[1]], rows=rows, spec=spec)
    if weighted:
        with pytest.raises(InvalidInputError, match="focal numerator"):
            resolve(summary, rows=[*rows, ["z", "a", "yes", "0.001"]], spec=spec)


def test_member_operands_are_computable_without_a_summary_and_sum_without_rounding():
    rows = [["x", "a", "yes", "1"], ["y", "a", "no", "1e-35"], ["z", "b", "no", "1"]]
    units, totals = read_members(
        contrast().member_source, "group_contrast", FIELDS, dict(enumerate(rows)), weighted=True
    )
    assert set(units) == {("x",), ("y",), ("z",)}
    assert totals == {
        "focal": {"numerator": Decimal(1), "denominator": Decimal("1." + "0" * 34 + "1")},
        "reference": {"numerator": Decimal(0), "denominator": Decimal(1)},
    }


@pytest.mark.parametrize(
    "saved_csv",
    [
        b"category,value,group,event,weight,n,total\n"
        b"B,2,g1,yes,0.375151,0.38,1.00\nA,3,g2,no,0.624849,,\n"
    ],
    indirect=True,
)
def test_reopen_chart_rebuilds_from_bound_rows(saved_csv):
    _, service, owner, research, run, _ = saved_csv
    source = dict(run_id=run.id, artifact_name="data.csv")
    spec = KeyComparison(
        kind="proportion",
        scope="Both rows",
        outcome="Observed",
        weighting="Unit weight",
        member_source=dict(
            **source,
            target="All records",
            unit="Category",
            keys=["category"],
            event=dict(column="event", value="yes"),
            weight_column="weight",
        ),
        focal=dict(
            label="All",
            numerator=[dict(**source, row_index=0, column="n")],
            denominator=[dict(**source, row_index=0, column="total")],
        ),
    )
    saved = save_chart(service, owner, research, run.id, command(key_comparisons=[spec]))
    reopened = read_view(service, owner, research, run.id, saved.name)
    (item,) = reopened.resolved_key_comparisons
    assert item.member_source == spec.member_source
    assert item.focal.numerator[0].value == "0.38"
    assert item.focal.numerator_weight == Decimal("0.375151")
    assert item.focal.rate == 0.375151
