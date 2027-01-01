"""Freeze actual open-code products into independently readable saved reports."""

import base64
import csv
import hashlib
import json
from html import escape
from io import StringIO

from grammosaic.research.code import artifact_replacements, calculation_input, read_run
from grammosaic.research.report_content import ReportContentError
from grammosaic.research.report_products import selected_products

FIGURE_MEDIA_TYPES = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/svg+xml",
        "text/html",
    }
)


def validate_current_artifacts(
    service, owner, research_id, selections, *, evidence=(), session=None
):
    selections = list(selections)
    selections.extend(
        (item.value["run_id"], item.value["name"])
        for item in evidence
        if item.tool == "code.artifact"
        and isinstance(item.value, dict)
        and item.value.get("run_id")
        and item.value.get("name")
    )
    if not selections:
        return
    replacements = artifact_replacements(
        service, owner, research_id, {run_id for run_id, _ in selections}, session=session
    )
    for run_id, name in selections:
        replacement = replacements.get((run_id, name))
        if replacement is not None:
            raise ReportContentError(
                f"代码产物 {run_id}/{name} 已被替代。请用 code.artifact 读取已采用的 "
                f"run_id={replacement.run_id}、name={replacement.name}，"
                "按最终读件核对报告正文与引用。"
            )


def collect_artifacts(service, owner, research_id, narrative, *, evidence=()):
    products = list(selected_products(narrative))
    selections = [(item.run_id, item.name) for item in products if item.kind == "artifact"]
    validate_current_artifacts(service, owner, research_id, selections, evidence=evidence)
    saved = []
    seen = set()
    chart_tables = {}
    visualizations = {}
    for item in products:
        if item.kind == "artifact":
            key = (item.run_id, item.name)
            if key in seen:
                continue
            seen.add(key)
            run = read_run(service, owner, research_id, item.run_id)
            if run.status != "succeeded":
                raise ReportContentError("报告中的代码产物需来自成功完成的运行。")
            artifact = next((a for a in run.artifacts if a.name == item.name), None)
            source_metadata = {}
            if artifact and artifact.view:
                from grammosaic.research.code_figures import render_view_svg
                from grammosaic.research.code_views import chart_source_rows, read_view

                resolved = read_view(service, owner, research_id, run.id, item.name)
                # In a report the comparison is typeset next to its claim or
                # figure. Leave the independently downloaded chart untouched.
                plot = resolved.model_copy(update={"resolved_key_comparisons": []})
                content = render_view_svg(plot).encode()
                media = "image/svg+xml"
                chart_source = resolved.chart.source
                source_run = (
                    run if chart_source.run_id == run.id
                    else read_run(service, owner, research_id, chart_source.run_id)
                )
                table = next(
                    a for a in source_run.artifacts if a.name == chart_source.artifact_name
                )
                interval = resolved.chart.measure if resolved.interval_guide else None
                fields = list(
                    dict.fromkeys(
                        field
                        for field in (
                            resolved.chart.x,
                            resolved.chart.y,
                            resolved.chart.group,
                            resolved.chart.lower,
                            resolved.chart.upper,
                            resolved.chart.point_key,
                            *resolved.chart.numerator_columns,
                            *resolved.chart.denominator_columns,
                            interval.fit_count_column if interval else None,
                            interval.average_count_column if interval else None,
                        )
                        if field
                    )
                )
                source_key, selected = _plot_table(resolved, source_run.id, table, fields)
                if source_key not in chart_tables:
                    chart_tables[source_key] = selected
                    source_metadata["chart_data"] = selected
                source_metadata = {
                    **source_metadata,
                    "chart_data_key": source_key,
                    "chart_data_columns": fields,
                    "chart_marks": {
                        mark.id: chart_source_rows(resolved.chart, mark)
                        for mark in resolved.selections
                    },
                    "view_manifest": resolved.original_manifest(),
                    "source_sha256": artifact.sha256,
                    "chart_source_sha256": table.sha256,
                }
                if resolved.resolved_key_comparisons:
                    source_metadata["chart_comparisons"] = [
                        c.model_dump(mode="json") for c in resolved.resolved_key_comparisons
                    ]
            else:
                content, saved_artifact = calculation_input(
                    service, owner, research_id, item.run_id, item.name
                )
                media = saved_artifact.media_type
            saved.append(
                {
                    "run_id": run.id,
                    "name": item.name,
                    "media_type": media,
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "content_base64": base64.b64encode(content).decode(),
                    # The immutable owned execution remains the authority for
                    # numerical inputs, which can contain entire predictive draws.
                    # Repeating them per figure can make a small report hundreds
                    # of megabytes. Freeze the code/provenance and figure bytes;
                    # retain an exact read reference for the original inputs.
                    "execution": {
                        **run.model_dump(mode="json", exclude={"inputs"}),
                        "inputs_reference": {
                            "run_id": run.id,
                            "url": f"/api/researches/{research_id}/code-runs/{run.id}",
                            "field": "inputs",
                        },
                    },
                    **source_metadata,
                }
            )
        else:
            figure = item
            from grammosaic.research.visualization_figures import render_visualization_svg
            from grammosaic.research.visualizations import read, summary

            key = figure.saved_view_key()
            if key in seen:
                continue
            seen.add(key)
            if figure.visualization_id not in visualizations:
                visualizations[figure.visualization_id] = read(
                    service, owner, research_id, figure.visualization_id
                )
            value = visualizations[figure.visualization_id]
            content = render_visualization_svg(
                value, figure.reading, figure.object_keys or None
            ).encode()
            saved.append(
                {
                    "visualization_key": key,
                    # The saved owned view is the authority for its population and
                    # topology. Several report readings reuse it in this call;
                    # freeze only metadata, the exact selection and SVG bytes.
                    "visualization": {
                        **summary(value).model_dump(mode="json", exclude={"initial_object_keys"}),
                        "read_assets_id": value.data.read_assets_id,
                    },
                    "visualization_reference": {
                        "kind": "visualization",
                        "visualization_id": figure.visualization_id,
                        "object_keys": figure.object_keys,
                        "reading": figure.reading or value.view,
                        "url": f"/api/researches/{research_id}/visualizations/{value.id}",
                    },
                    "name": value.title,
                    "media_type": "image/svg+xml",
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "content_base64": base64.b64encode(content).decode(),
                }
            )
    _name_plot_downloads(chart_tables.values(), reserved=(item["name"] for item in saved))
    return saved


