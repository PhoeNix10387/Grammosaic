"""Pure SVG rendering of the resolved original records used by the workbench."""

from math import ceil, floor, isfinite, log10, ulp
from sys import float_info

from grammosaic.research.chart_reading import interval_guide, value_axis
from grammosaic.research.code_views import ResolvedCodeView, ViewChart
from grammosaic.research.visual_style import PLOT, category_scale


def _group_colors(chart: ViewChart, groups):
    if not chart.group:
        return {"": PLOT["estimate"]}
    return category_scale(groups, chart.color_namespace, chart.group_keys)


def _legend_mark(x, y, kind, color):
    if kind == "bar":
        mark = f'<rect x="4" y="2" width="10" height="8" fill="{color}"/>'
    else:
        mark = ""
        if kind in {"line", "point_interval"}:
            path = "M0 6H18" if kind == "line" else "M1 2V10M1 6H17M17 2V10"
            mark = f'<path d="{path}" stroke="{color}" stroke-width="1.5"/>'
        mark += f'<circle cx="9" cy="6" r="3.5" fill="{color}"/>'
    return f'<g transform="translate({x:g} {y - 10:g})" data-role="legend-mark">{mark}</g>'


def _label_width(value):
    return sum(4 if char.isspace() else 13 if ord(char) > 255 else 7 for char in value)


def _label_lines(label, width):
    """Wrap full labels, including CJK and words wider than their column."""
    import re

    lines, line = [], ""
    for token in re.findall(r"[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*|\s+|.", label):
        for part in token if _label_width(token) > width else [token]:
            if line and _label_width(line) + _label_width(part) > width:
                lines.append(line.rstrip())
                line = ""
            if not line and not part.strip():
                continue
            line += part
    if line:
        lines.append(line.rstrip())
    return lines or [""]


def _svg_text(x, y, lines, *, anchor="start", size=13, color=PLOT["text"], role=""):
    from html import escape

    return (
        f'<text x="{x:.2f}" y="{y:.2f}" text-anchor="{anchor}" font-size="{size}" '
        f'fill="{color}" data-role="{role}">'
        + "".join(
            f'<tspan x="{x:.2f}" dy="{18 if index else 0}">{escape(line)}</tspan>'
            for index, line in enumerate(lines)
        )
        + "</text>"
    )


def _comparison_captions(view, bottom, width):
    bits = []
    for item in view.resolved_key_comparisons:
        lines = _label_lines(item.caption, width - 48)
        bits.append(_svg_text(24, bottom + 16, lines, size=12, role="key-comparison"))
        bottom += len(lines) * 18 + 4
    return bits, bottom


def _axis_domain(values, *, zero_baseline=False):
    if not values:
        return 0.0, 1.0
    low, high = min(values), max(values)
    if zero_baseline:
        return min(0.0, low), 1.0 if low == high == 0 else max(0.0, high)
    padding = (abs(low) or 1) * 0.05 if low == high else high * 0.05 - low * 0.05
    padding = max(ulp(0.0), padding)
    return max(-float_info.max, low - padding), min(float_info.max, high + padding)


def _axis_scale(domain, start, end):
    low, high = domain
    divisor = 1 if isfinite(high - low) else 2
    base = low / divisor
    span = high / divisor - base

    def scale(value):
        return start + (value / divisor - base) / span * (end - start)

    return scale


