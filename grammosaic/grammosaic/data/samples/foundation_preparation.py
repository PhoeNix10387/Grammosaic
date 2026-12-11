"""Project exact adopted foundation observations onto saved fixed correspondence."""

from collections import defaultdict
from types import SimpleNamespace as NS

from research_data.source_catalog import MEASUREMENT_SOURCES

from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.measurements.models import (
    ExecutionInput,
    Interpretation,
    MeasurementDefinition,
)
from grammosaic.data.samples.analysis_wide import VariableReference, project_wide
from grammosaic.data.samples.coordinates import valid_area_point
from grammosaic.data.samples.foundation_context import freeze_foundation_context
from grammosaic.data.samples.measurement_metadata import declared_type, measurement_unit
from grammosaic.data.samples.preparation_types import SourceIdentity
from grammosaic.data.samples.readable_utils import key
from grammosaic.data.sources.foundation import source_version


def prepare_foundation_wide(
    foundation,
    variables,
    *,
    response_variable_id,
    society_collection_id,
    measurements,
    interpretations,
    execution_input,
    context_directory,
    products=None,
    stop_requested=lambda: False,
):
    foundation.check()
    if len(set(variables)) != len(variables) or response_variable_id not in variables:
        raise ValueError("Unique selected variables must include Y")
    ordered = [response_variable_id, *sorted(v for v in variables if v != response_variable_id)]
    measurements = {v: MeasurementDefinition.model_validate(measurements[v]) for v in ordered}
    interpretations = {
        v: [Interpretation.model_validate(i) for i in interpretations[v]] for v in ordered
    }
    execution_input = ExecutionInput.model_validate(execution_input)
    all_products = products or {}
    products = {v: p.model_copy(deep=True) for v, p in all_products.items() if v in ordered}
    from grammosaic.data.measurements.derived import uploaded_source_populations

    uploaded = uploaded_source_populations(all_products, ordered)
    anchors = {
        v: uploaded[products[v].original_variable_id]["definition"]
        if v in products and products[v].original_variable_id in uploaded
        else foundation.definition(products[v].original_variable_id)
        if v in products
        else measurements[v]
        for v in ordered
    }
    domains = {}
    for v in ordered:
        saved = uploaded.get(anchors[v].id)
        actual = (
            {r.object_key.split(":", 1)[0] for r in saved["rows"]}
            if saved
            else {anchors[v].bindings[0].source.source}
        )
        if len(actual) != 1 or not actual.issubset(MEASUREMENT_SOURCES):
            raise ValueError("Mapped inputs require one exact domain object source")
        domains[v] = next(iter(actual))
    source = domains[response_variable_id]
    if (
        source not in {"grambank", "wals"}
        or measurements[response_variable_id].object_kind != "language"
    ):
        raise ValueError("One language Y required")
    if any(measurements[v].object_kind == "language" and domains[v] != source for v in ordered[1:]):
        raise ValueError("Language X requires exact response-source objects or an explicit mapping")
    if (
        any(measurements[v].object_kind == "society" for v in ordered[1:])
        and society_collection_id is None
    ):
        raise ValueError("Social X requires an explicit society collection")
    population = read_observations(
        foundation,
        None,
        dict(variables=ordered, society_collection_id=society_collection_id),
        products=all_products,
        interpretations=interpretations,
        measurement_definitions=measurements,
    )
    if stop_requested():
        raise InterruptedError("Wide preparation stopped")
    connections = foundation.connections
    if society_collection_id is not None:
        fixed = connections.matching(source, society_collection_id, include_candidates=False)
        language_rows, society_rows = fixed["languages"], fixed["societies"]
        decisions = fixed["matches"]
    else:
        language_rows, society_rows = connections.objects(source=source), []
        fixed, decisions = None, []
    # Numerical source exclusions belong to the frozen foundation object release.
    language_rows = [
        o for o in language_rows if (o.get("language_reference") or {}).get("eligible", True)
    ]
    attrs = {o["object_id"]: o for o in [*language_rows, *society_rows]}
    nodes = {n["glottocode"]: n for n in connections.classification_nodes()}
    objects, keep_nodes = [], set()
    for canonical, obj in sorted(attrs.items()):
        geo, ref = obj.get("geography") or {}, obj.get("language_reference") or {}
        node = nodes.get(obj.get("glottocode"))
        path = [*node["ancestors"], node["glottocode"]] if node else []
        keep_nodes.update(path)
        root = path[0] if path else None
        point, _ = valid_area_point(geo.get("latitude"), geo.get("longitude"))
        objects.append(
            dict(
                obj,
                object_key=canonical,
                object_id=obj["source_id"],
                table="societies" if obj["source"] == "dplace" else "languages",
                society_collection_id=obj.get("collection_id"),
                classification=dict(
                    language_classification_root_code=root,
                    language_classification_root_name=nodes[root].get("name") if root else None,
                    language_classification_state="available" if root else "not_matched",
                ),
                analysis_point=dict(
                    latitude=point[0] if point else None,
                    longitude=point[1] if point else None,
                    state="valid" if point else "missing",
                ),
                area=dict(area=geo.get("area"), state="assigned" if geo.get("area") else "missing"),
                phylogeny=ref,
            )
        )
    sources = {}
    for database in sorted(
        {source, *(["dplace"] if society_collection_id is not None else [])} | {"glottolog", "edge"}
    ):
        with foundation.open(database) as reader:
            metadata = reader.metadata["source"]
            sources[database] = SourceIdentity(
                snapshot=metadata.get("snapshot_commit") or source_version(reader),
                version=source_version(reader),
                archive_sha256=metadata.get("archive_sha256"),
            )
    from grammosaic.data.measurements.selection import selected_code

    y_adoption = next(
        a for a in execution_input.materials if a.measurement.id == response_variable_id
    )
    effective_languages = {
        r.object_key
        for r in population.observations
        if r.variable_id == response_variable_id
        and r.status == "usable"
        and selected_code(r.raw_code, y_adoption.included_codes)
    }
    relevant_societies = {
        r["society_object_id"]
        for r in decisions
        if r["state"] == "matched" and r.get("language_object_id") in effective_languages
    }
    objects = [o for o in objects if o["object_key"] in effective_languages | relevant_societies]
    keep_nodes = {
        code
        for o in objects
        for code in (
            [*nodes[o["glottocode"]]["ancestors"], o["glottocode"]]
            if o.get("glottocode") in nodes
            else []
        )
    }
    refids = sorted(
        {o["phylogeny"]["reference_id"] for o in objects if o["phylogeny"].get("reference_id")}
    )
    foundation.check()
    reference_rows = connections.references(refids)
    by_reference = {r["reference_id"]: r for r in reference_rows}
    for obj in objects:
        actual = by_reference.get(obj["phylogeny"].get("reference_id"), {})
        obj["phylogeny"] = dict(obj["phylogeny"], reference_kind=actual.get("kind"))
    context = freeze_foundation_context(
        context_directory,
        objects=objects,
        sources={k: v.model_dump(mode="json") for k, v in sources.items()},
        references=reference_rows,
        phylogeny=connections.phylogeny(refids),
        classification_nodes=[nodes[k] for k in sorted(keep_nodes)],
        provenance=connections.provenance(),
    )

    def endpoint(o):
        return NS(
            object_key=o["object_id"],
            object_id=o["source_id"],
            table="societies" if o["source"] == "dplace" else "languages",
        )

    languages, societies = [endpoint(o) for o in language_rows], [endpoint(o) for o in society_rows]
    pid = key(
        "foundation-analysis-population-v1",
        foundation.id,
        source,
        society_collection_id,
        [o.object_key for o in languages],
        [o.object_key for o in societies],
    )
    valid_languages = {o.object_key for o in languages}
    assigned = {
        r["society_object_id"]: r.get("language_object_id")
        for r in decisions
        if r["state"] == "matched"
    }
    matching = (
        NS(
            id=key("foundation-fixed-matching-v1", fixed),
            population_id=pid,
            societies=[
                NS(
                    society_object_key=o.object_key,
                    language_object_key=assigned.get(o.object_key)
                    if assigned.get(o.object_key) in valid_languages
                    else None,
                )
                for o in societies
            ],
        )
        if fixed
        else None
    )
    pop = NS(
        id=pid,
        language_source=source,
        society_collection_id=society_collection_id,
        languages=languages,
        societies=societies,
        sources=sources,
        source_content_ids={"foundation": foundation.id},
    )
    observations = {v: defaultdict(list) for v in ordered}
    observation_details = {}
    for row in population.observations:
        if row.ordinal is None and row.status == "no_observation":
            continue
        observation_details[row.variable_id, row.object_id, row.ordinal] = dict(
            raw_code=row.raw_code,
            source_status=row.status,
            semantic=row.semantic,
            physical_state=row.physical_state,
        )
        observations[row.variable_id][row.object_id].append(
            (row.ordinal, (row.value if row.status == "usable" else None, row.status))
        )
    references = {
        v: VariableReference(
            id=v,
            database=domains[v],
            source_version=anchors[v].bindings[0].source.version,
            object_table="languages" if measurements[v].object_kind == "language" else "societies",
            declared_type=declared_type(measurements[v]),
            unit=measurement_unit(measurements[v]),
        )
        for v in ordered
    }
    header, table = project_wide(
        [measurements[v] for v in ordered],
        observations,
        pop,
        matching,
        context,
        interpretations=interpretations,
        execution_input=execution_input,
        derived_products=products,
        source_references=references,
        observation_details=observation_details,
        stop_requested=stop_requested,
    )
    header.object_keys = {
        "language": {o.object_id: o.object_key for o in languages},
        "society": {o.object_id: o.object_key for o in societies},
    }
    header.id = key(header.version, header.model_dump(mode="json", exclude={"id"}), table.rows)
    foundation.check()
    return header, table, context