def _plot_table(view, run_id, table, fields):
    """Share only identical projections. Never cross one plot's rows with another's fields."""
    from grammosaic.research.chart_reading import linked_group_sizes

    positions = [view.columns.index(field) for field in fields]
    selected = sorted(zip(view.row_indices, view.rows, strict=True))
    indices = [index for index, _ in selected]
    rows = [[row[i] for i in positions] for _, row in selected]
    data = {
        "run_id": run_id, "name": table.name, "sha256": table.sha256,
        "columns": fields, "row_indices": indices, "rows": rows,
    }
    # Membership and a validated fraction are distinct claims. In particular,
    # a free-text weighting note cannot certify the arithmetic of a rate.
    counts = []
    count_kind = None
    if view.group_rates:
        cells = view.group_rates.cells
        count_kind = "count_columns"
        extra = ["verified_numerator", "verified_denominator"]
    elif cells := linked_group_sizes(view):
        count_kind = "member_columns"
        extra = ["linked_numerator_rows", "linked_denominator_rows"]
    if count_kind:
        for index in indices:
            cell = cells[index]
            counts.append((str(cell.count), str(cell.total)))
        names = {field.casefold() for field in fields}
        while names.intersection(extra):
            extra = ["_" + name for name in extra]
        data[count_kind] = extra
        data["columns"] = [*fields, *extra]
        for row, pair in zip(rows, counts, strict=True):
            row.extend(pair)
    # Identical source cells may represent different verified counts (1/2 vs 2/4).
    identity = [run_id, table.name, table.sha256, sorted(fields), indices, count_kind, counts]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest(), data


def _name_plot_downloads(tables, *, reserved=()):
    used = {name.rsplit("/", 1)[-1].casefold() for name in reserved}
    for number, data in enumerate(tables, 1):
        name = data["name"].rsplit("/", 1)[-1]
        filename = "plotted-" + name
        if filename.casefold() in used or len(filename.encode()) > 240:
            stem = name.rsplit(".", 1)[0].encode()[:200].decode(errors="ignore")
            filename = f"plotted-{number}-{stem}.csv"
            while filename.casefold() in used:
                number += 1
                filename = f"plotted-{number}-{stem}.csv"
        data["download_name"] = filename
        used.add(filename.casefold())


