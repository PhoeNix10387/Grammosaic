"""Selected readings at a cited location. The result file owns the full definition."""

import re
from decimal import Decimal, InvalidOperation

from pydantic import JsonValue

from grammosaic.platform.contracts import Model


class CitedQuantity(Model):
    reference: str
    kind: str
    values: dict[str, JsonValue]
    semantics: dict[str, JsonValue]
    context: dict[str, JsonValue]

    def select_value(self, field):
        # A scalar citation needs the basis that gives that field meaning,
        # not all other estimates saved at the same position.
        basis = {k: v for k, v in self.values.items() if k in _BASE and k != field}
        context = self.context | ({"basis": basis} if basis else {})
        return self.model_copy(update={"values": {field: self.values[field]}, "context": context})


_BASE = {
    "numerator",
    "denominator",
    "numerator_weight",
    "denominator_weight",
    "fit_count",
    "average_count",
    "members",
    "reference_numerator",
    "reference_denominator",
    "focal_numerator",
    "focal_denominator",
    "reference_numerator_weight",
    "reference_denominator_weight",
    "focal_numerator_weight",
    "focal_denominator_weight",
}
_ROOTS = {"", "/data", "/data/value"}


def _field(name):
    return name.replace("~1", "/").replace("~0", "~")


def _present(raw, *fields):
    return {k: raw[k] for k in fields if raw.get(k) is not None}


def _origin(item):
    link = item.get("original") or {}
    mount = link.get("mount") or {}
    # Large original selections already have a stable manifest address.
    return {
        **_present(link, "sha256", "records"),
        **_present(mount, "run_id", "artifact_name", "pointer", "source_pointer", "row_indices"),
    }


def cited_quantities(reference, artifact, pointer):
    """Read the selected quantities only. A directory entry is not a saved numerical reading."""
    tool = artifact.get("tool")
    owned = (artifact.get("data") or {}).get("value") or {}
    if not isinstance(owned, dict) or artifact.get("status", "ok") != "ok":
        return []
    if tool == "knowledge.contrast" and owned.get("collection") == "study":
        from grammosaic.research.knowledge.quantities import readings

        return readings(reference, artifact, owned, pointer)
    if tool in {"research.record.read", "research.record.save"}:
        readings = owned.get("quantity_readings") or []
        if pointer in {
            "",
            "/data",
            "/data/value",
            "/data/value/quantity_readings",
            "/data/value/content",
            "/data/value/summary",
        }:
            return [CitedQuantity.model_validate(q) for q in readings]
        match = re.fullmatch(
            r"/data/value/quantity_readings/(0|[1-9][0-9]*)(?:/values(?:/([^/]+))?)?", pointer
        )
        if match and int(match[1]) < len(readings):
            reading = CitedQuantity.model_validate(readings[int(match[1])])
            if match[2] is None:
                return [reading]
            if _field(match[2]) in reading.values:
                return [reading.select_value(_field(match[2]))]
        return []
    if tool in {"exploration.sample", "data.connections"} or (
        tool == "workspace.reference" and owned.get("kind") == "common_sample"
    ):
        return _sample_quantities(reference, artifact, owned, pointer)
    if tool not in {"code.artifact", "workspace.reference"}:
        return []
    if owned.get("visual_selection") or owned.get("selection"):
        return _code_quantities(reference, artifact, owned, pointer)
    if tool != "code.artifact":
        return []
    items = (owned.get("results") or {}).get("items") or []
    selected = None
    if pointer not in {
        "",
        "/data",
        "/data/value",
        "/data/value/results",
        "/data/value/results/items",
    }:
        match = re.fullmatch(
            r"/data/value/results/items/(0|[1-9][0-9]*)(?:/values(?:/([^/]+))?)?", pointer
        )
        if not match:
            return []
        index, selected = int(match[1]), match[2]
        items = items[index : index + 1]
    readings = []
    for item in items:
        # An overview names available items. Only detailed reads report values.
        if "values" not in item or not item.get("record_target"):
            continue
        values = item["values"]
        if selected is not None:
            name = _field(selected)
            if name not in values:
                continue
        original = _origin(item)
        reading = CitedQuantity(
            reference=reference,
            kind=item["kind"],
            values=values,
            semantics={
                field: item[field]
                for field in (
                    "key",
                    "label",
                    "target",
                    "unit",
                    "contrast",
                    "focal",
                    "reference",
                    "weighting",
                    "scope",
                    "method",
                    "interval_method",
                    "point_status",
                    "interval_status",
                    "fields",
                )
                if field in item
            },
            context={
                "target": item["record_target"],
                **({"original": original} if original else {}),
                **_present(owned, "sha256"),
                "diagnostics": [
                    {k: issue[k] for k in ("affects", "severity", "message")}
                    for issue in item.get("diagnostics", [])
                ],
            },
        )
        readings.append(reading if selected is None else reading.select_value(name))
    return readings


