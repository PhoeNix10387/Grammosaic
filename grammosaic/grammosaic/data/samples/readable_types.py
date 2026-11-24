"""Current scalar columns and table values; no multi-table preparation format."""

import math
from typing import Literal, Self

from pydantic import StrictBool, StrictFloat, StrictInt, StrictStr, model_validator

from grammosaic.platform.contracts import Model

Scalar = StrictStr | StrictBool | StrictInt | StrictFloat | None
ScalarType = Literal["null", "string", "boolean", "integer", "number"]


def scalar_type(value: Scalar) -> ScalarType:
    """Describe the actual source scalar, distinguishing bool from int."""
    if value is None:
        return "null"
    if type(value) is str:
        return "string"
    if type(value) is bool:
        return "boolean"
    if type(value) is int:
        return "integer"
    if type(value) is float and math.isfinite(value):
        return "number"
    raise ValueError("Readable cells must be finite JSON scalars")


class ReadableColumn(Model):
    name: str
    datatype: Literal["string", "boolean", "integer", "number", "scalar"]
    type_column: str | None = None


class ReadableTable(Model):
    columns: list[ReadableColumn]
    rows: list[dict[str, Scalar]]

    @model_validator(mode="after")
    def check_cells(self) -> Self:
        names = [column.name for column in self.columns]
        if not names or any(not name for name in names) or len(names) != len(set(names)):
            raise ValueError("Readable columns must have unique nonempty names")
        if "preparation_id" in names:
            raise ValueError("preparation_id belongs to exports, not stored table columns")
        by_name = {column.name: column for column in self.columns}
        for column in self.columns:
            if column.datatype == "scalar":
                label = by_name.get(column.type_column)
                if label is None or label is column or label.datatype != "string":
                    raise ValueError(f"Scalar column {column.name} needs a string type_column")
            elif column.type_column is not None:
                raise ValueError("Only scalar columns use type_column")
        for row in self.rows:
            if set(row) != set(names):
                raise ValueError("Readable row keys must exactly match the declared columns")
            for column in self.columns:
                actual = scalar_type(row[column.name])
                if column.datatype == "scalar":
                    if row[column.type_column] != actual:
                        raise ValueError(f"Scalar type label disagrees for {column.name}")
                elif (
                    actual != "null"
                    and actual != column.datatype
                    and not (column.datatype == "number" and actual == "integer")
                ):
                    raise ValueError(f"Readable datatype disagrees for {column.name}")
        return self
