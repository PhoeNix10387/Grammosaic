"""The assistant's native structured-output schema surface."""

from copy import deepcopy


def strict_schema(value, *, member_name=None, require_all=True):
    """Bind object domains, requiring every field only on strict provider transports.

    Pydantic's tagged unions have mutually exclusive literal tags, so anyOf keeps
    their meaning. CLI calls encode arguments as JSON text and may omit defaults.
    Open dictionaries must be bound to known domain keys before this boundary.
    """
    if isinstance(value, list):
        return [strict_schema(item, require_all=require_all) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key in {"properties", "$defs", "patternProperties", "dependentSchemas"}:
            result[key] = {
                name: strict_schema(child, member_name=name, require_all=require_all)
                for name, child in item.items()
                if key != "properties" or not isinstance(child, dict) or not child.get("readOnly")
            }
        elif key == "title" and member_name and item in (
            member_name, member_name.replace("_", " ").title()
        ):
            continue
        elif key in {"const", "enum", "examples"} or (
            not require_all and key == "default" and isinstance(item, (str, int, float))
        ):
            result[key] = deepcopy(item)
        elif key not in {"discriminator", "default"}:
            name = "anyOf" if key == "oneOf" else key
            result[name] = strict_schema(item, require_all=require_all)
    if result.get("type") == "object":
        if result.get("additionalProperties") is not False:
            raise ValueError("Structured output requires domain-bound object properties")
        fields = result.get("properties", {})
        result["required"] = list(fields) if require_all else [
            name for name in result.get("required", ()) if name in fields
        ]
    return result
