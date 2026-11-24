"""The assistant's native structured-output schema surface."""


def strict_schema(value):
    """Require explicit fields without widening their domain types or null semantics.

    Pydantic's tagged unions have mutually exclusive literal tags, so anyOf keeps
    their meaning. Defaults remain application behavior, not provider instructions.
    Open dictionaries must be bound to known domain keys before this boundary.
    """
    if isinstance(value, list):
        return [strict_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {
        ("anyOf" if key == "oneOf" else key): strict_schema(item)
        for key, item in value.items()
        if key not in {"discriminator", "default"}
    }
    if result.get("type") == "object":
        if result.get("additionalProperties") is not False:
            raise ValueError("Structured output requires domain-bound object properties")
        result["required"] = list(result.get("properties", {}))
    return result
