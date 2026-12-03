"""Exportable figures drawn only from saved relationship result summaries."""

import math
from html import escape
from textwrap import wrap

from grammosaic.research.visual_style import EFFECT, PLOT, PREDICTIVE, category_color, effect_color

_LEVELS = {
    "overall": "整体关系",
    "within_family": "语系内部",
    "between_family": "语系之间",
    "between_minus_within": "组间减组内",
}


def _text(value):
    return escape(str(value), quote=True)


def format_number(value, *, exact=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("Figure requires finite saved numeric values")
    if exact:
        return str(value)
    rounded = f"{value:.3f}".rstrip("0").rstrip(".")
    if value != 0 and float(rounded) == 0:
        return f"{value:.3e}"
    return "0" if rounded == "-0" else rounded


def _posterior(value, scale=1, positive=False):
    values = [value[key] for key in ("q025", "median", "q975")]
    for number in values:
        format_number(number)
    if not values[0] <= values[1] <= values[2] or (positive and values[0] <= 0):
        raise ValueError("Invalid saved posterior interval")
    return [v * scale for v in values]


def _probability_details(limitations, *, kind, continuous):
    """Present known product-wide notes for this selected figure; keep unknown warnings.

    Saved probability products combine categorical and continuous outputs. Their
    fixed notices are not all applicable to every selected plot. Original notes
    remain in the saved result; this changes only the figure's explanation.
    """
    notes = []
    for notice in limitations:
        if notice == "人工设置全部社会类别可能产生稀疏或未观察的组合；未更改默认参照。":
            if not continuous:
                notes.append("统一设置社会类别可能产生资料中稀疏或未观察的组合。")
        elif notice == "原对比ESS不适用于这些概率差；连续曲线仅限实际观察范围。":
            if kind == "probability_difference":
                notes.append("原系数对比的ESS不适用于本图的概率差。")
            if continuous:
                notes.append("连续变量关系仅在保存的观察范围内呈现。")
        else:
            notes.append(notice)
    return notes


def render_figure(result: dict, selection: dict) -> str:
    """Render one selected saved estimand as self-contained SVG and HTML table.

    The caller supplies an already validated OwnedResult; no scientific quantities
    are derived here. Percent conversion and log axis positioning are display only.
    Missing or unsupported saved products raise ValueError.
    """
    try:
        return _render(result, selection)
    except (KeyError, TypeError, StopIteration) as exc:
        raise ValueError("Selected figure has missing saved data") from exc


def _prepare_figure(result, selection):
    variable, kind, level = (selection[k] for k in ("variable_id", "kind", "estimand"))
    if selection["result_handle"] != result["id"]:
        raise ValueError("Figure result handle mismatch")
    if (
        kind not in {"probability", "probability_difference", "relationship"}
        or level not in _LEVELS
    ):
        raise ValueError("Unsupported figure selection")
    value = result["value"]
    original = value["input"]
    term = next(t for t in original["terms"] if t["variable_id"] == variable)
    name = next(m["name"] for m in original["measurements"] if m["variable_id"] == variable)
    labels = {
        item["code_id"]: item.get("label") or item["code_id"] for item in term.get("levels", [])
    }
    original_labels = dict(labels)
    authored_labels = selection.get("category_labels", [])
    codes = [item["code_id"] for item in authored_labels]
    if len(codes) != len(set(codes)):
        raise ValueError("Figure category labels must identify distinct saved code IDs")
    if set(codes) - labels.keys():
        raise ValueError("Figure category label refers to an unknown saved code ID")
    labels.update({item["code_id"]: item["label"] for item in authored_labels})

    def category(code):
        return labels[code]

    outcome = original["outcome"]
    source_event = outcome["event"]
    source_label = source_event.get("label") or source_event["code_id"]
    # Numeric category labels are source codes, not an explanation of the event.
    # Prefer the saved source definition; never infer polarity from code 0/1.
    try:
        float(source_label)
        event = source_event.get("definition") or f"源类别编码 {source_event['code_id']}"
    except (ValueError, TypeError):
        event = source_label
    event = selection.get("event_label") or f"{outcome['name']}（{event}）"
    notes = [
        f"事件：{event}。",
        "点为后验中位数，横线为逐项95%等尾后验区间；关联不表示因果。",
    ]
    details = []
    rows, curve = [], None
    category_codes = []
    quartiles = None
    cells = {}
    logarithmic = kind == "relationship"
    axis = (
        "优势比 OR（对数坐标；无关联 = 1）"
        if logarithmic
        else ("事件概率（%）" if kind == "probability" else "概率差（百分点；后者减前者）")
    )
    if logarithmic:
        decomposition = value.get("family_decomposition")
        if level == "overall":
            items = [i for i in value["contrasts"] if i["definition"]["variable_id"] == variable]
            for item in items:
                definition = item["definition"]
                label = (
                    f"{category(definition['denominator_code_id'])} → "
                    f"{category(definition['numerator_code_id'])}"
                    if definition["kind"] == "category_comparison"
                    else f"+{format_number(definition['original_delta'])} {definition['unit']}"
                )
                estimate = _posterior(item["odds_ratio"], positive=True)
                rows.append((label, estimate))
                if definition["kind"] == "category_comparison":
                    cells[(definition["denominator_code_id"], definition["numerator_code_id"])] = (
                        estimate
                    )
                if not definition["identified_by_fixed_design"]:
                    notes.append("缺少固定设计观察支持；此对比不能视为观察识别的关系。")
            details.append("其他预测量与依赖效应保持固定。")
        else:
            if not decomposition or decomposition["focal_variable_id"] != variable:
                raise ValueError("No saved decomposition for selected variable")
            for item in decomposition["contrasts"]:
                if item["estimand"] != level:
                    continue
                label = (
                    f"{category(item['from_code_id'])} → {category(item['to_code_id'])}"
                    if item["from_code_id"] is not None
                    else f"+{format_number(item['original_delta'])} {item['unit']}"
                )
                estimate = _posterior(item["odds_ratio"], positive=True)
                rows.append((label, estimate))
                if item["from_code_id"] is not None:
                    cells[(item["from_code_id"], item["to_code_id"])] = estimate
                if not item["identified_by_design"]:
                    notes.append("缺少设计支持：" + (item["information_reason"] or "观察不足"))
            details.append(decomposition["conditioning"])
            if level == "between_minus_within":
                axis = "OR 之比（对数坐标；无层间差 = 1）"
                notes.append(
                    "组间减组内是同一联合抽样的层间关系差；指数为 OR 之比，不是具体语系差或概率。"
                )
    else:
        availability = value["category_probabilities"]
        if availability["status"] != "complete":
            raise ValueError("No saved probability product")
        product = availability["result"]
        if (
            product["input_id"] != original["input_id"]
            or product["result_id"] != value["result_id"]
        ):
            raise ValueError("Probability input/result identity mismatch")
        notes.append("以最终纳入语言等权为参照，保留原模型中其他变量与背景条件。")
        curves = [
            c
            for c in product["continuous"]
            if c["variable_id"] == variable and c["estimand"] == level
        ]
        details.extend(
            _probability_details(product["limitations"], kind=kind, continuous=bool(curves))
        )
        if curves:
            if len(curves) != 1:
                raise ValueError("Ambiguous saved curve")
            saved = curves[0]
            if saved.get("unavailable_reason"):
                raise ValueError(saved["unavailable_reason"])
            if saved.get("reference_language_keys"):
                notes[-1] = (
                    f"以此曲线保存的{len(saved['reference_language_keys'])}种参照语言等权为参照，"
                    "保留此层保存的其他变量与背景条件。"
                )
            unit = saved["unit"]
            support = saved.get("support", {})
            observed_low = support.get("observed_min", saved["observed_min"])
            observed_high = support.get("observed_max", saved["observed_max"])
            if support.get("joint_support_warning"):
                notes.append(support["joint_support_warning"])
            notes.append(f"观察范围 [{format_number(observed_low)}, {format_number(observed_high)}] {unit}。")
            details.append(saved["fixed_conditions"] or "保留原模型中其他变量与背景条件。")
            if kind == "probability":
                curve = saved["points"]
                quartiles = saved.get("q25"), saved.get("q75")
                if len(curve) < 2:
                    raise ValueError("Saved curve requires at least two points")
                xs = [p["value"] for p in curve]
                if any(a >= b for a, b in zip(xs, xs[1:], strict=False)):
                    raise ValueError("Saved curve positions must increase")
                rows = [
                    (f"{format_number(p['value'])} {unit}", _posterior(p["posterior"], 100))
                    for p in curve
                ]
                details.append(f"显示范围 [{format_number(xs[0])}, {format_number(xs[-1])}] {unit}。")
            else:
                if saved["difference"] is None:
                    raise ValueError(saved["difference_reason"] or "No saved continuous difference")
                rows = [
                    (
                        f"Q25 → Q75：{format_number(saved['q25'])} → {format_number(saved['q75'])} {unit}",
                        _posterior(saved["difference"], 100),
                    )
                ]
        else:
            if level != "overall":
                raise ValueError("Category decomposition probabilities are not implemented")
            key = "categories" if kind == "probability" else "differences"
            for item in product[key]:
                if item["variable_id"] != variable:
                    continue
                label = (
                    category(item["code_id"])
                    if kind == "probability"
                    else f"{category(item['from_code_id'])} → {category(item['to_code_id'])}"
                )
                estimate = _posterior(item["posterior"], 100)
                rows.append((label, estimate))
                if kind == "probability_difference":
                    cells[(item["from_code_id"], item["to_code_id"])] = estimate
                else:
                    category_codes.append(item["code_id"])
    if not rows:
        raise ValueError("Selected figure has no saved estimates")
    matrix_key = ""
    if cells:
        if kind == "probability_difference":
            axis = "概率差（百分点；列减行）"
        notes[1] = (
            "格内数值及颜色表达后验中位数，逐项95%等尾后验区间见提示与数值表；关联不表示因果。"
        )
        matrix_key = (
            _matrix_direction(logarithmic)
            + "暖色：高于无差异值；冷色：低于无差异值；颜色深浅：中位数距无差异值的程度。"
            + f"● 95%区间不包含 {1 if logarithmic else 0}（无差异值），不是显著性判决；"
            "× 为同一类别，不作类别间比较；— 为非对角格没有保存估计。"
        )
    elif curve:
        notes[1] = (
            "实线为后验中位数，阴影为逐点95%等尾后验区间，不是整条曲线的同时区间；关联不表示因果。"
        )
    title = selection.get("title") or f"{outcome['name']} · {name} · {_LEVELS[level]} · {axis}"
    details.insert(
        0,
        f"原响应：{outcome['name']}（{outcome.get('variable_id', '未保存变量标识')}）；"
        f"事件原类别：{source_label}；编码：{source_event['code_id']}。"
        + (f"源定义：{source_event['definition']}。" if source_event.get("definition") else ""),
    )
    details.append(
        "显示值最多保留三位小数；极小非零值使用科学计数法。"
        "数值表中舍入值的提示保留完整精度，原始保存结果不变。"
    )
    if not logarithmic and not curves:
        notes[-1] = (
            "共同参照：在同一批纳入语言上比较各类别，保留其他变量与原背景条件。"
            "这些数值不是原属于各类别的语言内部比例。"
        )
        details.append(
            "将目标变量在全部社会贡献上统一设为各类别，保留其他变量及原依赖背景；"
            "按原权重先语言内平均完整线性预测量，再取 logistic，最后语言等权平均。"
        )
    return dict(
        title=title,
        axis=axis,
        notes=notes,
        details=details,
        rows=rows,
        category_codes=category_codes,
        curve=curve,
        quartiles=quartiles,
        cells=cells,
        logarithmic=logarithmic,
        labels=labels,
        original_labels=original_labels,
        matrix_key=matrix_key,
        name=name,
        variable=variable,
        kind=kind,
        unit=unit if curve else None,
    )


def _render(result, selection):
    figure = _prepare_figure(result, selection)
    (
        title,
        axis,
        notes,
        details,
        rows,
        curve,
        cells,
        logarithmic,
        labels,
        original_labels,
        matrix_key,
        name,
        variable,
        kind,
        unit,
    ) = (
        figure[key]
        for key in (
            "title",
            "axis",
            "notes",
            "details",
            "rows",
            "curve",
            "cells",
            "logarithmic",
            "labels",
            "original_labels",
            "matrix_key",
            "name",
            "variable",
            "kind",
            "unit",
        )
    )
    transform = math.log if logarithmic else float
    null = 1 if logarithmic else 0
    low = min([transform(null)] + [transform(r[1][0]) for r in rows])
    high = max([transform(null)] + [transform(r[1][2]) for r in rows])
    if kind == "probability":
        low, high = 0, 100
    if low == high:
        low, high = low - 0.5, high + 0.5

    def x(number):
        return 300 + (transform(number) - low) / (high - low) * 430

    label_lines = [wrap(label, width=21, break_long_words=True) for label, _ in rows]
    row_heights = [max(38, len(lines) * 17 + 12) for lines in label_lines]
    height = 100 + (250 if curve else sum(row_heights))
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" viewBox="0 0 800 {height}"'
        f' style="width:100%;max-width:1000px;background:{PLOT["surface"]}" fill="{PLOT["text"]}">'
        f"<title>{_text(title)}</title><desc>{_text(' '.join(notes))}</desc>"
    ]
    if cells:
        svg = []
    elif curve:
        xs = [p["value"] for p in curve]

        def curve_x(value):
            return 100 + (value - xs[0]) / (xs[-1] - xs[0]) * 630

        def cx(index):
            return curve_x(xs[index])

        def cy(number):
            return 275 - number * 2.2

        for n in (0, 25, 50, 75, 100):
            svg.append(
                f'<line x1="100" x2="730" y1="{cy(n):.2f}" y2="{cy(n):.2f}"'
                f' stroke="{PLOT["grid"]}"/>'
            )
        band = [(cx(i), cy(row[1][0])) for i, row in enumerate(rows)] + [
            (cx(i), cy(rows[i][1][2])) for i in reversed(range(len(rows)))
        ]
        svg.append(
            f'<polygon fill="{PLOT["estimate"]}" fill-opacity="0.12" points="'
            + " ".join(f"{a:.2f},{b:.2f}" for a, b in band)
            + '"/>'
        )
        svg.append(
            f'<polyline fill="none" stroke="{PLOT["estimate"]}" stroke-width="2" points="'
            + " ".join(f"{cx(i):.2f},{cy(row[1][1]):.2f}" for i, row in enumerate(rows))
            + '"/>'
        )
        for i, (_, (_, median, _)) in enumerate(rows):
            svg.append(
                f'<circle cx="{cx(i):.2f}" cy="{cy(median):.2f}" r="3"'
                f' fill="{PLOT["estimate"]}" stroke="{PLOT["surface"]}"/>'
            )
        q25, q75 = figure["quartiles"]
        if q25 is not None and q75 is not None and xs[0] <= q25 <= q75 <= xs[-1]:
            start, end = curve_x(q25), curve_x(q75)
            svg.append(
                f'<path d="M{start:.2f},310 v5 H{end:.2f} v-5"'
                f' fill="none" stroke="{PLOT["axis"]}"/>'
                f'<text x="{(start + end) / 2:.2f}" y="327" text-anchor="middle"'
                ' font-size="11">Q25 → Q75</text>'
            )
        for i in (0, len(rows) - 1):
            svg.append(
                f'<text x="{cx(i):.2f}" y="300" text-anchor="middle"'
                f' font-size="12">{_text(rows[i][0])}</text>'
            )
        for n in (0, 50, 100):
            svg.append(f'<text x="65" y="{cy(n):.2f}" font-size="12">{n}%</text>')
        svg.append('<text x="65" y="30" font-size="12">事件概率（%）</text>')
    else:
        ticks = (
            (0, 25, 50, 75, 100)
            if kind == "probability"
            else tuple(
                dict.fromkeys(
                    (
                        math.exp(low) if logarithmic else low,
                        null,
                        math.exp(high) if logarithmic else high,
                    )
                )
            )
        )
        if kind == "probability":
            for n in ticks:
                svg.append(
                    f'<line x1="{x(n):.2f}" x2="{x(n):.2f}" y1="20" y2="{height - 45}"'
                    f' stroke="{PLOT["grid"]}" stroke-width="1"/>'
                    f'<line x1="{x(n):.2f}" x2="{x(n):.2f}"'
                    f' y1="{height - 45}" y2="{height - 39}" stroke="{PLOT["axis"]}"/>'
                )
        else:
            svg.append(
                f'<line x1="{x(null):.2f}" x2="{x(null):.2f}" y1="20" y2="{height - 45}"'
                f' stroke="{PLOT["axis"]}" stroke-dasharray="4 4"/>'
            )
        top = 20
        for index, (_, (a, b, c)) in enumerate(rows):
            if kind == "probability":
                color = category_color(figure["category_codes"][index], variable)
                fill = color
            else:
                fill = effect_color(b, null)
                color = PLOT["axis"] if b == null else fill
            y = top + row_heights[index] / 2
            lines = label_lines[index]
            label_y = y - (len(lines) - 1) * 8.5 + 4
            spans = "".join(
                f'<tspan x="20" y="{label_y + i * 17:.2f}">{_text(line)}</tspan>'
                for i, line in enumerate(lines)
            )
            svg.append(
                f'<text font-size="12">{spans}</text>'
                f'<line x1="{x(a):.2f}" x2="{x(c):.2f}"'
                f' y1="{y}" y2="{y}" stroke="{color}" stroke-width="2"/>'
                f'<path d="M{x(a):.2f},{y - 4} v8 M{x(c):.2f},{y - 4} v8"'
                f' stroke="{color}" stroke-width="1.5"/>'
                f'<circle cx="{x(b):.2f}" cy="{y}" r="4" fill="{fill}" stroke="{color}"/>'
            )
            top += row_heights[index]
        for n in ticks:
            svg.append(
                f'<text x="{x(n):.2f}" y="{height - 25}" text-anchor="middle"'
                f' font-size="12">{format_number(n)}</text>'
            )
    svg.append(
        f'<text x="400" y="{height - 5}" text-anchor="middle"'
        f' font-size="12">{_text(f"测量值（{unit}）" if curve else axis)}</text></svg>'
    )
    if cells:
        svg = [_matrix(labels, cells, title, axis, logarithmic)]
    table = (
        "<table><thead><tr><th>类别／方向／位置</th>"
        + "<th>中位数</th><th>95% 区间</th></tr></thead><tbody>"
        + "".join(
            f"<tr><th>{_text(label)}</th><td>{_exact(b)}</td>"
            + f"<td>[{_exact(a)}, {_exact(c)}]</td></tr>"
            for label, (a, b, c) in rows
        )
        + "</tbody></table>"
    )
    category_key = (
        "<table><thead><tr><th>图中类别</th><th>原类别名称</th><th>原类别编码</th>"
        "</tr></thead><tbody>"
        + "".join(
            f"<tr><td>{_text(labels[code])}</td><td>{_text(label)}</td><td>{_text(code)}</td></tr>"
            for code, label in original_labels.items()
        )
        + "</tbody></table>"
        if original_labels
        else ""
    )
    return (
        "<figure><figcaption>"
        + _text(title)
        + "</figcaption>"
        + ('<p class="figure-key">' + _text(matrix_key) + "</p>" if matrix_key else "")
        + "".join(svg)
        + "<p>"
        + _text(" ".join(dict.fromkeys(notes)))
        + "</p><details><summary>数值表与图注</summary><p>"
        + _text(f"原测量：{name}（{variable}）。" + axis + "。" + " ".join(details))
        + "</p>"
        + category_key
        + table
        + "</details></figure>"
    )


