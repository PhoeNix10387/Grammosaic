"""Selection rules shared by source readers and association tools."""

from collections.abc import Iterable, Sequence

MAX_SOURCE_ROW = 2**63 - 1


def source_row_number(value: int) -> int:
    """Validate a one-based row locator before SQLite can coerce its type."""
    if type(value) is not int or not 1 <= value <= MAX_SOURCE_ROW:
        raise ValueError("_source_row must be a positive SQLite integer")
    return value


def identifiers(values: Iterable[str]) -> list[str]:
    """An explicit empty selection stays empty. Repeated members count once."""
    ids = [values] if isinstance(values, str) or not isinstance(values, Iterable) else list(values)
    if not all(isinstance(item, str) for item in ids):
        raise ValueError("Source IDs must be strings")
    return list(dict.fromkeys(ids))


def column_names(columns: Sequence[str], available: Iterable[str] | None = None) -> list[str]:
    """A projected record must have one distinct field per requested column."""
    if isinstance(columns, str) or not isinstance(columns, Sequence) or not columns:
        raise ValueError("Select at least one column in order")
    names = list(columns)
    if not all(isinstance(name, str) and name.strip() for name in names):
        raise ValueError("Column names must be nonempty strings")
    if len(names) != len(set(names)):
        raise ValueError("Column names must be unique")
    if available is not None and (unknown := set(names).difference(available)):
        raise ValueError(f"Unknown columns: {', '.join(sorted(unknown))}")
    return names
