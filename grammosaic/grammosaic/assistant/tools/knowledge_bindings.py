"""Name columns explicitly at the strict tool boundary; internal tables remain mappings."""

from copy import deepcopy


def _named(fields, name, member="value"):
    field = fields[name]
    fields[name] = {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "column": {"type": "string", "minLength": 1},
                member: field["additionalProperties"],
            },
            "required": ["column", member],
        },
        **({"description": field["description"]} if "description" in field else {}),
        **({"minItems": 1} if field.get("minProperties") else {}),
    }


def bind(name, schema):
    defs = schema.get("$defs", {})
    if name == "knowledge.save":
        fields = defs["CodingTable"]["properties"]
        _named(fields, "fields", "meaning")
        _named(fields, "unknown", "codes")
        _named(defs["ExceptionReading"]["properties"], "values")
        records = defs["ManualTable"]["properties"]["records"]
        records["items"] = {"type": "array", "items": records["items"]["additionalProperties"]}
        records["description"] = "One array per row, in the exact order given by table.fields."
    elif name == "knowledge.rows":
        _named(schema["properties"], "match")
    elif name == "knowledge.contrast":
        _named(defs["Frame"]["properties"], "where")


def _unpack(fields, name, member="value"):
    if not isinstance(fields.get(name), list):
        return
    columns = {}
    for item in fields[name]:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("column"), str)
            or member not in item
        ):
            raise ValueError(f"{name} entries need a column and a {member}.")
        column = item["column"].strip()
        if not column or column in columns:
            raise ValueError("Each named column must be nonempty and appear once.")
        columns[column] = item[member]
    fields[name] = columns


def unbind(name, arguments):
    args = deepcopy(arguments)
    if name == "knowledge.rows":
        _unpack(args, "match")
    if name == "knowledge.contrast":
        for side in ("left", "right"):
            if isinstance(args.get(side), dict):
                _unpack(args[side], "where")
    if name == "knowledge.save":
        for entry in args.get("entries") or ():
            table = entry.get("table") if isinstance(entry, dict) else None
            if not isinstance(table, dict):
                continue
            _unpack(table, "fields", "meaning")
            _unpack(table, "unknown", "codes")
            source = table.get("origin")
            if not isinstance(source, dict):
                continue
            for adjustment in source.get("adjustments") or ():
                if isinstance(adjustment, dict):
                    _unpack(adjustment, "values")
            if source.get("kind") == "manual" and isinstance(source.get("records"), list):
                fields = table.get("fields") or {}
                source["records"] = [
                    dict(zip(fields, row, strict=True)) if isinstance(row, list) else row
                    for row in source["records"]
                ]
    return args