def _exact(value):
    raw = str(int(value)) if value == int(value) else repr(value)
    display = format_number(value)
    if raw == display:
        return _text(display)
    return f'<span title="{_text(raw)}">{_text(display)}</span>'


def _matrix_direction(logarithmic):
    comparison = "OR 为列相对行。" if logarithmic else "概率差为列减行。"
    return "行：参照类别；列：比较类别；" + comparison


def _matrix_label_lines(label, available_width, font_size=11):
    # Reserve a full em for CJK and use the wider Latin glyphs to budget their lines.
    contains_cjk = any(ord(char) >= 0x2E80 for char in label)
    glyph_width = font_size if contains_cjk else font_size * 0.65
    return wrap(
        label,
        width=max(1, int(available_width / glyph_width)),
        break_on_hyphens=False,
        break_long_words=contains_cjk,
    )


def _matrix(labels, cells, title, axis, logarithmic):
    """Display each saved direction independently, without deriving reverse estimates."""
    codes = list(labels)
    if any(a not in labels or b not in labels for a, b in cells):
        raise ValueError("Saved comparison has an unknown category")
    size, left = 110, 255
    headers = {code: _matrix_label_lines(labels[code], size - 12) for code in codes}
    row_labels = {
        code: _matrix_label_lines(labels[code], left - 24, font_size=13) for code in codes
    }
    row_height = max(size, max(len(lines) for lines in row_labels.values()) * 16 + 12)
    top = 25 + max(len(lines) for lines in headers.values()) * 14
    bottom = top + len(codes) * row_height
    height = bottom + 60
    width = max(800, left + len(codes) * size + 28)
    transform = math.log if logarithmic else float
    null = 1 if logarithmic else 0
    span = max(0.01 if logarithmic else 1, max(abs(transform(v[1])) for v in cells.values()))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" viewBox="0 0 {width} {height}"'
        f' style="width:100%;background:{EFFECT["zero"]}" fill="{PLOT["text"]}">',
        f"<title>{_text(title)}</title><desc>{_text(_matrix_direction(logarithmic))}"
        "每个方向使用其原保存估计。</desc>",
    ]
    for index, code in enumerate(codes):
        label = labels[code]
        lines = row_labels[code]
        y = top + (index + 0.5) * row_height + 4
        parts.append(
            f'<text x="8" y="{y - (len(lines) - 1) * 8}" font-size="13">'
            + "".join(
                f'<tspan x="8" dy="{0 if i == 0 else 16}">{_text(line)}</tspan>'
                for i, line in enumerate(lines)
            )
            + "</text>"
        )
        x = left + index * size + size / 2
        parts.append(
            f'<text x="{x}" y="{top - 14 * len(headers[code])}"'
            f' text-anchor="middle" font-size="11"><title>{_text(label)}</title>'
            + "".join(
                f'<tspan x="{x}" dy="{0 if i == 0 else 14}">{_text(line)}</tspan>'
                for i, line in enumerate(headers[code])
            )
            + "</text>"
        )
    for row, a in enumerate(codes):
        for col, b in enumerate(codes):
            x, y = left + col * size, top + row * row_height
            estimate = cells.get((a, b))
            if estimate is None:
                missing = "同一类别，不作类别间比较" if a == b else "没有保存估计"
                symbol = "×" if a == b else "—"
                parts.append(
                    f"<g><title>{_text(labels[a])} → {_text(labels[b])}：{missing}</title>"
                    f'<rect x="{x}" y="{y}" width="{size}" height="{row_height}"'
                    f' fill="{PLOT["subtle"]}" stroke="{PLOT["surface"]}"/>'
                    f'<text x="{x + size / 2}" y="{y + row_height / 2 + 4}" text-anchor="middle"'
                    f' fill="{PLOT["muted"]}">{symbol}</text></g>'
                )
                continue
            low, median, high = estimate
            amount = min(1, abs(transform(median)) / span)
            fill = effect_color(median, null)
            opacity = amount if median != null else 1
            excludes_null = not low <= null <= high
            detail = (
                f"{labels[a]} → {labels[b]}：中位数 {median!r}；95%区间 [{low!r}, {high!r}]；{axis}"
            )
            parts.append(
                f'<g><title>{_text(detail)}</title><rect x="{x}" y="{y}"'
                f' width="{size}" height="{row_height}" fill="{fill}"'
                f' fill-opacity="{opacity:.3f}" stroke="{PLOT["surface"]}"/>'
                f'<text x="{x + size / 2}" y="{y + row_height / 2 + 4}" text-anchor="middle"'
                f' font-size="12">'
                f"{format_number(median)}</text>"
                + (
                    f'<circle cx="{x + size - 8}" cy="{y + row_height - 8}"'
                    f' r="2.5" fill="{PLOT["text"]}"/>'
                    if excludes_null
                    else ""
                )
                + "</g>"
            )
    ticks = (-span, 0, span)
    if logarithmic:
        parts.append(
            f'<text x="{left - 12}" y="{bottom + 24}" text-anchor="end"'
            ' font-size="11">log(OR)</text>'
        )
    parts.extend(_diverging_legend(left, bottom + 16, ticks))
    parts.append("</svg>")
    return "".join(parts)


