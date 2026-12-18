"""Readable static views of saved domain data, without sampling or inference."""

import json
from collections import Counter, defaultdict
from functools import lru_cache
from html import escape
from math import cos, isfinite, pi, sin
from pathlib import Path
from unicodedata import east_asian_width

from grammosaic.errors import InvalidInputError
from grammosaic.research.visual_style import AVAILABILITY, PLOT, category_color, sequential_color

AVAILABLE, MISSING, UNKNOWN = (
    AVAILABILITY["usable"],
    AVAILABILITY["unavailable"],
    AVAILABILITY["unresolved"],
)
PLOT_INK, PLOT_MUTED = PLOT["text"], PLOT["muted"]
PLOT_SURFACE, PLOT_SUBTLE, PLOT_GRID = PLOT["surface"], PLOT["subtle"], PLOT["grid"]
PLOT_REFERENCE, PLOT_SELECTION = PLOT["axis"], PLOT["selection"]


def _text(x, y, value, *, size=13, anchor="start", color=PLOT_INK):
    return (
        f'<text x="{x:g}" y="{y:g}" font-size="{size}" '
        f'text-anchor="{anchor}" fill="{color}">{escape(str(value))}</text>'
    )


def _wrap(value, width=38):
    lines, line, used = [], "", 0
    for character in str(value):
        size = 2 if east_asian_width(character) in {"W", "F"} else 1
        if used + size > width:
            lines.append(line)
            line, used = "", 0
        line += character
        used += size
    return [*lines, line]


def _rect(x, y, width, height, color, **attrs):
    extra = " ".join(
        f'{k.replace("_", "-")}="{escape(str(v), quote=True)}"' for k, v in attrs.items()
    )
    return (
        f'<rect x="{x:g}" y="{y:g}" width="{width:g}" height="{height:g}" fill="{color}" {extra}/>'
    )


def _material(value):
    if value.color_variable_id is None:
        return None
    item = next((m for m in value.materials if m.id == value.color_variable_id), None)
    if item is None:
        raise InvalidInputError("地图着色材料不属于原保存视图。")
    return item


def _column(value, material):
    """Old saved source-only snapshots retain their original column identities."""
    columns = {item.column_id for item in value.data.variables}
    return material.id if material.id in columns else material.measurement.id


def _material_names(value):
    return {
        **{m.measurement.id: m.name for m in value.materials},
        **{_column(value, m): m.name for m in value.materials},
    }


def _location(longitude, latitude):
    return (
        longitude is not None
        and latitude is not None
        and isfinite(longitude)
        and isfinite(latitude)
        and abs(longitude) <= 180
        and abs(latitude) <= 90
    )


def _clip_ring(points, bound, keep_right):
    """Clip cartographic geometry, never scientific objects."""
    output, previous = [], points[-1]
    for current in points:
        inside = current[0] >= bound if keep_right else current[0] <= bound
        was_inside = previous[0] >= bound if keep_right else previous[0] <= bound
        if inside != was_inside:
            fraction = (bound - previous[0]) / (current[0] - previous[0])
            output.append((bound, previous[1] + fraction * (current[1] - previous[1])))
        if inside:
            output.append(current)
        previous = current
    return output


