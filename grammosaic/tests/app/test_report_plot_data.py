"""The delivery contains plotted cells and verified counts, never the membership table."""

import base64
import csv
import io
import re
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest

from grammosaic.app.code_reports import (
    _name_plot_downloads,
    _plot_table,
    collect_artifacts,
    render_chart_data,
    render_saved_artifact,
)
from grammosaic.research.code_views import SaveChart, save_chart
from tests.fixtures.saved_chart import add_csv
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients


def _download(html):
    encoded = re.search(r'href="data:text/csv;charset=utf-8;base64,([^"]+)"', html)[1]
    return list(csv.reader(io.StringIO(base64.b64decode(encoded).decode())))


@pytest.mark.parametrize(
    "saved_csv", [b"label,p,hits,n,private\nA,44.2,23,52,never\nB,50,23,46,send\n"], indirect=True
)
def test_declared_cells_survive_delivery_without_promoting_them_to_verified_counts(saved_csv):
    from grammosaic.research.code_views import read_visual_selection
    from grammosaic.research.quantity_readings import cited_quantities, quantity_text

    _, service, owner, research, run, _ = saved_csv
    command = SaveChart(
        operation_id="roles", title="Declared columns",
        chart=dict(
            kind="bar", source={"artifact_name": "data.csv"}, x="label", y="p",
            numerator_columns=["hits"], denominator_columns=["n"], measure={"unit": "percent"},
        ),
        selections=[dict(id=k, label=k, unit="share", sources=[
            dict(artifact_name="data.csv", row_indices=[i])
        ]) for i, k in enumerate(("A", "B"))],
    )
    chart = save_chart(service, owner, research, run.id, command)
    ref = SimpleNamespace(run_id=run.id, name=chart.name)
    draft = SimpleNamespace(findings=[SimpleNamespace(artifacts=[ref], visualizations=[])])
    (item,) = collect_artifacts(service, owner, research, draft)
    html = render_saved_artifact(item)
    assert "制图时标为分子的列　hits" in html and "制图时标为分母的列　n" in html
    assert _download(html) == [
        ["source_row_index", "label", "p", "hits", "n"],
        ["0", "A", "44.2", "23", "52"],
        ["1", "B", "50", "23", "46"],
    ]
    selected = read_visual_selection(service, owner, research, run.id, chart.name, ["A"])
    receipt = {"tool": "code.artifact", "data": {"value": {
        "run_id": run.id, "name": chart.name, "visual_selection": selected.model_dump(mode="json"),
    }}}
    (q,) = cited_quantities("rate", receipt, "/data/value/visual_selection/items/0")
    assert q.values == {"point": "44.2"}
    assert q.semantics["numerator_columns"] == {"hits": "23"}
    assert q.semantics["denominator_columns"] == {"n": "52"}
    assert "制图时标为分子的列 hits 为 23" in quantity_text(q)
    assert "46" not in quantity_text(q)


@pytest.mark.parametrize(
    "saved_csv", [b"label,percent,yes,n,private\nA,25,secret,hidden,x\n"], indirect=True
)
def test_verified_member_counts_are_independent_of_source_names_and_not_weights(saved_csv):
    _, service, owner, research, run, _ = saved_csv
    add_csv(service, run, "members.csv", b"id\nprivate-1\nprivate-2\nprivate-3\nprivate-4\n")

    def plot(name, positive, weighting=None):
        command = SaveChart(
            operation_id=name, title=name,
            chart=dict(
                kind="bar", source={"artifact_name": "data.csv"}, x="label", y="percent",
                measure={"unit": "percent", "weighting": weighting},
            ),
            selections=[dict(id="A", label="A (99/100)", unit="share", sources=[
                dict(artifact_name="data.csv", row_indices=[0]),
                dict(artifact_name="members.csv", row_indices=positive, sample_members=True,
                     member_unit="language", member_role="numerator"),
                dict(artifact_name="members.csv", row_indices=[0, 1, 2, 3], sample_members=True,
                     member_unit="language", member_role="denominator"),
            ])],
        )
        return save_chart(service, owner, research, run.id, command).name

    artifacts = [
        SimpleNamespace(run_id=run.id, name=name)
        for name in [plot("verified", [2]), plot("weighted", [2], "group weights"),
                     plot("inconsistent", [1, 2])]
    ]
    draft = SimpleNamespace(findings=[SimpleNamespace(artifacts=artifacts, visualizations=[])])
    valid, weighted, mismatch = collect_artifacts(service, owner, research, draft)
    data = valid["chart_data"]
    assert valid["chart_data_columns"] == ["label", "percent"]
    html = render_chart_data(data, "plot")
    assert "分子和分母" in html
    assert not any(s in html for s in ("private", "secret", "hidden", "members.csv"))
    assert _download(html) == [
        ["source_row_index", "label", "percent", "verified_numerator", "verified_denominator"],
        ["0", "A", "25", "1", "4"],
    ]
    assert weighted["chart_data_key"] == mismatch["chart_data_key"] != valid["chart_data_key"]
    assert weighted["chart_data"]["columns"] == ["label", "percent"]
    assert weighted["chart_data"]["rows"] == [["A", "25"]]


