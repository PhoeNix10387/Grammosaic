"""Metadata of exact adopted measurement definitions and scientific readings."""

from grammosaic.data.measurements.semantics import (
    compile_value_interpretation,
)
from grammosaic.data.measurements.semantics import (
    numeric_measurement as numeric_measurement,
)


def declared_type(description):
    return description.value_domain.declared_scale


def measurement_unit(description):
    return description.value_domain.unit


def category_metadata(description, interpretations):
    read = compile_value_interpretation(description, interpretations)
    return [
        dict(
            code_id=str(category.code),
            label=category.label,
            definition=category.description,
            semantic=read(
                value=category.code, code=category.code, physical_state="present"
            ).semantic,
        )
        for category in description.value_domain.categories
    ]


def category_pointer(description, index):
    return f"value_domain/categories/{index}"


def source_database(variable):
    return variable.source_reference.database
