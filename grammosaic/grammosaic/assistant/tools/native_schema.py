"""Publish one native function directly from its bound input contract."""

from copy import deepcopy
from functools import cache

from grammosaic.assistant.schema import strict_schema


@cache
def _declared_schema(model):
    return model.model_json_schema()


def model_parameters(model):
    """Give each binding a private copy of the static declaration before adding task context."""
    return deepcopy(_declared_schema(model))


def function_parameters(schema, *, strict=True):
    """Retain only definitions reachable from this function's own parameters."""
    definitions = schema.get("$defs", {})
    reachable = set()

    def visit(value):
        if isinstance(value, dict):
            reference = value.get("$ref", "")
            if reference.startswith("#/$defs/"):
                name = reference[8:]
                if name not in reachable:
                    reachable.add(name)
                    visit(definitions[name])
            for key, child in value.items():
                if key != "$defs":
                    visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(schema)
    result = {key: value for key, value in schema.items() if key != "$defs"}
    if reachable:
        result["$defs"] = {key: definitions[key] for key in sorted(reachable)}
    return strict_schema(result, require_all=strict)


def control_parameters(model):
    schema = model_parameters(model)
    schema["properties"].pop("kind", None)
    schema["required"] = [key for key in schema.get("required", []) if key != "kind"]
    return schema


def execution_parameters(schema, profile):
    """Narrow a private copy of CodeExecute for a known table or working script.

    The executor, input model and authority are unchanged. The regular schema
    projection drops definitions that are no longer reachable.
    """
    fields = schema["properties"]
    fields.pop("assessment")
    if profile == "table":
        fields.pop("cases")
        fields.pop("case_keys")
        items = fields["files"]["items"]
        table, = [item for item in items["oneOf"] if item.get("$ref") == "#/$defs/SourceTableInput"]
        fields["files"]["items"] = table
        instruction = (
            "Create a table from the selected source tables with Python or R. Mount each as "
            "kind=source_table. /work/files.json lists named descriptors. Read each path as JSON "
            "with native fields in rows[].values. Save a CSV in /work/outputs/."
        )
    elif profile == "script":
        fields.pop("files")
        instruction = (
            "Run the saved script using workspace_entry or a pinned workspace_snapshot. "
            "Keep its analysis, frozen inputs and helpers unless a change is intended."
        )
    else:
        raise ValueError("Unknown execution profile")
    return (
        instruction + " For new file bindings, other data sources or fold assessment, "
        "open the full contract with tools(names=['code execution'])."
    )
