"""Read separate variable populations; never manufacture a cross-variable sample."""

from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from research_data.source_catalog import MEASUREMENT_SOURCES

from grammosaic.data.exploration.descriptive import describe
from grammosaic.data.exploration.measurement_reading import (
    measurement_value,
    numeric_definition,
    observation_value,
    source_code_counts,
    source_measurement,
)
from grammosaic.data.exploration.types import (
    OUTSIDE_MEASUREMENT_SCOPE,
    ExplorationClassificationTopology,
    ExplorationCoverage,
    ExplorationObservation,
    ExplorationQuery,
    ExplorationResult,
    ExplorationVariable,
    InputObservationSource,
    ObservationPopulation,
)
from grammosaic.data.measurements.derived import (
    derived_code_counts,
    product_has_code_lineage,
    product_object_source_ids,
    product_sha256,
    uploaded_source_populations,
)
from grammosaic.data.measurements.semantics import (
    compile_interpretation,
    compile_value_interpretation,
    default_interpretation,
)
from grammosaic.data.measurements.source import MeasurementSource
from grammosaic.data.samples.classification_topology import classification_closure
from grammosaic.data.samples.coordinates import valid_area_point
from grammosaic.data.samples.preparation import _identity, _key, _object_facts
from grammosaic.data.samples.preparation_decisions import classification_summary
from grammosaic.data.samples.preparation_selection import society_collection
from grammosaic.data.samples.readable_utils import key, name, object_key
from grammosaic.data.sources.database import SourceDatabase
from grammosaic.data.sources.read_assets import ReadAssets
from grammosaic.data.variables.catalog import VariableCatalog
from grammosaic.errors import InvalidInputError

SCOPE_BASIS = (
    "Each variable retains its own original source objects. Genealogical conditions select "
    "languages; Area conditions select societies using installed assignments. Neither side "
    "filters the other side's standalone population. Joint descriptions combine both "
    "populations through fixed correspondences. Included groups form a union, then "
    "exclusions apply. Unknown membership uses __unknown__; it survives exclusions of "
    "known groups and does not satisfy their explicit inclusion."
)


def _classification(code, loaded):
    facts = classification_summary({"glottocode": code}, loaded)
    root = facts["language_classification_root_code"]
    return (
        root,
        facts["language_classification_root_name"],
        "available" if root is not None else facts["language_classification_state"],
    )


def _source_objects(source, cards, assets):
    """Load each requested object table once, keeping source identity explicit."""
    result = {}
    for table in dict.fromkeys(c.reading.object_table for c in cards):
        keys = {c.reading.object_key for c in cards if c.reading.object_table == table}
        if len(keys) != 1:
            raise ValueError("Selected variables disagree about the original object identity")
        key = next(iter(keys))
        rows = {}
        for row in source.records(table):
            identifier = _key(row.get(key))
            if identifier is None or identifier in rows:
                raise ValueError("Missing or repeated original object identity")
            rows[identifier] = row
        result[table] = rows
    assets.check()
    return result


@lru_cache(maxsize=2)
def _classification_source(assets):
    reports = assets.metadata("reports")
    if "glottolog" not in reports:
        return {}, None
    source = SourceDatabase(Path(assets.manifest["data_root"]) / "databases/prepared/glottolog")
    assets.dependency_digest(source.path)
    nodes = {}
    for row in source.records("languoids"):
        if row["ID"] in nodes:
            raise ValueError("Repeated Glottolog classification identity")
        nodes[row["ID"]] = row
    assets.check()
    return nodes, key("languoids", list(nodes.values()))


