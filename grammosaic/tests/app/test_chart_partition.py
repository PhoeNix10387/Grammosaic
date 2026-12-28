"""Show a stack only if it is supported by the original, disjoint member sets."""

from xml.etree import ElementTree

import pytest

from grammosaic.research.chart_reading import ChartMeasure, group_rates, linked_group_sizes
from grammosaic.research.code_figures import render_view_svg
from grammosaic.research.code_views import (
    EmptyMemberLink,
    ResolvedCodeView,
    ViewObject,
    read_view,
    save_chart,
)
from tests.fixtures.saved_chart import command
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients


def example():
    view = ResolvedCodeView(
        title="Repeated local codes <A & B>",
        columns=["dataset", "item", "z", "N"],
        rows=[
            ["A", "t", "25", "4"],
            ["B", "s", "0", "1"],
            ["A", "s", "75", "4"],
            ["B", "t", "100", "1"],
        ],
        row_indices=[0, 1, 2, 3],
        chart=dict(
            source=dict(artifact_name="q.csv"),
            kind="bar",
            denominator_columns=["N"],
            category_order=["B", "A"],
            group_order=["s", "t"],
            group="item",
            x="dataset",
            y="z",
            y_label="重命名",
            measure=dict(unit="percent"),
        ),
    )
    view.selections = [
        ViewObject(
            id=str(n),
            label="value",
            unit="share",
            sources=[
                dict(artifact_name="q.csv", row_indices=[n]),
                *(
                    dict(
                        artifact_name="s.csv",
                        row_indices=indices,
                        sample_members=True,
                        member_role=role,
                        member_unit="社会",
                    )
                    for role, indices in (("denominator", d), ("numerator", p))
                    if indices
                ),
            ],
        )
        for n, (d, p) in enumerate(
            [([0, 1, 2, 3], [2]), ([4], []), ([0, 1, 2, 3], [0, 1, 3]), ([4], [4])]
        )
    ]
    return view


def resolve(v):
    return group_rates(v.chart, v.columns, v.rows, v.selections)


@pytest.mark.parametrize(
    "saved_csv",
    [b"category,value,group,hits,base,other,twin\nB,0,g1,0,2,2,0\nA,75,g2,3,4,4,3\n"],
    indirect=True,
)
def test_saved_cell_counts_follow_original_rows_without_inventing_members(saved_csv):
    _, service, owner, research, run, _ = saved_csv

    def side(index, label):
        row = dict(run_id=run.id, artifact_name="data.csv", row_index=index)
        return dict(
            label=label,
            numerator=[dict(row, column="hits")],
            denominator=[dict(row, column="base")],
        )

    comparison = dict(
        kind="group_contrast",
        outcome="presence",
        scope="all",
        reference=side(0, "B"),
        focal=side(1, "A"),
    )
    request = command(key_comparisons=[comparison])
    request.chart.group = None
    request.chart.group_order = []
    request.chart.group_labels = {}
    request.chart.measure = ChartMeasure(unit="percent")
    request.chart.denominator_columns = ["base"]
    context = service, owner, research, run.id
    figure = save_chart(*context, request)
    view = read_view(*context, figure.name)
    assert [(c.count, c.total) for c in view.group_rates.cells] == [(0, 2), (3, 4)]
    assert not view.group_rates.partition
    assert all(not source.member_role for m in view.selections for source in m.sources)
    svg = ElementTree.fromstring(render_view_svg(view))
    assert ["".join(g.itertext()) for g in svg.iter() if g.get("data-role") == "group-count"] == [
        "3/4",
        "0/2",
    ]

    def read(comparisons):
        return group_rates(
            view.chart, view.columns, view.rows, view.selections, comparisons=comparisons
        )

    saved = view.resolved_key_comparisons
    assert read([]) is None
    assert read([saved[0].model_copy(update={"weighting": "equal regions"})]) is None
    view.chart.denominator_columns = ["other"]
    assert read(saved) is None
    view.chart.denominator_columns = ["base"]
    view.chart.numerator_columns = ["twin"]
    assert read(saved) is None
    view.chart.numerator_columns = ["hits", "twin"]
    assert read(saved) is None
    view.chart.numerator_columns = ["hits"]
    assert read(saved) == view.group_rates
    view.rows[1][1] = "75.01"
    assert read(saved) is None
    view.rows[1][1] = "75"
    view.chart.source.run_id = "same-file-in-another-run"
    assert read(saved) is None


def test_linked_counts_cannot_verify_a_different_declared_numerator():
    view = example()
    view.columns.append("hits")
    for row, count in zip(view.rows, ("1", "0", "3", "1"), strict=True):
        row.append(count)
    view.chart.numerator_columns = ["hits"]
    assert resolve(view)
    view.rows[0][-1] = "2"
    assert resolve(view) is None
    assert linked_group_sizes(view) is None


def test_explicit_members_on_ungrouped_bars_do_not_require_a_legend():
    view = example()
    view.chart.group = None
    view.chart.show_legend = False
    view.rows = [view.rows[0]]
    view.selections = [view.selections[0]]
    rates = resolve(view)
    assert not rates.partition
    assert [(cell.count, cell.total) for cell in rates.cells] == [(1, 4)]