def render_saved_artifact(
    item, caption="", *, anchor=None, chart_tables=None, rendered_chart_tables=None,
    described_by=None,
):
    media = item["media_type"]
    data = item["content_base64"]
    title = escape(caption or item["name"])
    if media in {"image/png", "image/jpeg", "image/webp"}:
        body = f'<img alt="{title}" style="max-width:100%" src="data:{media};base64,{data}">'
    elif media == "image/svg+xml":
        if "view_manifest" in item or "visualization_key" in item:
            from grammosaic.app.report_fonts import with_plot_font

            data = base64.b64encode(with_plot_font(base64.b64decode(data))).decode()
        elif item.get("run_id") and item.get("sha256"):
            from grammosaic.app.report_fonts import with_artifact_font

            original = base64.b64decode(data)
            if hashlib.sha256(original).hexdigest() == item["sha256"]:
                data = base64.b64encode(with_artifact_font(original)).decode()
        body = f'<img alt="{title}" style="max-width:100%" src="data:image/svg+xml;base64,{data}">'
    elif media == "text/html":
        source = base64.b64decode(data).decode("utf-8")
        policy = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"
        source = (
            '<meta http-equiv="Content-Security-Policy" content="'
            + escape(policy, quote=True)
            + '">'
            + source
        )
        body = (
            f'<iframe title="{title}" sandbox="" style="width:100%;height:420px;border:0" '
            f'srcdoc="{escape(source, quote=True)}"></iframe>'
        )
    else:
        # Source tables and numerical draws are supporting files, not prose.
        # Embed their original bytes so the exported report remains self-contained.
        location = f' id="{escape(anchor, quote=True)}"' if anchor else ""
        return (
            f'<p class="report-attachment"{location}><a download="'
            + escape(item["name"], quote=True)
            + '" href="data:'
            + escape(media, quote=True)
            + ";base64,"
            + data
            + '">下载：'
            + title
            + "</a></p>"
        )
    source = ""
    if "chart_data_key" in item:
        key = item["chart_data_key"]
        data = (chart_tables or {}).get(key) or item.get("chart_data")
        if data is None:
            raise ReportContentError("报告图表缺少已保存的实际绘图数据。")
        anchor = "report-chart-data-" + key
        chart = item["view_manifest"]["chart"]
        axis_fields = (
            (("横轴", "y_label"), ("纵轴", "x_label"))
            if chart.get("kind") in {"bar", "point_interval"}
            else (("横轴", "x_label"), ("纵轴", "y_label"))
        )
        axes = [
            name + "：" + escape(chart[field]) for name, field in axis_fields if chart.get(field)
        ]
        # Chart-level column roles are declarations. An aggregate can give
        # groups equal weight even when its source lists counts of languages.
        reading = ["；".join(axes)] if axes else []
        measure = chart.get("measure") or {}
        weighting = (measure.get("weighting") or "").strip()
        if weighting:
            reading.append("计权方式　" + escape(weighting))
        if contributions := chart.get("contributions"):
            if weight := contributions.get("weight"):
                reading.append(
                    "按成员表的「" + escape(weight) + "」列加权。成员数与权重和分别计算。"
                )
            elif not weighting:
                reading.append("组内每种语言等权")
        for field, label in (("numerator_columns", "分子"), ("denominator_columns", "分母")):
            if fields := chart.get(field):
                reading.append("制图时标为" + label + "的列　" + "、".join(map(escape, fields)))
        if chart.get("kind") == "point_interval":
            for role, label in (
                ("fit_count_column", "拟合样本数所在列"),
                ("average_count_column", "取平均的样本数所在列"),
            ):
                column = measure.get(role)
                if column and column in data["columns"]:
                    reading.append(label + "　" + escape(column))
        source = '<p class="plot-origin">绘图原表　' + escape(data["name"]) + "</p>"
        description = "<br>".join(reading)
        if rendered_chart_tables is not None and key in rendered_chart_tables:
            source += '<details><summary>本图的读法与数据</summary>'
            source += (f"<p>{description}</p>" if description else "")
            source += f'<a href="#{anchor}">查看本图共用的原始绘图数据与下载</a></details>'
        else:
            if rendered_chart_tables is not None:
                rendered_chart_tables.add(key)
            source += render_chart_data(data, anchor, description)
    description = f' aria-describedby="{escape(described_by, quote=True)}"' if described_by else ""
    return (
        f"<figure{description}>" + body + "<figcaption>" + title + "</figcaption>"
        + source + "</figure>"
    )


