"""A readable result and its exact checks, both from one frozen comparison."""

from decimal import Decimal
from html import escape
from itertools import groupby

from grammosaic.research.key_comparisons import (
    ComparisonRowCount,
    ResolvedComparisonGroup,
    ResolvedKeyComparison,
    ResolvedWeightedComparisonGroup,
    percent_text,
)
from grammosaic.research.objects import RecordTarget


def _table_rows(groups):
    """Only explicit cells in a single table identify a row selection."""
    tables = {}
    for group in groups:
        for part in (group.numerator, group.denominator):
            if isinstance(part, ComparisonRowCount):
                return None
            for cell in part:
                tables.setdefault((cell.run_id, cell.artifact_name), set()).add(cell.row_index)
    if len(tables) != 1:
        return None
    (((run_id, name), rows),) = tables.items()
    return RecordTarget(kind="code", id=run_id, artifact_name=name, row_indices=sorted(rows))


def _plotted_rows(table, charts):
    # A chart may share a CSV with other views. Its own rows, not the union
    # in the downloadable file, determine whether it can locate the records.
    required = set(table.row_indices)
    matches = []
    for chart in charts:
        source = chart["view_manifest"]["chart"]["source"]
        if (source["run_id"], source["artifact_name"]) != (table.id, table.artifact_name):
            continue
        # The selected marks must cover these rows exactly once, without
        # silently adding adjacent observations from a larger selection.
        marks = {
            key: rows
            for key, rows in chart["chart_marks"].items()
            if rows and not required.isdisjoint(rows)
        }
        covered = [row for rows in marks.values() for row in rows]
        if sorted(covered) == table.row_indices:
            matches.append(
                RecordTarget(
                    kind="code",
                    id=chart["run_id"],
                    artifact_name=chart["name"],
                    selection_ids=list(marks),
                )
            )
    return matches[0] if len(matches) == 1 else None


def _count_source(source):
    if isinstance(source, ComparisonRowCount):
        conditions = "，".join(f"{item.column} = {item.value}" for item in source.where)
        return f"{source.artifact_name}（{conditions or '全部记录'}）"
    return "、".join(
        f"{item.artifact_name} 第 {item.row_index + 1} 条「{item.column}」" for item in source
    )


def _groups(comparison):
    return [comparison.focal, *([comparison.reference] if comparison.reference else [])]


def _shared_context(item):
    """Share a printed heading, never infer shared members from equal totals."""
    comparison, record = item
    groups = []
    for group in _groups(comparison):
        denominator = group.denominator
        if (
            record is None
            and isinstance(group, ResolvedComparisonGroup)
            and isinstance(denominator, list)
            and len(denominator) == 1
            and isinstance(group.numerator, list)
            and len(group.numerator) == 1
            and group.numerator[0].row_index == denominator[0].row_index
        ):
            # One plot may encode an outcome per row, repeating each group's
            # total. Only the heading is common. Each row keeps both addresses.
            denominator = tuple(
                (cell.run_id, cell.artifact_name, cell.column)
                for cell in (group.numerator[0], denominator[0])
            )
        total = (group.denominator_weight if isinstance(group, ResolvedWeightedComparisonGroup)
                 else group.denominator_count)
        groups.append((group.label, denominator, total))
    return (
        record.id if record else None,
        comparison.kind, comparison.scope, comparison.weighting, comparison.member_source, groups,
    )


def _weight(number):
    """Mark rounding explicitly. Exact decimal cells remain in the disclosure."""
    compact = format(number, ".6g")
    if number == Decimal(compact):
        return compact
    return "≈" + compact


def _row(comparison, record, *, charts, link, attachments):
    from grammosaic.app.code_reports import render_weighted_sources

    def value(text, target, *, chart=False):
        if target:
            label = "在图中核对对应的原行" if chart else "核对原表记录"
        else:
            target, label = record, "查看比较依据"
        return link(target, label, reading=text) if target else escape(text)

    groups = _groups(comparison)
    cells, sources = [], []
    for group in groups:
        label = escape(group.label)
        rate = f"{percent_text(group.rate)}%"
        if isinstance(group, ResolvedComparisonGroup):
            counts = f"{group.numerator_count}/{group.denominator_count}"
            sources.append(
                f"<li>{label}　分子取自{escape(_count_source(group.numerator))}，"
                f"分母取自{escape(_count_source(group.denominator))}。</li>"
            )
        else:
            counts = f"权重和 {_weight(group.numerator_weight)}/{_weight(group.denominator_weight)}"
        cells.append((label, value(rate, _table_rows([group])) + f"<small>{counts}</small>"))
    if comparison.difference is not None:
        table = _table_rows(groups)
        chart = _plotted_rows(table, charts) if table else None
        change = percent_text(comparison.difference, signed=True) + " 个百分点"
        cells.append(("前者减后者", value(change, chart or table, chart=bool(chart))))

    if comparison.weighting:
        details = render_weighted_sources(comparison, attachments)
    else:
        details = (
            "<details><summary>计算与原表位置</summary>"
            f"<p>{escape(comparison.caption)}</p><ul>" + "".join(sources) + "</ul></details>"
        )
    return escape(comparison.outcome), cells, details


def _reading(items, **context):
    first = items[0][0]
    scope = first.scope.rstrip("。，；：")
    if first.weighting:
        scope += "。加权方式为" + first.weighting.rstrip("。，；：")
    population = f'<p class="comparison-scope">{escape(scope)}。</p>'
    rows = [_row(c, target, **context) for c, target in items]
    if len(rows) == 1:
        outcome, cells, details = rows[0]
        values = "".join(f"<div><dt>{name}</dt><dd>{v}</dd></div>" for name, v in cells)
        return (
            f'<div class="comparison-reading"><p class="comparison-outcome">{outcome}</p>'
            f"<dl>{values}</dl>{population}{details}</div>"
        )

    headers = "".join(f'<th scope="col">{name}</th>' for name, _ in rows[0][1])
    body, checks = [], []
    for outcome, cells, details in rows:
        values = "".join(f"<td>{value}</td>" for _, value in cells)
        body.append(f'<tr><th scope="row">{outcome}</th>{values}</tr>')
        checks.append(details.replace("</summary>", f"　{outcome}</summary>", 1))
    return (
        f'<div class="comparison-reading">{population}'
        f'<table class="comparison-results"><thead><tr><th scope="col">比较项</th>{headers}'
        "</tr></thead><tbody>" + "".join(body) + "</tbody></table>" + "".join(checks) + "</div>"
    )


def render_comparisons(selected, *, charts, link, attachments, identify=None):
    """Group adjacent outcomes at one use, never across separate claims or figures."""
    html = []
    for _, adjacent in groupby(selected, key=_shared_context):
        items = list(adjacent)
        reading = _reading(items, charts=charts, link=link, attachments=attachments)
        if identify:
            reading = f'<div id="{identify(items)}">{reading}</div>'
        html.append(reading)
    return "".join(html)


def render_comparison(comparison: ResolvedKeyComparison, *, charts, link, attachments, record=None):
    return render_comparisons(
        [(comparison, record)], charts=charts, link=link, attachments=attachments
    )
