"""A readable result and its exact checks, both from one frozen comparison."""

from html import escape

from grammosaic.research.key_comparisons import (
    ComparisonRowCount,
    ResolvedComparisonGroup,
    ResolvedKeyComparison,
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


def render_comparison(comparison: ResolvedKeyComparison, *, charts, link, attachments, record=None):
    """Keep the population, estimand and reading scale outside the disclosure."""
    from grammosaic.app.code_reports import render_weighted_sources

    def value(text, target, *, chart=False):
        if target:
            label = "在图中核对对应的原行" if chart else "核对原表记录"
        else:
            target, label = record, "查看比较依据"
        return link(target, label, reading=text) if target else escape(text)

    groups = [comparison.focal]
    if comparison.reference:
        groups.append(comparison.reference)
    cells, sources = [], []
    for group in groups:
        label = escape(group.label)
        rate = f"{percent_text(group.rate)}%"
        counts = ""
        if isinstance(group, ResolvedComparisonGroup):
            counts = f"<small>{group.numerator_count}/{group.denominator_count}</small>"
            sources.append(
                f"<li>{label}　分子取自{escape(_count_source(group.numerator))}，"
                f"分母取自{escape(_count_source(group.denominator))}。</li>"
            )
        cells.append(
            f"<div><dt>{label}</dt><dd>{value(rate, _table_rows([group]))}{counts}</dd></div>"
        )
    if comparison.difference is not None:
        table = _table_rows(groups)
        chart = _plotted_rows(table, charts) if table else None
        change = percent_text(comparison.difference, signed=True) + " 个百分点"
        cells.append(
            '<div class="contrast"><dt>前者减后者</dt>'
            f"<dd>{value(change, chart or table, chart=bool(chart))}</dd></div>"
        )

    scope = comparison.scope.rstrip("。，；：")
    if comparison.weighting:
        scope += "。加权方式为" + comparison.weighting.rstrip("。，；：")
        details = render_weighted_sources(comparison, attachments)
    else:
        details = (
            "<details><summary>计算与原表位置</summary>"
            f"<p>{escape(comparison.caption)}</p><ul>" + "".join(sources) + "</ul></details>"
        )
    return (
        '<div class="comparison-reading">'
        f'<p class="comparison-outcome">{escape(comparison.outcome)}</p>'
        "<dl>" + "".join(cells) + "</dl>"
        f'<p class="comparison-scope">{escape(scope)}。</p>' + details + "</div>"
    )