def _diverging_legend(x, y, ticks):
    # Draw the scale directly so several standalone SVGs can share a report without ID collisions.
    width = 12
    for i in range(-10, 11):
        fill = effect_color(i)
        opacity = abs(i) / 10 if i else 1
        yield (
            f'<rect x="{x + (i + 10) * width}" y="{y}" width="{width}" height="8"'
            f' fill="{fill}" fill-opacity="{opacity:.3f}"/>'
        )
    for index, (anchor, value) in enumerate(zip(("start", "middle", "end"), ticks, strict=True)):
        yield (
            f'<text x="{x + index * 10.5 * width}" y="{y + 24}"'
            f' text-anchor="{anchor}" font-size="11">{format_number(value)}</text>'
        )


_PPC_TITLES = {
    "overall": "总体出现率预测检查",
    "category_contrast": "类别率差复现偏差",
    "continuous_bin": "沿观察X范围的关系形态预测检查",
    "group_dispersion": "组间异质性预测检查",
    "phylogenetic_disagreement": "模型谱系距离结构预测检查",
    "spatial_disagreement": "社会位置空间距离结构预测检查",
}
_PPC_UNITS = {
    "rate_difference": "率差（百分点；类别A减类别B）",
    "event_fraction": "事件比例（%）",
    "weighted_rate_variance": "组率的加权方差（比例平方）",
    "disagreement_fraction": "响应不一致比例（%）",
}
_PPC_SUPPORT = {
    "language_count": "不同语言数",
    "contribution_count": "社会贡献记录数",
    "denominator": "贡献权重和",
    "denominator_a": "类别A贡献权重和",
    "denominator_b": "类别B贡献权重和",
    "group_count": "组数",
    "single_language_group_count": "单语言组数",
    "pair_count": "不同语言对数（非独立样本量）",
    "pair_weight_sum": "语言对权重和",
    "missing_pair_weight": "遗漏配对权重",
    "lower": "区间下界",
    "upper": "区间上界",
    "unit": "原单位",
    "transform": "原变换",
    "area_source": "Area来源",
    "distance_unit": "距离定义",
    "single_language_group_fraction": "单语言组占比",
    "missing_coordinate_weight": "缺坐标贡献权重",
}
_PPC_CURVE_KINDS = {"continuous_bin", "phylogenetic_disagreement", "spatial_disagreement"}


