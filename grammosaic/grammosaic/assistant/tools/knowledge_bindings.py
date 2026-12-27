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


def _objects(items, path):
    if not isinstance(items, list):
        raise ValueError(f"{path}: supply an array of objects.")
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"{path}.{index}: supply an object.")
        yield f"{path}.{index}", item


def _unpack(fields, name, member="value", *, parent=""):
    if name not in fields:
        return
    columns = {}
    for path, item in _objects(fields[name], f"{parent}.{name}" if parent else name):
        if not isinstance(item.get("column"), str) or member not in item:
            raise ValueError(f"{path}: supply a column and a {member}.")
        column = item["column"].strip()
        if not column or column in columns:
            raise ValueError(f"{path}.column: use a nonempty, unique column name.")
        columns[column] = item[member]
    fields[name] = columns


def _unpack_table(table, path):
    _unpack(table, "fields", "meaning", parent=path)
    _unpack(table, "unknown", "codes", parent=path)
    source = table.get("origin")
    if not isinstance(source, dict):
        return
    if "adjustments" in source:
        for item_path, item in _objects(source["adjustments"], f"{path}.origin.adjustments"):
            _unpack(item, "values", parent=item_path)
    if source.get("kind") == "manual" and "records" in source:
        fields = table.get("fields")
        if not fields:
            raise ValueError(f"{path}.fields: name the columns in manual row order.")
        records = source["records"]
        if not isinstance(records, list):
            raise ValueError(f"{path}.origin.records: supply an array of rows.")
        for index, row in enumerate(records):
            if not isinstance(row, list) or len(row) != len(fields):
                raise ValueError(
                    f"{path}.origin.records.{index}: supply an array of {len(fields)} values "
                    "in table.fields order."
                )
            records[index] = dict(zip(fields, row, strict=True))


def unbind(name, arguments):
    args = deepcopy(arguments)
    if name == "knowledge.rows":
        _unpack(args, "match")
    if name == "knowledge.contrast":
        for side in ("left", "right"):
            if isinstance(args.get(side), dict):
                _unpack(args[side], "where", parent=side)
    if name == "knowledge.save":
        for path, entry in _objects(args.get("entries"), "entries"):
            if isinstance(entry.get("table"), dict):
                _unpack_table(entry["table"], f"{path}.table")
    return args