@pytest.mark.parametrize(
    "saved_csv", [b"key,answer,side\nA,0,b\nB,0,a\nA,75,a\nB,100,b\n"], indirect=True
)
def test_grouped_proportions_preserve_member_weight_column_without_measure(saved_csv):
    from tests.fixtures.saved_chart import weighted_chart

    ctx, command = weighted_chart(saved_csv)
    command.chart.group = "side"
    command.chart.contributions.focal = None
    command.selections = []
    ref = SimpleNamespace(run_id=ctx[-1], name=save_chart(*ctx, command).name)
    draft = SimpleNamespace(findings=[SimpleNamespace(artifacts=[ref], visualizations=[])])
    (item,) = collect_artifacts(*ctx[:3], draft)
    html = render_saved_artifact(item)
    assert "按成员表的「wt」列加权" in html and "权重和" in html
    assert "verified_numerator" not in _download(html)[0]


@pytest.mark.parametrize("saved_csv", [b"label,p,,n\nA,50,1,2\n"], indirect=True)
@pytest.mark.parametrize("role", ["numerator_columns", "denominator_columns"])
def test_declared_columns_cannot_export_an_unnamed_cell(saved_csv, role):
    from grammosaic.errors import InvalidInputError

    _, service, owner, research, run, _ = saved_csv
    command = SaveChart(
        operation_id=role, title="Unnamed source",
        chart=dict(kind="bar", source={"artifact_name": "data.csv"}, x="label", y="p",
                   **{role: [""]}),
    )
    with pytest.raises(InvalidInputError, match="nonblank original CSV headers"):
        save_chart(service, owner, research, run.id, command)


def test_subset_counts_follow_source_indices_and_never_overwrite_plotted_columns():
    source = SimpleNamespace(name="语言" * 90 + ".csv", sha256="same")
    columns = ["verified_numerator", "source_row_index"]
    rates = SimpleNamespace(cells=[
        SimpleNamespace(count=23, total=46), SimpleNamespace(count=0, total=5),
    ])
    view = SimpleNamespace(
        columns=columns, rows=[["A", "0"]], row_indices=[1], group_rates=rates,
    )
    key, table = _plot_table(view, "run", source, columns)
    assert _plot_table(view, "run", source, columns[::-1])[0] == key
    assert table["columns"] == [*columns, "_verified_numerator", "_verified_denominator"]
    assert table["rows"] == [["A", "0", "0", "5"]]
    rates.cells[1].total = 8
    other_key, other = _plot_table(view, "run", source, columns)
    assert other_key != key
    _name_plot_downloads([table, other])
    names = {t["download_name"] for t in (table, other)}
    assert len(names) == 2 and all(len(n.encode()) <= 255 and n.endswith(".csv") for n in names)
    table["name"] = "x.csv"
    _name_plot_downloads([table], reserved=["PLOTTED-X.CSV", "plotted-1-x.csv"])
    assert table["download_name"] == "plotted-2-x.csv"