@lru_cache(maxsize=1)
def _basemap():
    """Reuse the installed workbench Natural Earth asset, without network access."""
    path = Path(__file__).resolve().parents[2] / "frontend/public/world-reference.topo.json"
    value = json.loads(path.read_text())
    if value.get("version") != "natural-earth-reference-v1":
        raise InvalidInputError("报告底图资源版本不符合要求。")
    sx, sy = value["transform"]["scale"]
    tx, ty = value["transform"]["translate"]
    arcs = []
    for arc in value["arcs"]:
        x = y = 0
        coordinates = []
        for dx, dy in arc:
            x, y = x + dx, y + dy
            coordinates.append((x * sx + tx, y * sy + ty))
        arcs.append(coordinates)
    layers = {}
    for layer in ("land", "lakes"):
        rings = []
        for geometry in value["objects"][layer]["geometries"]:
            polygons = (
                geometry["arcs"] if geometry["type"] == "MultiPolygon" else [geometry["arcs"]]
            )
            for polygon in polygons:
                for ring in polygon:
                    coordinates = []
                    for index in ring:
                        arc = arcs[index] if index >= 0 else list(reversed(arcs[~index]))
                        coordinates.extend(arc if not coordinates else arc[1:])
                    # Unwrap then clip: an antimeridian coast must not fill the ocean.
                    unwrapped = [coordinates[0]]
                    for lon, lat in coordinates[1:]:
                        previous = unwrapped[-1][0]
                        while lon - previous > 180:
                            lon -= 360
                        while lon - previous < -180:
                            lon += 360
                        unwrapped.append((lon, lat))
                    for shift in (-360, 0, 360):
                        clipped = _clip_ring(
                            [(lon + shift, lat) for lon, lat in unwrapped], -180, True
                        )
                        if clipped:
                            clipped = _clip_ring(clipped, 180, False)
                        if len(clipped) >= 3:
                            rings.append(clipped)
        layers[layer] = rings
    return layers


