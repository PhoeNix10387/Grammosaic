"""Independent native views reuse saved synthetic data without any execution."""

# ruff: noqa: F811

import hashlib

import pytest

from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.code import CodeArtifact, _root, read_run
from grammosaic.research.code_figures import render_view_svg
from grammosaic.research.code_views import read_view, save_chart
from grammosaic.research.visual_style import PLOT, category_color
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.saved_chart import command
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


def test_independent_chart_immutable_revision_identity_and_http(saved_csv):
    client, service, owner, research, run, raw = saved_csv
    authored = save_chart(service, owner, research, run.id, command())
    assert authored.origin == "authored_view"
    assert save_chart(service, owner, research, run.id, command()) == authored
    view = read_view(service, owner, research, run.id, authored.name)
    assert view.rows == [["B", "2", "g1"], ["A", "3", "g2"]]
    assert view.row_indices == [0, 1]
    assert view.selections[0].sources[0].run_id == run.id
    assert "甲" in render_view_svg(view)
    assert 'data-role="legend"' not in render_view_svg(view)
    assert "甲，第二组: 3" in render_view_svg(view)  # Source labels remain in mark tooltips.
    second = command(operation_id="edit", replaces=dict(run_id=run.id, artifact_name=authored.name))
    response = client.post(
        f"/api/researches/{research}/code-runs/{run.id}/views", json=second.model_dump(mode="json")
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] != authored.name
    assert read_view(service, owner, research, run.id, authored.name) == view
    current = read_run(service, owner, research, run.id)
    assert current.code == run.code and current.created_at == run.created_at
    assert current.artifacts[0] == run.artifacts[0]
    assert (
        _root(service, run.research_id, run.id) / "work" / "outputs" / "data.csv"
    ).read_bytes() == raw
    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.research.objects import CodeReference

    frozen = freeze_reference(
        service,
        owner,
        research,
        CodeReference(run_id=run.id, artifact_name=authored.name, selection_ids=["row-0"]),
    )
    assert frozen["visual_selection"]["items"][0]["sources"][0]["selection"]["rows"] == [
        ["B", "2", "g1"]
    ]


def test_chart_revision_can_repair_an_invalid_declaration_without_touching_source(saved_csv):
    _, service, owner, research, run, raw = saved_csv
    name = "original.view.json"
    original = b'{"title":"Original","chart":{"kind":"bar"}}'
    folder = _root(service, run.research_id, run.id) / "work" / "outputs"
    (folder / name).write_bytes(original)
    artifact = CodeArtifact(
        name=name, media_type="application/json", size=len(original),
        sha256=hashlib.sha256(original).hexdigest(), url="/fixture",
        view_error="The member table has no column glottocode",
    )
    with service.database.session() as session:
        row = session.get(CodeRunRow, run.id)
        row.payload = {**row.payload, "artifacts": [*row.payload["artifacts"], artifact.model_dump(mode="json")]}
        session.commit()

    replacement = save_chart(service, owner, research, run.id, command(
        replaces={"run_id": run.id, "artifact_name": name},
    ))
    assert replacement.view.replaces.artifact_name == name
    assert read_view(service, owner, research, run.id, replacement.name).rows == [["B", "2", "g1"], ["A", "3", "g2"]]
    assert (folder / name).read_bytes() == original
    assert (folder / "data.csv").read_bytes() == raw
    with pytest.raises(InvalidInputError, match="chart"):
        save_chart(service, owner, research, run.id, command(
            operation_id="replace-a-table", replaces={"run_id": run.id, "artifact_name": "data.csv"},
        ))


def test_invalid_chart_values_and_conflicting_operation(saved_csv):
    _, service, owner, research, run, _ = saved_csv
    save_chart(service, owner, research, run.id, command())
    changed = command().model_copy(update={"title": "Different"})
    with pytest.raises(ConflictError):
        save_chart(service, owner, research, run.id, changed)
    invalid = command(operation_id="invalid")
    invalid.chart.category_order = ["unavailable"]
    with pytest.raises(InvalidInputError, match="chart.category_order.*unavailable"):
        save_chart(service, owner, research, run.id, invalid)
    invalid.chart.category_order = []
    invalid.chart.group_keys = {"unavailable": "raw-code"}
    with pytest.raises(InvalidInputError, match="chart.group_keys.*unavailable"):
        save_chart(service, owner, research, run.id, invalid)
    invalid.chart.group_keys = {}
    invalid.chart.kind = "scatter"
    with pytest.raises(InvalidInputError, match=r"row_indices \[0\].*chart.x='category'.*'B'"):
        save_chart(service, owner, research, run.id, invalid)
    invalid.chart.x = "value"
    invalid.chart.category_order = ["2", "3"]
    invalid.chart.category_labels = {}
    corrected = save_chart(service, owner, research, run.id, invalid)
    assert read_view(service, owner, research, run.id, corrected.name).chart.x == "value"


@pytest.fixture
def comparison_evidence(saved_csv):
    from grammosaic.storage.workspace import ArtifactRow, TaskRow

    _, service, _, research, run, _ = saved_csv
    with service.database.session() as session:
        session.add(TaskRow(
            id="comparison-task", research_id=research, kind="assistant",
            status="succeeded", version=1, generation=1, payload={},
        ))
        session.flush()
        session.add(ArtifactRow(
            task_id="comparison-task", ref="result:comparison",
            payload={
                "research_id": research, "tool": "code.read", "status": "ok",
                "data": {"value": {"id": run.id, "research_id": research}},
            },
        ))
        session.commit()
    return "result:comparison"


def test_chart_reuses_finding_comparison_with_original_count_sources(saved_csv, comparison_evidence):
    from grammosaic.research.records import SaveResearchRecord, save

    client, service, owner, research, run, _ = saved_csv
    source = {"run_id": run.id, "artifact_name": "data.csv"}

    def cell(row):
        return {**source, "row_index": row, "column": "value"}

    def rows(*conditions):
        return {
            **source, "where": [{"column": column, "value": value} for column, value in conditions]
        }

    row_comparison = {
        "kind": "baseline_shift",
        "scope": "Saved sample",
        "outcome": "Category B",
        "focal": {
            "label": "Group g2",
            "numerator": rows(("category", "B"), ("group", "g2")),
            "denominator": rows(("group", "g2")),
        },
        "reference": {
            "label": "All saved records",
            "numerator": rows(("category", "B")),
            "denominator": rows(),
        },
    }
    count_comparison = {
        "kind": "proportion",
        "scope": "每种语言只计一次。",
        "outcome": "属于 B 类的记录。",
        "focal": {
            "label": "All saved counts",
            "numerator": [cell(0)],
            "denominator": [cell(0), cell(1)],
        },
    }
    finding = save(service, owner, research, SaveResearchRecord(
        operation_id="save-key-comparison",
        record_type="finding",
        title="Observed conditional shift",
        summary="Category B occurs in group g1.",
        content="The baseline comes from both groups.",
        basis="program_fact",
        targets=[{"kind": "code", "id": run.id, "artifact_name": "data.csv"}],
        evidence_refs=[comparison_evidence],
        key_comparisons=[row_comparison, count_comparison],
    ))
    baseline, proportion = finding.key_comparisons
    assert baseline.difference == -0.5
    assert baseline.focal.numerator_count == 0
    assert baseline.reference.denominator_count == 2
    assert proportion.focal.rate == 0.4
    assert proportion.caption.startswith("每种语言只计一次。属于 B 类的记录。All saved counts")
    assert proportion.focal.denominator[1].row_index == 1
    root = f"/api/researches/{research}/code-runs/{run.id}"
    projected = client.get(root + "/findings").json()
    assert projected[0]["title"] == "Observed conditional shift"
    assert projected[0]["claim"]["text"] == "The baseline comes from both groups."
    assert projected[0]["key_comparisons"][0] == baseline.model_dump(mode="json")

    chart = save_chart(
        service, owner, research, run.id,
        command(comparison_refs=[{"record_id": finding.id, "comparison_index": 0}]),
    )
    view = read_view(service, owner, research, run.id, chart.name)
    assert view.resolved_key_comparisons == [baseline]
    assert baseline.caption == (
        "Saved sample，Category B。Group g2 0/1 (0.0%) "
        "− All saved records 1/2 (50.0%) = -50.0 个百分点"
    )
    assert baseline.caption in render_view_svg(view)
    assert "resolved_key_comparisons" not in view.original_manifest()
    assert view.original_manifest()["comparison_refs"][0]["record_id"] == finding.id

    row_comparison["focal"]["numerator"] = rows(("category", "B"))
    with pytest.raises(InvalidInputError, match="outside the denominator"):
        save_chart(
            service,
            owner,
            research,
            run.id,
            command(operation_id="bad-comparison", key_comparisons=[row_comparison]),
        )


