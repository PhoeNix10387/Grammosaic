"""Read separate variable populations; never manufacture a cross-variable sample."""


from grammosaic.data.exploration.coverage import coverage
from grammosaic.data.exploration.descriptive import describe
from grammosaic.data.exploration.measurement_reading import (
    measurement_value,
    numeric_definition,
    observation_status,
    source_code_counts,
)
from grammosaic.data.exploration.types import (
    OUTSIDE_MEASUREMENT_SCOPE,
    ExplorationQuery,
    ExplorationResult,
    InputObservationSource,
    ObservationPopulation,
)
from grammosaic.data.measurements.derived import (
    product_has_code_lineage,
    product_object_source_ids,
    product_sha256,
    uploaded_source_populations,
)
from grammosaic.data.measurements.semantics import (
    compile_value_interpretation,
)
from grammosaic.data.sources.foundation import FoundationData
from grammosaic.data.variables.catalog import FoundationCatalog
from grammosaic.errors import InvalidInputError

SCOPE_BASIS = (
    "Each variable retains its own original source objects. Genealogical conditions select "
    "languages; Area conditions select societies using installed assignments. Neither side "
    "filters the other side's standalone population. Joint descriptions combine both "
    "populations through fixed correspondences. Included groups form a union, then "
    "exclusions apply. Unknown membership uses __unknown__; it survives exclusions of "
    "known groups and does not satisfy their explicit inclusion."
)


def read_observations(
    read_assets: FoundationData,
    catalog: FoundationCatalog,
    query: ExplorationQuery | dict,
    *,
    products=None,
    interpretations=None,
    measurement_definitions=None,
) -> ObservationPopulation:
    """Read complete original populations without describing or joining variables.

    Query pagination is applied only by explore_data. Each original observation,
    duplicate and explicit no-observation row remains attached to its source object.
    """
    query = ExplorationQuery.model_validate(query).model_copy(deep=True)
    products = products or {}
    if products:
        from grammosaic.data.exploration.source_checks import verify_inputs

        verify_inputs(
            read_assets, catalog, products, _requested(query), reread=_read_projection
        )
    return _read_projection(
        read_assets, catalog, query, products=products, interpretations=interpretations,
        measurement_definitions=measurement_definitions,
    )


def _requested(query):
    return list(dict.fromkeys([*query.variables, *(query.sample_variables or [])]))


def _read_projection(
    read_assets, catalog, query, *, products, interpretations=None, measurement_definitions=None,
    object_keys=None,
):
    """Project inputs after checking their ancestors, without rechecking the whole chain."""
    derived_requested = _requested(query)
    source_ids = {
        v: product_object_source_ids(products[v], products) if v in products else [v]
        for v in derived_requested
    }
    original_query = query
    query = query.model_copy(
        update={
            "variables": list(
                dict.fromkeys(source for v in query.variables for source in source_ids[v])
            ),
            "sample_variables": list(
                dict.fromkeys(
                    source
                    for v in (query.sample_variables or query.variables)
                    for source in source_ids[v]
                )
            ),
        }
    )
    from grammosaic.data.exploration.foundation_reading import read_population

    population, allowed = read_population(
        read_assets,
        query,
        catalog=catalog,
        interpretations=interpretations,
        measurement_definitions=measurement_definitions,
        saved_sources=uploaded_source_populations(products, derived_requested),
    )
    if object_keys is not None:
        # A fixed contribution does not require its saved parent to provide
        # outputs for objects newly added outside that contribution.
        population.observations = [
            row for row in population.observations if row.object_key in object_keys
        ]
        allowed = {key: objects & object_keys for key, objects in allowed.items()}
    variables, rows = _project_products(
        read_assets,
        population.variables,
        population.observations,
        allowed,
        derived_requested,
        source_ids,
        products,
        interpretations,
        measurement_definitions,
    )
    return population.model_copy(
        update={
            "query": original_query,
            "variables": variables,
            "observations": rows,
        }
    )