@pytest.mark.parametrize(
    "saved_csv", [b"label,percent,n,different_n\nA,77.8,9,8\n"], indirect=True
)
def test_rounded_percentages_keep_linked_rows_separate_from_rate_arithmetic(saved_csv):
    _, service, owner, research, run, _ = saved_csv
    add_csv(service, run, "members.csv", b"id\n" + b"".join(
        f"private-{n}\n".encode() for n in range(15)
    ))

    def plot(name, weighting, denominator, numerator):
        sources = [
            dict(artifact_name="data.csv", row_indices=[0]),
            dict(artifact_name="members.csv", sample_members=True, member_unit="language",
                 member_role="denominator", row_indices=list(range(9))),
            dict(artifact_name="members.csv", sample_members=True, member_unit="language",
                 member_role="excluded", row_indices=list(range(9, 15))),
        ]
        if numerator:
            sources.append(dict(
                artifact_name="members.csv", sample_members=True, member_unit="language",
                member_role="numerator", row_indices=list(range(numerator)),
            ))
        command = SaveChart(
            operation_id=name, title=name,
            chart=dict(
                kind="bar", source={"artifact_name": "data.csv"}, x="label", y="percent",
                denominator_columns=[denominator],
                measure={"unit": "percent", "weighting": weighting, "decimals": 1},
            ),
            selections=[dict(id="A", label="A", unit="share", sources=sources)],
        )
        return SimpleNamespace(
            run_id=run.id, name=save_chart(service, owner, research, run.id, command).name,
        )

    plots = [
        plot("equal", "Each language contributes equally", "n", 7),
        plot("weighted", "Equal family weights", "n", 5),
        plot("incomplete", None, "n", None),
        plot("different", None, "different_n", 7),
    ]
    draft = SimpleNamespace(findings=[SimpleNamespace(artifacts=plots, visualizations=[])])
    equal, weighted, incomplete, different = collect_artifacts(service, owner, research, draft)
    assert equal["chart_data_key"] != weighted["chart_data_key"]
    for item, n in ((equal, "7"), (weighted, "5")):
        data = item["chart_data"]
        assert data["member_columns"] == ["linked_numerator_rows", "linked_denominator_rows"]
        assert "count_columns" not in data
        assert data["rows"] == [["A", "77.8", "9", n, "9"]]
        html = render_chart_data(data, "plot")
        assert "关联的原表行数" in html and "verified_numerator" not in html
        assert "members.csv" not in html and "private-" not in html
    for item in (incomplete, different):
        assert "member_columns" not in item["chart_data"]
        assert "count_columns" not in item["chart_data"]


@pytest.mark.parametrize("saved_csv", [b"label,item,p,n\nB,s,35,2\nB,t,100,2\n"], indirect=True)
def test_other_bars_covering_the_group_cannot_supply_missing_links(saved_csv):
    _, service, owner, research, run, _ = saved_csv
    add_csv(service, run, "members.csv", b"id\nprivate-1\nprivate-2\n")

    def members(role):
        return dict(
            artifact_name="members.csv", row_indices=[0, 1], sample_members=True,
            member_unit="language", member_role=role,
        )

    marks = [
        dict(id="s", label="s", unit="share", sources=[
            dict(artifact_name="data.csv", row_indices=[0]), members("denominator"),
        ]),
        dict(id="t", label="t", unit="share", sources=[
            dict(artifact_name="data.csv", row_indices=[1]), members("denominator"),
            members("numerator"),
        ]),
    ]
    for name, weighting in (("unweighted", None), ("weighted", "Equal family weights")):
        command = SaveChart(
            operation_id=name, title=name,
            chart=dict(
                kind="bar", source={"artifact_name": "data.csv"}, x="label", group="item",
                y="p", denominator_columns=["n"],
                measure={"unit": "percent", "weighting": weighting},
            ),
            selections=marks,
        )
        plot = save_chart(service, owner, research, run.id, command)
        item = SimpleNamespace(run_id=run.id, name=plot.name)
        draft = SimpleNamespace(findings=[SimpleNamespace(artifacts=[item], visualizations=[])])
        saved, = collect_artifacts(service, owner, research, draft)
        assert _download(render_saved_artifact(saved)) == [
            ["source_row_index", "label", "p", "item", "n"],
            ["0", "B", "35", "s", "2"],
            ["1", "B", "100", "t", "2"],
        ]