def _sample_quantities(reference, artifact, owned, pointer):
    from grammosaic.research.cited_objects import cited_objects

    if artifact["tool"] == "workspace.reference":
        sample = owned.get("value") or {}
    elif artifact["tool"] == "data.connections":
        sample = (owned.get("summary") or {}).get("matched_sample") or {}
    else:
        sample = owned
    if not sample.get("sample_ref"):
        return []
    targets = cited_objects(artifact, pointer)
    if len(targets) != 1 or targets[0].kind != "common_sample":
        return []
    target = targets[0]
    loc = target.sample_reading
    if loc and loc.estimate and sample.get("estimate"):
        return _contrast_reading(reference, target, sample, pointer)
    if not loc or not loc.cell or not loc.axes:
        return []
    row, column = loc.cell
    table = sample.get("table") or {}
    cell = sample.get("selected_cell") or {}
    metric = loc.metric
    if [cell.get("row"), cell.get("column")] != [row, column]:
        cell = {}
    if not cell and tuple(table.get("axes") or ()) == loc.axes:
        cells = table.get("cells") or []
        cell = next((c for c in cells if c["row"] == row and c["column"] == column), {})
        if cell:
            # Keep the marginal from the calculation, even if only one cell is shown.
            cell = {
                **cell,
                "row_total": (table.get("row_totals") or {}).get(row),
                "column_total": (table.get("column_totals") or {}).get(column),
                "total": table.get("total"),
            }
    if not cell or metric not in {"row_proportion", "column_proportion", "joint_proportion"}:
        return []
    denominator = {
        "row_proportion": "row_total",
        "column_proportion": "column_total",
        "joint_proportion": "total",
    }[metric]
    if cell.get(denominator) is None or metric not in cell:
        return []
    row_label = cell.get("row_label") or (table.get("row_labels") or {}).get(row, row)
    column_label = cell.get("column_label") or (table.get("column_labels") or {}).get(
        column, column
    )
    suffix = "_weight" if loc.weighting != "members" else ""
    return [
        CitedQuantity(
            reference=reference,
            kind="sample_rate",
            values={
                "point": cell[metric],
                "numerator" + suffix: cell["weight"],
                "denominator" + suffix: cell[denominator],
                **_present(cell, "members"),
            },
            semantics={
                "unit": "fraction",
                "weighting": loc.weighting,
                "estimate": metric,
                "label": f"{row_label} × {column_label}",
                "scope": {
                    "row_total": row_label,
                    "column_total": column_label,
                    "total": "完整共同样本",
                }[denominator],
                "fields": {
                    "point": metric,
                    "numerator" + suffix: "weight",
                    "denominator" + suffix: denominator,
                },
            },
            context={
                "target": target.model_dump(mode="json", exclude_none=True),
                **_present(cell, "qualifications"),
                **_present(sample, "comparison"),
            },
        )
    ]


