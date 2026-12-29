"""Read the comparable support of two material selections in one research."""

from grammosaic.data.exploration.sample_comparison import (
    SampleComparison,
    compare_samples,
    support_counts,
)
from grammosaic.data.exploration.sampling import (
    object_source,
    sample_variables,
    select_population_sample,
)
from grammosaic.data.sources.frozen import FrozenAssetChangedError
from grammosaic.errors import AssetChangedError, InvalidInputError
from grammosaic.research.exploration_inputs import exploration_inputs
from grammosaic.research.material_description import read_material_population
from grammosaic.research.objects import ResearchExplorationQuery
from grammosaic.research.transforms import saved_products


def keyed_support(before, after):
    """A keyed descriptive contrast has no synthetic matching or population metadata."""
    return support_counts(
        {k: r["weight"] for k, r in before.items()},
        {k: r["weight"] for k, r in after.items()},
    )


def _object_sources(population, required):
    """Use the original object binding, including measurements derived from another source."""
    columns = {
        card.column_id: object_source(card, population.observations)
        for card in population.variables
        if card.column_id in required
    }
    result = {}
    for row in population.observations:
        if row.column_id in columns:
            source = columns[row.column_id]
            if result.setdefault(row.object_key, source) != source:
                raise InvalidInputError("An original object key has conflicting source bindings.")
    return result


def compare_explorations(service, owner, research_id, left, right) -> SampleComparison:
    left = ResearchExplorationQuery.model_validate(left)
    right = ResearchExplorationQuery.model_validate(right)
    # Python equality conflates JSON codes such as 1 and true. Sharing a read
    # must preserve the exact category selection, including the original type.
    same_query = left.model_dump_json() == right.model_dump_json()
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        left_inputs = exploration_inputs(session, research_id, record.payload, left)
        right_inputs = (
            left_inputs
            if same_query
            else exploration_inputs(session, research_id, record.payload, right)
        )
        products = saved_products(session, research_id, [*left_inputs, *right_inputs])

    try:
        assets = service.exploration_assets()

        def sample(request, inputs):
            population = read_material_population(
                assets, service.evidence, request, inputs, products
            )
            result = select_population_sample(
                assets, population, population.observations, sample_variables(population.query)
            )
            if result["basis"] == "language_equal":
                result["object_sources"] = _object_sources(population, result["sample_column_ids"])
            return {
                **result,
                "read_assets_id": population.read_assets_id,
                "columns": population.variables,
            }

        left_sample = sample(left, left_inputs)
        right_sample = left_sample if same_query else sample(right, right_inputs)
        return compare_samples(left_sample, right_sample)
    except FrozenAssetChangedError as error:
        raise AssetChangedError(str(error)) from error
