"""Describe exact research uses while preserving source measurement identities."""

import json

from grammosaic.data.exploration.descriptive import describe
from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.exploration.sampling import has_source_record
from grammosaic.data.exploration.selection import apply_category_selection, selection_counts
from grammosaic.data.exploration.types import (
    ExplorationQuery,
    ExplorationResult,
    ObservationPopulation,
)
from grammosaic.data.measurements.models import ContentReference
from grammosaic.errors import InvalidInputError, SocietyCollectionRequiredError
from grammosaic.research.materials import derive_scope


def _topology(populations):
    """Union scoped forests by original node and object identities, never by columns."""
    first = populations[0].topology
    nodes, edges, languages = {}, {}, {}
    for population in populations:
        topology = population.topology
        for node in topology.nodes:
            previous = nodes.get(node.id)
            nodes[node.id] = node.model_copy(
                update={
                    "ancestor_only": node.ancestor_only
                    and (previous.ancestor_only if previous else True)
                }
            )
        edges.update({(edge.parent_id, edge.child_id): edge for edge in topology.edges})
        languages.update({language.object_key: language for language in topology.languages})
    return first.model_copy(
        update={
            "nodes": list(nodes.values()),
            "edges": list(edges.values()),
            "languages": list(languages.values()),
            "language_count": len(languages),
            "unknown_language_count": sum(v.state != "mapped" for v in languages.values()),
            "display_root_ids": sorted(
                node.id for node in nodes.values() if node.parent_id not in nodes
            ),
            "missing_node_ids": sorted(
                {
                    identity
                    for population in populations
                    for identity in population.topology.missing_node_ids
                }
            ),
        }
    )


def _shared_collection(columns):
    """A joint design uses the intersection of source populations, never post-filter counts."""
    domains = [
        set(card.source_collections) for card in columns if card.unit == "original_society_record"
    ]
    if len(domains) < 2 or not all(domains):
        return None
    common = set.intersection(*domains)
    if not common:
        raise InvalidInputError("所选社会测量没有共同的社会集合，请分别保留样本，或提供对应依据。")
    if len(common) > 1:
        raise SocietyCollectionRequiredError([{"id": k, "name": k} for k in sorted(common)])
    return common.pop()


