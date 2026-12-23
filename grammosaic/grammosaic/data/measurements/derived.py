"""Explicit definitions and scientific readings of actually executed derived measurements."""

from research_data.observation_context import observation_context

from grammosaic.data.measurements.models import (
    CategoryInterpretation,
    Derivation,
    Interpretation,
    MeasurementDefinition,
)
from grammosaic.data.measurements.store import content_reference


def direct_input_record(row):
    """Keep direct observation facts; ancestors remain in their saved input products."""
    if row.source == "uploaded" and row.raw_record and "file" in row.raw_record:
        # The uploaded row supplies the original cells and exact file locator.
        return row.model_dump(mode="json")
    result = row.model_dump(mode="json", exclude={"raw_record"})
    if context := observation_context(row.source, row.raw_record):
        result["source_context"] = context
    return result


def product_dependencies(product, products):
    """Resolve exact saved direct inputs once; never replace frozen definitions by current ones."""
    result, visiting = {}, set()

    def visit(current):
        if current.variable_id in visiting:
            raise ValueError("Cyclic saved measurement dependencies")
        if current.variable_id in result:
            return
        visiting.add(current.variable_id)
        for definition in current.input_definitions:
            dependency = products.get(definition.id)
            if dependency is None:
                if definition.derivation is not None:
                    raise ValueError("Saved derived input product is unavailable: " + definition.id)
                continue
            if content_reference(dependency.definition) != content_reference(definition):
                raise ValueError("Saved derived input differs from frozen input definition")
            if dependency.read_assets_id != current.read_assets_id:
                raise ValueError("Saved derived input belongs to another read asset snapshot")
            visit(dependency)
        visiting.remove(current.variable_id)
        result[current.variable_id] = current

    visit(product)
    return result


def product_has_code_lineage(product, products):
    return any(
        p.command.method.kind == "code" for p in product_dependencies(product, products).values()
    )


def product_object_source_ids(product, products):
    dependencies = product_dependencies(product, products)

    def sources(current):
        if current.command.method.kind == "code" and current.command.method.anchor is not None:
            return [current.original_variable_id]
        return list(
            dict.fromkeys(
                leaf
                for definition in current.input_definitions
                for leaf in (
                    sources(dependencies[definition.id])
                    if definition.id in dependencies
                    else [definition.id]
                )
            )
        )

    selected = set(sources(product))
    return [identity for identity in product.source_variable_ids if identity in selected]


def uploaded_source_populations(products, requested):
    """Reopen only the participating subjects of each uploaded object axis.

    A record used in the calculation can describe a different subject, or none.
    Only the anchor bindings belong to the population used to explore the result.
    """
    from grammosaic.data.exploration.types import ExplorationObservation

    result, visited = {}, set()
    for identifier in requested:
        if identifier not in products:
            continue
        for product in product_dependencies(products[identifier], products).values():
            if product.variable_id in visited:
                continue
            visited.add(product.variable_id)
            method = product.command.method
            anchor = method.anchor if method.kind == "code" else None
            if not anchor or not anchor.variable_id.startswith("uploaded:"):
                continue
            vid = anchor.variable_id
            definition = next(d for d in product.input_definitions if d.id == vid)
            entry = result.setdefault(vid, {"definition": definition, "rows": {}})
            if content_reference(entry["definition"]) != content_reference(definition):
                raise ValueError("Saved external field definitions disagree")
            for output in product.observations:
                raw = output.raw_record
                binding = next(
                    origin for origin in raw["origins"]
                    if origin["file"] == anchor.file and origin["variable_id"] == vid
                )
                for index in binding["anchor_indices"]:
                    row = ExplorationObservation.model_validate(raw["inputs"][vid][index])
                    key = (row.object_key, row.observation_id, row.ordinal)
                    previous = entry["rows"].get(key)
                    if previous is None:
                        entry["rows"][key] = row
                    elif previous != row:
                        # Logical names belong to individual runs, not the original file.
                        alias = {"raw_record": {"file", "mount_index"}}
                        if previous.model_dump(exclude=alias) != row.model_dump(exclude=alias):
                            raise ValueError("Saved external field observations disagree")
    return {
        key: {"definition": entry["definition"], "rows": list(entry["rows"].values())}
        for key, entry in result.items()
    }


def derived_definition(
    *,
    identifier,
    name,
    description,
    anchor,
    domain,
    inputs,
    input_interpretations,
    execution_ref,
    operation,
    parameters,
    research_id=None,
):
    """Create a new measurement; original source declarations are never inherited."""
    return MeasurementDefinition(
        id=identifier,
        name=name,
        definition=description,
        object_kind=anchor.object_kind,
        observation_unit=anchor.observation_unit,
        value_domain=domain,
        research_id=research_id,
        derivation=Derivation(
            inputs=[content_reference(value) for value in inputs],
            input_interpretations={
                identity: [content_reference(value) for value in readings]
                for identity, readings in input_interpretations.items()
            },
            execution_ref=execution_ref,
            operation=operation,
            parameters=parameters,
        ),
    )


def derived_interpretation(definition):
    """Output categories are explicit method declarations, not guessed source labels."""
    return Interpretation(
        id=definition.id + ":interpretation",
        measurement=content_reference(definition),
        research_id=definition.research_id,
        author="explicit-measurement-derivation",
        statement="Scientific meaning declared by the executed derivation",
        basis="Actual derivation operation, input readings and frozen parameters",
        category_rules=[
            CategoryInterpretation(
                code=category.code,
                semantic="substantive",
                support="project_interpreted",
                basis="Explicit derived category declaration",
            )
            for category in definition.value_domain.categories
        ],
    )


def derived_observation(row, *, categorical):
    """Expose the actual output state while keeping original inputs in raw_record."""
    row.column_id = row.variable_id
    original_ordinal = row.ordinal
    row.observation_id = (
        f"derived:{row.variable_id}:{row.object_key}:{original_ordinal or 'output'}"
    )
    row.ordinal = None
    row.raw_value = row.value
    row.raw_code = row.value if categorical and row.value is not None else None
    row.value_present = True
    row.physical_state = "present" if row.value is not None else "null"
    row.semantic = "substantive" if row.status == "usable" else "uninterpreted"
    row.support = "project_interpreted" if row.status == "usable" else "insufficient"
    row.semantic_reason = (
        "Explicit executed measurement derivation"
        if row.status == "usable"
        else row.transform_reason or "Input does not support a derived value"
    )
    row.known_information = None
    row.unresolved_information = None if row.status == "usable" else row.semantic_reason
    return row


def derived_code_counts(rows):
    """Count actual derived output rows, never the source inputs or outside-domain cells."""
    import json

    counts = {}
    for row in rows:
        if row.observation_id is None:
            continue
        key = json.dumps(row.raw_code, sort_keys=True, ensure_ascii=False)
        item = counts.setdefault(key, {"code": row.raw_code, "count": 0, "semantic_counts": {}})
        item["count"] += 1
        meanings = item["semantic_counts"]
        meanings[row.semantic] = meanings.get(row.semantic, 0) + 1
        if len(meanings) == 1:
            item.update(semantic=row.semantic, support=row.support, reason=row.semantic_reason)
        else:
            item.update(
                semantic="mixed",
                support="conflicting",
                reason="Output code has observations with distinct interpreted meanings",
            )
    return list(counts.values())


def product_sha256(payload):
    """Content identity shared by saved product references and exploration projections."""
    import hashlib
    import json

    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()