@pytest.mark.parametrize(
    "saved_csv",
    [b"category,value,group,weight,total\nB,15.47,g1,7.0,45.25\nA,48.17,g2,23.0,47.75\n"],
    indirect=True,
)
def test_weighted_finding_preserves_csv_cells_in_chart_and_report(saved_csv, comparison_evidence):
    import base64
    import csv
    import re
    from io import StringIO

    from grammosaic.app.reports import generate_report
    from grammosaic.research.records import SaveResearchRecord, save
    from grammosaic.research.report_content import ReportDraft

    client, service, owner, research, run, _ = saved_csv
    source = {"artifact_name": "data.csv", "run_id": run.id}

    def group(label, row):
        cell = {**source, "row_index": row}
        return dict(
            label=label,
            numerator=[{**cell, "column": "weight"}],
            denominator=[{**cell, "column": "total"}],
        )

    comparison = dict(
        kind="group_contrast",
        outcome="Distinction",
        scope="All matches",
        focal=group("Stratified", 1),
        reference=group("Other", 0),
    )
    with pytest.raises(InvalidInputError, match="nonnegative integer count"):
        save_chart(service, owner, research, run.id, command(key_comparisons=[comparison]))
    comparison["weighting"] = "One unit per language, divided across its matched societies"
    record = save(
        service,
        owner,
        research,
        SaveResearchRecord(
            operation_id="weighted-finding",
            record_type="finding",
            title="Weighted contrast",
            evidence_refs=[comparison_evidence],
            basis="inference",
            summary="Compare politeness categories",
            content="Paired languages",
            targets=[{"kind": "code", "id": run.id, "artifact_name": "data.csv"}],
            key_comparisons=[comparison],
        ),
    )
    result = record.key_comparisons[0]
    assert result.focal.rate == pytest.approx(23 / 47.75)
    assert result.reference.rate == pytest.approx(7 / 45.25)
    assert result.difference == pytest.approx(23 / 47.75 - 7 / 45.25)
    stored = client.get(f"/api/researches/{research}/code-runs/{run.id}/findings").json()[0]
    resolved = stored["key_comparisons"][0]
    assert resolved["reference"]["denominator_weight"] == "45.25"
    assert "denominator_count" not in resolved["reference"]
    assert resolved["reference"]["denominator"] == [
        {**comparison["reference"]["denominator"][0], "value": "45.25"}
    ]
    refs = [{"record_id": record.id, "comparison_index": 0}]
    chart = save_chart(service, owner, research, run.id, command(comparison_refs=refs))
    view = read_view(service, owner, research, run.id, chart.name)
    assert view.resolved_key_comparisons == [result]
    assert "7.0/45.25" in render_view_svg(view)
    from grammosaic.research.chart_reading import ChartMeasure
    from grammosaic.research.code_views import read_visual_selection
    from grammosaic.research.quantity_readings import cited_quantities, quantity_text

    explicit = command(operation_id="weighted-rate", comparison_refs=refs)
    explicit.chart.measure = ChartMeasure(unit="percent")
    explicit.chart.numerator_columns = ["weight"]
    explicit.chart.denominator_columns = ["total"]
    rate = save_chart(service, owner, research, run.id, explicit)
    from grammosaic.research.chart_reading import plotted_support

    saved_rate = read_view(service, owner, research, run.id, rate.name)
    assert plotted_support(saved_rate, 0)["numerator_weight"] == "7.0"
    saved_rate.chart.numerator_columns = ["value"]
    assert plotted_support(saved_rate, 0) == {}
    selected = read_visual_selection(service, owner, research, run.id, rate.name, ["row-0"])
    receipt = {"tool": "code.artifact", "data": {"value": {
        "run_id": run.id, "name": rate.name, "visual_selection": selected.model_dump(mode="json"),
    }}}
    (q,) = cited_quantities("rate", receipt, "/data/value/visual_selection/items/0")
    assert q.values == {"point": "15.47", "numerator_weight": "7.0", "denominator_weight": "45.25"}
    assert q.semantics["weighting"] == comparison["weighting"] and q.semantics["rounded"]
    assert q.context["target"]["selection_ids"] == ["row-0"]
    assert q.context["original"]["sha256"] == run.artifacts[0].sha256
    assert q.context["original"]["row_indices"] == [0]
    assert "7.0/45.25" in quantity_text(q)
    assert "23.0" not in quantity_text(q)
    long_total = "21.999999999999999900"
    reading = q.model_copy(update={"values": {**q.values, "denominator_weight": long_total}})
    assert "7.0/≈22" in quantity_text(reading)
    assert reading.values["denominator_weight"] == long_total
    claim = dict(
        text="The rates vary across groups.", basis="inference", qualification="", evidence_refs=[]
    )
    report = generate_report(
        service,
        owner,
        research,
        narrative=ReportDraft(
            title="Weighted evidence",
            blocks=[{"kind": "paragraph", "claims": [{**claim, "comparison_refs": refs}]}],
        ),
    )
    assert result.caption in report.html
    url = f"/api/researches/{research}/evidence/trace"

    def trace(target):
        response = client.post(url, json=target)
        response.raise_for_status()
        return response.json()

    record_link = {"kind":"record", "id":record.id, "pointer":"/key_comparisons/0"}
    assert "查看比较依据" in report.html
    declaration = trace(record_link)
    assert declaration["original"]["comparisons"] == [result.caption]
    groups = [link for link in declaration["inputs"] if link["role"] == "bound"]
    assert [(link["target"]["row_indices"], link["target"]["column"]) for link in groups] == [
        ([1], "weight"), ([1], "total"), ([0], "weight"), ([0], "total")
    ]
    assert all(link["detail"] == comparison["weighting"] for link in groups)
    raw = trace(groups[-1]["target"])
    assert raw["original"]["table"]["rows"][0][-1] == "45.25"
    assert any(use["target"]["id"] == record.id for use in raw["uses"])
    assert "+32.7 个百分点" in result.caption and comparison["weighting"] in result.caption
    data = re.search(r'download="cited-data.csv" href="[^"]*base64,([^"]+)', report.html)[1]
    cells = list(csv.DictReader(StringIO(base64.b64decode(data).decode())))
    assert {
        "run_id": run.id,
        "artifact_name": "data.csv",
        "row_index": "0",
        "column": "total",
        "value": "45.25",
    } in cells
    chart_only = generate_report(
        service,
        owner,
        research,
        narrative=ReportDraft(
            title="Weighted figure",
            blocks=[
                {"kind": "paragraph", "claims": [claim]},
                {"kind": "heading", "title": "Compare groups"},
                {"kind": "paragraph", "claims": [claim]},
                *(
                    dict(kind="artifact", run_id=run.id, name=name)
                    for name in (chart.name, "data.csv")
                ),
            ],
        ),
    )
    assert result.caption in chart_only.html
    assert (
        'href="#comparison-source-1"' in chart_only.html
        and 'id="comparison-source-1"' in chart_only.html
    )
    assert chart_only.html.count('download="data.csv"') == 1
    assert 'download="cited-data.csv"' not in chart_only.html


@pytest.mark.parametrize(
    ("numerator", "denominator", "expected"),
    [
        ("0.1", "0.3", 1 / 3),
        ("0", "0.1", 0),
        ("0.00000000000000000000000000001", "1", 1e-29),
        ("-0.2", "1", None),
        ("NaN", "1", None),
        ("1", "Infinity", None),
        ("0", "0", None),
        ("0.4", "0.2", None),
    ],
)
def test_weight_sum_validation(tmp_path, numerator, denominator, expected):
    from grammosaic.research.code import read_table_selection
    from grammosaic.research.key_comparisons import KeyComparison, resolve_key_comparisons

    path = tmp_path / "weights.csv"
    path.write_text(f"weight\n{numerator}\n0\n{denominator}\n")
    cells = [
        dict(run_id="run", artifact_name=path.name, row_index=i, column="weight") for i in range(3)
    ]
    comparison = KeyComparison(
        kind="proportion",
        scope="All",
        outcome="Event",
        weighting="Observation weight",
        focal=dict(label="Sample", numerator=cells[:2], denominator=cells[2:]),
    )

    def read_table(run_id, name, indices):
        return read_table_selection(path, indices)

    if expected is None:
        with pytest.raises(InvalidInputError):
            resolve_key_comparisons([comparison], read_table)
    else:
        (resolved,) = resolve_key_comparisons([comparison], read_table)
        assert resolved.focal.rate == expected


