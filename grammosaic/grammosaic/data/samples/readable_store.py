"""Lossless scalar CSV encoding used by the single-wide producer and exports."""

import math
import re

from grammosaic.data.samples.readable_types import Scalar, scalar_type

_NULL = "\\N"
_INTEGER = re.compile(r"-?(?:0|[1-9][0-9]*)\Z")
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?\Z")


def _encode(value: Scalar) -> str:
    actual = scalar_type(value)
    if actual == "null":
        return _NULL
    if actual == "string":
        return "\\" + value if value.startswith("\\") else value
    if actual == "boolean":
        return "true" if value else "false"
    return str(value)


def _decode(cell: str, datatype: str) -> Scalar:
    if cell == _NULL:
        return None
    if datatype == "null":
        raise ValueError("A null scalar must use the null marker")
    if datatype == "string":
        if cell.startswith("\\\\"):
            return cell[1:]
        if cell.startswith("\\"):
            raise ValueError("A string beginning with backslash must be escaped")
        return cell
    if datatype == "boolean":
        if cell not in {"true", "false"}:
            raise ValueError("Boolean CSV cells must be true or false")
        return cell == "true"
    if datatype == "integer":
        if not _INTEGER.fullmatch(cell):
            raise ValueError("Invalid integer CSV cell")
        return int(cell)
    if datatype == "number":
        if not _NUMBER.fullmatch(cell):
            raise ValueError("Invalid number CSV cell")
        value = int(cell) if _INTEGER.fullmatch(cell) else float(cell)
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("CSV numbers must be finite")
        return value
    raise ValueError(f"Unsupported CSV datatype: {datatype}")
