"""The assistant's native structured-output schema surface."""

from copy import deepcopy


def strict_schema(value, *, member_name=None):
    """Require explicit fields without widening their domain types or null semantics.

    Pydantic's tagged unions have mutually exclusive literal tags, so anyOf keeps
    their meaning. Defaults remain application behavior, not provider instructions.
    Open dictionaries must be bound to known domain keys before this boundary.
    """
    if isinstance(value, list):
        return [strict_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key in {"properties", "$defs", "patternProperties", "dependentSchemas"}:
            result[key] = {
                name: strict_schema(child, member_name=name)
                for name, child in item.items()
                if key != "properties" or not isinstance(child, dict) or not child.get("readOnly")
            }
        elif key == "title" and member_name and item in (
            member_name, member_name.replace("_", " ").title()
        ):
            continue
        elif key in {"const", "enum", "examples"}:
            result[key] = deepcopy(item)
        elif key not in {"discriminator", "default"}:
            result["anyOf" if key == "oneOf" else key] = strict_schema(item)
    if result.get("type") == "object":
        if result.get("additionalProperties") is not False:
            raise ValueError("Structured output requires domain-bound object properties")
        result["required"] = list(result.get("properties", {}))
    return result