@pytest.mark.parametrize(
    ("values", "weighted", "difference", "reading"),
    [
        ("1,3\n2,7", False, 1 / 21, "+4.8"),  # 33.3 - 28.6 would give 4.7
        ("8,11\n4,13", False, 60 / 143, "+42.0"),
        ("9,12\n4,13", False, 23 / 52, "+44.2"),
        ("0,5\n0,8", False, 0, "+0.0"),
        ("1,100000\n0,4", False, 1e-5, "+0.001"),
        ("0.5,1\n0.500000000000000001,1", True, -1e-18, "-1e-16"),
        ("0.17379807692307692,1.0\n0.0,1.0", True, 0.17379807692307692, "+17.4"),
    ],
)
def test_comparison_difference_precedes_display_rounding(
    tmp_path, values, weighted, difference, reading,
):
    from grammosaic.research.code import read_table_selection
    from grammosaic.research.key_comparisons import KeyComparison, resolve_key_comparisons

    path = tmp_path / "summary.csv"
    path.write_text(f"n,total\n{values}\n")

    def group(label, index):
        source = dict(run_id="run", artifact_name=path.name, row_index=index)
        return dict(label=label, numerator=[dict(**source, column="n")],
                    denominator=[dict(**source, column="total")])

    comparison = KeyComparison(
        kind="group_contrast", scope="Sample", outcome="Observed",
        weighting="Equal weight per region" if weighted else None,
        focal=group("A", 0), reference=group("B", 1),
    )
    (result,) = resolve_key_comparisons(
        [comparison], lambda _run, _name, indices: read_table_selection(path, indices)
    )
    assert result.difference == difference
    assert f"{reading} 个百分点" in result.caption


def test_assistant_chart_save_preserves_original_category_identity(saved_csv):
    from types import SimpleNamespace

    from grammosaic.assistant.tools.handlers.charts import ChartSave, ChartTools

    _, service, owner, research, run, _ = saved_csv
    args = ChartSave(
        operation_id="category-colors",
        run_id=run.id,
        title="Named categories",
        chart=dict(
            kind="bar",
            source=dict(artifact_name="data.csv"),
            x="category",
            y="value",
            group="group",
            color_namespace="catalog:variable",
            group_keys=[{"value": "g2", "key": "原编码"}],
        ),
    )
    ctx = SimpleNamespace(task_id=None, owner=owner, research_id=research)
    result = ChartTools.chart_save(SimpleNamespace(service=service), ctx, args)
    artifact = result["value"]["artifact"]
    view = read_view(service, owner, research, run.id, artifact["name"])
    assert view.chart.color_namespace == "catalog:variable"
    assert view.chart.group_keys == {"g2": "原编码"}


def test_native_chart_null_defaults_use_saved_csv_without_a_color_namespace(saved_csv):
    from types import SimpleNamespace

    from grammosaic.assistant.tools.handlers.charts import ChartSave, ChartTools
    from grammosaic.assistant.tools.native_schema import function_parameters

    _, service, owner, research, run, _ = saved_csv
    chart = {
        "kind": "bar", "source": {"artifact_name": "data.csv"}, "x": "category",
        "y": "value", "group": "group",
    }
    args = {
        "operation_id": "nullable-options", "run_id": run.id, "title": "Named categories",
        "chart": chart,
    }
    explicit = {
        **args,
        **dict.fromkeys(("description", "primary", "selections", "key_comparisons", "comparison_refs")),
        "chart": {
            **chart,
            **dict.fromkeys((
                "category_order", "category_labels", "group_order", "group_labels",
                "group_keys", "color_namespace", "show_legend",
            )),
        },
    }
    parsed = ChartSave.model_validate(explicit, strict=True)
    assert parsed == ChartSave.model_validate(args, strict=True)
    schema = function_parameters(ChartSave.model_json_schema())
    namespace = schema["$defs"]["ChartSettings"]["properties"]["color_namespace"]
    assert {"type": "null"} in namespace["anyOf"]
    with pytest.raises(ValueError, match="y"):
        ChartSave.model_validate({**args, "chart": {**chart, "y": None}}, strict=True)
    ctx = SimpleNamespace(task_id=None, owner=owner, research_id=research)
    result = ChartTools.chart_save(SimpleNamespace(service=service), ctx, parsed)["value"]
    view = read_view(service, owner, research, run.id, result["artifact"]["name"])
    assert view.chart.color_namespace == ""
    assert view.chart.show_legend is True
    assert view.rows == [["B", "2", "g1"], ["A", "3", "g2"]]

def test_rejected_task_cannot_publish_chart(saved_csv, monkeypatch):
    _, service, owner, research, run, _ = saved_csv

    def stopped(*args, **kwargs):
        raise ConflictError("Stopped task")

    monkeypatch.setattr(service, "check_task", stopped)
    with pytest.raises(ConflictError):
        save_chart(
            service,
            owner,
            research,
            run.id,
            command(),
            task_context={"task_id": "stopped", "generation": 1},
        )
    assert len(read_run(service, owner, research, run.id).artifacts) == 1
    assert not (_root(service, run.research_id, run.id) / "views").exists()


def test_chart_cannot_attach_to_queued_execution(saved_csv):
    _, service, owner, research, run, _ = saved_csv
    with service.database.session() as session:
        row = session.get(CodeRunRow, run.id)
        row.payload = {**row.payload, "status": "queued"}
        session.commit()
    with pytest.raises(ConflictError):
        save_chart(service, owner, research, run.id, command())
    assert not (code_root := _root(service, run.research_id, run.id) / "views").exists(), code_root


def test_shared_plot_data_keeps_each_charts_declared_weighting_and_column_roles():
    from grammosaic.app.code_reports import render_saved_artifact

    item = {
        "name": "comparison.png", "media_type": "image/png", "content_base64": "",
        "chart_data_key": "shared",
        "chart_data": {
            "name": "groups.csv", "run_id": "source", "columns": ["group", "n", "difference"],
            "row_indices": [0], "rows": [["G", "37", "20.1"]],
        },
    }
    rendered = set()

    def plot(rule):
        chart = {"denominator_columns": ["n"], "measure": {"weighting": rule}}
        return render_saved_artifact(
            {**item, "view_manifest": {"chart": chart}}, rendered_chart_tables=rendered
        )

    first, second = plot("按语言等权"), plot("组内按语言，组间按语系 <4> 等权")
    assert "按语言等权" in first and "语系" not in first
    assert "组间按语系 &lt;4&gt; 等权" in second and "按语言等权" not in second
    assert all("制图时标为分母的列　n" in html for html in (first, second))
    assert 'download="plotted-groups.csv"' in first and 'href="#report-chart-data-shared"' in second
    assert '<td>37</td>' in first and '<td>37</td>' not in second


def test_chart_note_distinguishes_declared_counts_from_verified_ratio():
    from grammosaic.research.quantity_readings import CitedQuantity, quantity_text

    reading = CitedQuantity(
        reference="figure", kind="plotted_value", context={}, values={"point": 20.1},
        semantics={
            "label": "比例差", "unit": "percentage_points", "weighting": "组间等权",
            "denominator_columns": {"covered": 37},
        },
    )
    note = quantity_text(reading)
    assert "组间等权" in note and "制图时标为分母的列 covered 为 37" in note
    rate = reading.model_copy(update={
        "values": {"point": 0.5, "numerator": 2, "denominator": 4},
        "semantics": {"label": "比例", "unit": "fraction", "denominator_columns": {"n": 4}},
    })
    assert "分子与分母为 2/4" in quantity_text(rate) and "制图时" not in quantity_text(rate)