@pytest.mark.parametrize(
    "saved_csv", [b"Source_Row_Index,p,lo,hi,n,avg<1>,private\nA,22,15,34,91,66,secret\n"],
    indirect=True,
)
def test_interval_download_keeps_both_population_counts_only_where_displayed(saved_csv):
    _, service, owner, research, run, _ = saved_csv

    def plot(kind, **fields):
        command = SaveChart(
            operation_id=kind, title=kind,
            chart=dict(
                kind=kind, source={"artifact_name": "data.csv"}, x="Source_Row_Index", y="p",
                measure=dict(
                    unit="percent", fit_count_column="n", average_count_column="avg<1>",
                    count_unit="languages",
                ),
                **fields,
            ),
        )
        name = save_chart(service, owner, research, run.id, command).name
        return SimpleNamespace(run_id=run.id, name=name)

    plots = [plot("point_interval", lower="lo", upper="hi"), plot("bar")]
    draft = SimpleNamespace(findings=[SimpleNamespace(artifacts=plots, visualizations=[])])
    interval, bar = collect_artifacts(service, owner, research, draft)
    svg = ElementTree.fromstring(base64.b64decode(interval["content_base64"]))
    assert "用 91 languages拟合，在 66 languages上取平均" in " ".join(svg.itertext())
    html = render_saved_artifact(interval)
    assert "拟合样本数所在列　n" in html and "取平均的样本数所在列　avg&lt;1&gt;" in html
    assert _download(html) == [
        ["_source_row_index", "Source_Row_Index", "p", "lo", "hi", "n", "avg<1>"],
        ["0", "A", "22", "15", "34", "91", "66"],
    ]
    assert _download(render_saved_artifact(bar)) == [
        ["_source_row_index", "Source_Row_Index", "p"],
        ["0", "A", "22"],
    ]


def test_interval_figures_share_a_download_only_for_the_same_projected_table():
    rendered = set()
    tables = {
        key: dict(
            name="summary.csv", run_id=key, row_indices=[0],
            columns=["label", "estimate", "n", "average_n"], rows=[[key, "0.4", n, "37"]],
        ) for key, n in (("first", "89"), ("second", "63"))
    }

    def figure(key):
        chart = dict(kind="point_interval", measure=dict(
            fit_count_column="n", average_count_column="average_n",
        ))
        return render_saved_artifact(
            dict(
                name=key, media_type="image/png", content_base64="", chart_data_key=key,
                view_manifest=dict(chart=chart),
            ),
            chart_tables=tables, rendered_chart_tables=rendered,
        )

    first, second, repeated = map(figure, ("first", "second", "second"))
    assert _download(first)[1][-2:] == ["89", "37"]
    assert 'id="report-chart-data-second"' in second
    assert _download(second)[1][-2:] == ["63", "37"]
    assert 'href="#report-chart-data-second"' in repeated and "data:text/csv" not in repeated
    assert rendered == set(tables)


@pytest.mark.parametrize(
    "saved_csv,verified",
    [
        (b"label,value,n,hits\nA,1.00000000001,4,4\n", False),
        (b"label,value,n,hits\nA,-1e-11,1000000000000,1\n", False),
        (b"label,value,n,hits\nA,1e-16,1000000000000,1\n", False),
        (b"label,value,n,hits\nA,1,1000000000000,999999999999\n", False),
        (b"label,value,n,hits\nA,0.999999999999,1000000000000,999999999999\n", True),
        (b"label,value,n,hits\nA,1e-12,1000000000000,1\n", True),
        (b"label,value,n,hits\nA,0.3333333333333,3,1\n", True),
    ],
    indirect=["saved_csv"],
)
def test_exact_counts_are_not_published_for_out_of_range_or_clipped_rates(saved_csv, verified):
    _, service, owner, research, run, _ = saved_csv
    row = dict(run_id=run.id, artifact_name="data.csv", row_index=0)
    group = dict(
        label="A", numerator=[dict(row, column="hits")], denominator=[dict(row, column="n")]
    )
    request = SaveChart(
        operation_id="proportion", title="Proportion",
        chart=dict(
            kind="bar", source={"artifact_name": "data.csv"}, x="label", y="value",
            denominator_columns=["n"], measure={"unit": "fraction"},
        ),
        key_comparisons=[dict(kind="proportion", scope="all", focal=group, outcome="presence")],
    )
    name = save_chart(service, owner, research, run.id, request).name
    item = SimpleNamespace(run_id=run.id, name=name)
    draft = SimpleNamespace(findings=[SimpleNamespace(artifacts=[item], visualizations=[])])
    table = collect_artifacts(service, owner, research, draft)[0]["chart_data"]
    assert ("count_columns" in table) == verified