def render_chart_data(data, anchor, description=""):
    """Expose only selected plotted values, with exact original CSV row identities."""
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    row_column = "source_row_index"
    names = {column.casefold() for column in data["columns"]}
    while row_column in names:
        row_column = "_" + row_column
    writer.writerow([row_column, *data["columns"]])
    writer.writerows(
        [index, *row] for index, row in zip(data["row_indices"], data["rows"], strict=True)
    )
    encoded = base64.b64encode(stream.getvalue().encode()).decode()
    headers = ["原数据行索引（从0开始）", *data["columns"]]
    counts = ""
    if fields := data.get("count_columns"):
        counts = (
            f"<p>{escape(fields[0])} 和 {escape(fields[1])} 分别是核验后的分子和分母计数，"
            "由图表绑定的记录或单元格得到。</p>"
        )
    elif fields := data.get("member_columns"):
        counts = (
            f"<p>{escape(fields[0])} 和 {escape(fields[1])} 分别是分子和分母关联的原表行数。"
            "两列用于核对成员范围。零行只表示关联的分子记录为空。加权结果仍须按原计算方法读取。</p>"
        )
    return (
        f'<details id="{anchor}"><summary>本图实际绘图数据与下载</summary>'
        + (f"<p>{description}</p>" if description else "")
        + "<p>原文件："
        + escape(data["name"])
        + "；原运行："
        + escape(data["run_id"])
        + "。原表只摘录报告所选图使用的行和列。"
        + "</p>"
        + counts
        + '<p><a download="'
        + escape(data.get("download_name", "plotted-" + data["name"]), quote=True)
        + '" href="data:text/csv;charset=utf-8;base64,'
        + encoded
        + '">下载实际绘图数据 CSV</a></p>'
        + '<div class="chart-data-table"><table><thead><tr>'
        + "".join("<th>" + escape(field) + "</th>" for field in headers)
        + "</tr></thead><tbody>"
        + "".join(
            "<tr><th>"
            + str(index)
            + "</th>"
            + "".join("<td>" + escape(value) + "</td>" for value in row)
            + "</tr>"
            for index, row in zip(data["row_indices"], data["rows"], strict=True)
        )
        + "</tbody></table></div></details>"
    )


def render_weighted_sources(comparison, attachments, downloads):
    rows = []
    files = {}
    labels = {}
    for group in (comparison.focal, comparison.reference):
        if group is None:
            continue
        for role, cells in (("分子", group.numerator), ("分母", group.denominator)):
            for cell in cells:
                key = cell.run_id, cell.artifact_name
                if key not in files:
                    labels[key] = f"原表 {len(files) + 1}（{cell.artifact_name}）"
                table = files.setdefault(key, {})
                table[(cell.row_index, cell.column)] = cell.value
                rows.append(
                    (group.label, role, labels[key], str(cell.row_index), cell.column, cell.value)
                )
    links = []
    for (run_id, name), values in files.items():
        anchor = attachments.get((run_id, name))
        label = escape(labels[(run_id, name)])
        if anchor:
            links.append(f'<a href="#{anchor}">转到{label}的下载位置</a>')
            continue
        stream = StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(["run_id", "artifact_name", "row_index", "column", "value"])
        writer.writerows(
            (run_id, name, row, column, value) for (row, column), value in values.items()
        )
        encoded = base64.b64encode(stream.getvalue().encode()).decode()
        # A second comparison can cite different cells of the same named table.
        # Disambiguate only the exported slice, never the frozen source name.
        filename = f"cited-{name}"
        number = 1
        while filename.casefold() in downloads:
            number += 1
            filename = f"cited-{number}-{name}"
        downloads.add(filename.casefold())
        links.append(
            f'<a download="{escape(filename, quote=True)}" '
            f'href="data:text/csv;charset=utf-8;base64,{encoded}">'
            f"下载{label}中引用的单元格</a>"
        )
    return (
        "<details><summary>加权比较的原表依据</summary><p>" + escape(comparison.caption) + "</p>"
        '<p>数据行从 0 开始，不含表头。</p><div class="chart-data-table"><table><thead><tr>'
        + "".join(
            "<th>" + field + "</th>" for field in ("组别", "用途", "原表", "数据行", "列名", "原值")
        )
        + "</tr></thead><tbody>"
        + "".join(
            "<tr>" + "".join("<td>" + escape(v) + "</td>" for v in row) + "</tr>" for row in rows
        )
        + "</tbody></table></div><p>"
        + "，".join(links)
        + "</p></details>"
    )