def test_report_shares_only_identical_plotted_rows_and_columns(saved_csv, monkeypatch):
    import base64
    import csv
    import io
    import re
    from types import SimpleNamespace

    from grammosaic.app.code_reports import collect_artifacts
    from grammosaic.app.report_narrative import render_narrative
    from grammosaic.research import code_views
    from grammosaic.research.report_content import ReportDraft

    _, service, owner, research, run, raw = saved_csv
    first_command = command()
    first_command.chart.y_label = "人数（人）"
    first_command.chart.group = None
    first_command.chart.group_order = []
    first_command.chart.group_labels = {}
    first = save_chart(service, owner, research, run.id, first_command)
    second_command = command(operation_id="second-chart")
    second_command.chart.kind = "scatter"
    second_command.chart.x = "value"
    second_command.chart.category_order = []
    second_command.chart.category_labels = {}
    second = save_chart(service, owner, research, run.id, second_command)
    repeat = save_chart(service, owner, research, run.id, first_command.model_copy(
        update={"operation_id": "same-data", "title": "Same selection"}
    ))
    original_reader = code_views.read_view

    def selected_view(*args):
        view = original_reader(*args)
        index = 1 if args[-1] == second.name else 0
        return view.model_copy(update={"rows": [view.rows[index]], "row_indices": [index]})

    monkeypatch.setattr(code_views, "read_view", selected_view)
    claim = dict(text="Synthetic statement", basis="inference", evidence_refs=[], qualification="")
    draft = ReportDraft.model_validate(
        dict(
            title="Independent reader",
            blocks=[
                {"kind": "paragraph", "claims": [claim]},
                {"kind": "heading", "title": "Saved data"},
                {"kind": "paragraph", "claims": [claim]},
                dict(kind="artifact", run_id=run.id, name=first.name),
                dict(kind="artifact", run_id=run.id, name=second.name),
                dict(kind="artifact", run_id=run.id, name=repeat.name),
            ],
        )
    )
    saved = collect_artifacts(service, owner, research, draft)
    assert len(saved) == 3 and sum("chart_data" in item for item in saved) == 2
    assert saved[0]["chart_data_key"] == saved[2]["chart_data_key"]
    assert saved[0]["chart_data"]["rows"] == [["B", "2"]]
    assert saved[1]["chart_data"]["rows"] == [["3", "g2"]]
    html = render_narrative(
        SimpleNamespace(
            narrative=draft,
            evidence=[],
            science=None,
            code_artifacts=saved,
        ),
        "today",
    )
    assert "人数（人）" in html
    assert "横轴：人数（人）" in html
    assert "纵轴：人数（人）" not in html
    assert "（原列 " not in html.split("<details", 1)[0]
    assert "value" not in html.split("<details", 1)[0]
    assert html.count("下载实际绘图数据 CSV</a>") == 2
    assert len(set(re.findall(r'download="(plotted-.*?)"', html))) == 2
    assert "查看本图共用的原始绘图数据与下载" in html
    assert "<td>g1</td>" not in html and "<td>A</td>" not in html
    encoded = re.findall(r'href="data:text/csv;charset=utf-8;base64,([^\"]+)"', html)
    downloaded = [list(csv.reader(io.StringIO(base64.b64decode(s).decode()))) for s in encoded]
    assert downloaded == [
        [["source_row_index", "category", "value"], ["0", "B", "2"]],
        [["source_row_index", "value", "group"], ["1", "3", "g2"]],
    ]
    assert (
        _root(service, run.research_id, run.id) / "work" / "outputs" / "data.csv"
    ).read_bytes() == raw


@pytest.mark.parametrize(
    "count,label", [(3, "A long scientific category description"), (11, "原社会类别与可用语言样本")]
)
def test_static_chart_wraps_categories_in_readable_horizontal_rows(count, label):
    from xml.etree import ElementTree as ET

    from grammosaic.research.code_views import ResolvedCodeView

    rows = [[f"{label} {i}", "0.5", "group"] for i in range(count)]
    view = ResolvedCodeView(
        title="Saved chart",
        columns=["category", "value", "group"],
        rows=rows,
        row_indices=list(range(count)),
        chart=dict(
            kind="bar",
            source={"artifact_name": "source.csv"},
            x="category",
            y="value",
            group="group",
            x_label="A long axis label " * 8,
        ),
    )
    root = ET.fromstring(render_view_svg(view))
    ns = "{http://www.w3.org/2000/svg}"
    categories = [e for e in root.iter(ns + "text") if e.get("data-role") == "category"]
    assert len(categories) == count
    for element, original in zip(categories, rows, strict=True):
        assert "".join(t.text or "" for t in element).replace(" ", "") == original[0].replace(
            " ", ""
        )
    # Labels have a fixed readable width instead of shrinking as categories grow.
    assert len(categories[-1].findall(ns + "tspan")) <= 2
    bottoms = [float(e.get("y")) + 18 * (len(e) - 1) for e in categories]
    assert all(
        bottom < float(next_e.get("y"))
        for bottom, next_e in zip(bottoms[:-1], categories[1:], strict=True)
    )
    axis = next(e for e in root.iter(ns + "text") if e.get("data-role") == "category-axis")
    assert float(axis.get("y")) + 18 * (len(axis) - 1) < float(categories[0].get("y"))
    value_axis = next(e for e in root.iter(ns + "text") if e.get("data-role") == "value-axis")
    axis_bottom = float(value_axis.get("y")) + 18 * (len(value_axis) - 1)
    tick = next(e for e in root.iter(ns + "text") if e.get("data-role") == "tick")
    assert axis_bottom < float(tick.get("y")) < float(categories[0].get("y"))
    legend = next(e for e in root.iter(ns + "text") if e.get("data-role") == "legend")
    assert float(legend.get("y")) < float(value_axis.get("y"))
    assert float(root.get("viewBox").split()[-1]) > max(bottoms)


@pytest.mark.parametrize(
    "values,edges",
    [
        (["0.2", "0.6"], (0, 0.6)),
        (["39.9", "84.1"], (0, 80)),
        (["-0.4", "0.2"], (-0.4, 0.2)),
        (["-0.4", "-0.2"], (-0.4, 0)),
    ],
)
def test_static_bar_axis_covers_observed_values_from_zero(values, edges):
    from xml.etree import ElementTree as ET

    from grammosaic.research.code_views import ResolvedCodeView

    view = ResolvedCodeView(
        title="Original values",
        columns=["x", "y"],
        rows=[[str(i), value] for i, value in enumerate(values)],
        row_indices=[0, 1],
        chart=dict(kind="bar", source={"artifact_name": "source.csv"}, x="x", y="y"),
    )
    root = ET.fromstring(render_view_svg(view))
    ticks = [
        "".join(e.itertext())
        for e in root.iter("{http://www.w3.org/2000/svg}text")
        if e.get("data-role") == "tick"
    ]
    assert (float(ticks[0]), float(ticks[-1])) == edges
    assert "0" in ticks
    assert view.rows == [[str(i), value] for i, value in enumerate(values)]


@pytest.mark.parametrize("kind", ["scatter", "line"])
def test_static_numeric_axis_labels_show_close_values_and_units(kind):
    from xml.etree import ElementTree as ET

    from grammosaic.research.code_views import ResolvedCodeView

    view = ResolvedCodeView(
        title="Numeric coordinates",
        columns=["x", "y"],
        rows=[["1000.000001", "-20.0000004"], ["1000.000004", "-20.0000001"]],
        row_indices=[4, 7],
        chart=dict(
            kind=kind,
            source={"artifact_name": "source.csv"},
            x="x",
            y="y",
            x_label="Elevation (m)",
            y_label="Temperature (°C)",
        ),
    )
    root = ET.fromstring(render_view_svg(view))
    ns = "{http://www.w3.org/2000/svg}"
    for axis, label, span, unit in (
        ("x", "1000", "3.3e-6", "Elevation (m)"),
        ("y", "-20", "3.3e-7", "Temperature (°C)"),
    ):
        ticks = [
            "".join(e.itertext()) for e in root.findall(f'.//{ns}text[@data-role="{axis}-tick"]')
        ]
        assert ticks == [label]
        axis_title = root.find(f'.//{ns}text[@data-role="{axis}-axis"]')
        assert [e.text for e in axis_title] == [unit, f"坐标轴跨度 {span}"]
    assert [e.get("data-source-row") for e in root.iter(ns + "g")] == ["4", "7"]
    first, second = list(root.iter(ns + "circle"))
    assert float(second.get("cx")) - float(first.get("cx")) > 400
    assert float(first.get("cy")) - float(second.get("cy")) > 220