def _project_products(
    read_assets,
    variables,
    all_rows,
    allowed,
    derived_requested,
    source_ids,
    products,
    interpretations,
    measurement_definitions,
):
    if any(v in products for v in derived_requested):
        original_rows = all_rows
        original_variables = {v.variable_id: v for v in variables}
        all_rows, variables = [], []
        for identifier in derived_requested:
            source_id = source_ids[identifier][0]
            variable = original_variables[source_id]
            source_rows = [r for r in original_rows if r.variable_id == source_id]
            if identifier in products:
                product = products[identifier]
                code_lineage = product_has_code_lineage(product, products)
                keys = {r.object_key for r in source_rows}
                if any(
                    (r.observation_id or "").startswith("derived:") for r in product.observations
                ):
                    # A frozen code anchor may include members of an explicit society
                    # collection beyond a source variable's observed-only denominator.
                    eligible = allowed[source_id] if code_lineage else keys
                    selected_rows = [r for r in product.observations if r.object_key in eligible]
                    saved_keys = {r.object_key for r in selected_rows}
                    if keys - saved_keys:
                        if not code_lineage:
                            raise InvalidInputError(
                                "Derived variable does not cover requested original records"
                            )
                        originals_by_key = {r.object_key: r for r in source_rows}
                        for missing_key in sorted(keys - saved_keys):
                            original = originals_by_key[missing_key]
                            selected_rows.append(
                                original.model_copy(
                                    update={
                                        "variable_id": identifier,
                                        "column_id": identifier,
                                        "observation_id": None,
                                        "ordinal": None,
                                        "value_present": False,
                                        "raw_value": None,
                                        "raw_code": None,
                                        "value": None,
                                        "status": "transform_undefined",
                                        "transform_reason": OUTSIDE_MEASUREMENT_SCOPE,
                                        "unit_observation_count": 0,
                                        "unit_usable": False,
                                        "raw_record": None,
                                        "physical_state": None,
                                        "semantic": "uninterpreted",
                                        "support": "insufficient",
                                        "semantic_reason": OUTSIDE_MEASUREMENT_SCOPE,
                                        "known_information": None,
                                        "unresolved_information": (
                                            "Outside saved derived measurement scope"
                                        ),
                                    }
                                )
                            )
                else:
                    indexed = {
                        (r.object_key, r.observation_id or r.ordinal): r
                        for r in product.observations
                    }
                    if len(indexed) != len(product.observations):
                        raise InvalidInputError("Derived variable repeats original records")
                    selected_rows = []
                    for row in source_rows:
                        saved = indexed.get((row.object_key, row.observation_id or row.ordinal))
                        if saved is None:
                            raise InvalidInputError(
                                "Derived variable does not cover requested original records"
                            )
                        selected_rows.append(saved)
                definition = (measurement_definitions or {}).get(identifier, product.definition)
                adopted_readings = list((interpretations or {}).get(identifier, []))
                meaning_for = compile_value_interpretation(
                    definition, [product.interpretation, *adopted_readings]
                )
                # Scientific adoption is a projection over immutable saved output values.
                # The new population uses the installed classification and geography.
                # Keep original input records in the saved calculation unchanged.
                current = (
                    {row.object_key: row for row in source_rows}
                    if product.read_assets_id != read_assets.id else {}
                )
                selected_rows = [row.model_copy(deep=True) for row in selected_rows]
                for row in selected_rows:
                    if (endpoint := current.get(row.object_key)) is not None:
                        for attr in (
                            "name", "glottocode", "family_root", "family_name", "society_area",
                            "classification_status", "latitude", "longitude", "source_groups",
                        ):
                            setattr(row, attr, getattr(endpoint, attr))
                    if row.outside_measurement_scope:
                        continue
                    meaning = meaning_for(
                        value=row.raw_value, code=row.raw_code, physical_state=row.physical_state
                    )
                    row.semantic, row.support = meaning.semantic, meaning.support
                    row.semantic_reason = meaning.reason
                    row.known_information = meaning.known_information
                    row.unresolved_information = meaning.unresolved_information
                    if row.raw_value is None and row.transform_reason:
                        row.semantic_reason = row.transform_reason
                        row.unresolved_information = row.transform_reason
                    row.value = measurement_value(
                        definition,
                        value=row.raw_value,
                        code=row.raw_code,
                        physical_state=row.physical_state,
                        semantic=meaning.semantic,
                        interpretations=[product.interpretation, *adopted_readings],
                    )
                    if row.raw_value is not None:
                        row.status = observation_status(row.value, meaning.semantic)
                    row.unit_usable = (
                        None if row.unit_observation_count > 1 else row.status == "usable"
                    )

                variable = variable.model_copy(
                    update={
                        "variable_id": identifier,
                        "column_id": identifier,
                        "measurement": definition,
                        "input_sources": {
                            item.id: InputObservationSource(
                                bindings=item.bindings,
                                execution_ref=item.derivation.execution_ref
                                if item.derivation
                                else None,
                            )
                            for item in product.input_definitions
                        },
                        "source_measurement": {
                            "id": identifier,
                            "sha256": product_sha256(product.model_dump(mode="json")),
                        },
                        "interpretation": product.interpretation,
                        "adopted_interpretations": adopted_readings,
                        "source_code_counts": source_code_counts(selected_rows, definition),
                        "recode_code_ids": sorted(
                            {
                                str(row.value)
                                for row in selected_rows
                                if row.status == "usable" and definition.value_domain.categories
                            }
                        ),
                        "distribution_kind": "continuous"
                        if numeric_definition(
                            definition, [product.interpretation, *adopted_readings]
                        )
                        else (
                            "ordinal"
                            if definition.value_domain.declared_scale == "ordinal"
                            else "nominal"
                        ),
                        "coverage": coverage(selected_rows),
                    }
                )
            else:
                selected_rows = source_rows
            variables.append(variable)
            all_rows.extend(selected_rows)
    return variables, all_rows


def explore_data(
    read_assets: FoundationData,
    catalog: FoundationCatalog,
    query: ExplorationQuery | dict,
    *,
    products=None,
    interpretations=None,
    measurement_definitions=None,
    full_population: bool = False,
) -> ExplorationResult:
    """Describe independent populations and return their requested display page."""
    population = read_observations(
        read_assets,
        catalog,
        query,
        products=products,
        interpretations=interpretations,
        measurement_definitions=measurement_definitions,
    )
    query = population.query
    descriptive = describe(
        population.variables,
        population.observations,
        query,
        read_assets,
    )
    rows = [r for r in population.observations if r.variable_id in query.variables]
    total = len(rows)
    offset = 0 if full_population else query.offset
    limit = max(1, total) if full_population else query.limit
    page = rows[offset : offset + limit]
    return ExplorationResult(
        **population.model_dump(exclude={"variables", "observations"}),
        variables=[v for v in population.variables if v.variable_id in query.variables],
        observations=page,
        descriptive=descriptive,
        total=total,
        offset=offset,
        limit=limit,
        has_more=offset + len(page) < total,
    )