def _contrast_reading(reference, target, sample, pointer):
    """Preserve the actual two denominators even for a citation of the difference alone."""
    base = pointer.removeprefix("/data/value")
    if base.startswith("/value"):
        base = base.removeprefix("/value")
    if (
        pointer not in _ROOTS
        and not re.fullmatch(
            r"/estimate(?:/estimate|/groups(?:/[01](?:/(?:estimate|weight_denominator|"
            r"weighted_numerator|event_rows|rows|languages))?)?)?",
            base,
        )
        and base != ""
    ):
        return []
    estimate = sample["estimate"]
    reading = target.sample_reading
    spec = reading.estimate
    groups = estimate["groups"]
    values = {"point": estimate["estimate"]}
    for name, group in zip(("reference", "focal"), groups, strict=True):
        values.update(
            {
                name + "_denominator": group["rows"],
                name + "_denominator_weight": group["weight_denominator"],
                name + "_numerator_weight": group["weighted_numerator"],
                name + "_point": group["estimate"],
            }
        )
        if group.get("event_rows") is not None:
            values[name + "_numerator"] = group["event_rows"]
    columns = sample.get("columns") or {}
    outcome = columns.get(spec.outcome_id) or {}
    return [
        CitedQuantity(
            reference=reference,
            kind="sample_contrast",
            values=values,
            semantics={
                "unit": "fraction" if estimate["statistic"] == "proportion" else "original",
                "statistic": estimate["statistic"],
                "weighting": reading.weighting,
                "outcome": outcome.get("name", spec.outcome_id),
                "event": estimate.get("event_label") or spec.category,
                "group": (columns.get(spec.contrast.column) or {}).get(
                    "name", spec.contrast.column
                ),
                "reference": groups[0]["label"],
                "focal": groups[1]["label"],
                "direction": estimate["direction"],
                "exact": bool(sample.get("match_filter")),
                "retain_parent_weights": spec.retain_parent_weights,
                "allocation_scope": spec.allocation_scope,
            },
            context={
                "target": target.model_dump(mode="json", exclude_none=True),
                "allocation_rows": estimate["allocation_rows"],
                "compared_rows": estimate["compared_rows"],
                "language_count": estimate["language_count"],
                "shared_languages": estimate["shared_languages"],
                "shared_observations": estimate["shared_observations"],
                **_present(sample, "comparison"),
            },
        )
    ]


def _contrast_text(meaning, values):
    weighted = meaning["weighting"] != "members"
    order = {
        "members": "每行一份",
        "equal_language": "在全样本按语言条目分配，再分组",
        "equal_language_within_group": "先分组，再按语言条目分配",
    }[meaning["weighting"]]
    if meaning.get("allocation_scope") == "compared":
        order = "两组并集内每个语言条目的配对平分一份"
    if meaning["exact"]:
        order += (
            "，仅精确配对"
            + ("，保留原权重" if meaning["retain_parent_weights"] else "，在保留行上重分")
            if weighted
            else "，仅精确配对"
        )
    proportion = meaning["statistic"] == "proportion"

    def term(group):
        label = meaning[group]
        denominator = values.get(group + "_denominator_weight")
        numerator = values.get(group + "_numerator_weight")
        if not denominator or numerator is None:
            return f"{label}（无有效分母）"
        return f"{label}（{numerator:.6g} / {denominator:.6g}）"

    outcome = meaning["outcome"] + (f"取“{meaning['event']}”的比例" if proportion else "的均值")
    kind = "分子和分母按权重合计" if weighted else "分母为行数"
    point = values.get("point")
    delta = (
        ""
        if point is None
        else (f"，差 {100 * point:+.4g} 个百分点" if proportion else f"，差 {point:+.5g}")
    )
    return f"{outcome}，{order}。{term('focal')}减去{term('reference')}{delta}。{kind}。"


