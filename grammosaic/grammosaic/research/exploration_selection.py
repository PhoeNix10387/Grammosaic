"""Read complementary descriptions from one unchanged exploration, without a write."""

from pydantic import Field

from grammosaic.data.exploration.descriptive import describe
from grammosaic.data.exploration.sampling import sample_variables, select_population_sample
from grammosaic.data.exploration.selected_sites import positions_for, project_sample, split_objects
from grammosaic.data.exploration.types import DescriptiveSummary
from grammosaic.data.sources.frozen import FrozenAssetChangedError
from grammosaic.errors import AssetChangedError, ConflictError
from grammosaic.platform.contracts import Model
from grammosaic.research.common_samples import prepared_sample
from grammosaic.research.material_description import read_material_population
from grammosaic.research.objects import ResearchExplorationQuery, SelectionReading


class ReadSelectedSites(SelectionReading):
    query: ResearchExplorationQuery
    common_sample_ref: str | None = None
    object_keys: list[str] = Field(min_length=1)


class SelectionComparison(Model):
    selected: DescriptiveSummary
    remainder: DescriptiveSummary
    selected_objects: list[str]
    remainder_objects: list[str]
    shared_objects: list[str]


def resolve_frame(service, owner, study, query, *, include_sources):
    assets = service.exploration_assets()
    try:
        request, inputs, products = service.exploration_parameters(owner, study, query)
        population = read_material_population(
            assets,
            service.evidence,
            request,
            inputs,
            products,
            include_formation_sources=include_sources,
        )
        sample = select_population_sample(
            assets, population, population.observations, sample_variables(population.query)
        )
        return population, sample, inputs
    except FrozenAssetChangedError as error:
        raise AssetChangedError(str(error)) from error


def selection_positions(population, sample, request):
    if request.site_indices is not None and not request.common_sample_ref:
        raise ConflictError("配对位置需要原样本版本，请重新打开原表。")
    if (
        request.common_sample_ref
        and prepared_sample(population, sample).ref != request.common_sample_ref
    ):
        raise ConflictError("材料或配对已有变化，请回到原版本或在新表中重新选择。")
    keys = set(request.object_keys or [])
    if not keys or keys - {o.object_key for o in population.observations}:
        raise ConflictError("请在同一张原表中选择要比较的记录。")
    return positions_for(sample["sample_sites"], keys, request.site_indices)


def compare_selection(service, owner, study, request):
    population, sample, _ = resolve_frame(
        service, owner, study, request.query, include_sources=bool(request.common_sample_ref)
    )
    return compare_frame(service, population, sample, request)


def compare_frame(service, population, sample, request):
    selected = selection_positions(population, sample, request)
    sites = sample["sample_sites"]
    other = set(range(len(sites))) - selected
    left, right = split_objects(sites, selected, population.observations, request.object_keys)

    def side(keys, positions):
        summary = describe(
            population.variables,
            [r for r in population.observations if r.object_key in keys],
            population.query,
            service.exploration_assets(),
            sample=project_sample(sample, positions),
        )
        if summary.basis == "language_equal_paired":
            summary.conditions.append(
                "Each pair retains its share of the language's weight in the full sample. "
                "Single-column summaries count unique original records on each side."
            )
        return summary

    return SelectionComparison(
        selected=side(left, selected),
        remainder=side(right, other),
        selected_objects=sorted(left),
        remainder_objects=sorted(right),
        shared_objects=sorted(left & right),
    )
