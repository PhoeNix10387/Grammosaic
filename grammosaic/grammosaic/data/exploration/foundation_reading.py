"""Explore native foundation populations without numerical eligibility filtering."""

from collections import defaultdict

from grammosaic.data.exploration.coverage import coverage
from grammosaic.data.exploration.measurement_reading import (
    numeric_definition,
    observation_status,
    observation_value,
    source_code_counts,
)
from grammosaic.data.exploration.source_checks import installed_reading
from grammosaic.data.exploration.types import (
    ExplorationClassificationTopology,
    ExplorationObservation,
    ExplorationVariable,
    ObservationPopulation,
)
from grammosaic.data.measurements.foundation import FoundationMeasurementSource
from grammosaic.data.measurements.semantics import compile_interpretation, default_interpretation
from grammosaic.data.measurements.store import content_reference
from grammosaic.data.samples.classification_topology import classification_closure
from grammosaic.data.samples.identity import SourceIdentity
from grammosaic.data.sources.foundation import source_version, split_identity
from grammosaic.errors import InvalidInputError, NotFoundError


def observation_column_sources(units):
    """Meanings of enrichment columns on foundation observation rows."""
    points = {
        "original_language_record": "the original language record's coordinates",
        "original_society_record": "the original society record's coordinates",
        "external_record": "the mapped source object's coordinates, when available",
    }
    endpoints = " or ".join(label for unit, label in points.items() if unit in units)
    return {
        "observations.source_works": (
            "Published CLDF work IDs within each source, deduplicated across page locators. "
            "Use these IDs for shared-work checks and raw_record.source for exact citations. "
            "Empty or absent means dependence is unknown."
        ),
        "observations.society_area": (
            "AUTOTYP Area of "
            + (endpoints or "the original record's coordinates")
            + ". Assigned from the nearest original AUTOTYP reference point with a published Area; "
            "AUTOTYP objects with a published Area keep their own. Null means unassigned. "
            "Use the object key with the attributes reader for the exact assignment."
        ),
        "observations.family_root": (
            "Root of the Glottolog classification path for the object's Glottocode; "
            "family_name labels that same root."
        ),
    }


def _selected(value, included, excluded):
    value = value or "__unknown__"
    return (included is None or value in included) and value not in (excluded or [])


