"""JSON encoding and pagination shared by data tools."""

from decimal import Decimal
from typing import Any

ENCODING = {
    "decimal": "Exact decimal text in JSON; use Decimal(text) when needed.",
    "json": "Null, booleans, arrays and objects retain their JSON types.",
    "csv_null": "\\N",
    "csv_string": "A source string starting with backslash is prefixed with one more backslash.",
    "csv_boolean": "true or false",
    "csv_nested": "Lists and objects are JSON in the cell; use the column schema.",
}


def json_safe(value: Any) -> Any:
    """Preserve decimal precision at the JSON boundary without a catch-all repr."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_safe(item) for item in value]
    return value


def validate_page(offset: int, limit: int) -> None:
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a nonnegative integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError(
            "limit must be a positive integer; use full/export for complete data"
        )


def next_offset(offset: int, limit: int, total: int) -> int | None:
    return offset + limit if offset + limit < total else None


def continuation(tool: str, query: dict, offset: int | None) -> dict | None:
    if offset is None:
        return None
    return {"tool": tool, "arguments": {**query, "offset": offset}}