def render_predictive_figure(
    review: dict, *, check_id: str | None = None, variable_id: str | None = None
) -> str:
    """Render saved statistics, preserving check families and joint-replication semantics."""
    selected = [
        item
        for item in review.get("checks", [])
        if (not check_id or check_id in (item["check_id"], "kind:" + item["kind"]))
        and (not variable_id or item.get("variable_id") == variable_id)
    ]
    panels = []
    if check_id in (None, "overall"):
        overall = [
            dict(
                kind="overall",
                label="总体事件比例",
                unit="event_fraction",
                definition="",
                statistic=g["event_fraction"],
                support={},
            )
            for g in review["groups"]
            if g["dimension"] == "overall" and g["event_fraction"].get("observed") is not None
        ]
        if overall:
            panels.append(_ppc_panel(overall, review))
    groups = {}
    for item in selected:
        groups.setdefault((item["kind"], item.get("variable_id")), []).append(item)
    for items in groups.values():
        available = [
            item for item in items if item["status"] == "available" and item.get("statistic")
        ]
        if available:
            panels.append(
                _ppc_panel(
                    available, review, series=check_id is None or check_id.startswith("kind:")
                )
            )
        for item in items:
            if item["status"] == "unavailable":
                panels.append(
                    "<p>未覆盖检查："
                    + _text(item["label"] + "：" + (item["unavailable_reason"] or "不可用"))
                    + "</p>"
                )
    if not panels:
        if check_id is None:
            return "<p>仅保存概率分布，尚无可呈现的复制响应统计量。</p>"
        raise ValueError("Selected predictive check has no saved statistic")
    return "".join(panels)