def test_horizontal_intervals_preserve_saved_values_reference_and_source_rows():
    from xml.etree import ElementTree as ET

    from grammosaic.research.code_views import ResolvedCodeView

    rows = [
        ["Bilateral vs Patrilineal", "Family + Area", "-25", "-45", "-5"],
        ["Matrilineal vs Patrilineal", "Unadjusted", "24", "11", "38"],
        ["Bilateral vs Patrilineal", "Unadjusted", "-40", "-60", "40"],
    ]
    view = ResolvedCodeView(
        title="Saved adjustment comparisons",
        description="Approximate 95% family-clustered intervals; exploratory.",
        columns=["contrast", "stage", "difference_pp", "lower_pp", "upper_pp"],
        rows=rows,
        row_indices=[7, 9, 12],
        chart=dict(
            kind="point_interval",
            source={"run_id": "original-run", "artifact_name": "source.csv"},
            x="contrast",
            y="difference_pp",
            lower="lower_pp",
            upper="upper_pp",
            group="stage",
            category_order=["Matrilineal vs Patrilineal", "Bilateral vs Patrilineal"],
            group_order=["Unadjusted", "Family + Area"],
            y_label="Difference (percentage points)",
        ),
    )
    original = view.model_dump()
    root = ET.fromstring(render_view_svg(view))
    ns = "{http://www.w3.org/2000/svg}"
    marks = {
        int(e.get("data-source-row")): e
        for e in root.iter(ns + "g")
        if e.get("data-source-row") is not None
    }
    assert set(marks) == {7, 9, 12}
    # The saved bounds [-60, 40] leave a 5% margin for interval caps.
    point = marks[7].find(ns + "circle")
    assert float(point.get("cx")) == 521.82
    interval = marks[7].find(ns + "path").get("d")
    assert interval.startswith("M410.91 ") and "H632.73" in interval
    assert "-25 [-45, -5]" in marks[7].find(ns + "title").text
    assert "24 [11, 38]" in marks[9].find(ns + "title").text
    assert float(marks[9].find(ns + "circle").get("cy")) < float(point.get("cy"))
    zero = next(e for e in root.iter(ns + "path") if e.get("data-role") == "zero-reference")
    assert zero.get("d").startswith("M660.45 ")
    assert "Approximate 95% family-clustered" in root.find(ns + "desc").text
    assert view.model_dump() == original


def test_static_interval_axis_excludes_distant_zero_and_preserves_constant_series():
    from xml.etree import ElementTree as ET

    from grammosaic.research.code_views import ResolvedCodeView

    view = ResolvedCodeView(
        title="An observed interval",
        columns=["category", "value", "lower", "upper"],
        rows=[["A", "1000", "1000", "1000"]],
        row_indices=[42],
        chart=dict(
            kind="point_interval",
            source={"artifact_name": "source.csv"},
            x="category",
            y="value",
            lower="lower",
            upper="upper",
        ),
    )
    root = ET.fromstring(render_view_svg(view))
    ticks = [float("".join(e.itertext())) for e in root.findall('.//{*}text[@data-role="tick"]')]
    assert ticks == [950, 975, 1000, 1025, 1050]
    assert root.find('.//{*}path[@data-role="zero-reference"]') is None
    assert root.find('.//{*}g[@data-source-row="42"]/{*}title').text == "A: 1000 [1000, 1000]"


@pytest.mark.parametrize("kind", ["bar", "point_interval"])
def test_many_category_groups_have_distinct_lanes_and_unclipped_full_legends(kind):
    from xml.etree import ElementTree as ET

    from grammosaic.research.code_views import ResolvedCodeView

    groups = [f"Adjustment stage {i}: " + "family and society Area effects " * 4 for i in range(6)]
    categories = [
        f"Contrast {i}: Complex stratification vs Absence of distinctions" for i in range(11)
    ]
    rows = [[category, group, "-0.2", "-0.4", "0.1"] for category in categories for group in groups]
    view = ResolvedCodeView(
        title="Saved multi-category contrasts " * 4,
        columns=["category", "group", "estimate", "lower", "upper"],
        rows=rows,
        row_indices=list(range(len(rows))),
        chart=dict(
            kind=kind,
            source={"artifact_name": "source.csv"},
            x="category",
            y="estimate",
            group="group",
            lower="lower" if kind == "point_interval" else None,
            upper="upper" if kind == "point_interval" else None,
        ),
    )
    root = ET.fromstring(render_view_svg(view))
    ns = "{http://www.w3.org/2000/svg}"
    width, height = map(float, root.get("viewBox").split()[2:])
    marks = [e for e in root.iter(ns + "g") if e.get("data-source-row") is not None]
    assert len(marks) == len(rows)
    mark_nodes = [e.find(ns + ("circle" if kind == "point_interval" else "rect")) for e in marks]
    lanes = [float(e.get("cy" if kind == "point_interval" else "y")) for e in mark_nodes]
    assert len(set(lanes)) == len(rows)
    assert [e.get("fill") for e in mark_nodes[: len(groups)]] == list(map(category_color, groups))
    legend_marks = [e for e in root.iter(ns + "g") if e.get("data-role") == "legend-mark"]
    assert len(legend_marks) == len(groups)
    for entry, mark in zip(legend_marks, mark_nodes, strict=False):
        assert entry.find(mark.tag).get("fill") == mark.get("fill")
        assert (entry.find(ns + "path") is not None) == (kind == "point_interval")
    legends = [e for e in root.iter(ns + "text") if e.get("data-role") == "legend"]
    assert ["".join(e.itertext()).replace(" ", "") for e in legends] == [
        g.replace(" ", "") for g in groups
    ]
    assert all(len(e) > 1 and e.get("fill") == PLOT["text"] for e in legends)
    for element in root.iter(ns + "text"):
        x, y = float(element.get("x")), float(element.get("y"))
        assert 0 <= x < width and 0 <= y < height
        assert y + 18 * (len(element) - 1) < height
        if element.get("data-role") in {"legend", "category"}:
            # Full wrapped lines fit their allotted label columns, including the
            # second legend column; no clipping/ellipsis can hide a stage name.
            max_width = 400 if element.get("data-role") == "legend" else 250
            for line in element:
                extent = sum(
                    4 if char.isspace() else 13 if ord(char) > 255 else 7
                    for char in line.text or ""
                )
                assert extent <= max_width and x + extent < width
    assert float(legends[-1].get("y")) + 18 * (len(legends[-1]) - 1) < min(lanes)


@pytest.mark.parametrize("kind,mark", [("bar", "rect"), ("line", "circle")])
def test_static_chart_colors_follow_raw_identity_across_order_and_filter(kind, mark):
    from xml.etree import ElementTree as ET

    from grammosaic.research.code_views import ResolvedCodeView

    view = ResolvedCodeView(
        title="Saved data",
        columns=["x", "y", "group"],
        rows=[["2", "1", "one"], ["2", "3", "two"]],
        row_indices=[4, 7],
        chart=dict(
            kind=kind,
            source={"artifact_name": "data.csv"},
            x="x",
            y="y",
            group="group",
            color_namespace="catalog:variable",
            group_keys={"two": "原编码"},
        ),
    )
    expected = category_color("原编码", "catalog:variable")
    for rows, indices, order in (
        (view.rows, view.row_indices, []),
        (list(reversed(view.rows)), [7, 4], ["two", "one"]),
        ([view.rows[1]], [7], ["two"]),
    ):
        view = view.model_copy(
            update={
                "rows": rows,
                "row_indices": indices,
                "chart": view.chart.model_copy(
                    update={
                        "group_order": order,
                        "group_labels": {"two": "Renamed"} if order else {},
                    }
                ),
            }
        )
        root = ET.fromstring(render_view_svg(view))
        point = root.find(f'.//{{*}}g[@data-source-row="7"]/{{*}}{mark}')
        assert point.get("fill") == expected
        legend = root.findall(f'.//{{*}}g[@data-role="legend-mark"]/{{*}}{mark}')
        assert legend[(order or ["one", "two"]).index("two")].get("fill") == expected