def read_material_population(
    assets,
    catalog,
    request,
    inputs,
    products,
    *,
    include_formation_sources=False,
    joint_design=False,
):
    """Read exact adopted columns without joining, paginating or describing their rows."""
    pairing = inputs.pairing
    if pairing is not None:
        if request.matching_language_source not in (None, pairing.language_source) or (
            request.society_collection_id not in (None, pairing.society_collection_id)
        ):
            raise InvalidInputError("所选参照库或社会集与原配对表不同。请另选配对方式。")
        request = request.model_copy(
            update={
                "matching_language_source": pairing.language_source,
                "society_collection_id": pairing.society_collection_id,
            }
        )
    populations, variables, observations = [], [], []
    readings, source_rows = {}, {}
    formation_columns = set(request.sample_variables or request.variables)

    def read(reading, query):
        identity = reading.measurement.id
        # Identical scientific reads can share source work even if the materials
        # have different names or identities. This cache lasts one request only.
        query_key = query.model_dump(mode="json", exclude_none=True)
        for field in ("excluded_family_roots", "excluded_society_areas"):
            if query_key.get(field) == []:
                del query_key[field]
        key = json.dumps(
            {
                "measurement": reading.measurement_ref.model_dump(mode="json"),
                "interpretations": [
                    ref.model_dump(mode="json") for ref in reading.interpretation_refs
                ],
                "query": query_key,
            },
            sort_keys=True,
        )
        if key not in readings:
            readings[key] = read_observations(
                assets,
                catalog,
                query,
                products=products,
                interpretations={identity: reading.interpretations},
                measurement_definitions={identity: reading.measurement},
            )
        return readings[key]

    def columns():
        for material, reading in inputs:
            identity = reading.measurement.id
            query = ExplorationQuery(
                variables=[identity],
                society_collection_id=request.society_collection_id,
                **derive_scope([material]).model_dump(exclude_none=True),
            )
            population = read(reading, query)
            variable = next(v for v in population.variables if v.variable_id == identity)
            yield material, reading, query, population, variable

    initial = list(columns())
    if joint_design and request.society_collection_id is None:
        collection = _shared_collection([v for *_, v in initial])
        if collection:
            request = request.model_copy(update={"society_collection_id": collection})

    for material, reading, query, population, variable in initial:
        identity = reading.measurement.id
        if (
            variable.unit == "original_society_record"
            and request.society_collection_id
            and variable.collection_id != request.society_collection_id
            and query.society_collection_id is None
        ):
            population = read(
                reading,
                query.model_copy(
                    update={
                        "society_collection_id": request.society_collection_id,
                    }
                ),
            )
            variable = next(v for v in population.variables if v.variable_id == identity)
        populations.append(population)
        included_codes = material.get("included_codes")
        rows = apply_category_selection(
            [row for row in population.observations if row.variable_id == identity], included_codes
        )
        variables.append(
            variable.model_copy(
                update={
                    "column_id": material["id"],
                    "column_name": material["name"],
                    "adoption": ContentReference.model_validate(material["adoption"]),
                    "working_copy_changes": material.get("working_copy_changes", []),
                    "scope": material["scope"],
                    "included_codes": included_codes,
                    **selection_counts(rows),
                    "scope_object_keys": sorted({row.object_key for row in rows}),
                }
            )
        )
        observations.extend(row.model_copy(update={"column_id": material["id"]}) for row in rows)
        if (
            include_formation_sources
            and material["id"] in formation_columns
            and variable.unit != "external_record"
        ):
            unscoped = read(reading, ExplorationQuery(variables=[identity]))
            originals = [
                row
                for row in unscoped.observations
                if row.variable_id == identity and has_source_record(row)
            ]
            source_rows[material["id"]] = (
                originals
                if included_codes is None
                else apply_category_selection(originals, included_codes)
            )

    population = ObservationPopulation(
        read_assets_id=populations[0].read_assets_id,
        paired_input=pairing,
        query=material_query(request, [material for material, _ in inputs]),
        scope_basis="Each column uses its adopted interpretation and the displayed scope and "
        "category selection. working_copy_changes identifies temporary edits to that adoption. "
        "Joint descriptions align original objects, not reading variants as additional samples.",
        variables=variables,
        observations=observations,
        formation_source_rows=source_rows,
        topology=_topology(populations),
        conditions=list(dict.fromkeys(c for p in populations for c in p.conditions)),
    )
    if fixed := getattr(inputs, "member_list", None):
        from grammosaic.data.exploration.list_membership import restrict_to_list

        population = restrict_to_list(assets, population, *fixed)
    if pairing and assets.id != pairing.read_assets_id:
        from .pairing_sources import verify

        societies = {
            row.object_key for row in population.observations
            if row.column_id in formation_columns and row.object_key in pairing.decisions
        }
        languages = {
            language for key in societies if (language := pairing.decisions[key]["language_key"])
        }
        verify(
            assets, pairing.dependencies, societies, languages,
            source=pairing.language_source, collection=pairing.society_collection_id,
        )
    return population


def material_query(request, materials):
    """Keep selected column keys and original measurement identities side by side."""
    ids = {material["id"]: material["measurement"]["id"] for material in materials}
    return ExplorationQuery(
        variables=list(dict.fromkeys(ids[key] for key in request.variables)),
        sample_variables=list(dict.fromkeys(ids[key] for key in request.sample_variables))
        if request.sample_variables
        else None,
        column_ids=request.variables,
        sample_column_ids=request.sample_variables or request.variables,
        society_collection_id=request.society_collection_id,
        matching_language_source=request.matching_language_source,
        offset=request.offset,
        limit=request.limit,
    )


def describe_materials(
    assets, catalog, request, inputs, products, *, full_population=False, save_sample=None,
    include_sample_observations=False,
):
    population = read_material_population(
        assets,
        catalog,
        request,
        inputs,
        products,
        include_formation_sources=save_sample is not None,
    )
    from grammosaic.data.exploration.sampling import sample_variables, select_population_sample

    required = sample_variables(population.query)
    sample = select_population_sample(assets, population, population.observations, required)
    summary = describe(
        population.variables, population.observations, population.query, assets, sample=sample
    )
    if save_sample is not None and any(
        v.column_id in required and v.unit != "external_record" for v in population.variables
    ):
        summary.sample_ref = save_sample(population, sample)
    # Frozen selections can retain supporting records without changing the displayed pair.
    rows = [
        row for row in population.observations
        if row.column_id in request.variables
        or (include_sample_observations and row.column_id in required)
    ]
    offset = 0 if full_population else request.offset
    limit = max(1, len(rows)) if full_population else request.limit
    return ExplorationResult(
        **population.model_dump(exclude={"variables", "observations"}),
        paired_input=population.paired_input,
        variables=population.variables,
        observations=rows[offset : offset + limit],
        total=len(rows),
        offset=offset,
        limit=limit,
        has_more=offset + limit < len(rows),
        descriptive=summary,
    )