def _ppc_label(item):
    support = item["support"]
    if item["kind"] in _PPC_CURVE_KINDS and "lower" in support:
        return f"{format_number(support['lower'], exact=True)}–{format_number(support['upper'], exact=True)}"
    if item["kind"] == "group_dispersion":
        return (
            "语系组率离散程度"
            if item.get("check_id", "").endswith("family")
            else "社会Area组率离散程度"
        )
    return item["label"]


def _ppc_panel(items, review, *, series=False):
    kind, unit = items[0]["kind"], items[0]["unit"]
    curve = series and kind in _PPC_CURVE_KINDS
    title = _PPC_TITLES[kind]
    if kind == "category_contrast":
        stage = "先验" if review.get("kind") == "prior" else "后验"
        title += f"（{stage}预测检查，非关系效应）"
    title += " · " + items[0]["variable_id"] if items[0].get("variable_id") else ""
    if series and kind == "category_contrast":
        svg = _ppc_matrix(items, title)
        legend = (
            "格内数值与颜色为观察率差减复制中位数，单位百分点；暖色为正偏离，冷色为负偏离。"
            "方向为列类别减行类别。这是复现偏差，不是关系效应或显著性矩阵。"
        )
    elif curve:
        svg = _ppc_curve(items, title)
        legend = (
            "深色实线与菱形为观察统计量，蓝色虚线与圆点为复制中位数。"
            "图中区间为逐项等尾预测区间。"
        )
    else:
        svg = _ppc_intervals(items, title)
        legend = "深色菱形为观察值，蓝色圆点为复制中位数。图中区间为逐项等尾预测区间。"
    scale = 1 if unit == "weighted_rate_variance" else 100

    def fmt(value):
        return format_number(value * scale)

    rows = []
    supports = []
    for index, item in enumerate(items, start=1):
        d = item["statistic"]
        row_label = _ppc_label(item)
        if curve:
            row_label = f"{index}. {row_label}"
        interval, inner = d["interval"], d.get("interval50")
        inner_text = "未保存" if not inner else f"[{fmt(inner[0])}, {fmt(inner[1])}]"
        rows.append(
            f'<tr><th scope="row">{_text(row_label)}</th>'
            f"<td>{'未提供' if d.get('observed') is None else fmt(d['observed'])}</td>"
            f"<td>{fmt(d['median'])}</td>"
            f"<td>{inner_text}</td>"
            f"<td>[{fmt(interval[0])}, {fmt(interval[1])}]</td></tr>"
        )
        entries = [
            f"{label}：{_ppc_support_value(value, exact=key in {'lower', 'upper'})}"
            for key, label in _PPC_SUPPORT.items()
            if (value := item["support"].get(key)) is not None
            and not isinstance(value, (dict, list))
        ]
        area_sources = item["support"].get("area_sources") or {}
        if isinstance(area_sources, dict):
            for key, label in (
                ("area_sources", "Area分类来源"),
                ("coordinate_sources", "坐标来源"),
                ("assignment_methods", "Area分配方法"),
            ):
                if area_sources.get(key):
                    entries.append(
                        label + "：" + "、".join(str(value) for value in area_sources[key])
                    )
        if entries:
            supports.append("<p>" + _text(row_label + "：" + "；".join(entries)) + "</p>")
    mode = "先验" if review.get("kind") == "prior" else "后验"
    count = review.get("draw_count")
    replication = f"{mode}复制：{count}次。" if count is not None else ""
    replication += (
        "固定观察设计，在看到Y之前由本次保存模型的先验生成。"
        if mode == "先验"
        else "固定观察设计，条件于本次拟合的已估计依赖效应；不检验新组泛化。"
    )
    definitions = " ".join(
        dict.fromkeys(item["definition"] for item in items if item["definition"])
    )
    return (
        '<figure class="predictive-check"><h5>'
        + _text(title)
        + "</h5>"
        + svg
        + "<figcaption>"
        + _text(replication + legend)
        + "逐项描述范围，不是参数可信区间、同时区间或校准检验。"
        + "</figcaption>"
        + "<details><summary>检查数值与支持</summary><p>"
        + _text(_PPC_UNITS[unit])
        + "</p><table><thead><tr><th>统计量</th><th>观察值</th>"
        "<th>复制中位数</th><th>50%区间</th><th>95%区间</th></tr>"
        "</thead><tbody>"
        + "".join(rows)
        + "</tbody></table><p>统计定义："
        + _text(definitions)
        + "</p>"
        + "".join(supports)
        + "</details></figure>"
    )