@pytest.mark.parametrize("column", ["glottocode", "language_glottocode"])
def test_member_table_keeps_plot_and_exact_subgroup_evidence(saved_csv, column, tmp_path):
    from grammosaic.assistant.workflows.tool_feedback import compact
    from grammosaic.research.code_views import read_visual_selection

    _, service, owner, research, run, _ = saved_csv
    raw = column.encode() + b",trait\naaaa1234,x\nbbbb1234,y\naaaa1234,x\n"
    name = "subjects.csv"
    (_root(service, run.research_id, run.id) / "work" / "outputs" / name).write_bytes(raw)
    artifact = CodeArtifact(name=name, media_type="text/csv", size=len(raw),
                            sha256=hashlib.sha256(raw).hexdigest(), url="/members")
    with service.database.session() as session:
        row = session.get(CodeRunRow, run.id)
        row.payload = {**row.payload, "artifacts": [*row.payload["artifacts"], artifact.model_dump(mode="json")]}
        session.commit()
    spec = command()
    spec.selections[0].sources.append(type(spec.selections[0].sources[0])(
        artifact_name=name, row_indices=[0, 2], sample_members=True, member_group="trait x",
        glottocode_column=None if column == "glottocode" else column,
    ))
    saved = save_chart(service, owner, research, run.id, spec)
    resolved = read_view(service, owner, research, run.id, saved.name)
    assert resolved.selections[0].sources[1].glottocode_column == column
    raw = read_visual_selection(service, owner, research, run.id, saved.name, ["row-0"]).model_dump(mode="json")
    receipt = {"tool": "code.artifact", "result_ref": "result:original", "data": {"value": {
        "run_id": run.id, "name": saved.name, "visual_selection": raw,
    }}}
    plotted, members = compact(receipt)["data"]["value"]["visual_selection"]["items"][0]["sources"]
    assert plotted["plotted_values"] == [["B", "2", "g1"]]
    assert "selection" not in plotted
    assert (members["member_group"], members["records"], members["distinct_glottocodes"]) == ("trait x", 2, 1)
    assert "rows" not in members
    assert members["records_read"]["arguments"]["result_ref"].endswith("/visual_selection/items/0/sources/1/selection")
    assert raw["items"][0]["sources"][1]["selection"]["row_indices"] == [0, 2]
    assert raw["items"][0]["sources"][1]["selection"]["rows"] == [["aaaa1234", "x"], ["aaaa1234", "x"]]
    import json

    from grammosaic.research.code_inputs import ChartMembersInput, resolve_files
    mount = ChartMembersInput(**compact(receipt)["data"]["value"]["visual_selection"]["member_input"])
    folder = tmp_path / "files"
    file, = resolve_files(service, owner, research, [mount], folder)
    table, = json.loads((folder / mount.name).read_bytes())["tables"]
    assert file.rows == 2
    assert [(r["row_index"], r["values"]) for r in table["rows"]] == [
        (0, ["aaaa1234", "x"]), (2, ["aaaa1234", "x"]),
    ]
    assert all(r["memberships"][0]["glottocode_column"] == column for r in table["rows"])
    from grammosaic.assistant.workflows.code_feedback import chart_selection_reading
    mixed = read_visual_selection(service, owner, research, run.id, saved.name, ["row-0", "row:1"])
    partial = chart_selection_reading(mixed.model_dump(mode="json"), run_id=run.id, artifact_name=saved.name)
    assert partial["member_input"]["selection_ids"] == ["row-0"]
    assert partial["marks_without_declared_members"] == ["row:1"]
    with pytest.raises(InvalidInputError, match="no declared sample members"):
        resolve_files(service, owner, research, [mount.model_copy(update={
            "selection_ids": ["row-0", "row:1"],
        })], tmp_path / "mixed")


def test_marks_keep_separate_member_tables_and_overlapping_provenance(saved_csv, tmp_path):
    import json

    from grammosaic.assistant.workflows.code_feedback import chart_selection_reading
    from grammosaic.research.code_inputs import ChartMembersInput, resolve_files
    from grammosaic.research.code_views import ViewObject, ViewSource, read_visual_selection

    _, service, owner, rid, run, _ = saved_csv
    tables = {
        "pairs.csv": b"glottocode,society\naaaa1234,first\naaaa1234,second\n",
        "languages.csv": b"glottocode,language\naaaa1234,A\n",
    }
    with service.database.session() as session:
        row = session.get(CodeRunRow, run.id)
        artifacts = list(row.payload["artifacts"])
        for name, raw in tables.items():
            (_root(service, run.research_id, run.id) / "work" / "outputs" / name).write_bytes(raw)
            artifacts.append(CodeArtifact(name=name, media_type="text/csv", size=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(), url="/members").model_dump(mode="json"))
        row.payload = {**row.payload, "artifacts": artifacts}
        session.commit()
    spec = command()
    pairs = ViewSource(artifact_name="pairs.csv", row_indices=[0, 1], sample_members=True,
                       member_unit="语言—社会配对记录", member_group="全部配对", member_role="denominator")
    spec.selections[0].sources.extend([
        pairs, pairs.model_copy(update={"row_indices": [1], "member_group": "已核对", "member_role": "numerator"})
    ])
    spec.selections.append(ViewObject(
        id="row-1", label="A", unit="柱",
        sources=[ViewSource(artifact_name="data.csv", row_indices=[1]),
                 ViewSource(artifact_name="languages.csv", row_indices=[0],
                            sample_members=True, member_unit="语言")],
    ))
    chart = save_chart(service, owner, rid, run.id, spec)
    desktop = read_view(service, owner, rid, run.id, chart.name)
    selected = read_visual_selection(service, owner, rid, run.id, chart.name, ["row-0", "row-1"])
    for mark, frozen in zip(desktop.selections, selected.items, strict=True):
        assert [
            (s.run_id, s.artifact_name, s.row_indices, s.member_unit, s.member_group, s.member_role)
            for s in mark.sources if s.sample_members
        ] == [
            (s.reference.run_id, s.reference.artifact_name, s.selection.row_indices, s.member_unit, s.member_group, s.member_role)
            for s in frozen.sources if s.sample_members
        ]
    brief = chart_selection_reading(selected.model_dump(), run_id=run.id, artifact_name=chart.name)
    assert [(t["artifact_name"], t["member_unit"], t["records"], t["distinct_glottocodes"])
            for item in brief["items"] for t in item["member_tables"]] == [
        ("pairs.csv", "语言—社会配对记录", 2, 1), ("languages.csv", "语言", 1, 1)
    ]
    mount = ChartMembersInput.model_validate(brief["member_input"])
    folder = tmp_path / "files"
    receipt, = resolve_files(service, owner, rid, [mount], folder)
    assert receipt.rows == 3
    pairs, languages = json.loads((folder / mount.name).read_bytes())["tables"]
    assert [pairs["artifact_name"], languages["artifact_name"]] == ["pairs.csv", "languages.csv"]
    assert [r["row_index"] for r in pairs["rows"]] == [0, 1]
    assert [m["group"] for m in pairs["rows"][1]["memberships"]] == ["全部配对", "已核对"]
    assert [m["member_role"] for m in pairs["rows"][1]["memberships"]] == ["denominator", "numerator"]
    assert pairs["rows"][0]["memberships"][0]["member_unit"] == "语言—社会配对记录"
    assert languages["rows"][0]["memberships"] == [
        {"mark_id": "row-1", "group": None, "member_unit": "语言", "glottocode_column": "glottocode"}
    ]
    spec.selections[0].sources[1].row_indices = [0]
    with pytest.raises(InvalidInputError, match="complete denominator"):
        save_chart(service, owner, rid, run.id, spec)


def test_described_evidence_is_not_counted_as_sample_members(saved_csv):
    from grammosaic.assistant.workflows.code_feedback import chart_selection_reading
    from grammosaic.research.code_views import read_visual_selection
    from grammosaic.research.evidence_trace import read_trace
    from grammosaic.research.objects import RecordTarget

    _, service, owner, rid, run, _ = saved_csv
    spec = command()
    source = spec.selections[0].sources[0]
    source.member_unit = "语境"
    source.language_key_column = "category"
    chart = save_chart(service, owner, rid, run.id, spec)
    selection = read_visual_selection(service, owner, rid, run.id, chart.name, ["row-0"])
    brief = chart_selection_reading(selection.model_dump(), run_id=run.id, artifact_name=chart.name)
    item = brief["items"][0]
    row = item["sources"][0]
    assert (row["member_unit"], row["language_key_column"]) == ("语境", "category")
    assert not row.get("sample_members") and not item.get("member_tables")
    assert "member_input" not in brief
    selected = RecordTarget(
        kind="code", id=run.id, artifact_name=chart.name, selection_ids=["row-0"]
    )
    trace = read_trace(service, owner, rid, selected)
    assert [ref.detail for ref in trace.inputs if ref.role == "bound"] == ["语境"]
    source.glottocode_column = "nonexistent"
    with pytest.raises(InvalidInputError, match="nonexistent"):
        save_chart(service, owner, rid, run.id, spec)


def test_repeated_chart_errors_retain_exact_ranges_and_independent_problems():
    from pydantic import ValidationError

    from grammosaic.research.code_views import CodeView, _view_issues

    spec = command().model_dump(exclude={"operation_id"})
    original = spec["selections"][0]
    spec["selections"] = [
        {**original, "id": str(i), "sources": [
            *original["sources"],
            dict(artifact_name="table.csv", row_indices=[i], member_role="denominator")
            if i != 6 else dict(artifact_name="table.csv", row_indices=[i, i]),
        ]}
        for i in range(325)
    ]
    with pytest.raises(ValidationError) as caught:
        CodeView.model_validate(spec)
    text = _view_issues(caught.value)
    assert text.count("require sample_members=true") == 1
    assert "selections[0-5,7-324].sources.1" in text
    assert "selections[6].sources.1" in text and "must be distinct" in text


