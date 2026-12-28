from xml.etree import ElementTree as ET

import pytest

from grammosaic.research.chart_reading import interval_guide
from grammosaic.research.code_figures import render_view_svg
from grammosaic.research.code_views import ResolvedCodeView


def test_many_categories_keep_all_original_points_and_a_shared_scale_in_the_report():
    labels = [f"分类组{i:02}" for i in range(31)]
    # Deliberately store rows in the opposite order from the declared axis.
    view = ResolvedCodeView(
        title="逐语言观察",
        chart=dict(
            kind="scatter", x_scale="category", category_order=labels,
            source={"artifact_name": "observations.csv"}, x="family", y="estimate",
            point_key="id", x_jitter=0.2, lower="lo", upper="hi",
        ),
        columns=["family", "estimate", "id", "lo", "hi"],
        rows=[[name, "2", f"case-{i}", "1", "3"] for i, name in enumerate(reversed(labels))],
        row_indices=list(range(40, 71)), x_offsets=[0.1] * len(labels),
    )
    root = ET.fromstring(render_view_svg(view))
    panels = root.findall('.//{*}g[@data-role="category-panel"]')
    assert len(panels) > 1
    ticks = root.findall('.//{*}text[@data-role="x-tick"]')
    assert ["".join(t.itertext()) for t in ticks] == labels
    assert len({t.get("y") for t in ticks}) == len(panels)
    assert len({tuple(n.get("y") for n in p.findall('.//{*}text')) for p in panels}) == 1
    marks = root.findall('.//{*}g[@data-source-row]')
    assert len(marks) == len(labels)
    margins = []
    for i, (tick, mark) in enumerate(zip(reversed(ticks), marks, strict=True)):
        assert mark.get("data-object-key") == f"case-{i}"
        assert mark.get("data-source-row") == str(i + 40)
        point = mark.find("{*}circle")
        assert float(point.get("cx")) > float(tick.get("x"))
        margins.append(float(tick.get("y")) - float(point.get("cy")))
        assert 0 < float(point.get("cy")) < float(root.get("viewBox").split()[-1])
        path = mark.find("{*}path").get("d").split(" ")[1].split("M")[0]
        lo, hi = map(float, path.split("V"))
        assert hi < float(point.get("cy")) < lo
    assert max(margins) - min(margins) < 0.01


def test_posterior_rows_require_one_source_and_do_not_change_a_prediction_interval(
    tmp_path, monkeypatch
):
    from pydantic import ValidationError

    from grammosaic.errors import InvalidInputError
    from grammosaic.research import code
    from grammosaic.research.chart_reading import ChartMeasure, PosteriorSeries
    from grammosaic.research.code_views import _check_draw_sources

    record = PosteriorSeries(row_index=0, artifact_name="samples.csv", value_column="difference")
    with pytest.raises(ValidationError):
        PosteriorSeries(**record.model_dump(exclude_none=True), focal_column="one")
    with pytest.raises(ValidationError):
        ChartMeasure(unit="difference", interval="standard_error", level=0.95)
    chart = estimates("difference").chart
    chart.measure.posterior_draws = [record]
    source = tmp_path / "samples.csv"
    source.write_text("draw,difference\n93,0\n")
    monkeypatch.setattr(code, "calculation_input", lambda *args: (source.read_bytes(), None))
    run = type("Run", (), {"id": "fit"})
    _check_draw_sources(None, None, None, run, chart, [[1]], False)
    chart.measure.posterior_draws.append(record)
    with pytest.raises(InvalidInputError, match="one posterior"):
        _check_draw_sources(None, None, None, run, chart, [[1]], False)
    chart.measure.posterior_draws = [record.model_copy(update={"draw_column": "gone"})]
    with pytest.raises(InvalidInputError, match="gone"):
        _check_draw_sources(None, None, None, run, chart, [[1]], False)


def estimates(unit):
    return ResolvedCodeView(
        title="The title is not a scale or a denominator",
        columns=["case", "p", "min", "max", "n", "avg"],
        rows=[
            ["A", "2.453", "2.333", "2.72", "91", "91"],
            ["B", "2.548", "2.215", "2.69", "91", "66"],
        ],
        row_indices=[8, 10],
        chart=dict(
            kind="point_interval",
            source={"artifact_name": "calculation.csv"},
            x="case",
            y="p",
            lower="min",
            upper="max",
            measure=dict(
                unit=unit,
                focal="G",
                reference="H",
                fit_count_column="n",
                average_count_column="avg",
                count_unit="种语言",
                estimate="中位数",
                decimals=1,
                interval="credible",
                level=0.95,
            ),
        ),
    )


@pytest.mark.parametrize(
    ("label", "ending"),
    [
        ("比例（全样本，％）", "比例（全样本，％）"),
        ("比例 (paired, %)", "比例 (paired, %)"),
        ("估计值（覆盖率，95%）", "估计值（覆盖率，95%）（%）"),
    ],
)
def test_value_axis_distinguishes_a_percentage_unit_from_a_level(label, ending):
    from grammosaic.research.chart_reading import value_axis

    chart = estimates("percent").chart
    chart.y_label = label
    assert value_axis(chart).endswith(ending)


@pytest.mark.parametrize(
    ("unit", "equal", "operation"),
    [("difference", 0, "−"), ("ratio", 1, "÷"), ("percentage_points", 0, "−")],
)
def test_interval_has_a_declared_reference_and_both_populations(unit, equal, operation):
    view = estimates(unit)
    reading = interval_guide(view.chart, view.columns, view.rows)
    assert reading.equality == equal
    assert reading.rows[0].estimate == reading.rows[1].estimate == "2.5"
    assert view.rows[0][1] == "2.453" and view.rows[1][1] == "2.548"
    assert "91" in reading.rows[1].population and "66" in reading.rows[1].population
    assert reading.interval == "95% 可信区间"
    view.interval_guide = reading
    assert "interval_guide" not in view.original_manifest()
    svg = ET.fromstring(render_view_svg(view))
    label = "zero-reference" if not equal else "equality-reference"
    assert svg.find(f'.//{{*}}path[@data-role="{label}"]') is not None
    visible = " ".join(svg.itertext())
    assert f"G {operation} H" in visible
    assert reading.interval in visible and reading.rows[1].population in visible
    assert reading.rows[0].endpoints in visible and reading.rows[1].endpoints in visible
    assert "2.453" in visible and "2.548" in visible


def test_rounding_does_not_create_an_exact_tie_or_invent_confidence():
    view = estimates("ratio")
    view.rows[1][1:4] = ["1.0001", "0.99", "1.001"]
    view.chart.measure.level = None
    view.chart.measure.interval = "range"
    reading = interval_guide(view.chart, view.columns, view.rows)
    assert reading.rows[1].estimate == "1.0001"
    assert reading.interval == "方案范围"
    assert "95%" not in " ".join(ET.fromstring(render_view_svg(view)).itertext())


def test_bar_legend_and_both_panels_share_distinct_series_colors():
    groups = ["原有记录", "只用政治层级", "政治层级加三项资料"]
    view = ResolvedCodeView(
        title="地区内分层与整区留出",
        columns=["test", "method", "difference"],
        rows=[[d, g, "42"] for d in ["within", "outside"] for g in groups],
        row_indices=list(range(6)),
        chart=dict(
            kind="bar",
            source={"artifact_name": "table.csv"},
            x="test",
            y="difference",
            group="method",
        ),
    )
    root = ET.fromstring(render_view_svg(view))
    for color in ("#263b79", "#a25f90", "#c3a019"):
        assert len(root.findall(f".//*[@fill='{color}']")) == 3
