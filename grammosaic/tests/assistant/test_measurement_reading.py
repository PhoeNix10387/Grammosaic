"""Reading freshness and native contract checks without invoking a research model."""

from grammosaic.assistant.tools.native_schema import function_parameters
from grammosaic.config import ResourceConfig
from grammosaic.data.measurements.models import Interpretation
from grammosaic.data.variables.catalog import FoundationCatalog
from grammosaic.research.measurement_interpretations import store_for
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_shared_interpretation_change_refreshes_cached_definition_read(tools):
    tools.service.evidence = tools.evidence = FoundationCatalog(ResourceConfig().research_data_root)
    ctx = begin(tools)
    request = {"ids": ["grambank:GB028"]}
    first = tools.call(ctx, "variables.read", request)
    assert first.status == "ok", first.error
    value = first.data["items"][0]
    assert "card" not in value
    source = tools.service.source_measurement_reading("grambank:GB028")
    with tools.service.database.session() as session:
        store = store_for(session)
        reference = store.save_definition(source.measurement)
        store.save_interpretation(
            Interpretation(
                id="synthetic-shared-correction",
                measurement=reference,
                author="Synthetic source reviewer",
                statement="Review measurement scope before interpretation",
                basis="Synthetic metadata correction; source values unchanged",
            )
        )
        session.commit()
    second = tools.call(ctx, "variables.read", request)
    assert second.status == "ok", second.error
    assert second.result_ref != first.result_ref
    assert second.data["items"][0]["definition"] == value["definition"]
    assert (
        len(second.data["items"][0]["interpretation_refs"]) == len(value["interpretation_refs"]) + 1
    )


def test_interpretation_tools_publish_native_contracts(tools):
    for name in ("measurement.read", "measurement.interpret"):
        schema = function_parameters(tools.tools[name].input.model_json_schema())
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert "material_id" in schema["properties"]