def test_member_records_without_language_key_can_be_opened_and_mounted(saved_csv, tmp_path):
    import json

    from grammosaic.assistant.workflows.code_feedback import chart_selection_reading
    from grammosaic.research.code_inputs import ChartMembersInput, resolve_files
    from grammosaic.research.code_views import read_visual_selection

    _, service, owner, rid, run, _ = saved_csv
    spec = command()
    source = spec.selections[0].sources[0]
    source.sample_members = True
    source.member_unit = "社会"
    chart = save_chart(service, owner, rid, run.id, spec)
    resolved = read_view(service, owner, rid, run.id, chart.name)
    assert resolved.selections[0].sources[0].glottocode_column is None
    selection = read_visual_selection(service, owner, rid, run.id, chart.name, ["row-0"])
    brief = chart_selection_reading(selection.model_dump(), run_id=run.id, artifact_name=chart.name)
    table, = brief["items"][0]["member_tables"]
    assert table == {"run_id": run.id, "artifact_name": "data.csv", "records": 1, "member_unit": "社会"}
    assert brief["items"][0]["sources"][0]["plotted_values"] == [["B", "2", "g1"]]
    folder = tmp_path / "files"
    mount = ChartMembersInput.model_validate(brief["member_input"])
    resolve_files(service, owner, rid, [mount], folder)
    (row,) = json.loads((folder / mount.name).read_bytes())["tables"][0]["rows"]
    assert row["values"] == ["B", "2", "g1"] and row["memberships"][0]["glottocode_column"] is None

    source.glottocode_column = "nonexistent"
    with pytest.raises(InvalidInputError, match="nonexistent"):
        save_chart(service, owner, rid, run.id, spec)


def test_declared_chart_row_unit_and_denominators_reach_object_reading(saved_csv):
    from types import SimpleNamespace

    from grammosaic.assistant.tasks.object_readings import code_chart

    _, service, owner, rid, run, _ = saved_csv
    cmd = command()
    cmd.chart.group = None
    cmd.chart.group_labels = {}
    cmd.chart.group_order = []
    cmd.chart.row_unit = "group"
    cmd.chart.numerator_columns = ["value"]
    cmd.chart.denominator_columns = ["value"]
    artifact = save_chart(service, owner, rid, run.id, cmd)
    reading = code_chart(service, SimpleNamespace(owner=owner, research_id=rid),
                         {"run_id": run.id, "artifact_name": artifact.name}, {})
    assert reading["all_plotted_values"] == {"columns": ["category", "value"],
                                            "rows": [["B", "2"], ["A", "3"]]}
    assert reading["declared_row_unit"] == "group"
    assert reading["numerators"]["declared_columns"] == ["value"]
    assert reading["denominators"]["source_ranges"]["value"]["nonblank_rows"] == reading["plotted_rows"]
    assert reading["table_read"]["arguments"] == {"name": "data.csv", "run_id": run.id}
    assert reading["table_read"]["source_columns"] == ["category", "value", "group"]
    assert reading["table_read"]["column_count"] == 3
    cmd.chart.denominator_columns = ["absent"]
    with pytest.raises(InvalidInputError, match="Denominator columns"):
        save_chart(service, owner, rid, run.id, cmd)
    cmd.chart.denominator_columns = []
    cmd.chart.numerator_columns = ["absent"]
    with pytest.raises(InvalidInputError, match="Numerator columns"):
        save_chart(service, owner, rid, run.id, cmd)

def test_chart_values_cover_only_encoding_and_never_sample_a_large_chart():
    from types import SimpleNamespace as NS

    from grammosaic.assistant.tasks.object_readings import plotted_values

    view = NS(chart=NS(x="measure", y="fraction", lower="low", upper="high", group=None,
                       numerator_columns=[], denominator_columns=[]),
              columns=["measure", "n", "fraction", "low", "high"],
              rows=[["A", "381", "0.50", "0.22", "0.69"]])
    assert plotted_values(view) == {"columns": ["measure", "fraction", "low", "high"],
                                    "rows": [["A", "0.50", "0.22", "0.69"]]}
    view.rows *= 100
    assert plotted_values(view) is None
    view.rows = [["x" * 20000, "2", "0.50", "0.1", "0.9"]]
    assert plotted_values(view) is None

def test_attached_mark_and_its_original_rows_survive_correction_and_report(saved_csv):
    import json

    from grammosaic.app.report_narrative import report_evidence
    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.research.activities import read_source
    from grammosaic.research.cited_objects import cited_objects
    from grammosaic.research.code_views import read_findings
    from grammosaic.research.objects import CodeReference
    from grammosaic.research.records import SaveResearchRecord, read, read_records, save
    from grammosaic.research.report_judgments import ReportCitation, judgment_updates
    from grammosaic.storage.workspace import ArtifactRow, TaskRow

    _, service, owner, study, run, _ = saved_csv
    chart = save_chart(service, owner, study, run.id, command())
    selection = CodeReference(run_id=run.id, artifact_name=chart.name, selection_ids=["row-0"])
    snapshot = freeze_reference(service, owner, study, selection)
    ref = "result:selected-mark"
    receipt = {"research_id": study, "status": "ok", "tool": "workspace.reference",
               "data": {"value": snapshot}, "result_ref": ref}
    with service.database.session() as session:
        session.add(TaskRow(id="turn", research_id=study, kind="assistant", status="succeeded",
                            version=1, generation=1, payload={}))
        session.flush()
        session.add(ArtifactRow(task_id="turn", ref=ref, payload=receipt))
        session.commit()
    target, = cited_objects(receipt)
    assert target.selection_ids == ["row-0"]
    from grammosaic.research.evidence_trace import read_trace

    chart_reading = read_trace(service, owner, study, target)
    assert all(link.detail is None for link in chart_reading.inputs if link.role == "bound")
    rows = next(link.target for link in chart_reading.inputs if link.role == "bound")
    assert rows.row_indices == [0]
    origin = read_trace(service, owner, study, rows)
    assert origin.original["table"]["rows"] == [["B", "2", "g1"]]
    assert target in [link.target for link in origin.uses]
    row, = cited_objects(receipt, "/data/value/visual_selection/items/0/sources/0/selection/rows/0/1")
    assert (row.artifact_name, row.row_indices, row.column) == ("data.csv", [0], snapshot["visual_selection"]["items"][0]["sources"][0]["selection"]["columns"][1])
    assert cited_objects(receipt, "/input") == []
    cmd = SaveResearchRecord(operation_id="save-mark", record_type="finding", title="Marked group",
                             summary="An observation", content="Original interpretation", basis="program_fact",
                             evidence_refs=[ref], targets=[target.model_dump(mode="json")])
    for requested in (["row:1"], ["row-0", "row:1"]):
        other = target.model_copy(update={"selection_ids": requested})
        with pytest.raises(InvalidInputError, match="exact run") as rejected:
            save(service, owner, study, cmd.model_copy(update={"targets": [other]}))
        reader = json.loads(str(rejected.value).split("Read target: ")[1])
        assert reader == {
            "tool": "code.artifact",
            "arguments": {"run_id": run.id, "name": chart.name, "selection_ids": requested},
        }
    prior = save(service, owner, study, cmd)
    revised = save(service, owner, study, cmd.model_copy(update={
        "action": "correct", "supersedes": prior.id, "operation_id": "correct-mark",
        "content": "Corrected interpretation", "targets": [],
    }))
    assert read(service, owner, study, prior.id).status == "superseded"
    current = read(service, owner, study, revised.id)
    assert current.evidence_objects == current.targets == [target]
    assert read_source(service, owner, study, "record", revised.id) == current.model_dump(mode="json")
    finding, = read_findings(service, owner, study, run.id, chart.name)
    assert finding.code_targets == [target] and finding.claim.text == "Corrected interpretation"
    observed = {"tool": "research.record.read", "status": "ok", "data": {"value": current.model_dump(mode="json")}}
    cited = report_evidence("result:record#/data/value/content", observed, current.content).workbench_objects
    assert [(t.kind, t.id) for t in cited] == [("record", current.id), ("code", run.id)]
    assert cited[1] == target
    assert report_evidence("result:record#/data/value/id", observed, current.id).workbench_objects == []
    with service.database.session() as session:
        entries = read_records(session, service.owned(session, owner, study))
        old = ReportCitation(claim_path="p_0000000000000001", record_id=prior.id)
        new = ReportCitation(claim_path="p_0000000000000001", record_id=current.id)
        note = judgment_updates([old], entries)[old.key]
        assert (note.current_id, note.retired, note.summary) == (current.id, False, current.summary)
        assert judgment_updates([new], entries) == {}
        assert judgment_updates([], entries) == {}


