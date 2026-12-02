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


def function_parameters(schema):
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
    return strict_schema(result)


def control_parameters(model):
    schema = model_parameters(model)
    schema["properties"].pop("kind", None)
    schema["required"] = [key for key in schema.get("required", []) if key != "kind"]
    return schema
