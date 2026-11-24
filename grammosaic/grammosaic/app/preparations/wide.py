"""Single-table routes reuse the existing owned, generation-checked read operation."""

from typing import Annotated

from fastapi import Depends
from fastapi.responses import Response

from grammosaic.app.preparations import wide_contracts as c
from grammosaic.data.measurements.semantics import numeric_measurement
from grammosaic.data.measurements.store import content_reference
from grammosaic.data.samples.frozen_review import pointer_part
from grammosaic.data.samples.value_availability import review_value_availability
from grammosaic.modeling.methods.additive_support import summarize_wide


def read(service, owner, research_id, identity, command, operation):
    def value(reader):
        if operation == "overview":
            availability = review_value_availability(reader, command.query)
            return c.WideOverview(
                schema_value=reader.schema(),
                summary=summarize_wide(reader, command.query, specification=command.specification),
                availability=availability,
                rows=reader.map_rows(command.query, availability=availability),
            )
        if operation == "availability":
            return review_value_availability(reader, command.query)
        if operation == "measurement":
            reader.check()
            if command.variable_id not in reader.header.measurements:
                raise ValueError("Measurement is not part of this preparation")
            definition = reader.header.measurements[command.variable_id]
            interpretations = reader.header.interpretations[command.variable_id]
            return c.FrozenMeasurementOption(
                variable_id=definition.id,
                variable=definition,
                source=reader.location(f"/measurements/{pointer_part(definition.id)}"),
                measurement_ref=content_reference(definition),
                interpretations=interpretations,
                interpretation_refs=[content_reference(v) for v in interpretations],
                numeric=numeric_measurement(definition, interpretations),
            )
        if operation == "schema":
            return reader.schema()
        if operation == "classification":
            return reader.classification_topology(
                command.query,
                language_ids=command.language_ids,
                data_root=service.preparations.config.data_root,
            )
        if operation == "summary":
            return summarize_wide(reader, command.query, specification=command.specification)
        if operation == "page":
            return reader.page(command.query, offset=command.offset, limit=command.limit)
        if operation == "export":
            return reader.export_csv(command.query)
        raise ValueError("Unknown wide read")

    outputs = {
        "overview": c.OwnedWideOverview,
        "availability": c.OwnedAvailability,
        "schema": c.OwnedWideSchema,
        "measurement": c.OwnedWideMeasurement,
        "classification": c.OwnedClassificationTopology,
        "summary": c.OwnedWideSummary,
        "page": c.OwnedWidePage,
        "export": lambda value, **_: value,
    }
    return service._read(
        owner, research_id, identity, command, value, outputs[operation], invalid_query=True
    )


def install_routes(app, service, user):
    CurrentUser = Annotated[object, Depends(user)]
    base = "/api/researches/{research_id}/preparations/{identity}"

    @app.post(base + "/wide/classification", response_model=c.OwnedClassificationTopology)
    def classification(
        research_id: str, identity: str, body: c.ClassificationRequest, current: CurrentUser
    ):
        return read(service, current.id, research_id, identity, body, "classification")

    @app.post(base + "/availability", response_model=c.OwnedAvailability)
    def availability(research_id: str, identity: str, body: c.WideRead, current: CurrentUser):
        return read(service, current.id, research_id, identity, body, "availability")

    @app.post(base + "/wide/overview", response_model=c.OwnedWideOverview)
    def overview(research_id: str, identity: str, body: c.WideSummaryRequest, current: CurrentUser):
        return read(service, current.id, research_id, identity, body, "overview")

    @app.post(base + "/wide/measurement", response_model=c.OwnedWideMeasurement)
    def measurement(
        research_id: str, identity: str, body: c.WideMeasurementRequest, current: CurrentUser
    ):
        return read(service, current.id, research_id, identity, body, "measurement")

    @app.post(base + "/wide/schema", response_model=c.OwnedWideSchema)
    def schema(research_id: str, identity: str, body: c.WideRead, current: CurrentUser):
        return read(service, current.id, research_id, identity, body, "schema")

    @app.post(base + "/wide/summary", response_model=c.OwnedWideSummary)
    def summary(research_id: str, identity: str, body: c.WideSummaryRequest, current: CurrentUser):
        return read(service, current.id, research_id, identity, body, "summary")

    @app.post(base + "/wide/page", response_model=c.OwnedWidePage)
    def page(research_id: str, identity: str, body: c.WidePageRequest, current: CurrentUser):
        return read(service, current.id, research_id, identity, body, "page")

    @app.post(base + "/wide/export")
    def export(research_id: str, identity: str, body: c.WideRead, current: CurrentUser):
        return Response(
            read(service, current.id, research_id, identity, body, "export"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="wide.csv"'},
        )