@pytest.mark.parametrize("saved_csv", [b"category,value,group\nB,2,g1\nA,2,g2\n"], indirect=True)
def test_one_mark_in_reply_history_and_published_report_stays_local_on_revision(saved_csv):
    import html
    import json
    import re

    from grammosaic.app.report_narrative import report_evidence
    from grammosaic.app.reports import generate_report
    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.research.cited_objects import cited_objects
    from grammosaic.research.evidence_trace import read_trace
    from grammosaic.research.history_reading import activity_work
    from grammosaic.research.objects import CodeReference, RecordTarget
    from grammosaic.research.records import SaveResearchRecord, read, save, task_citation_index
    from grammosaic.research.report_content import ReportDraft
    from grammosaic.storage.workspace import ArtifactRow, ReportRow, TaskRow

    client, service, owner, study, run, _ = saved_csv
    ctx = service, owner, study
    first = save_chart(*ctx, run.id, command())
    revision = save_chart(*ctx, run.id, command(
        operation_id="second-edition", replaces=dict(run_id=run.id, artifact_name=first.name)
    ))
    mark = read_view(*ctx, run.id, first.name).selections[-1].id
    assert mark != "row-0"
    artifacts, targets = {}, []
    for name, selected in [(first.name, "row-0"), (first.name, mark), (revision.name, "row-0")]:
        address = CodeReference(run_id=run.id, artifact_name=name, selection_ids=[selected])
        value = freeze_reference(*ctx, address)
        ref = "result:" + hashlib.sha256(address.model_dump_json().encode()).hexdigest()
        artifacts[ref] = {
            "research_id": study, "result_ref": ref, "status": "ok", "tool": "workspace.reference",
            "data": {"value": value},
        }
        target, = cited_objects(artifacts[ref])
        targets.append(target)
    a, b, c = targets
    assert not a.overlaps(b) and not a.overlaps(c)
    ref, alternative, _ = artifacts
    claim = dict(text="The B group has a value of two.", basis="program_fact",
                 evidence_refs=[ref], qualification="")
    reply = {"text": claim["text"], "claims": [claim]}
    with service.database.session() as session:
        task = TaskRow(
            id="reply", research_id=study, kind="assistant", status="succeeded",
            version=1, generation=1, payload={"result": reply, "created_at": utc_now_iso()},
        )
        session.add(task)
        session.flush()
        for key, obj in artifacts.items():
            session.add(ArtifactRow(task_id=task.id, ref=key, payload=obj))
        session.flush()
        task.payload = {**task.payload, **task_citation_index(session, study, task.id, reply)}
        session.commit()
    finding = SaveResearchRecord(
        operation_id="first-claim", record_type="finding", title="The first interpretation",
        content="Synthetic interpretation", summary="Known comparison", basis="program_fact",
        targets=[a.model_dump(mode="json")], evidence_refs=[ref],
    )
    one = save(*ctx, finding)
    (quantity,) = one.quantity_readings
    assert quantity.values == {"point": "2"}
    assert quantity.context["target"] == a.model_dump(mode="json", exclude_none=True)
    trace = read_trace(*ctx, RecordTarget(kind="record", id=one.id))
    assert "为 2" in trace.original["quantities"][0]
    (source,) = [
        link.target for link in trace.inputs if link.target and link.target.column == "value"
    ]
    assert source.row_indices == [0] and source.artifact_name == "data.csv"
    two = save(*ctx, finding.model_copy(update={"operation_id": "second-claim", "title":"Independent use"}))
    task_read = read_trace(*ctx, RecordTarget(kind="task", id="reply"))
    assert [x.target for x in task_read.inputs if x.role == "cited"] == [a]
    work = activity_work(*ctx).research_path
    link, = next(f for f in work.findings if f.id == one.id).evidence
    assert (link.target.id, link.target.artifact_name, link.target.selection_ids) == (a.id, a.artifact_name, a.selection_ids)
    report = generate_report(
        service,
        owner,
        study,
        narrative=ReportDraft(
            title="Observed groups", blocks=[{"kind": "paragraph", "claims": [claim]}]
        ),
        evidence=[report_evidence(ref, artifacts[ref], artifacts[ref]["data"])],
    )
    links = [
        RecordTarget.model_validate(json.loads(html.unescape(key)))
        for key in re.findall('data-workbench-object="([^"]+)"', report.html)
    ]
    assert [target for target in links if target.artifact_name] == [a]
    assert report.html.count("核对数值和范围") == 1
    assert trace.original["quantities"][0] in report.html
    assert [target.id for target in links if not target.artifact_name] == [a.id]

    def uses(target):
        return {x.target.id for x in read_trace(*ctx, target).uses if x.role == "cited"}

    assert {one.id, two.id, "reply"} == uses(a)
    assert uses(b) == uses(c) == set()
    with service.database.session() as session:
        row = session.get(ReportRow, report.id)
        row.payload = {**row.payload, "publication": "published"}
        session.commit()
    assert {one.id, two.id, "reply", report.id} == uses(a)
    corrected = save(*ctx, finding.model_copy(update={
        "action": "correct", "supersedes": one.id, "operation_id": "replace-first",
        "targets": [b], "evidence_refs": [alternative],
    }))
    assert uses(a) == {two.id, "reply", report.id}
    assert uses(b) == {corrected.id}
    assert uses(c) == set()
    assert read(*ctx, one.id).evidence_objects == read(*ctx, two.id).evidence_objects == [a]
    assert read(*ctx, corrected.id).evidence_objects == [b]
    assert read_trace(*ctx, RecordTarget(kind="report", id=report.id)).inputs[0].target == a
    for obj, expected in [(a, [0]), (b, [1]), (c, [0])]:
        step = next(x.target for x in read_trace(*ctx, obj).inputs if x.role == "bound")
        assert step.row_indices == expected
        assert read_trace(*ctx, step).original["table"]["rows"][0][1] == "2"
    other = create(client)["id"]
    assert client.post(f"/api/researches/{other}/evidence/trace", json=a.model_dump()).status_code == 404


def test_frozen_mount_and_declared_records_are_different_for_each_output(saved_csv):
    from grammosaic.research.code import CodeCommand, execute
    from grammosaic.research.evidence_trace import read_trace
    from grammosaic.research.objects import RecordTarget

    _, service, owner, research, run, _ = saved_csv
    ctx = service, owner, research
    origin = dict(run_id=run.id, artifact_name="data.csv", kind="artifact")
    command = CodeCommand(
        title="Two independent products", language="python", operation_id="declared-calculation",
        files=[dict(name="raw", **origin)],
        code="""import csv
from pathlib import Path
with open('files/raw') as table:
    first = next(csv.DictReader(table))
Path('outputs/chosen.csv').write_text('value\\n'+first['value']+'\\n')
Path('outputs/control.csv').write_text('value\\n3\\n')
""",
        science_choices={
            "estimand": "First recorded value", "sample_selection":"First record only",
            "weighting":"One unit", "method":"Read value without transformation",
            "calculation_inputs":[{"name":"raw", "output":"chosen.csv", "row_indices":[0]}],
        },
    )
    result = execute(*ctx, command)
    assert result.status == "succeeded", result.error
    selected = RecordTarget(kind="code", id=result.id, artifact_name="chosen.csv")
    control = selected.model_copy(update={"artifact_name":"control.csv"})
    source = RecordTarget(kind="code", id=run.id, artifact_name="data.csv", row_indices=[0])
    assert [(x.role, x.target) for x in read_trace(*ctx, selected).inputs] == [("declared", source)]
    assert {x.role for x in read_trace(*ctx, control).inputs} == {"available","unknown"}
    assert [x.target for x in read_trace(*ctx, source).uses if x.role=="declared"] == [selected]
    other = source.model_copy(update={"row_indices":[1]})
    assert not any(x.role=="declared" for x in read_trace(*ctx, other).uses)


@pytest.mark.parametrize(
    "numerator", ["24", "24.0", "24.000", "24.5", "24.0000000000000001", "-1.0", "NaN"]
)
def test_saved_count_cells_keep_integral_csv_values_without_rounding(tmp_path, numerator):
    from grammosaic.research.code import read_table_selection
    from grammosaic.research.key_comparisons import KeyComparison, resolve_key_comparisons

    path = tmp_path / "counts.csv"
    path.write_text(f"observations\n{numerator}\n62.0\n0.5\n")
    cells = [
        dict(run_id="run", artifact_name=path.name, row_index=i, column="observations")
        for i in range(2)
    ]
    spec = KeyComparison(
        kind="proportion",
        scope="all",
        outcome="event",
        focal=dict(label="count", numerator=cells[:1], denominator=cells[1:]),
    )

    def load(run_id, name, indices):
        return read_table_selection(path, indices)

    if numerator in ("24", "24.0", "24.000"):
        (value,) = resolve_key_comparisons([spec], load)
        assert value.focal.numerator_count == 24
        assert value.focal.denominator_count == 62
    else:
        with pytest.raises(InvalidInputError, match="integer count"):
            resolve_key_comparisons([spec], load)