def _ppc_support_value(value, *, exact=False):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return format_number(value, exact=exact)
    return str(value)


def _ppc_svg(title, height, width=800):
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" role="img" '
        f'viewBox="0 0 {width} {height}" style="width:100%;background:{PLOT["surface"]}"'
        f' fill="{PLOT["text"]}">'
        f"<title>{_text(title)}</title>"
    )


def _ppc_legend(y, *, has50, band50=False, band95=False):
    def interval(x, level, band, thickness):
        mark = (
            f'<rect x="{x}" y="-5" width="20" height="10" fill="{PREDICTIVE[f"band{level}"]}"/>'
            if band
            else f'<line x1="{x}" x2="{x + 20}" y1="0" y2="0"'
            f' stroke="{PREDICTIVE["predicted"]}" stroke-width="{thickness}"/>'
        )
        return mark + f'<text x="{x + 28}" y="4">{level}%预测区间</text>'

    return (
        f'<g transform="translate(200,{y})" font-size="11" aria-label="预测检查图例">'
        f'<path d="M0 -5 L5 0 L0 5 L-5 0 Z" fill="{PREDICTIVE["observed"]}"/>'
        '<text x="12" y="4">观察值</text>'
        f'<circle cx="86" cy="0" r="4" fill="{PREDICTIVE["predicted"]}"/>'
        '<text x="98" y="4">复制中位数</text>'
        + (interval(178, 50, band50, 8) if has50 else "")
        + interval(306 if has50 else 178, 95, band95, 3)
        + "</g>"
    )