def read_observations(
    read_assets: ReadAssets,
    catalog: VariableCatalog,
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
    derived_requested = list(dict.fromkeys([*query.variables, *(query.sample_variables or [])]))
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
    requested = list(dict.fromkeys([*query.variables, *(query.sample_variables or [])]))
    from grammosaic.data.sources.foundation import FoundationData

    if isinstance(read_assets, FoundationData):
        from grammosaic.data.exploration.foundation_reading import read_population

        population, allowed = read_population(
            read_assets,
            query,
            catalog=catalog,
            interpretations=interpretations,
            measurement_definitions=measurement_definitions,
            saved_sources=uploaded_source_populations(products, derived_requested),
        )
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
    read_assets.check()
    catalog.check()
    root = Path(read_assets.manifest["data_root"])
    read_assets.bind_root(root)
    for identifier in requested:
        if identifier.split(":", 1)[0] not in MEASUREMENT_SOURCES:
            raise InvalidInputError(
                f"Exploration reads {', '.join(MEASUREMENT_SOURCES)} assets; "
                f"unsupported variable source: {identifier}"
            )
        if identifier not in catalog.cards:
            raise InvalidInputError(f"Unknown exploration variable: {identifier}")
    cards = read_assets.variables(requested)
    reports = read_assets.metadata("reports")
    for card in cards:
        if card.database != card.id.split(":", 1)[0]:
            raise ValueError("Variable identity disagrees with its source")
        # The catalog and immutable read handle must refer to the same source bytes.
        path = (root / "databases/prepared" / card.database / "records.sqlite").resolve()
        if path not in catalog._dependencies:
            raise ValueError("Variable catalog belongs to a different source root")
        read_assets.dependency_digest(path)

    has_classification = "glottolog" in reports
    nodes, classification_id = _classification_source(read_assets)
    known_nodes = {*nodes, "__unknown__"}
    if (set(query.family_roots or []) | set(query.excluded_family_roots or [])) - known_nodes:
        raise InvalidInputError(
            "Unknown node in installed Glottolog classification. Use a node Glottocode "
            "from the actual topology, or __unknown__ for unclassified objects."
        )
    classification = {
        "languoids": nodes,
        "available": set(reports),
        # Root ancestry uses the shared source rule; no language type or genealogical
        # family is inferred without the separately bound language-type configuration.
        "type_config_identity": None,
    }

    definitions, shared, adopted, source_observations = {}, {}, {}, {}
    observations = {c.id: defaultdict(list) for c in cards}
    objects = {}
    grouped = defaultdict(list)
    for card in cards:
        grouped[card.database].append(card)
    for database, group in grouped.items():
        source = SourceDatabase(root / "databases/prepared" / database)
        objects[database] = _source_objects(source, group, read_assets)
        reader = MeasurementSource(source)
        requested_rows = {}
        by_table = defaultdict(list)
        for card in group:
            by_table[card.reading.table].append(card.id)
        with source.connect() as connection:
            for table, identifiers in by_table.items():
                requested_rows[table] = [
                    {"ordinal": ordinal, "source_id": sid, "payload": raw}
                    for ordinal, sid, raw in read_assets.records(
                        database, table, identifiers, connection
                    )
                ]
        raw_by_table = {
            table: {row["ordinal"]: row["payload"] for row in rows}
            for table, rows in requested_rows.items()
        }
        for card in group:
            parameter_id = next(iter(card.reading.selector.values()))
            reader, measurement = source_measurement(
                source, card.id, parameter_id, society=database == "dplace", reader=reader
            )
            measurement = (measurement_definitions or {}).get(card.id, measurement)
            definitions[card.id] = measurement
            shared[card.id] = default_interpretation(measurement)
            adopted[card.id] = list((interpretations or {}).get(card.id, []))
            interpret = compile_interpretation(measurement, [shared[card.id], *adopted[card.id]])
            actual = list(
                reader.observations(measurement, rows=requested_rows[measurement.bindings[0].table])
            )
            source_observations[card.id] = actual
            raw_rows = raw_by_table[measurement.bindings[0].table]
            for observation in actual:
                identifier = _key(observation.object_key[card.reading.object_key])
                if identifier not in objects[database][card.reading.object_table]:
                    raise ValueError("Observation refers to an absent original object")
                interpreted = interpret(observation)
                value = observation_value(
                    measurement, interpreted, interpretations=[shared[card.id], *adopted[card.id]]
                )
                status = (
                    "usable"
                    if value is not None and interpreted.semantic == "substantive"
                    else "undetermined"
                    if interpreted.semantic in {"substantive", "uninterpreted"}
                    else interpreted.semantic
                )
                ordinal = observation.location.ordinal
                raw = raw_rows[ordinal]
                observations[card.id][identifier].append(
                    (
                        ordinal,
                        observation.source_id,
                        raw,
                        observation.physical_state != "absent_field",
                        observation.value,
                        observation.code,
                        value,
                        status,
                        interpreted,
                    )
                )

    from grammosaic.data.exploration.scope import installed_areas, scope_members

    areas, known_areas = installed_areas(read_assets)
    if (set(query.society_areas or []) | set(query.excluded_society_areas or [])) - (
        known_areas | {"__unknown__"}
    ):
        raise InvalidInputError("Unknown Area in installed catalog")
    allowed = scope_members(read_assets, cards, objects, reports, classification, query, areas)

    variables, all_rows = [], []
    language_objects = {}
    total = 0
    for card in cards:
        unit = (
            "original_society_record" if card.database == "dplace" else "original_language_record"
        )
        collection = _key(card.source_metadata.get("parameter", {}).get("Contribution_ID"))
        all_objects = objects[card.database][card.reading.object_table]
        population_basis = "original source language records"
        if card.database == "dplace":
            # A parameter's contribution identifies its measurement source.
            # Environmental contributions refer directly to existing societies;
            # they do not declare a new society population of their own.
            society_collections = {
                _key(obj.get("Contribution_ID"))
                for obj in all_objects.values()
                if obj.get("type") == "society"
            }
            if (
                query.society_collection_id is not None
                and query.society_collection_id not in society_collections
            ):
                raise InvalidInputError("Unknown society collection in installed D-PLACE societies")
            collection = society_collection(card, society_collections)
            if collection is None:
                # Without a declared collection, absent observations have no known denominator.
                all_objects = {
                    k: v
                    for k, v in all_objects.items()
                    if k in observations[card.id] and v.get("type") == "society"
                }
                population_basis = (
                    "observed original societies only; variable collection is undeclared"
                )
            else:
                all_objects = {
                    k: v
                    for k, v in all_objects.items()
                    if v.get("type") == "society" and _key(v.get("Contribution_ID")) == collection
                }
                population_basis = "original society records in the variable's declared collection"
            if set(observations[card.id]) - all_objects.keys():
                raise ValueError(
                    "Society observation conflicts with variable collection or record type"
                )
            if query.society_collection_id is not None:
                if collection is not None and collection != query.society_collection_id:
                    raise InvalidInputError(
                        "Requested society collection conflicts with the variable's "
                        "declared collection"
                    )
                all_objects = {
                    k: v
                    for k, v in objects[card.database][card.reading.object_table].items()
                    if v.get("type") == "society"
                    and _key(v.get("Contribution_ID")) == query.society_collection_id
                }
                collection = query.society_collection_id
                population_basis = "original society records in the explicitly selected collection"
        counts = Counter()
        statuses = Counter()
        source_identity = _identity(reports[card.database])
        schema = read_assets.metadata("schemas:" + card.database)[card.reading.object_table]
        for identifier, obj in sorted(all_objects.items()):
            code = _key(obj.get(card.reading.glottocode_field))
            family, family_name, state = _classification(code, classification)
            original_key = object_key(
                card.database, source_identity, card.reading.object_table, identifier
            )
            if original_key not in allowed[card.id]:
                continue
            if unit == "original_language_record":
                language_objects[original_key] = {
                    "object_key": original_key,
                    "name": name(obj),
                    "glottocode": code,
                }
            geography, _ = _object_facts(schema, obj)
            point, _ = valid_area_point(geography.get("latitude"), geography.get("longitude"))
            originals = observations[card.id].get(identifier, [])
            usable = any(row[-2] == "usable" for row in originals)
            counts.update(
                {
                    "units": 1,
                    "observed_units": bool(originals),
                    "unobserved_units": not originals,
                    "units_with_usable_value": usable,
                    "units_without_usable_value": not usable,
                    "single_usable_units": len(originals) == 1 and usable,
                    "multiple_observation_units": len(originals) > 1,
                    "observation_records": len(originals),
                    "missing_glottocode_units": code is None,
                    "missing_classification_units": family is None,
                    "missing_location_units": point is None,
                }
            )
            for ordinal, sid, raw, present, raw_value, raw_code, value, status, interpreted in (
                originals or [(None, None, None, False, None, None, None, "no_observation", None)]
            ):
                statuses[status] += 1
                all_rows.append(
                    ExplorationObservation(
                        physical_state=interpreted.observation.physical_state
                        if interpreted
                        else None,
                        semantic=interpreted.semantic if interpreted else None,
                        support=interpreted.support if interpreted else None,
                        semantic_reason=interpreted.reason if interpreted else None,
                        known_information=interpreted.known_information if interpreted else None,
                        unresolved_information=interpreted.unresolved_information
                        if interpreted
                        else None,
                        society_area=areas.get(
                            (card.database, card.reading.object_table, identifier)
                        ),
                        variable_id=card.id,
                        source=card.database,
                        source_version=card.source_version,
                        unit=unit,
                        object_id=identifier,
                        object_key=original_key,
                        name=name(obj),
                        glottocode=code,
                        family_root=family,
                        family_name=family_name,
                        classification_status=state,
                        latitude=point[0] if point else None,
                        longitude=point[1] if point else None,
                        observation_id=sid,
                        ordinal=ordinal,
                        value_present=present,
                        raw_value=raw_value,
                        raw_code=raw_code,
                        value=value,
                        status=status,
                        unit_observation_count=len(originals),
                        unit_usable=None if len(originals) > 1 else usable,
                        raw_record=raw,
                    )
                )
                total += 1
        selected_object_ids = {row.object_id for row in all_rows if row.variable_id == card.id}
        variables.append(
            ExplorationVariable(
                variable_id=card.id,
                unit=unit,
                definition=card,
                source_measurement={"id": card.id, "sha256": catalog.cards[card.id]["sha256"]},
                measurement=definitions[card.id],
                object_binding=definitions[card.id].bindings[0],
                interpretation=shared[card.id],
                adopted_interpretations=adopted[card.id],
                source_code_counts=source_code_counts(
                    [
                        observation
                        for observation in source_observations[card.id]
                        if _key(observation.object_key[card.reading.object_key])
                        in selected_object_ids
                    ],
                    definitions[card.id],
                    [shared[card.id], *adopted[card.id]],
                ),
                recode_code_ids=list(
                    dict.fromkeys(
                        str(row.value)
                        for row in all_rows
                        if row.variable_id == card.id
                        and row.status == "usable"
                        and definitions[card.id].value_domain.categories
                    )
                ),
                distribution_kind="continuous"
                if numeric_definition(definitions[card.id], [shared[card.id], *adopted[card.id]])
                else (
                    "ordinal"
                    if definitions[card.id].value_domain.declared_scale == "ordinal"
                    else "nominal"
                ),
                collection_id=collection,
                population_basis=population_basis,
                coverage=ExplorationCoverage(
                    **{
                        field: counts[field]
                        for field in ExplorationCoverage.model_fields
                        if field != "status_counts"
                    },
                    status_counts=dict(sorted(statuses.items())),
                ),
            )
        )
    read_assets.check()
    catalog.check()
    variables, all_rows = _project_products(
        read_assets,
        variables,
        all_rows,
        allowed,
        derived_requested,
        source_ids,
        products,
        interpretations,
        measurement_definitions,
    )
    query = original_query
    return ObservationPopulation(
        read_assets_id=read_assets.id,
        query=query,
        scope_basis=SCOPE_BASIS,
        variables=variables,
        observations=all_rows,
        topology=ExplorationClassificationTopology(
            read_assets_id=read_assets.id,
            glottolog_source=_identity(reports["glottolog"]) if has_classification else None,
            glottolog_table_content_id=classification_id,
            **classification_closure(nodes, language_objects),
        ),
        conditions=[
            "This is source exploration, not a prepared analysis or fitted model sample.",
            "Original source coverage stays separate; descriptive common samples use unique "
            "values and fixed correspondences.",
            "Coverage precedes pagination; status counts include no_observation for absent units.",
            "Multiple originals stay separate; no observation is selected or averaged.",
            "Positions come from source records without completion or model-specific adoption.",
            "Substantive values do not establish model support, estimability or eligibility.",
            "Without a declared society collection, only observed societies are counted; "
            "missing coverage is unknown.",
        ],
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
        cards, all_rows, variables = [], [], []
        for identifier in derived_requested:
            source_id = source_ids[identifier][0]
            variable = original_variables[source_id]
            source_rows = [r for r in original_rows if r.variable_id == source_id]
            if identifier in products:
                product = products[identifier]
                code_lineage = product_has_code_lineage(product, products)
                if product.read_assets_id != read_assets.id:
                    raise InvalidInputError("Derived variable belongs to different read assets")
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
                    indexed = {(r.object_key, r.ordinal): r for r in product.observations}
                    if len(indexed) != len(product.observations):
                        raise InvalidInputError("Derived variable repeats original records")
                    selected_rows = []
                    for row in source_rows:
                        saved = indexed.get((row.object_key, row.ordinal))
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
                selected_rows = [row.model_copy(deep=True) for row in selected_rows]
                for row in selected_rows:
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
                        row.status = (
                            "usable"
                            if row.value is not None
                            else "undetermined"
                            if meaning.semantic in {"substantive", "uninterpreted"}
                            else meaning.semantic
                        )
                    row.unit_usable = (
                        None if row.unit_observation_count > 1 else row.status == "usable"
                    )
                from grammosaic.data.exploration.transforms import coverage

                variable = variable.model_copy(
                    update={
                        "variable_id": identifier,
                        "column_id": identifier,
                        "definition": None,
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
                        "source_code_counts": derived_code_counts(selected_rows),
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
                definition, selected_rows = variable.definition, source_rows
            cards.append(definition)
            variables.append(variable)
            all_rows.extend(selected_rows)
    return variables, all_rows


def explore_data(
    read_assets: ReadAssets,
    catalog: VariableCatalog,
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