def _axis_number(value):
    if abs(value) >= 1e21 or value != 0 and float(f"{value:.3f}") == 0:
        mantissa, exponent = f"{value:.3e}".split("e")
        return f"{mantissa.rstrip('0').rstrip('.')}e{int(exponent)}"
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _axis_ticks(domain, divisions=4):
    low, high = domain
    raw = high / divisions - low / divisions
    unit = 10.0 ** floor(log10(raw)) if raw > 0 and isfinite(raw) else 0.0
    step = min((n * unit for n in (1, 2, 2.5, 5, 10)), key=lambda v: abs(v - raw))
    if step and max(abs(low / step), abs(high / step)) < 2**53:
        values = [i * step for i in range(ceil(low / step - 1e-10), floor(high / step + 1e-10) + 1)]
    else:
        values = []
    if not values:
        values = list(dict.fromkeys(
            low * (1 - i / divisions) + high * (i / divisions) for i in range(divisions + 1)
        ))
    positions = {}
    for value in values:
        label = _axis_number(value) if value else "0"
        positions.setdefault(label, []).append(value)
    ticks = [(values[(len(values) - 1) // 2], label) for label, values in positions.items()]
    span = f"坐标轴跨度 {_axis_number(high - low)}" if len(ticks) < len(values) else None
    return ticks, span


def _finish_figure(view, bits, cursor, description):
    from html import escape

    captions, cursor = _comparison_captions(view, cursor, 960)
    bits.extend(captions)
    height = cursor + 16
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 {height}" '
        'font-family="Arial, sans-serif" role="img">'
        f"<title>{escape(view.title)}</title><desc>{escape(description)}</desc>"
        f'<rect width="960" height="{height}" fill="{PLOT["surface"]}"/>' + "".join(bits) + "</svg>"
    )


def _render_composition(view, bits, heading_y, categories, groups, colors):
    from html import escape

    c, partition = view.chart, view.group_rates
    xi, gi = view.columns.index(c.x), view.columns.index(c.group)
    by_key = {(row[xi], row[gi]): i for i, row in enumerate(view.rows)}
    heading = _label_lines(c.x_label or c.x, 226)
    bits.append(_svg_text(24, heading_y, heading, role="category-axis"))
    heading_y += 18 * (len(heading) - 1)
    left, width = 268, 574
    for tick in range(0, 101, 25):
        bits.append(_svg_text(left + width * tick / 100, heading_y, [f"{tick}%"],
                              anchor="middle", role="tick"))
    bits.append(_svg_text(936, heading_y, ["组内总数"], anchor="end"))
    cursor = heading_y + 14
    for category in categories:
        lines = _label_lines(c.category_labels.get(category, category), 226)
        height = max(len(lines) * 18 + 16, 52)
        center = cursor + height / 2
        bits.append(f'<path d="M24 {cursor}H936" stroke="{PLOT["grid"]}"/>')
        bits.append(_svg_text(24, center + 5 - (len(lines)-1)*9, lines, role="category"))
        total = partition.cells[by_key[category, groups[0]]].total
        bits.append(_svg_text(936, center + 5, [str(total)], anchor="end", role="total"))
        offset = 0
        for group in groups:
            i = by_key[category, group]
            count = partition.cells[i].count
            start = left + width * offset / total
            span = width * count / total
            color = colors[group]
            name = c.group_labels.get(group, group)
            tooltip = f"{c.category_labels.get(category, category)}，{name}，{count}/{total}"
            bits.append(
                f'<g data-source-row="{view.row_indices[i]}" data-role="segment">'
                f"<title>{escape(tooltip)}</title>"
                f'<rect x="{start:.3f}" y="{center - 15}" width="{span:.3f}" '
                f'height="30" fill="{color}"/>'
            )
            if span >= 14 + 8 * len(str(count)):
                bits.append(_svg_text(start + span / 2, center + 5, [str(count)], size=14,
                                      anchor="middle", color=_count_ink(color), role="count"))
            bits.append("</g>")
            offset += count
        cursor += height
    note = "每行合计为 100%，段长表示组内比例，数字表示成员数。"
    if partition.unit:
        note += f"计数单位为 {partition.unit}。"
    lines = _label_lines(note, 902)
    bits.append(_svg_text(24, cursor + 16, lines, role="composition-note"))
    return _finish_figure(view, bits, cursor + len(lines)*18, note)


def _count_ink(color):
    # Choose light or dark text by the displayed fill, independent of category identity.
    rgb = (int(color[i:i+2], 16) / 255 for i in (1, 3, 5))
    linear = (x / 12.92 if x < .04045 else ((x + .055) / 1.055) ** 2.4 for x in rgb)
    brightness = sum(v * w for v, w in zip(linear, (.2126, .7152, .0722), strict=True))
    return PLOT["surface"] if brightness < .22 else "#101922"


def _render_categorical_svg(view):
    """One horizontal lane per saved row, grouped under its original category.

    Horizontal labels and a flowing legend keep adjustment stages and long
    contrasts readable. Only geometry changes: no estimates, uncertainty levels
    or additional comparisons are computed or inferred.
    """
    from html import escape

    c = view.chart
    col = {name: index for index, name in enumerate(view.columns)}
    categories = list(dict.fromkeys([*c.category_order, *(r[col[c.x]] for r in view.rows)]))
    groups = (
        list(dict.fromkeys([*c.group_order, *(r[col[c.group]] for r in view.rows)]))
        if c.group
        else [""]
    )
    colors = _group_colors(c, groups)
    fields = (c.y,) if c.kind == "bar" else (c.y, c.lower, c.upper)
    values = [float(row[col[field]]) for row in view.rows for field in fields]
    guide = view.interval_guide or interval_guide(c, view.columns, view.rows)
    equality = guide.equality if guide else None
    reference = equality if equality is not None else 0
    if equality is not None:
        values.append(equality)
    limit = None
    if c.kind == "bar" and c.measure:
        limit = {"percent":100, "fraction":1}.get(c.measure.unit)
    domain = _axis_domain(values, zero_baseline=c.kind == "bar")
    ticks, axis_span = _axis_ticks(domain)
    if limit and all(0 <= v <= limit for v in values):
        domain = (0, limit)
        ticks = [(i * limit / 4, f"{i*limit/4:g}") for i in range(5)]
        axis_span = None
    longest_tick = 7 * max(len(label) for _, label in ticks)
    left, right = 300, min(910, 952 - longest_tick / 2)
    rates = view.group_rates
    fractions = []
    if rates and not rates.partition:
        fractions = [f"{cell.count}/{cell.total}" for cell in rates.cells]
        right = min(right, 902 - 9 * max(map(len, fractions)))
    if guide:
        right = min(right, 726)
    x = _axis_scale(domain, left, right)
    show_zero = domain[0] <= reference <= domain[1]
    if longest_tick > (right - left) / 4:
        ticks, _ = _axis_ticks(domain, divisions=2)
    if (c.kind == "bar" or equality is not None) and all(tick != reference for tick, _ in ticks):
        baseline = x(reference)
        ticks = sorted(
            [
                (tick, label)
                for tick, label in ticks
                if abs(x(tick) - baseline) > 7 * len(label) / 2 + 12
            ]
            + [(reference, str(reference))]
        )

    title_lines = _label_lines(view.title, 880 * 13 / 17)
    bits = [_svg_text(24, 28, title_lines, size=17, role="title")]
    heading_y = 28 + len(title_lines) * 18 + 10
    if c.group and c.show_legend:
        # Two bounded columns; each legend row reserves its full wrapped height.
        for start in range(0, len(groups), 2):
            entries = groups[start : start + 2]
            wrapped = [_label_lines(c.group_labels.get(group, group), 400) for group in entries]
            for column, (group, lines) in enumerate(zip(entries, wrapped, strict=True)):
                legend_x = 35 + column * 455
                color = colors[group]
                bits.append(_legend_mark(legend_x - 9, heading_y, c.kind, color))
                bits.append(_svg_text(legend_x + 12, heading_y, lines, role="legend"))
            heading_y += max(map(len, wrapped)) * 18 + 10
    if rates and rates.partition:
        return _render_composition(view, bits, heading_y, categories, groups, colors)
    category_axis_lines = _label_lines(c.x_label or c.x, 250)
    metric_lines = _label_lines(value_axis(c), right - left)
    if axis_span:
        metric_lines.append(axis_span)
    top = heading_y + max(len(category_axis_lines), len(metric_lines)) * 18 + 14
    bits.append(_svg_text(24, heading_y, category_axis_lines, role="category-axis"))
    bits.append(
        _svg_text((left + right) / 2, heading_y, metric_lines, anchor="middle", role="value-axis")
    )
    cursor = top
    if guide:
        bits.append(_svg_text(934, top - 8, ["估计值　" + guide.interval],
                              anchor="end", size=12, color=PLOT["muted"], role="estimate-label"))
    by_category = {category: [] for category in categories}
    for index, row in enumerate(view.rows):
        by_category[row[col[c.x]]].append((index, row))
    group_order = {group: i for i, group in enumerate(groups)}
    marks = []
    step = 23
    if guide:
        panel = [
            _label_lines(f"{item.estimate}　{item.endpoints}", 196) for item in guide.rows
        ]
        step = 36 + max(len(lines) for lines in panel)*18
    for category_index, category in enumerate(categories):
        members = by_category[category]
        if c.group:
            members.sort(key=lambda item: group_order[item[1][col[c.group]]])
        lines = _label_lines(c.category_labels.get(category, category), 250)
        block_height = max(len(lines) * 18 + 16, len(members) * step + 16)
        if category_index % 2 == 0:
            bits.append(
                f'<rect x="16" y="{cursor:.2f}" width="920" height="{block_height:.2f}" '
                f'fill="{PLOT["grid"]}" fill-opacity="0.45" data-role="category-band"/>'
            )
        center = cursor + block_height / 2
        bits.append(_svg_text(24, center - (len(lines) - 1) * 9 + 4, lines, role="category"))
        for lane, (source_index, row) in enumerate(members):
            y = center + (lane - (len(members) - 1) / 2) * step - (9 if guide else 0)
            group = row[col[c.group]] if c.group else ""
            color = colors[group]
            estimate = float(row[col[c.y]])
            tooltip = f"{c.category_labels.get(category, category)}"
            if c.group:
                tooltip += f"，{c.group_labels.get(group, group)}"
            tooltip += f": {row[col[c.y]]}"
            if fractions:
                fraction = fractions[source_index]
                tooltip += f"（{fraction}）"
                marks.append(_svg_text(934, y + 4, [fraction], anchor="end", role="group-count"))
            if c.kind == "point_interval":
                lower, upper = (float(row[col[field]]) for field in (c.lower, c.upper))
                tooltip += f" [{row[col[c.lower]]}, {row[col[c.upper]]}]"
                if guide:
                    item = guide.rows[source_index]
                    marks.append(
                        _svg_text(
                            934, y + 4, panel[source_index], anchor="end", role="interval-reading"
                        )
                    )
                    if item.population:
                        label = _svg_text(left, y+23, [item.population], size=12,
                                          color=PLOT["muted"], role="interval-population")
                        marks.append(f'<g stroke="{PLOT["surface"]}" stroke-width="4" '
                                     f'paint-order="stroke">{label}</g>')
            marks.append(
                f'<g data-source-row="{view.row_indices[source_index]}">'
                f"<title>{escape(tooltip)}</title>"
            )
            if c.kind == "point_interval":
                marks.append(
                    f'<path d="M{x(lower):.2f} {y:.2f}H{x(upper):.2f}'
                    f"M{x(lower):.2f} {y - 4:.2f}V{y + 4:.2f}"
                    f'M{x(upper):.2f} {y - 4:.2f}V{y + 4:.2f}" '
                    f'fill="none" stroke="{color}" stroke-width="2" data-role="interval"/>'
                )
                marks.append(
                    f'<circle cx="{x(estimate):.2f}" cy="{y:.2f}" r="4" '
                    f'fill="{color}" data-role="estimate"/>'
                )
            elif estimate == 0:
                marks.append(
                    f'<line x1="{x(0):.2f}" x2="{x(0):.2f}" y1="{y - 6:.2f}" y2="{y + 6:.2f}" '
                    f'stroke="{color}" stroke-width="2" data-role="zero-bar"/>'
                )
            else:
                marks.append(
                    f'<rect x="{min(x(0), x(estimate)):.2f}" y="{y - 6:.2f}" '
                    f'width="{abs(x(estimate) - x(0)):.2f}" height="12" fill="{color}" '
                    'data-role="bar"/>'
                )
            marks.append("</g>")
        cursor += block_height
    bottom = cursor
    for tick, label in ticks:
        bits.append(
            f'<path d="M{x(tick):.2f} {top:.2f}V{bottom:.2f}" fill="none" '
            f'stroke="{PLOT["grid"]}" data-role="grid"/>'
        )
        bits.append(
            _svg_text(
                x(tick),
                top - 8,
                [label],
                anchor="middle",
                size=11,
                color=PLOT["muted"],
                role="tick",
            )
        )
    bits.append(f'<path d="M{left} {top}H{right}" fill="none" stroke="{PLOT["axis"]}"/>')
    if show_zero:
        dash = ' stroke-dasharray="5 4"' if c.kind == "point_interval" else ""
        role = "zero-reference" if reference == 0 else "equality-reference"
        bits.append(
            f'<path d="M{x(reference):.2f} {top:.2f}V{bottom:.2f}" fill="none" '
            f'stroke="{PLOT["axis"]}"{dash} data-role="{role}"/>'
        )
    bits.extend(marks)
    cursor = bottom
    if c.kind == "point_interval":
        note = "点为保存的估计，横线为保存的区间。" + ("虚线为0。" if show_zero else "")
        if guide:
            note = f"点为{guide.statistic}，线为{guide.interval}"
            if equality is not None:
                note += f"，虚线 {equality} 表示无差异"
            note += "。" + (c.measure.scope or "")
        lines = _label_lines(note, 892)
        bits.append(
            _svg_text(
                24,
                bottom + 22,
                lines,
                size=12,
                role="interval-note",
            )
        )
        cursor += 24 + (len(lines)-1)*18
    return _finish_figure(view, bits, cursor, view.description)


def render_view_svg(view: ResolvedCodeView):
    """Static rendering from the same resolved original records as the workbench."""
    from html import escape

    c = view.chart
    if c.kind in {"bar", "point_interval"}:
        return _render_categorical_svg(view)
    col = {name: i for i, name in enumerate(view.columns)}
    rows = view.rows

    def number(row, field):
        return float(row[col[field]])

    fields = (c.y, c.lower, c.upper) if c.lower and c.upper else (c.y,)
    values = [number(row, field) for row in rows for field in fields]
    y_domain = _axis_domain(values)
    y_ticks, y_axis_span = _axis_ticks(y_domain)
    categories = {key: i for i, key in enumerate(c.category_order)} if c.category_scatter else {}
    if categories:
        offsets = view.x_offsets or [0] * len(rows)
        positions = [
            categories[row[col[c.x]]] + offset for row, offset in zip(rows, offsets, strict=True)
        ]
        x_domain = (-0.5, len(categories) - 0.5)
        x_ticks = [(i, c.category_labels.get(key, key)) for key, i in categories.items()]
        x_axis_span = None
        longest_x_tick = 0
    else:
        positions = [number(row, c.x) for row in rows]
        x_domain = _axis_domain(positions)
        x_ticks, x_axis_span = _axis_ticks(x_domain)
        longest_x_tick = 7 * max(len(label) for _, label in x_ticks)
    left = max(75, 8 + longest_x_tick / 2, 16 + 7 * max(len(label) for _, label in y_ticks))
    right = min(665, 732 - longest_x_tick / 2)
    width = right - left
    if longest_x_tick > width / 4:
        x_ticks, _ = _axis_ticks(x_domain, divisions=2)
    # Wrap categorical scatter axes without changing the order, jitter or
    # vertical scale of the original observations. Match the desktop layout.
    panel_count = 1
    slots = len(categories)
    if categories:
        slot_width = min(116, max(56, max(_label_width(label) + 16 for _, label in x_ticks)))
        panel_count = ceil(len(categories) / max(1, floor(width / slot_width)))
        slots = ceil(len(categories) / panel_count)
        x_domain = (-0.5, slots - 0.5)
    tick_lines = [
        _label_lines(label, max(10, width / slots - 12)) if categories else [label]
        for _, label in x_ticks
    ]
    title_lines = _label_lines(view.title, 650 * 13 / 17)
    ylabel_lines = _label_lines(value_axis(c), width)
    if y_axis_span:
        ylabel_lines.append(y_axis_span)
    ylabel_y = 25 + len(title_lines) * 18 + 8
    top = ylabel_y + len(ylabel_lines) * 18
    bottom = top + (264 if panel_count > 1 else 285)
    tick_depth = (max(map(len, tick_lines)) - 1) * 18
    step = bottom - top + tick_depth + 60
    sx = _axis_scale(x_domain, left, right)
    sy = _axis_scale(y_domain, bottom, top)

    groups = (
        list(dict.fromkeys([*c.group_order, *(row[col[c.group]] for row in rows)]))
        if c.group
        else [""]
    )
    colors = _group_colors(c, groups)
    xlabel_y = bottom + (panel_count - 1) * step + 46 + tick_depth
    xlabel_lines = _label_lines(c.x_label or c.x, width)
    if x_axis_span:
        xlabel_lines.append(x_axis_span)
    legend_y = xlabel_y + len(xlabel_lines) * 18 + 16
    legend_lines = [_label_lines(c.group_labels.get(g, g), 590) for g in groups]
    height = max(
        440,
        legend_y
        + (sum(len(lines) * 18 + 8 for lines in legend_lines) if c.group and c.show_legend else 0),
    )
    captions, caption_bottom = _comparison_captions(view, height, 740)
    height = caption_bottom + (12 if captions else 0)
    bits = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 740 {height}" '
        'font-family="Arial, sans-serif" role="img">',
        f"<title>{escape(view.title)}</title><desc>{escape(view.description)}</desc>",
        f'<rect width="740" height="{height}" fill="{PLOT["surface"]}"/>',
        _svg_text(30, 25, title_lines, size=17),
        _svg_text(left, ylabel_y, ylabel_lines, role="y-axis"),
    ]
    for panel in range(panel_count):
        edge = right
        if panel_count > 1:
            count = min(slots, len(categories) - panel * slots)
            edge = sx(count - 0.5)
            bits.append(f'<g data-role="category-panel" transform="translate(0 {panel * step})">')
            for col_index in range(1, count):
                bits.append(
                    f'<path d="M{sx(col_index - 0.5):.2f} {top}V{bottom}" '
                    f'stroke="{PLOT["grid"]}" stroke-dasharray="3 4"/>'
                )
        for tick, label in y_ticks:
            y = sy(tick)
            bits.append(f'<path d="M{left} {y:.2f}H{edge}" fill="none" stroke="{PLOT["grid"]}"/>')
            bits.append(
                _svg_text(
                    left - 8, y + 4, [label], anchor="end", size=11,
                    color=PLOT["muted"], role="y-tick",
                )
            )
        bits.append(
            f'<path d="M{left} {top}V{bottom}H{edge}" fill="none" stroke="{PLOT["axis"]}"/>'
        )
        if panel_count > 1:
            bits.append("</g>")
    for gi, group in enumerate(groups):
        members = [
            (i, row) for i, row in enumerate(rows) if not c.group or row[col[c.group]] == group
        ]
        color = colors[group]
        if c.kind == "line" and members:
            members.sort(key=lambda item: number(item[1], c.x))
            points = " ".join(
                f"{sx(number(r, c.x)):.2f},{sy(number(r, c.y)):.2f}" for _, r in members
            )
            bits.append(
                f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2"/>'
            )
        for source_index, row in members:
            panel = categories[row[col[c.x]]] // slots if categories else 0
            offset = panel * step
            x = sx(positions[source_index] - panel * slots)
            y = sy(number(row, c.y)) + offset
            tooltip = "\n".join(
                f"{name}: {cell}" for name, cell in zip(view.columns, row, strict=True)
            )
            identity = (
                f' data-object-key="{escape(row[col[c.point_key]], quote=True)}"'
                if c.point_key
                else ""
            )
            bits.append(
                f'<g data-source-row="{view.row_indices[source_index]}"{identity}>'
                f"<title>{escape(tooltip)}</title>"
            )
            if c.lower and c.upper:
                low = sy(number(row, c.lower)) + offset
                high = sy(number(row, c.upper)) + offset
                bits.append(
                    f'<path d="M{x:.2f} {low:.2f}V{high:.2f}'
                    f'M{x - 5:.2f} {low:.2f}H{x + 5:.2f}M{x - 5:.2f} {high:.2f}H{x + 5:.2f}" '
                    f'fill="none" stroke="{color}" stroke-width="2"/>'
                )
            bits.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="{color}"/></g>')
        if c.group and c.show_legend:
            bits.append(_legend_mark(75, legend_y, c.kind, color))
            bits.append(_svg_text(98, legend_y, legend_lines[gi], size=12, role="legend"))
            legend_y += len(legend_lines[gi]) * 18 + 8
    for (tick, _), labels in zip(x_ticks, tick_lines, strict=True):
        panel, column = divmod(tick, slots) if categories else (0, tick)
        bits.append(
            _svg_text(
                sx(column),
                bottom + 21 + panel * step,
                labels,
                anchor="middle",
                size=11,
                color=PLOT["muted"],
                role="x-tick",
            )
        )
    bits.extend(
        [
            _svg_text((left + right) / 2, xlabel_y, xlabel_lines, anchor="middle", role="x-axis"),
            *captions,
            "</svg>",
        ]
    )
    return "".join(bits)
