"""Owned single-table reads; availability rules belong to the domain."""

from pydantic import JsonValue

from grammosaic.app.preparations.read_requests import (
    ClassificationRequest as ClassificationRequest,
)
from grammosaic.app.preparations.read_requests import (
    WidePageRequest as WidePageRequest,
)
from grammosaic.app.preparations.read_requests import (
    WideRead as WideRead,
)
from grammosaic.app.preparations.read_requests import (
    WideSummaryRequest as WideSummaryRequest,
)
from grammosaic.app.preparations.review_contracts import FrozenMeasurementOption, PreparationReadOut
from grammosaic.data.samples.analysis_wide_reader import WidePage, WideSummary
from grammosaic.data.samples.classification_topology import ClassificationTopology
from grammosaic.data.samples.value_availability import ValueAvailabilityReview
from grammosaic.platform.contracts import Model


class OwnedClassificationTopology(PreparationReadOut):
    value: ClassificationTopology


class OwnedAvailability(PreparationReadOut):
    value: ValueAvailabilityReview


class OwnedWideSchema(PreparationReadOut):
    value: dict[str, JsonValue]


class OwnedWideSummary(PreparationReadOut):
    value: WideSummary


class OwnedWidePage(PreparationReadOut):
    value: WidePage


class WideOverview(Model):
    schema_value: dict[str, JsonValue]
    summary: WideSummary
    availability: ValueAvailabilityReview
    rows: list[dict[str, JsonValue]]


class OwnedWideOverview(PreparationReadOut):
    value: WideOverview


class WideMeasurementRequest(WideRead):
    variable_id: str


class OwnedWideMeasurement(PreparationReadOut):
    value: FrozenMeasurementOption