def _ppc_intervals(items, title):
    positions = [
        v
        for item in items
        for v in (
            *item["statistic"]["interval"],
            item["statistic"].get("observed"),
            item["statistic"]["median"],
        )
        if v is not None
    ]
    for value in positions:
        format_number(value)
    low, high = min(positions), max(positions)
    if low == high:
        low, high = low - 0.01, high + 0.01

    def x(value):
        return 310 + (value - low) / (high - low) * 420

    heights = [max(44, len(wrap(_ppc_label(item), width=24)) * 16 + 16) for item in items]
    axis_bottom = 65 + sum(heights)
    svg = [_ppc_svg(title, axis_bottom + 36)]
    top = 12
    for item, row_height in zip(items, heights, strict=True):
        d = item["statistic"]
        y = top + row_height / 2
        lines = wrap(_ppc_label(item), width=24)
        for index, line in enumerate(lines):
            svg.append(
                f'<text x="10" y="{y - (len(lines) - 1) * 8 + index * 16}" '
                f'font-size="11">{_text(line)}</text>'
            )
        a, c = d["interval"]
        svg.append(
            f'<line x1="{x(a):.3f}" x2="{x(c):.3f}" '
            f'y1="{y}" y2="{y}" stroke="{PREDICTIVE["predicted"]}" '
            f'stroke-width="3"/>'
        )
        if inner := d.get("interval50"):
            svg.append(
                f'<line x1="{x(inner[0]):.3f}" '
                f'x2="{x(inner[1]):.3f}" y1="{y}" '
                f'y2="{y}" stroke="{PREDICTIVE["predicted"]}" stroke-width="8"/>'
            )
        svg.append(
            f'<circle cx="{x(d["median"]):.3f}" cy="{y}" r="4"'
            f' fill="{PREDICTIVE["predicted"]}" stroke="{PLOT["surface"]}"/>'
        )
        if d.get("observed") is not None:
            svg.append(
                '<path d="M0 -5 L5 0 L0 5 L-5 0 Z"'
                f' transform="translate({x(d["observed"]):.3f},{y + 12})"'
                f' fill="{PREDICTIVE["observed"]}" stroke="{PLOT["surface"]}"/>'
            )
        top += row_height
    scale = 1 if items[0]["unit"] == "weighted_rate_variance" else 100
    svg.append(
        f'<text x="310" y="{axis_bottom - 25}" '
        f'font-size="11">{format_number(low * scale)}</text>'
        f'<text x="730" y="{axis_bottom - 25}" '
        f'font-size="11" text-anchor="end">'
        f"{format_number(high * scale)}</text>"
        f'<text x="420" y="{axis_bottom - 5}" '
        f'font-size="12" text-anchor="middle">'
        f"{_text(_PPC_UNITS[items[0]['unit']])}</text>"
    )
    svg.extend((
        _ppc_legend(axis_bottom + 15, has50=any(i["statistic"].get("interval50") for i in items)),
        "</svg>",
    ))
    return "".join(svg)


def _ppc_curve(items, title):
    band95 = len(items) > 1
    band50 = band95 and all(item["statistic"].get("interval50") for item in items)

    def x(i):
        return 90 + i / (len(items) - 1) * 620 if len(items) > 1 else 400

    def y(value):
        return 270 - value * 240

    svg = [_ppc_svg(title, 397)]
    for value in (0, 0.25, 0.5, 0.75, 1):
        svg.append(
            f'<line x1="90" x2="710" y1="{y(value)}" y2="{y(value)}" stroke="{PLOT["grid"]}"/>'
        )
    for key, color, band in (
        ("interval", PREDICTIVE["band95"], band95),
        ("interval50", PREDICTIVE["band50"], band50),
    ):
        if band:
            points = [(x(i), y(item["statistic"][key][0])) for i, item in enumerate(items)] + [
                (x(i), y(items[i]["statistic"][key][1])) for i in reversed(range(len(items)))
            ]
            svg.append(
                '<polygon fill="'
                + color
                + '" points="'
                + " ".join(f"{a:.3f},{b:.3f}" for a, b in points)
                + '"/>'
            )
    for i, item in enumerate(items):
        px = x(i)
        for key, width in (("interval", 3), ("interval50", 8)):
            if bounds := item["statistic"].get(key):
                svg.append(
                    f'<line x1="{px:.5g}" x2="{px:.5g}" y1="{y(bounds[0])}"'
                    f' y2="{y(bounds[1])}" stroke="{PREDICTIVE["predicted"]}"'
                    f' stroke-width="{width}"/>'
                )
    medians = " ".join(
        f"{x(i):.3f},{y(item['statistic']['median']):.3f}" for i, item in enumerate(items)
    )
    svg.append(
        f'<polyline fill="none" stroke="{PREDICTIVE["predicted"]}" stroke-width="2"'
        f' stroke-dasharray="5 4" points="{medians}"/>'
    )
    observed_path = []
    previous_observed = False
    for i, item in enumerate(items):
        observed = item["statistic"].get("observed")
        if observed is not None:
            command = "L" if previous_observed else "M"
            observed_path.append(f"{command}{x(i):.3f},{y(observed):.3f}")
        previous_observed = observed is not None
    if observed_path:
        svg.append(
            f'<path fill="none" stroke="{PREDICTIVE["observed"]}" stroke-width="2"'
            f' d="{" ".join(observed_path)}"/>'
        )
    for i, item in enumerate(items):
        d = item["statistic"]
        px = x(i)
        svg.append(
            f'<circle cx="{px}" cy="{y(d["median"])}" r="3" fill="{PREDICTIVE["predicted"]}"/>'
        )
        if (observed := d.get("observed")) is not None:
            svg.append(
                f'<path d="M0 -5 L5 0 L0 5 L-5 0 Z" '
                f'transform="translate({px:.3f},{y(observed):.3f})"'
                f' fill="{PREDICTIVE["observed"]}" stroke="{PLOT["surface"]}"/>'
            )
        svg.append(
            f"<g><title>{i + 1}. {_text(_ppc_label(item))}</title>"
            f'<text x="{px:.3f}" y="292" text-anchor="middle" font-size="12">{i + 1}</text></g>'
        )
    for value in (0, 0.5, 1):
        svg.append(f'<text x="55" y="{y(value)}" font-size="11">{format_number(value * 100)}%</text>')
    kind = items[0]["kind"]
    axis = (
        "社会位置球面距离（km）"
        if kind == "spatial_disagreement"
        else "模型谱系距离d²（非树枝长或年代）"
        if kind == "phylogenetic_disagreement"
        else "观察X区间（" + str(items[0]["support"].get("unit") or "原单位") + "）"
    )
    svg.append(
        f'<text x="400" y="325" text-anchor="middle" '
        f'font-size="12">{_text(axis)}</text>'
        '<text x="400" y="350" text-anchor="middle" font-size="11">'
        "保存的可用区间按区间顺序等间距排列，编号对应下方数值表。</text>"
        f'<text x="80" y="17" font-size="12">'
        f"{_text(_PPC_UNITS[items[0]['unit']])}</text>"
    )
    svg.extend((
        _ppc_legend(
            376,
            has50=any(item["statistic"].get("interval50") for item in items),
            band50=band50,
            band95=band95,
        ),
        "</svg>",
    ))
    return "".join(svg)


