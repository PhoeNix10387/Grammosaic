"""Selected readings at a cited location. The result file owns the full definition."""

import re

from pydantic import JsonValue

from grammosaic.platform.contracts import Model


class CitedQuantity(Model):
    reference: str
    kind: str
    values: dict[str, JsonValue]
    semantics: dict[str, JsonValue]
    context: dict[str, JsonValue]

    def select_value(self, field):
        return self.model_copy(update={"values": {field: self.values[field]}})


def cited_quantities(reference, artifact, pointer):
    """Read the selected quantities only. A directory entry is not a saved numerical reading."""
    tool = artifact.get("tool")
    owned = (artifact.get("data") or {}).get("value") or {}
    if not isinstance(owned, dict):
        return []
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
            if match[2] in reading.values:
                return [reading.select_value(match[2])]
        return []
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
            name = selected.replace("~1", "/").replace("~0", "~")
            if name not in values:
                continue
            values = {name: values[name]}
        readings.append(
            CitedQuantity(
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
                    "diagnostics": [
                        {k: issue[k] for k in ("affects", "severity", "message")}
                        for issue in item.get("diagnostics", [])
                    ],
                },
            )
        )
    return readings
