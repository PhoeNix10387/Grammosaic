"""Wide-data tools and isolated preparation bindings for assistant checks."""

from copy import deepcopy

from grammosaic.app.storage import PreparationRow
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.data.measurements.store import content_reference
from tests.fixtures.modeling.additive import fixture, slim


def begin(f):
    tools = ResearchTools(f.a.app.state.relationships.research, f.config)
    ctx = tools.begin(f.owner, f.research["id"])
    ctx.research["bag"] = [{"id": v} for v in f.payload["input"]["variables"]]
    return tools, ctx


def use_wide(f, monkeypatch):
    source, catalog, _, _ = fixture()
    # M's source-shaped fixture uses bare Y/X IDs; the application uses database:feature IDs.
    source.response_variable_id = "grambank:" + source.response_variable_id
    for variable in source.variables:
        card = variable.description
        variable.description = card.model_copy(
            update={"id": variable.source_reference.database + ":" + card.id}
        )
        variable.source_reference.id = variable.description.id
        variable.interpretations = [
            interpretation.model_copy(
                update={
                    "id": variable.description.id + ":" + interpretation.id,
                    "measurement": content_reference(variable.description),
                }
            )
            for interpretation in variable.interpretations
        ]
    reader = slim(source, catalog)
    with f.a.app.state.database.session() as session:
        row = session.get(PreparationRow, f.payload["id"])
        row.payload = {
            **row.payload,
            "ordinary_version": "analysis-wide-preparation-v1",
            "source_preparation_id": reader.header.id,
            "preparation_id": reader.header.id,
            "input": {
                **row.payload["input"],
                "variables": [v.id for v in reader.header.variables],
                "response_variable_id": reader.header.response_variable_id,
            },
        }
        session.commit()
        f.payload = deepcopy(row.payload)
    monkeypatch.setattr(f.service, "_open", lambda *a: reader)
    return reader