def _map(value, selected, top):
    material = _material(value)
    variable_id = material.measurement.id if material else None
    column_id = _column(value, material) if material else None
    distribution = next(
        (d for d in value.data.descriptive.variables if d.column_id == column_id), None
    )
    categories = distribution.categories if distribution else []
    numeric = distribution.numeric if distribution and distribution.kind == "continuous" else None
    lo, hi = (numeric.minimum, numeric.maximum) if numeric else (None, None)
    rows = (
        list(
            {r.object_key: r for r in value.data.observations if r.column_id == column_id}.values()
        )
        if material
        else value.data.descriptive.sample_sites
    )
    body = [_text(28, top, material.name if material else "资料位置与共同可用性", size=17)]
    top += 26
    left, width, height = 48, 824, 390

    def project(lon, lat):
        return left + (lon + 180) / 360 * width, top + (90 - lat) / 180 * height

    body.append(_rect(left, top, width, height, PLOT_SURFACE))
    for layer, color, stroke in (
        ("land", "#ededed", "#c9c9c9"),
        ("lakes", PLOT_SURFACE, PLOT_GRID),
    ):
        commands = []
        for ring in _basemap()[layer]:
            points = [project(lon, lat) for lon, lat in ring]
            commands.append("M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in points) + "Z")
        body.append(
            f'<path data-basemap="{layer}" d="{"".join(commands)}" fill="{color}" '
            f'fill-rule="evenodd" stroke="{stroke}" stroke-width=".45"/>'
        )
    for lon in range(-120, 181, 60):
        x, _ = project(lon, 90)
        body.append(
            f'<path d="M{x:g},{top:g}v{height}" stroke="{PLOT_GRID}" stroke-dasharray="2 5"/>'
        )
        body.append(_text(x, top + height + 18, f"{lon}°", size=11, anchor="middle"))
    for lat in (-60, -30, 0, 30, 60):
        _, y = project(-180, lat)
        body.append(
            f'<path d="M{left},{y:g}h{width}" stroke="{PLOT_GRID}" stroke-dasharray="2 5"/>'
        )
        body.append(_text(42, y + 4, f"{lat}°", size=11, anchor="end"))
    paired = not material and value.data.descriptive.basis == "language_equal_paired"
    # Mirror selectedExplorationSites: explicit societies select their own connection,
    # even when the selection also contains that connection's language.
    specific_languages = {
        row.language_key
        for row in rows
        if not material and row.society_key and row.society_key in selected
    }

    def is_selected(row):
        if material:
            return row.object_key in selected
        return bool(
            row.society_key in selected
            or (
                row.language_key not in specific_languages
                and selected.intersection(row.object_keys)
            )
        )

    located = [row for row in rows if _location(row.longitude, row.latitude)]
    for row in sorted(
        located,
        key=is_selected,
    ):
        highlighted = is_selected(row)
        if material:
            if row.unit_observation_count > 1 or row.unit_usable is None:
                color = UNKNOWN
                reason = (
                    "多条原观察，取值未确定" if row.unit_observation_count > 1 else "取值未确定"
                )
                detail = f"{row.name or row.object_id}；{reason}"
            else:
                if row.unit_usable is False:
                    color = MISSING
                elif not row.selection_eligible:
                    color = PLOT_REFERENCE
                elif distribution and distribution.kind == "continuous":
                    color = UNKNOWN
                    if isinstance(row.value, (int, float)):
                        bounds = (lo, hi) if lo is not None and hi is not None else (row.value,) * 2
                        color = sequential_color(row.value, *bounds)
                else:
                    color = category_color(row.value, variable_id)
                inclusion = (
                    "；未纳入本次比较" if row.unit_usable and not row.selection_eligible else ""
                )
                detail = (
                    f"{row.name or row.object_id}；原值={row.value}；状态={row.status}{inclusion}"
                )
            sector = None
        else:
            excluded = bool(row.reasons) and all(
                why == "outside_category_selection" for why in row.reasons.values()
            )
            color = (
                PLOT_REFERENCE
                if excluded
                else AVAILABLE
                if row.common_usable is True
                else MISSING
                if row.common_usable is False
                else UNKNOWN
            )
            detail = (
                f"{row.name}；共同可用={row.common_usable}；权重={row.weight}"
                f"；有效社会 n={row.complete_societies}" + ("；未纳入本次比较" if excluded else "")
            )
            n = row.complete_societies
            sector = (
                (
                    0
                    if row.common_usable is False
                    else 1 / min(n, 5)
                    if n is not None and n > 0
                    else None
                )
                if paired
                else None
            )
        x, y = project(row.longitude, row.latitude)
        role = (
            "语言"
            if (row.unit == "original_language_record" if material else row.society_key is None)
            else "社会"
        )
        opacity = (
            1
            if material or row.common_usable is True
            else 0.22
            if row.common_usable is False
            else 0.65
        )
        body.append(
            f'<g data-map-point="true" data-role="{role}" opacity="{opacity}">'
            f"<title>{escape(detail)}；{role}位置</title>"
        )
        body.append(
            f'<circle cx="{x:g}" cy="{y:g}" r="4.5" fill="{"none" if paired else PLOT_SURFACE}" '
            f'stroke="{AVAILABILITY["unavailableInk"] if color == MISSING else color}" stroke-width="1.1"/>'
        )
        if paired and sector is not None and 0 < sector < 1:
            angle = 2 * pi * sector
            body.append(
                f'<path d="M{x:g},{y:g}L{x:g},{y - 4.5:g}A4.5,4.5 0 {int(sector > 0.5)} 1 '
                f'{x + 4.5 * sin(angle):g},{y - 4.5 * cos(angle):g}Z" fill="{color}"/>'
            )
        elif not paired or sector == 1:
            body.append(f'<circle cx="{x:g}" cy="{y:g}" r="3.6" fill="{color}"/>')
        if paired and (sector is None or row.common_usable is None):
            body.append(_text(x + 7, y - 5, "?", size=9))
        if highlighted:
            body.append(
                f'<circle cx="{x:g}" cy="{y:g}" r="7" fill="none" '
                f'stroke="{PLOT_SELECTION}" stroke-width="2"/>'
            )
        body.append("</g>")
    top += height + 43
    if material:
        if distribution and distribution.kind == "continuous":
            if lo is not None and hi is not None:
                for i in range(32):
                    body.append(
                        _rect(
                            28 + i * 6,
                            top - 12,
                            6,
                            12,
                            sequential_color(lo + (hi - lo) * i / 31, lo, hi),
                        )
                    )
                direction = "（浅→深）" if hi != lo else ""
                body.append(_text(232, top, f"原值 {lo:g} — {hi:g}{direction}"))
            else:
                body.append(_text(28, top, "原资料没有可用数值范围。"))
            top += 24
        elif distribution:
            for category in categories:
                lines = _wrap(f"{category.label} [{category.code}]", 105)
                body.append(_rect(28, top - 11, 12, 12, category_color(category.code, variable_id)))
                body.extend(_text(48, top + i * 17, line, size=12) for i, line in enumerate(lines))
                top += len(lines) * 17 + 4
        body.append(
            _text(
                28,
                top,
                "橙：缺失／不可用；蓝灰：未确定；中灰：未纳入。每点为原语言或社会对象，不是模型概率。",
                size=12,
            )
        )
    else:
        body.append(
            _text(
                28,
                top,
                "绿：共同可用；橙（透明度 0.22）：未共同可用；灰（0.65）：未确定；中灰：未纳入。",
                size=12,
            )
        )
        top += 19
        body.append(
            _text(
                28,
                top,
                "语言—社会贡献：每语言总权重为 1，贡献为 1/n；n > 5 时角度保底为 1/5。"
                if paired
                else "按原语言或社会对象展示，不使用贡献扇形。",
                size=12,
            )
        )
    top += 21
    body.append(
        _text(
            28,
            top,
            f"有位置的候选项 {len(located)} / {len(rows)}；无位置项未画在地图上，未从资料中删除。",
            size=12,
        )
    )
    top += 20
    body.append(
        _text(
            28,
            top,
            "位置沿原保存资料；语言位置不替代社会位置。底图：与工作台共用的 Natural Earth。",
            size=12,
        )
    )
    return body, top + 34


def _forest(value, selected, top):
    topology = value.data.topology
    nodes = {node.id: node for node in topology.nodes}
    children = defaultdict(list)
    for edge in topology.edges:
        children[edge.parent_id].append(edge.child_id)
    selected_languages = set(selected)
    for site in value.data.descriptive.sample_sites:
        if selected.intersection(site.object_keys) and site.language_key:
            selected_languages.add(site.language_key)
    counts, chosen = Counter(), Counter()
    for language in topology.languages:
        identity, seen = language.node_id, set()
        while identity in nodes and identity not in seen:
            seen.add(identity)
            counts[identity] += 1
            chosen[identity] += int(
                language.object_key in selected_languages
                or language.language_id in selected_languages
            )
            identity = nodes[identity].parent_id
    roots = sorted(
        (r for r in topology.display_root_ids if r in nodes), key=lambda r: (-counts[r], r)
    )
    body = [
        _text(28, top, "Glottolog 分类森林概览", size=17),
        _text(
            28,
            top + 23,
            "各根独立；数字为原资料语言数，深色边框标出含所选对象的分支；不是数值 BM 树。",
            size=12,
        ),
    ]
    top += 42
    # Fixed two-column overview: selection never removes unselected roots.
    for index, root in enumerate(roots[:12]):
        x, y = 28 + index % 2 * 438, top + index // 2 * 104
        name = nodes[root].name or nodes[root].glottocode
        body.append(
            f'<g data-forest-root="{escape(root, quote=True)}"><title>'
            f"{escape(name)}；语言 {counts[root]}；含所选 {chosen[root]}</title>"
        )
        body.append(
            _rect(
                x,
                y,
                418,
                94,
                PLOT_SUBTLE,
                stroke=PLOT_SELECTION if chosen[root] else PLOT_GRID,
                rx=7,
            )
        )
        lines = _wrap(name, 44)
        body.append(
            _text(
                x + 12,
                y + 22,
                f"{lines[0]}{'…' if len(lines) > 1 else ''} · {counts[root]}",
                size=14,
            )
        )
        branch_ids = sorted((c for c in children[root] if counts[c]), key=lambda c: (-counts[c], c))
        for offset, child in enumerate(branch_ids[:2]):
            cy = y + 48 + offset * 19
            body.append(
                f'<path d="M{x + 18},{y + 29}V{cy}H{x + 31}" fill="none" stroke="{PLOT_MUTED}"/>'
            )
            label = nodes[child].name or nodes[child].glottocode
            lines = _wrap(label, 39)
            body.append(
                _text(
                    x + 36,
                    cy + 4,
                    f"{lines[0]}{'…' if len(lines) > 1 else ''} · {counts[child]}",
                    size=12,
                    color=PLOT_INK if chosen[child] else PLOT_MUTED,
                )
            )
        if len(branch_ids) > 2:
            body.append(_text(x + 250, y + 82, f"另 {len(branch_ids) - 2} 分支", size=11))
        if not branch_ids:
            body.append(_text(x + 12, y + 52, "该根无下级分类分支", size=12, color=PLOT_MUTED))
        body.append("</g>")
    top += ((min(12, len(roots)) + 1) // 2) * 104
    if len(roots) > 12:
        rest = roots[12:]
        body.append(
            _text(
                28,
                top + 8,
                f"另 {len(rest)} 个独立根：{sum(counts[r] for r in rest)} 种语言，"
                f"含所选 {sum(chosen[r] for r in rest)} 种。",
                size=12,
            )
        )
        top += 28
    body.append(
        _text(
            28,
            top + 8,
            f"共 {len(roots)} 个独立根；分类未知语言：{topology.unknown_language_count}。"
            "概览收起分支不排除语言。",
            size=12,
        )
    )
    return body, top + 36


def _coverage_rows(dimension):
    """Sum disjoint saved groups only, marking the condensed remainder explicitly."""
    rows = sorted(dimension.rows, key=lambda r: (-r.candidate_count, r.label))
    visible = [r.model_dump() for r in rows[:12]]
    if len(rows) > 12:
        rest = rows[12:]
        visible.append(
            dict(
                key="__other__",
                label=f"其余 {len(rest)} 组（汇总）",
                candidate_count=sum(r.candidate_count for r in rest),
                common_count=sum(r.common_count for r in rest),
                candidate_site_indices=[i for r in rest for i in r.candidate_site_indices],
                cells=[
                    dict(
                        column_id=c.column_id or c.variable_id,
                        variable_id=c.variable_id,
                        **{
                            field: sum(
                                getattr(
                                    next(
                                        v
                                        for v in r.cells
                                        if (v.column_id or v.variable_id)
                                        == (c.column_id or c.variable_id)
                                    ),
                                    field,
                                )
                                for r in rest
                            )
                            for field in (
                                "usable_count",
                                "unavailable_count",
                                "unresolved_count",
                                "excluded_by_selection_count",
                            )
                        },
                    )
                    for c in rest[0].cells
                ],
            )
        )
    return visible


def _coverage(value, selected, top, *, missing):
    summary = value.data.descriptive
    names = _material_names(value)
    body = []
    if not summary.grouped_coverage:
        return [_text(28, top, "原保存资料未提供组别覆盖；未以零值代替。")], top + 32
    for dimension in summary.grouped_coverage:
        unit = "语言" if dimension.unit == "language" else "社会"
        label = "Family" if dimension.dimension == "family" else "Area"
        rows = _coverage_rows(dimension)
        variables = (
            [*(summary.sample_column_ids or summary.sample_variables), None] if missing else [None]
        )
        for offset in range(0, len(variables), 5):
            columns = variables[offset : offset + 5]
            body += [
                _text(28, top, f"{label} · 按{unit}计数", size=16),
                _text(
                    28,
                    top + 21,
                    "组内比例以候选数为分母；绿：可用，橙：未可用，蓝灰：未确定，中灰：未纳入。"
                    if missing
                    else "浅条：候选，深条：共同可用；各组使用相同数量尺度。",
                    size=12,
                ),
            ]
            top += 48
            cell_width = 590 / len(columns)
            if missing:
                max_lines = 1
                for index, variable in enumerate(columns):
                    text = _wrap(
                        names.get(variable, variable) if variable else "全部变量共同可用",
                        max(10, int(cell_width / 7)),
                    )
                    max_lines = max(max_lines, len(text))
                    body.extend(
                        _text(288 + index * cell_width, top + i * 16, line, size=11)
                        for i, line in enumerate(text)
                    )
                top += max_lines * 16 + 8
            maximum = max((r["candidate_count"] for r in rows), default=1) or 1
            for row in rows:
                selected_row = any(
                    selected.intersection(summary.sample_sites[i].object_keys)
                    for i in row["candidate_site_indices"]
                )
                lines = _wrap(row["label"], 31)
                height = max(48, len(lines) * 16 + 19)
                body.append(
                    _rect(
                        24,
                        top - 15,
                        870,
                        height - 3,
                        PLOT_SURFACE if selected_row else PLOT_SUBTLE,
                        stroke=PLOT_SELECTION if selected_row else "none",
                        rx=3,
                    )
                )
                body.extend(_text(34, top + i * 16, line, size=12) for i, line in enumerate(lines))
                body.append(
                    _text(
                        34,
                        top + len(lines) * 16,
                        f"候选 {row['candidate_count']} {unit}",
                        size=11,
                        color=PLOT_MUTED,
                    )
                )
                if not missing:
                    width = 396 * row["candidate_count"] / maximum
                    body.append(_rect(288, top - 9, width, 14, PLOT_GRID))
                    body.append(
                        _rect(288, top - 9, 396 * row["common_count"] / maximum, 14, AVAILABLE)
                    )
                    percentage = (
                        f"{100 * row['common_count'] / row['candidate_count']:.1f}%"
                        if row["candidate_count"]
                        else "不可计算"
                    )
                    body.append(
                        _text(
                            700,
                            top + 3,
                            f"{row['common_count']} / {row['candidate_count']} · {percentage}",
                            size=12,
                        )
                    )
                else:
                    for index, variable in enumerate(columns):
                        cell = next(
                            c
                            for c in row["cells"]
                            if (c.get("column_id") or c["variable_id"]) == variable
                        )
                        x = 288 + index * cell_width
                        count = row["candidate_count"]
                        body.append(
                            f'<g data-coverage-cell="{escape(str(variable), quote=True)}"><title>'
                            f"{escape(row['label'])}；可用 {cell['usable_count']}；"
                            f"未可用 {cell['unavailable_count']}；"
                            f"未确定 {cell['unresolved_count']}；"
                            + (
                                f"未纳入 {cell['excluded_by_selection_count']}；"
                                if cell.get("excluded_by_selection_count")
                                else ""
                            )
                            + f"候选 {count} {unit}</title>"
                        )
                        position = x
                        for field, color in (
                            ("usable_count", AVAILABLE),
                            ("unavailable_count", MISSING),
                            ("unresolved_count", UNKNOWN),
                            ("excluded_by_selection_count", PLOT_REFERENCE),
                        ):
                            if field == "excluded_by_selection_count" and not cell.get(field):
                                continue
                            width = (cell_width - 18) * cell.get(field, 0) / count if count else 0
                            body.append(_rect(position, top - 9, width, 12, color))
                            position += width
                        text = f"{cell['usable_count']}/{count}" if count else "0/0（不可计算）"
                        body.append(_text(x, top + 20, text, size=11))
                        body.append("</g>")
                top += height
            top += 24
    return body, top


def _missing_patterns(value, selected, top):
    summary = value.data.descriptive
    names = _material_names(value)
    units = {
        "original_language": "原语言",
        "original_society": "原社会",
        "fixed_link_or_unlinked_original": "固定配对或未配对原记录",
    }
    body = [
        _text(28, top, f"未共同可用原因组合 · {units[summary.missing_pattern_unit]}", size=16),
        _text(
            28,
            top + 23,
            f"候选 {summary.candidate_units}；共同可用 {summary.common_units}。"
            "此处与 Family／Area 计数单位可能不同。",
            size=12,
        ),
    ]
    top += 49
    reasons = {
        "no_observation": "无观察",
        "no_corresponding_object": "没有对应对象",
        "missing": "缺失",
        "source_missing": "来源缺失",
        "outside_category_selection": "未纳入本次比较",
        "not_applicable": "不适用",
        "null_value": "空值",
        "empty_value": "空白值",
        "unknown": "来源标为未知",
        "uncertain": "来源标为不确定",
        "mixed": "混合值",
        "undetermined": "语义未定",
        "no_pair": "无配对",
        "no_fixed_pair": "无固定对应",
        "multiple_observations": "重复观察",
        "multiple_original_observations": "重复观察",
        "ambiguous_language_identity": "语言身份未确定",
        "invalid": "非法值",
        "missing_value": "缺失值",
        "transform_undefined": "加工未定义",
    }
    patterns = sorted(summary.missing_patterns, key=lambda p: -p.units)
    maximum = max((p.units for p in patterns), default=1) or 1
    for pattern in patterns[:8]:
        label = "；".join(
            f"{names.get(k, '跨库对应' if k == '__link__' else k)}：{reasons.get(r, r)}"
            for k, r in pattern.reasons.items()
        )
        lines = _wrap(label, 65)
        highlighted = any(
            site.reasons == pattern.reasons and selected.intersection(site.object_keys)
            for site in summary.sample_sites
        )
        body.append(f'<g opacity="{1 if not selected or highlighted else 0.4}">')
        body.extend(_text(28, top + i * 16, line, size=11) for i, line in enumerate(lines))
        body.append(_rect(490, top - 10, 335 * pattern.units / maximum, 13, PLOT_REFERENCE))
        body += [_text(838, top + 1, pattern.units, size=12), "</g>"]
        top += max(29, len(lines) * 16 + 10)
    if len(patterns) > 8:
        highlighted = any(
            site.reasons == pattern.reasons and selected.intersection(site.object_keys)
            for pattern in patterns[8:]
            for site in summary.sample_sites
        )
        body.append(f'<g opacity="{1 if not selected or highlighted else 0.4}">')
        body.append(
            _text(
                28,
                top,
                f"其余 {len(patterns) - 8} 种原因组合共 "
                f"{sum(p.units for p in patterns[8:])} 项（仍计入总体）。",
                size=12,
            )
        )
        body.append("</g>")
        top += 24
    if not patterns:
        body.append(_text(28, top, "原保存资料无未共同可用原因组合。", size=12))
        top += 24
    return body, top + 12


def render_visualization_svg(value, reading=None, object_keys=None):
    """Render the complete saved population; selections highlight, never filter."""
    reading = reading or value.view
    selected = set(object_keys or [])
    if not selected <= {row.object_key for row in value.data.observations}:
        raise InvalidInputError("报告选中的对象不属于原领域视图。")
    if reading not in {"map", "phylogeny", "linked", "sample", "missing"}:
        raise InvalidInputError("不支持的领域图读法。")
    body, top = [_text(28, 31, value.title, size=21)], 65
    if reading in {"map", "linked"}:
        part, top = _map(value, selected, top)
        body += part
    if reading in {"phylogeny", "linked"}:
        part, top = _forest(value, selected, top)
        body += part
    if reading in {"sample", "missing"}:
        summary = value.data.descriptive
        weight_basis = "社会等权" if summary.basis == "society_equal" else "语言等权"
        body.append(
            _text(
                28,
                top,
                f"共同样本：{summary.language_count} 种语言 · {summary.society_count} 个社会 · "
                f"{summary.contribution_count} 条贡献",
                size=15,
            )
        )
        body.append(
            _text(
                28,
                top + 22,
                f"{weight_basis}总贡献：{summary.total_weight:g}；下列覆盖条按原对象计数，不用贡献权重替代。",
                size=12,
            )
        )
        part, top = _coverage(value, selected, top + 54, missing=reading == "missing")
        body += part
        if reading == "missing":
            part, top = _missing_patterns(value, selected, top)
            body += part
    if selected:
        body.append(
            _text(
                28,
                top,
                f"所选原对象 {len(selected)} 个；选择用于定位，图中总体与计数仍为原保存资料。",
                size=12,
            )
        )
        top += 25
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-label="{escape(value.title, quote=True)}" viewBox="0 0 920 {top + 15}" '
        'font-family="sans-serif">'
        + _rect(0, 0, 920, top + 15, PLOT_SURFACE, data_role="plot-background")
        + "".join(body)
        + "</svg>"
    )
