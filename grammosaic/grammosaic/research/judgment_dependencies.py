"""Resolve exact adopted readings from saved execution identity metadata only.

Unsupported execution kinds and old records without frozen metadata yield no inferred
link. No current-material lookup, scientific artifact read, or recursive payload scan
is permitted here.
"""

from sqlalchemy import select

from grammosaic.app.storage import (
    CodeRunRow,
    PreparationRow,
    RelationshipJobRow,
    RelationshipResultRow,
)
from grammosaic.data.measurements.models import ContentReference, ExecutionInput
from grammosaic.data.measurements.store import adoption_reference
from grammosaic.research.measurement_interpretations import store_for
from grammosaic.research.memory_contracts import MATERIAL_ASPECTS

ASPECTS = MATERIAL_ASPECTS


def _dict(value):
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else value


def validate_dependencies(session, research_id, dependencies):
    """Validate explicit immutable references within this research's saved history."""
    from grammosaic.research.memory_contracts import MaterialDependency

    result = []
    for value in dependencies:
        dependency = MaterialDependency.model_validate(_dict(value))
        store_for(session).adoption_content(research_id, dependency.adoption)
        result.append(dependency.model_dump(mode="json"))
    return result


def resolve_material_dependencies(session, research, entry):
    """Return explicit and inferred exact references, without reading result tables."""
    research_id = research["id"] if isinstance(research, dict) else research.id
    owner_id = research.get("owner_id") if isinstance(research, dict) else research.owner_id
    entry = _dict(entry)
    result = validate_dependencies(session, research_id, entry.get("material_dependencies", []))
    seen = {(d["adoption"]["id"], d["adoption"]["digest"]) for d in result}
    inferred = {}
    visited = set()

    def add(reference, reason, aspects=None):
        reference = ContentReference.model_validate(reference)
        key = (reference.id, reference.digest)
        if key in seen:
            return
        if key in inferred:
            combined = set(inferred[key]["aspects"]) | set(aspects or ASPECTS)
            inferred[key]["aspects"] = [aspect for aspect in ASPECTS if aspect in combined]
            return
        store_for(session).adoption_content(research_id, reference)
        inferred[key] = {
            "adoption": reference.model_dump(),
            "aspects": list(aspects or ASPECTS),
            "reason": reason,
        }
        result.append(inferred[key])

    def preparation(identity):
        row = session.execute(
            select(
                PreparationRow.research_id,
                PreparationRow.owner_id,
                PreparationRow.payload["input"]["execution_input"],
            ).where(PreparationRow.id == identity)
        ).first()
        if row is None or row[0] != research_id or (owner_id is not None and row[1] != owner_id):
            return
        if not isinstance(row[2], dict):
            return
        execution = ExecutionInput.model_validate(row[2])
        if execution.research_id != research_id or execution.execution_id != identity:
            return
        # The frozen execution must itself exist in the saved execution store.
        try:
            saved = store_for(session).execution_input(research_id, identity)
        except KeyError:
            return
        if saved != execution:
            raise ValueError("Preparation disagrees with its frozen execution input")
        for adoption in execution.materials:
            add(
                adoption_reference(adoption), f"Frozen adopted input used by preparation {identity}"
            )

    def job(identity, binding=None):
        row = session.execute(
            select(
                RelationshipJobRow.research_id,
                RelationshipJobRow.kind,
                RelationshipJobRow.binding["plan"]["preparation"]["source_preparation_id"],
                RelationshipJobRow.payload["input_id"],
                RelationshipJobRow.payload["content_result_id"],
            ).where(RelationshipJobRow.id == identity)
        ).first()
        if row is None or row[0] != research_id or row[1] not in {"input", "run"}:
            return
        if binding and any(
            binding.get(key) and binding[key] != row[index]
            for key, index in (
                ("analysis_input_id", 3),
                ("analysis_content_result_id", 4),
            )
        ):
            raise ValueError("Finding binding disagrees with saved analysis identity")
        if row[2]:
            preparation(row[2])

    def target(kind, identity, binding=None):
        if not identity or (kind, identity) in visited:
            return
        visited.add((kind, identity))
        if kind == "preparation":
            preparation(identity)
        elif kind == "result":
            # Project identity columns only; saved numerical payloads remain unopened.
            row = session.execute(
                select(RelationshipResultRow.run_id).where(RelationshipResultRow.id == identity)
            ).first()
            if row:
                job(row[0], binding)
        elif kind == "job":
            job(identity, binding)
        elif kind == "code":
            row = session.execute(
                select(CodeRunRow.research_id, CodeRunRow.payload["resolved_files"]).where(
                    CodeRunRow.id == identity
                )
            ).first()
            if row is None or row[0] != research_id:
                return
            for item in row[1] or []:
                metadata = item.get("provenance", {})
                if item.get("kind") == "preparation":
                    target("preparation", metadata.get("source_preparation_id"))
                elif item.get("kind") == "model_input":
                    target("job", metadata.get("input_job_id"))
                elif item.get("kind") == "posterior":
                    target("result", metadata.get("result_id"))
                elif item.get("kind") in {"materials", "context", "sample", "observations"}:
                    for material in metadata.get("materials", []):
                        if material.get("adoption"):
                            add(
                                material["adoption"],
                                f"Saved adopted reading exported to code {identity}",
                                material.get("aspects")
                                or (
                                    ["measurement", "interpretations"]
                                    if item.get("kind") == "observations"
                                    else None
                                ),
                            )
                # Other code exports do not establish an adopted material input.

    for value in entry.get("bindings", []):
        binding = _dict(value)
        if binding.get("analysis_result"):
            target("result", binding["analysis_result"], binding)
        elif binding.get("analysis_input_job"):
            target("job", binding["analysis_input_job"], binding)
    for value in entry.get("targets", []):
        value = _dict(value)
        target(value["kind"], value["id"])
    return result


def enrich_dependencies(session, research, entries):
    """Attach frozen provenance to projected finding dictionaries in place."""
    from grammosaic.research.memory_contracts import MaterialDependency

    for entry in entries:
        value = _dict(entry)
        if value.get("record_type") == "finding":
            try:
                dependencies = resolve_material_dependencies(session, research, value)
            except (KeyError, ValueError) as error:
                # Invalid saved bindings remain inspectable. Never substitute
                # today's adoption or make one broken finding block all memory.
                reasons = list(
                    dict.fromkeys(
                        [
                            *value.get("review_reasons", []),
                            f"Frozen adopted dependencies could not be read: {error}",
                        ]
                    )
                )
                status = "superseded" if value.get("status") == "superseded" else "needs_review"
                if isinstance(entry, dict):
                    entry.update(status=status, review_reasons=reasons)
                else:
                    entry.status, entry.review_reasons = status, reasons
                continue
            if isinstance(entry, dict):
                entry["material_dependencies"] = dependencies
            else:
                entry.material_dependencies = [
                    MaterialDependency.model_validate(d) for d in dependencies
                ]
    return entries
