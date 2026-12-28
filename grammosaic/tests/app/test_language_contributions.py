"""Language-weighted contrasts bind to the exact saved members, not to the plot label."""

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research.code_views import (
    read_view,
    read_visual_selection,
    save_chart,
)
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.saved_chart import weighted_chart
from tests.fixtures.workspace import clients as clients


@pytest.mark.parametrize("saved_csv", [b"key,answer\nA,75\nB,-100\nC,1\n"], indirect=True)
def test_contribution_sources_and_explicit_or_generated_marks(saved_csv):
    ctx, command = weighted_chart(saved_csv)
    original = command.model_dump()
    art = save_chart(*ctx, command)
    assert command.model_dump() == original
    assert save_chart(*ctx, command) == art
    data = read_view(*ctx, art.name)
    assert len(data.contribution_readings) == 2
    assert data.group_rates is None
    first, second = data.contribution_readings
    assert (first.distinct, second.distinct) == (2, 2)
    assert [(s.group, s.positive, s.rate) for s in first.groups] == [("a", 1, 0.75), ("b", 0, 0)]
    for mark, rows in (("a", [[0, 2], [1]]), ("row:1", [[4], [3]]), ("row:2", [])):
        selection = read_visual_selection(*ctx, art.name, [mark])
        assert [
            s.selection.row_indices for s in selection.items[0].sources if s.sample_members
        ] == rows
    assert "contribution_readings" not in data.original_manifest()


@pytest.mark.parametrize(
    "saved_csv",
    [b"key,answer,side\nA,0,b\nB,0,a\nA,75,a\nB,100,b\n"],
    indirect=True,
)
def test_grouped_shares_bind_each_bar_to_its_own_member_rows(saved_csv):
    ctx, command = weighted_chart(saved_csv)
    command.chart.group = "side"
    command.chart.contributions.focal = None
    command.selections = []
    art = save_chart(*ctx, command)
    view = read_view(*ctx, art.name)
    assert view.group_rates is None  # Numbers of languages are not weighted rates.
    assert [
        (r.plot_row, r.groups[0].group, r.groups[0].rate) for r in view.contribution_readings
    ] == [
        (0, "b", 0),
        (1, "a", 0),
        (2, "a", 0.75),
        (3, "b", 1),
    ]
    for i, expected in enumerate(([1], [4], [0, 2], [3])):
        selection = read_visual_selection(*ctx, art.name, [f"row:{i}"])
        sources = {
            s.member_role: s.selection.row_indices
            for s in selection.items[0].sources
            if s.sample_members
        }
        assert sources["denominator"] == expected
        assert sources.get("numerator", []) == ([], [], [2], [3])[i]
        assert set(sources) <= {"numerator", "denominator"}


@pytest.mark.parametrize(
    "saved_csv",
    [b"key,answer,side\nA,50,a\nA,0,b\nB,0,a\nB,100,b\n"],
    indirect=True,
)
def test_grouped_unweighted_shares_use_each_eligible_denominator(saved_csv):
    ctx, command = weighted_chart(saved_csv)
    command.chart.group = "side"
    command.chart.contributions.focal = command.chart.contributions.weight = None
    command.selections = []
    art = save_chart(*ctx, command)
    rates = read_view(*ctx, art.name).group_rates
    assert not rates.partition
    assert [(c.count, c.total) for c in rates.cells] == [(1, 2), (0, 1), (0, 1), (1, 1)]


@pytest.mark.parametrize(
    "saved_csv, group, reason",
    [
        (b"key,answer,side\nA,0,b\n", None, "focal"),
        (b"key,answer,side\nA,0,other\n", "side", "group code"),
        (b"key,answer,side\nA,0,b\nA,0,b\n", "side", "one plotted row"),
        (b"key,answer,side\nA,75,b\n", "side", "Member records"),
        (b"key,answer,side\nA,1e-14,b\n", "side", "Member records"),
        (b"key,answer,side\nB,99.999999999999999,b\n", "side", "Member records"),
        (b"key,answer,side\nC,0,b\n", "side", "No positive weight"),
    ],
    indirect=["saved_csv"],
)
def test_grouped_shares_do_not_infer_sides_or_borrow_another_group(saved_csv, group, reason):
    ctx, command = weighted_chart(saved_csv)
    command.chart.group = group
    command.chart.contributions.focal = None
    command.selections = []
    with pytest.raises(InvalidInputError, match=reason):
        save_chart(*ctx, command)


@pytest.mark.parametrize(
    ("saved_csv", "weight"),
    [(b"key,answer\nA,50\nB,0\n", None), (b"key,answer\nA,75\nB,0\n", "wt")],
    indirect=["saved_csv"],
)
def test_only_equal_weight_shares_display_member_counts(saved_csv, weight):
    ctx, command = weighted_chart(saved_csv)
    spec = command.chart.contributions
    spec.groups, spec.focal, spec.weight = {"a": "one"}, None, weight
    art = save_chart(*ctx, command)
    view = read_view(*ctx, art.name)
    if weight:
        assert view.group_rates is None
    else:
        assert not view.group_rates.partition
        assert [(c.count, c.total) for c in view.group_rates.cells] == [(1, 2), (0, 1)]


@pytest.mark.parametrize("saved_csv", [b"key,answer,hits,n\nA,50,0,7\nB,0,0,1\n"], indirect=True)
def test_inconsistent_count_labels_do_not_verify_a_selection_through_contributions(saved_csv):
    from grammosaic.research.chart_reading import plotted_support

    ctx, command = weighted_chart(saved_csv)
    spec = command.chart.contributions
    spec.groups, spec.focal, spec.weight = {"a": "one"}, None, None
    command.chart.numerator_columns = ["hits"]
    command.chart.denominator_columns = ["n"]
    view = read_view(*ctx, save_chart(*ctx, command).name)
    assert view.group_rates is None and plotted_support(view, 0) == {}
    assert plotted_support(view, 1)["numerator"] == 0
    assert plotted_support(view, 1)["denominator"] == 1


@pytest.mark.parametrize("saved_csv", [b"key,answer\nA,75\nB,-100\n"], indirect=True)
@pytest.mark.parametrize(
    ("extra", "edit", "reason"),
    [
        (b"A,2,other,a,y,3\n", {}, "one record"),
        (b"", {"focal": "b"}, "direction"),
        (b"", {"weight": None}, "scope"),
        (b"", {"weight": "unknown"}, "columns"),
        (b"A,3,unknown,a,y,-1\n", {}, "weight"),
        (b"A,3,unknown,a,y,nan\n", {}, "weight"),
    ],
)
def test_unjustified_contributions_never_published(saved_csv, extra, edit, reason):
    ctx, command = weighted_chart(saved_csv, extra)
    command.chart.contributions = command.chart.contributions.model_copy(update=edit)
    with pytest.raises(InvalidInputError, match=reason):
        save_chart(*ctx, command)