def _ppc_matrix(items, title):
    labels = {}
    for item in items:
        support = item["support"]
        for suffix in ("a", "b"):
            index = support.get(
                "category_" + suffix + "_index", str(support.get("category_" + suffix))
            )
            labels[index] = str(
                support.get(
                    "category_" + suffix + "_label", support.get("category_" + suffix, suffix)
                )
            )
    order = list(labels)
    if all(isinstance(key, int) for key in order):
        order.sort()
    cells = {
        (
            item["support"].get("category_b_index", str(item["support"].get("category_b"))),
            item["support"].get("category_a_index", str(item["support"].get("category_a"))),
        ): item
        for item in items
    }
    size, left = 110, 220
    headers = {key: _matrix_label_lines(labels[key], size - 12, font_size=10) for key in order}
    row_labels = {key: _matrix_label_lines(labels[key], left - 28, font_size=10) for key in order}
    top = 25 + max(len(lines) for lines in headers.values()) * 14
    row_height = max(size, max(len(lines) for lines in row_labels.values()) * 14 + 16)
    width = max(800, left + len(order) * size + 28)
    svg = [_ppc_svg(title, top + len(order) * row_height + 60, width)]
    row_top = top
    color_maximum = max(
        (
            abs(item["statistic"]["observed"] - item["statistic"]["median"])
            for item in items
            if item["statistic"].get("observed") is not None
        ),
        default=0,
    )
    color_extent = color_maximum or 0.01
    for i, key in enumerate(order):
        label = labels[key]
        header_x = left + i * size + size / 2
        svg.append(f'<text text-anchor="middle" font-size="10"><title>{_text(label)}</title>')
        for line_index, line in enumerate(headers[key]):
            svg.append(f'<tspan x="{header_x}" y="{18 + line_index * 14}">{_text(line)}</tspan>')
        svg.append("</text>")
        label_top = row_top + row_height / 2 - (len(row_labels[key]) - 1) * 7
        svg.append(f'<text text-anchor="end" font-size="10"><title>{_text(label)}</title>')
        for line_index, line in enumerate(row_labels[key]):
            svg.append(
                f'<tspan x="{left - 16}" y="{label_top + line_index * 14}">{_text(line)}</tspan>'
            )
        svg.append("</text>")
        for j, other in enumerate(order):
            x, y = left + j * size, row_top
            item = cells.get((key, other))
            if item and item["statistic"].get("observed") is not None:
                deviation = 100 * (item["statistic"]["observed"] - item["statistic"]["median"])
                color = effect_color(deviation)
                alpha = min(abs(deviation / 100) / color_extent, 1) if deviation else 1
                tooltip = (
                    f"{labels[other]} − {labels[key]}：观察减复制中位数 {format_number(deviation)} 百分点"
                )
                svg.append(
                    f"<g><title>{_text(tooltip)}</title>"
                    f'<rect x="{x}" y="{y}" width="{size - 2}" '
                    f'height="{row_height - 2}" fill="{color}" '
                    f'fill-opacity="{alpha:.3f}"/><text '
                    f'x="{x + size / 2}" y="{y + row_height / 2}" '
                    f'text-anchor="middle" font-size="12">'
                    f"{format_number(deviation)}</text></g>"
                )
            else:
                svg.append(
                    f'<rect x="{x}" y="{y}" width="{size - 2}"'
                    f' height="{row_height - 2}" fill="{PLOT["subtle"]}"/>'
                    f'<text x="{x + size / 2}" y="{y + row_height / 2}" '
                    f'text-anchor="middle" font-size="12">'
                    f"{'×' if key == other else '—'}</text>"
                )
        row_top += row_height
    svg.extend(
        _diverging_legend(
            left,
            row_top + 16,
            (-100 * color_extent, 0, 100 * color_extent),
        )
    )
    svg.append("</svg>")
    return "".join(svg)