def test_inclusive_zero_reordered_groups_fraction_and_svg_agree():
    v = example()
    v.group_rates = resolve(v)
    assert v.group_rates.partition
    assert [cell.count for cell in v.group_rates.cells] == [1, 0, 3, 1]
    assert v.group_rates.unit == "社会" and v.group_rates.scale == 100
    doc = ElementTree.fromstring(render_view_svg(v))
    segments = [g for g in doc.iter() if g.get("data-role") == "segment"]
    assert [g.get("data-source-row") for g in segments] == ["1", "3", "2", "0"]
    assert ["".join(list(g)[0].itertext()).split("，")[-1] for g in segments] == [
        "0/1",
        "1/1",
        "3/4",
        "1/4",
    ]
    assert [float(list(g)[1].get("width")) for g in segments] == [0, 574, 430.5, 143.5]
    assert "group_rates" not in v.original_manifest()
    for row in v.rows:
        row[2] = str(float(row[2]) / 100)
    assert resolve(v) is None
    v.chart.measure = ChartMeasure(unit="fraction")
    assert resolve(v).scale == 1


def test_weighted_bars_need_an_explicit_empty_set_from_the_same_population():
    view = example()
    view.chart.measure.weighting = "Equal regions"
    for mark in view.selections:
        for source in mark.sources:
            if source.member_role:
                source.run_id = "members"
    assert resolve(view) is None
    assert linked_group_sizes(view) is None
    empty = EmptyMemberLink(
        run_id="members", artifact_name="s.csv", source_rows_column="matches",
        member_role="numerator", member_unit="社会",
    )
    view.empty_members = {"1": [empty.model_copy(update={"member_unit": "语言"})]}
    assert linked_group_sizes(view) is None
    view.empty_members = {"1": [empty]}
    sizes = linked_group_sizes(view)
    assert (sizes[1].count, sizes[1].total) == (0, 1)
    assert resolve(view) is None


@pytest.mark.parametrize("stored", ["1e-11", "1e-500"])
def test_a_nonzero_rate_cannot_confirm_a_missing_numerator_as_zero(stored):
    view = example()
    view.rows[1][2] = stored
    assert resolve(view) is None
    assert linked_group_sizes(view) is None


def test_reordered_percentages_can_be_read_without_stacking_distinct_denominators():
    v = example()
    # The two bars of A describe different populations. Both fractions are
    # observable, including when their percentages happen to add to 100.
    v.rows[0][3] = "8"
    v.selections[0].sources[1].row_indices = list(range(8))
    v.selections[0].sources[2].row_indices = [2, 7]
    v.selections[1].sources.append(v.selections[3].sources[2].model_copy())
    v.rows[1][2] = "100"
    rates = v.group_rates = resolve(v)
    assert not rates.partition
    assert [(cell.count, cell.total) for cell in rates.cells] == [(2, 8), (1, 1), (3, 4), (1, 1)]
    svg = ElementTree.fromstring(render_view_svg(v))
    assert not [g for g in svg.iter() if g.get("data-role") == "segment"]
    assert ["".join(g.itertext()) for g in svg.iter() if g.get("data-role") == "group-count"] == [
        "1/1",
        "1/1",
        "3/4",
        "2/8",
    ]
    v.chart.measure.weighting = "equal families"
    assert resolve(v) is None
    v.chart.measure.weighting = None
    v.rows[0][2] = "25.01"
    assert resolve(v) is None


@pytest.mark.parametrize(
    "issue",
    [
        "overlap",
        "missing",
        "mismatched_population",
        "missing_group",
        "false_size",
        "rounding",
        "wrong_scale",
        "same_names_different_runs",
        "different_unit",
        "unknown_denominator",
        "non_numeric_size",
        "source_gap",
    ],
)
def test_no_invented_partition(issue):
    v = example()
    a = v.selections[0]
    if issue == "overlap":
        a.sources[2].row_indices = [0]
    elif issue == "missing":
        v.selections[2].sources[2].row_indices = [1, 3]
        v.rows[2][2] = "50"
    elif issue == "mismatched_population":
        a.sources[1].row_indices = [2, 3, 6, 8]
    elif issue == "missing_group":
        v.rows[1][1] = "t"
    elif issue == "false_size":
        v.rows[1][3] = "2"
    elif issue == "rounding":
        v.rows[0][2] = "25.001"
    elif issue == "wrong_scale":
        v.chart.measure = ChartMeasure(unit="count")
    elif issue == "same_names_different_runs":
        a.sources[2].run_id = "other"
    elif issue == "different_unit":
        a.sources[2].member_unit = "语言"
    elif issue == "unknown_denominator":
        a.sources.pop(1)
    elif issue == "non_numeric_size":
        v.rows[2][3] = "四个"
    elif issue == "source_gap":
        a.sources[0].row_indices = [3]
    assert resolve(v) is None
    assert 'data-role="segment"' not in render_view_svg(v)