def read_population(
    data,
    query,
    *,
    catalog=None,
    interpretations=None,
    measurement_definitions=None,
    saved_sources=None,
):
    """Return complete per-variable source populations and scoped canonical keys."""
    from grammosaic.data.exploration.reader import SCOPE_BASIS

    data.check()
    if catalog is not None and catalog.data.id != data.id:
        raise InvalidInputError("Catalogue and source use different read assets")
    connections = data.connections
    nodes = {n["glottocode"]: n for n in connections.classification_nodes()}
    known = set(nodes) | {"__unknown__"}
    if (set(query.family_roots or []) | set(query.excluded_family_roots or [])) - known:
        raise InvalidInputError(
            "Unknown node in installed Glottolog classification. Use Glottocodes in "
            "query.family_roots and query.excluded_family_roots."
        )
    known_areas = {r["Area"] for r in connections.areas()} | {"__unknown__"}
    if (set(query.society_areas or []) | set(query.excluded_society_areas or [])) - known_areas:
        raise InvalidInputError("Unknown Area in installed catalog")
    with data.open("glottolog") as reader:
        metadata = reader.metadata["source"]
        pseudo_roots = reader.pseudo_roots()
        glottolog_source = SourceIdentity(
            snapshot=metadata["snapshot_commit"],
            version=source_version(reader),
            archive_sha256=metadata.get("archive_sha256"),
        )
    published_groups = {}
    rows, variables, allowed, language_objects = [], [], {}, {}
    for identity in dict.fromkeys([*query.variables, *(query.sample_variables or [])]):
        if identity in (saved_sources or {}):
            saved = saved_sources[identity]
            measurement = saved["definition"]
            society = measurement.object_kind == "society"
            domains = {row.object_key.partition(":")[0] for row in saved["rows"]}
            selected_rows = []
            for original in saved["rows"]:
                node = nodes.get(original.glottocode)
                memberships = (
                    set([*node["ancestors"], original.glottocode]) if node else {"__unknown__"}
                )
                if not society:
                    if query.family_roots is not None and not memberships.intersection(
                        query.family_roots
                    ):
                        continue
                    if memberships.intersection(query.excluded_family_roots or []):
                        continue
                    if (
                        query.glottocodes is not None
                        and (original.glottocode or "__unknown__") not in query.glottocodes
                    ):
                        continue
                elif (
                    not _selected(
                        original.society_area, query.society_areas, query.excluded_society_areas
                    )
                    or query.society_collection_id is not None
                    and original.object_key.split(":", 2)[1] != query.society_collection_id
                ):
                    continue
                selected_rows.append(original.model_copy(deep=True))
                if not society:
                    language_objects[original.object_key] = dict(
                        object_key=original.object_key,
                        name=original.name,
                        glottocode=original.glottocode,
                    )
            allowed[identity] = {row.object_key for row in selected_rows}
            rows.extend(selected_rows)
            collections = (
                {row.object_key.split(":", 2)[1] for row in selected_rows} if society else set()
            )
            variables.append(
                ExplorationVariable(
                    variable_id=identity,
                    unit=measurement.observation_unit,
                    measurement=measurement,
                    object_binding=measurement.bindings[0],
                    object_source=next(iter(domains)) if len(domains) == 1 else None,
                    source_measurement={
                        "id": identity,
                        "sha256": content_reference(measurement).digest,
                    },
                    interpretation=default_interpretation(measurement),
                    distribution_kind="continuous"
                    if numeric_definition(measurement)
                    else "ordinal"
                    if measurement.value_domain.declared_scale == "ordinal"
                    else "nominal",
                    collection_id=next(iter(collections)) if len(collections) == 1 else None,
                    source_collections=tuple(
                        sorted({row.object_key.split(":", 2)[1] for row in saved["rows"]})
                    )
                    if society
                    else (),
                    population_basis="frozen external field records used by the saved measurement",
                    coverage=coverage(selected_rows),
                )
            )
            continue
        try:
            database, variable_id = split_identity(identity)
        except NotFoundError as error:
            raise InvalidInputError(
                f"unsupported variable source for exploration: {identity}"
            ) from error
        endpoints = connections.observation_endpoints(database)
        with data.open(database) as reader:
            if database == "wals" and database not in published_groups:
                published_groups[database] = {
                    item["language_id"]: {
                        f"{database}.languages.{field}": item[field]
                        for field in ("family", "macroarea", "genus", "parent_id")
                        if item.get(field)
                    }
                    for item in reader.table("languages", raw=True)
                }
            if database == "dplace" and database not in published_groups:
                # The society's reference year is not the date of any particular value.
                # Collection + ID identifies the published row. An xd_id may span several.
                published_groups[database] = {
                    (item["society_collection_id"], item["society_id"]): {
                        f"dplace.societies.{field}": item[field]
                        for field in ("society_collection_id", "xd_id", "main_focal_year")
                        if item.get(field) not in (None, "")
                    }
                    for item in reader.table("societies", raw=True)
                }
            source = FoundationMeasurementSource(reader)
            try:
                published = source.definition(
                    variable_id, measurement_id=identity
                )
            except KeyError as error:
                raise InvalidInputError(f"Unknown exploration variable: {identity}") from error
            measurement, adopted = installed_reading(
                published, (measurement_definitions or {}).get(identity),
                list((interpretations or {}).get(identity, [])),
            )
            shared = default_interpretation(measurement)
            readings = [shared, *adopted]
            interpret = compile_interpretation(measurement, readings)
            society = database == "dplace"
            source_collections = set()
            by_object = defaultdict(list)
            raw = {}
            for observation, cells in source.observation_records(measurement):
                if society:
                    source_collections.add(observation.conditions["society_collection_id"])
                raw[observation.location.ordinal] = cells
                by_object[observation.conditions["object_id"]].append(observation)
            collections = sorted(source_collections)
            collection = collections[0] if len(collections) == 1 else None
            if society and query.society_collection_id is not None:
                if query.society_collection_id not in collections:
                    raise InvalidInputError(
                        "Requested society collection conflicts with variable coverage"
                    )
                collection = query.society_collection_id
            objects = [
                o
                for o in endpoints
                if not society
                or (
                    o.collection_id == collection
                    if collection
                    else o.collection_id in collections
                )
            ]
            available_keys = {o.object_id for o in endpoints}
            if set(by_object) - available_keys:
                raise ValueError("Observation refers to an absent original object")
            selected, variable_rows = set(), []
            for obj in objects:
                object_id, code = obj.object_id, obj.glottocode
                node = nodes.get(code)
                path = [*node["ancestors"], code] if node else []
                root = path[0] if path else None
                area = obj.area
                # Family selects language endpoints; Area selects society endpoints.
                if not society:
                    memberships = set(path) if path else {"__unknown__"}
                    if query.family_roots is not None and not memberships.intersection(
                        query.family_roots
                    ):
                        continue
                    if memberships.intersection(query.excluded_family_roots or []):
                        continue
                    if (
                        query.glottocodes is not None
                        and (code or "__unknown__") not in query.glottocodes
                    ):
                        continue
                elif not _selected(area, query.society_areas, query.excluded_society_areas):
                    continue
                selected.add(object_id)
                if not society:
                    language_objects[object_id] = dict(
                        object_key=object_id, name=obj.name, glottocode=code
                    )
                point = obj.point
                key = (obj.collection_id, obj.source_id) if society else obj.source_id
                source_groups = published_groups.get(database, {}).get(key, {})
                if not society and obj.source_level:
                    # This is the publication's own level, not today's classification node.
                    source_groups = {
                        **source_groups,
                        f"{database}.languages.level": obj.source_level,
                    }
                actual = by_object.get(object_id, [])
                interpreted = [(o, interpret(o)) for o in actual]
                values = [
                    observation_value(measurement, i, interpretations=readings)
                    for _, i in interpreted
                ]
                statuses = [
                    observation_status(value, i.semantic)
                    for (_, i), value in zip(interpreted, values, strict=True)
                ]
                records = list(zip(interpreted, values, statuses, strict=True))
                for pair, value, status in records or [(None, None, "no_observation")]:
                    observation, meaning = pair if pair else (None, None)
                    variable_rows.append(
                        ExplorationObservation(
                            variable_id=identity,
                            source=database,
                            source_version=source.identity.version,
                            unit="original_society_record"
                            if society
                            else "original_language_record",
                            object_id=obj.source_id,
                            object_key=object_id,
                            name=obj.name,
                            glottocode=code,
                            source_groups=source_groups,
                            family_root=root,
                            family_name=nodes[root].get("name") if root else None,
                            classification_status="available" if root else "not_matched",
                            latitude=point[0] if point else None,
                            longitude=point[1] if point else None,
                            society_area=area,
                            observation_id=observation.source_id if observation else None,
                            ordinal=observation.location.ordinal if observation else None,
                            value_present=observation.physical_state != "absent_field"
                            if observation
                            else False,
                            raw_value=observation.conditions["raw_value"] if observation else None,
                            raw_code=observation.code if observation else None,
                            value=value,
                            status=status,
                            unit_observation_count=len(actual),
                            unit_usable=None if len(actual) > 1 else "usable" in statuses,
                            raw_record=raw[observation.location.ordinal] if observation else None,
                            physical_state=observation.physical_state if observation else None,
                            semantic=meaning.semantic if meaning else None,
                            support=meaning.support if meaning else None,
                            semantic_reason=meaning.reason if meaning else None,
                            known_information=meaning.known_information if meaning else None,
                            unresolved_information=meaning.unresolved_information
                            if meaning
                            else None,
                        )
                    )
            allowed[identity] = selected
            rows.extend(variable_rows)
            reference = content_reference(measurement)
            variables.append(
                ExplorationVariable(
                    variable_id=identity,
                    unit="original_society_record" if society else "original_language_record",
                    measurement=measurement,
                    object_binding=measurement.bindings[0],
                    object_source=database,
                    source_measurement={
                        "id": identity,
                        "sha256": catalog.cards[identity]["sha256"]
                        if catalog is not None
                        else reference.digest,
                    },
                    interpretation=shared,
                    adopted_interpretations=adopted,
                    source_code_counts=source_code_counts(variable_rows, measurement),
                    recode_code_ids=list(
                        dict.fromkeys(
                            str(r.value)
                            for r in variable_rows
                            if r.status == "usable" and measurement.value_domain.categories
                        )
                    ),
                    distribution_kind="continuous"
                    if numeric_definition(measurement, readings)
                    else "ordinal"
                    if measurement.value_domain.declared_scale == "ordinal"
                    else "nominal",
                    collection_id=collection,
                    source_collections=tuple(collections),
                    population_basis="original society records in declared source collections"
                    if society
                    else "original source language records",
                    coverage=coverage(variable_rows),
                )
            )
    data.check()
    return ObservationPopulation(
        read_assets_id=data.id,
        query=query,
        scope_basis=SCOPE_BASIS,
        variables=variables,
        observations=rows,
        topology=ExplorationClassificationTopology(
            read_assets_id=data.id,
            glottolog_source=glottolog_source,
            glottolog_table_content_id=connections.classification_content_id,
            **classification_closure(nodes, language_objects, pseudo_roots=pseudo_roots),
        ),
        conditions=[
            "Original duplicates and absent observations remain explicit.",
            *(
                f"{field}: {meaning}"
                for field, meaning in observation_column_sources(
                    {v.unit for v in variables}
                ).items()
            ),
            "Source object coordinates and Glottolog classification do not depend "
            "on numerical eligibility.",
        ],
    ), allowed