def _code_quantities(reference, artifact, owned, pointer):
    from grammosaic.research.cited_objects import cited_objects

    visual = owned.get("visual_selection")
    marks = re.fullmatch(r"/data/value/visual_selection(?:/items(?:/(\d+))?)?", pointer)
    if visual and (pointer in _ROOTS or marks):
        targets = cited_objects(artifact, pointer)
        if len(targets) != 1 or not targets[0].selection_ids:
            return []
        selected = set(targets[0].selection_ids)
        return [
            quantity
            for item in visual["items"]
            if item["id"] in selected
            if (quantity := _plotted_quantity(reference, visual, item, targets[0], owned))
        ]
    # Keep a free-code scalar addressable without inventing an estimand from a header.
    loc = re.fullmatch(
        r"/data/value/(?:visual_selection/items/(\d+)/sources/(\d+)/)?selection/rows/(\d+)/(\d+)",
        pointer,
    )
    if not loc:
        return []
    source = visual["items"][int(loc[1])]["sources"][int(loc[2])] if loc[1] else owned
    table = source["selection"]
    row, index = int(loc[3]), int(loc[4])
    # A CSV record can extend beyond the header. That cell is still available
    # by position, but it cannot supply a named scientific quantity.
    if row >= len(table["rows"]) or index >= min(len(table["columns"]), len(table["rows"][row])):
        return []
    column = table["columns"][index]
    if table["columns"].count(column) != 1:
        return []
    raw = table["rows"][row][index]
    try:
        if not Decimal(str(raw)).is_finite():
            return []
    except InvalidOperation:
        return []
    targets = cited_objects(artifact, pointer)
    if len(targets) != 1 or not targets[0].column:
        return []
    return [
        CitedQuantity(
            reference=reference,
            kind="table_cell",
            values={"value": raw},
            semantics={"label": column, "fields": {"value": column}},
            context={
                "target": targets[0].model_dump(mode="json", exclude_none=True),
                **_present(source, "sha256"),
            },
        )
    ]


def _plotted_quantity(reference, visual, item, target, owned):
    chart = visual.get("encoding") or {}
    binding = chart.get("source") or {}
    measure = chart.get("measure") or {}
    plots = {}
    for source in item.get("sources") or []:
        if any(source["reference"].get(k) != binding.get(k) for k in ("run_id", "artifact_name")):
            continue
        data = source["selection"]
        for index, row in zip(data["row_indices"], data["rows"], strict=True):
            plots[index] = dict(zip(data["columns"], row, strict=True))
    # A band or a whole curve has no unique scalar. Keep the selection only.
    if len(plots) != 1:
        return None
    index, row = next(iter(plots.items()))
    if not chart.get("y") or chart["y"] not in row:
        return None
    fields = {
        "point": chart["y"],
        **_present(chart, "lower", "upper"),
        **{
            k: measure[k + "_column"]
            for k in ("fit_count", "average_count")
            if measure.get(k + "_column")
        },
    }
    values = {key: row[name] for key, name in fields.items() if name in row}
    terms = _present(
        measure,
        "unit",
        "scope",
        "estimate",
        "focal",
        "reference",
        "weighting",
        "interval",
        "level",
        "count_unit",
    )
    support = item.get("support") or {}
    if support.get("row_index") == index:
        values.update(_present(support, *sorted(_BASE)))
        terms = {
            **_present(support, "unit", "scope", "outcome", "weighting", "count_unit", "rounded"),
            **terms,
            # The checked subtraction is in the actual group order, even when
            # the display labels have been edited independently.
            **_present(support, "focal", "reference"),
        }
        fields.update(support.get("fields", {}))
    for role in ("numerator_columns", "denominator_columns"):
        if chart.get(role):
            terms[role] = _present(row, *chart[role])
    original = {
        **binding,
        "row_indices": [index],
        "column": chart["y"],
        **({"sha256": visual["source_sha256"]} if visual.get("source_sha256") else {}),
    }
    mark = target.model_copy(update={"selection_ids": [item["id"]]})
    return CitedQuantity(
        reference=reference,
        kind="plotted_value",
        values=values,
        semantics={
            "label": item["label"],
            "fields": fields,
            **terms,
            **_present(chart, "row_unit"),
            "coordinates": _present(row, chart.get("x"), chart.get("group")),
        },
        context={
            "target": mark.model_dump(mode="json", exclude_none=True),
            "original": original,
            **_present(owned, "sha256"),
        },
    )


def quantity_text(reading):
    """A local note at an evidence link. Never interpret a raw field as a rate."""
    meaning = reading.semantics
    values = {**(reading.context.get("basis") or {}), **reading.values}
    if reading.kind == "sample_contrast":
        return _contrast_text(meaning, values)
    if reading.kind == "coding_contrast":
        from grammosaic.research.knowledge.quantities import describe

        return describe(reading, values)
    if reading.kind == "table_cell":
        return f"{meaning['label']} = {values['value']}（原表值）"
    if reading.kind not in {"sample_rate", "plotted_value"}:
        # Full result items have their own diagnostic-aware renderer.
        return None
    estimate = {
        "row_proportion": "行内占比",
        "column_proportion": "列内占比",
        "joint_proportion": "全表占比",
    }.get(meaning.get("estimate"), meaning.get("estimate"))
    unit = {
        "percent": "%",
        "fraction": "（比例，0 到 1）",
        "percentage_points": " 个百分点",
        "count": "",
        "ratio": " 倍",
        "difference": "",
        "value": "",
    }.get(meaning.get("unit"), "")
    if values.get("point") is None:
        point = "无法估计"
    elif meaning.get("unit") in {"fraction", "percent"}:
        from grammosaic.research.key_comparisons import percent_text

        proportion = float(values["point"]) / (100 if meaning["unit"] == "percent" else 1)
        point = percent_text(proportion) + "%"
    else:
        point = f"{values['point']}{unit}"
    # The user-supplied estimate can describe a whole calculation, not just name a statistic.
    label = str(meaning.get("label") or "读数").strip().rstrip("。")
    text = [f"{label}为 {point}"]
    if estimate and estimate != label:
        text.append(f"计算口径为{estimate}")
    if meaning.get("rounded"):
        text.append("图中读数与原表计算结果在所存小数位上一致")
    if meaning.get("scope"):
        text.append(f"范围为{meaning['scope']}")
    if meaning.get("reference") and meaning.get("focal"):
        text.append(f"以{meaning['reference']}为参照，考察{meaning['focal']}")
    weighting = meaning.get("weighting")
    if weighting and weighting != "members":
        text.append("按语言条目等权" if weighting == "equal_language" else f"权重规则为{weighting}")
    for side in ("focal", "reference"):
        for suffix, label in (("_weight", "权重和"), ("", "记录数")):
            num, den = side + "_numerator" + suffix, side + "_denominator" + suffix
            if num in values and den in values and side in meaning:
                text.append(f"{meaning[side]}的分子与分母{label}为 {values[num]}/{values[den]}")
    if "numerator" in values and "denominator" in values:
        text.append(f"分子与分母为 {values['numerator']}/{values['denominator']}")
    elif "numerator_weight" in values and "denominator_weight" in values:
        from grammosaic.research.key_comparisons import weight_text

        def weight(key):
            raw = str(values[key])
            try:
                number = Decimal(raw)
            except InvalidOperation:
                return raw
            return weight_text(number) if number.is_finite() else raw

        sums = f"{weight('numerator_weight')}/{weight('denominator_weight')}"
        text.append(f"分子与分母的权重和为 {sums}")
    else:
        for role, label in (("numerator_columns", "分子"), ("denominator_columns", "分母")):
            text.extend(
                f"制图时标为{label}的列 {key} 为 {value}"
                for key, value in (meaning.get(role) or {}).items()
            )
    for field, role in (("fit_count", "用于拟合"), ("average_count", "用于计算平均值")):
        if field in values:
            text.append(f"{values[field]} {meaning.get('count_unit') or '个单位'}{role}")
    if values.get("lower") not in (None, "") and values.get("upper") not in (None, ""):
        method = {
            "credible": "可信区间",
            "confidence": "置信区间",
            "prediction": "预测区间",
            "resampling": "重抽样区间",
            "standard_error": "标准误范围",
            "range": "范围",
        }.get(meaning.get("interval"), "图示范围")
        level = f"{meaning['level'] * 100:g}% " if meaning.get("level") else ""
        text.append(f"{level}{method}为 {values['lower']}{unit} 至 {values['upper']}{unit}")
    return "，".join(part.rstrip().rstrip("。，；") for part in text) + "。"


def quantity_notes(readings):
    return list(dict.fromkeys(text for q in readings if (text := quantity_text(q))))
