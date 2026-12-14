"""Resolve exact adopted readings from saved execution identity metadata only.

Unsupported execution kinds and old records without frozen metadata yield no inferred
link. No current-material lookup, scientific artifact read, or recursive payload scan
is permitted here.
"""

from functools import cached_property

from sqlalchemy import select

from grammosaic.app.storage import (
    CodeRunRow,
    CommonSampleRow,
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


def _validate_dependencies(dependencies, read_adoption):
    from grammosaic.research.memory_contracts import MaterialDependency

    result = []
    for value in dependencies:
        dependency = MaterialDependency.model_validate(_dict(value))
        read_adoption(dependency.adoption)
        result.append(dependency.model_dump(mode="json"))
    return result


def validate_dependencies(session, research_id, dependencies):
    """Validate explicit immutable references within this research's saved history."""
    reads = _FrozenReads(session, {"id": research_id})
    return _validate_dependencies(dependencies, reads.adoption)


class _FrozenReads:
    """Retain verified scientific originals only for one owned projection."""

    def __init__(self, session, research):
        self.session = session
        self.research_id = research["id"] if isinstance(research, dict) else research.id
        self.owner_id = (
            research.get("owner_id") if isinstance(research, dict) else research.owner_id
        )
        self.adoptions = set()
        self.preparations = {}
        self.jobs = {}
        self.results = {}
        self.code_files = {}
        self.samples = {}

    def sample(self, identity):
        ref = identity.removesuffix("/exact_glottocode")
        if ref not in self.samples:
            columns = self.session.scalar(
                select(CommonSampleRow.basis["columns"]).where(
                    CommonSampleRow.research_id == self.research_id, CommonSampleRow.ref == ref
                )
            )
            self.samples[ref] = [c["adoption"] for c in (columns or {}).values() if c.get("adoption")]
        return self.samples[ref]

    @cached_property
    def store(self):
        return store_for(self.session)

    def adoption(self, reference):
        key = (reference.id, reference.digest)
        if key not in self.adoptions:
            self.store.adoption_content(self.research_id, reference)
            self.adoptions.add(key)

    def preparation(self, identity):
        if identity in self.preparations:
            return self.preparations[identity]
        row = self.session.execute(
            select(
                PreparationRow.research_id,
                PreparationRow.owner_id,
                PreparationRow.payload["input"]["execution_input"],
            ).where(PreparationRow.id == identity)
        ).first()
        if row is None or row[0] != self.research_id or (
            self.owner_id is not None and row[1] != self.owner_id
        ):
            return ()
        if not isinstance(row[2], dict):
            return ()
        execution = ExecutionInput.model_validate(row[2])
        if execution.research_id != self.research_id or execution.execution_id != identity:
            return ()
        # The frozen execution must itself exist in the saved execution store.
        try:
            saved = self.store.execution_input(self.research_id, identity)
        except KeyError:
            return ()
        if saved != execution:
            raise ValueError("Preparation disagrees with its frozen execution input")
        references = tuple(adoption_reference(adoption) for adoption in execution.materials)
        self.preparations[identity] = references
        return references

    def job(self, identity):
        if identity in self.jobs:
            return self.jobs[identity]
        row = self.session.execute(
            select(
                RelationshipJobRow.research_id,
                RelationshipJobRow.kind,
                RelationshipJobRow.binding["plan"]["preparation"]["source_preparation_id"],
                RelationshipJobRow.payload["input_id"],
                RelationshipJobRow.payload["content_result_id"],
                RelationshipJobRow.status,
            ).where(RelationshipJobRow.id == identity)
        ).first()
        if row is None or row[0] != self.research_id or row[1] not in {"input", "run"}:
            return
        # Processing may still assign the final input and result identities.
        if row[5] in {"ready", "succeeded"} and row[2] and row[3] and row[4]:
            self.jobs[identity] = row
        return row

    def result(self, identity):
        if identity not in self.results:
            # Project identity only. Saved numerical payloads remain unopened.
            run_id = self.session.scalar(
                select(RelationshipResultRow.run_id).where(RelationshipResultRow.id == identity)
            )
            if run_id is not None:
                self.results[identity] = run_id
        return self.results.get(identity)

    @staticmethod
    def _run_query():
        return select(
            CodeRunRow.id,
            CodeRunRow.payload["resolved_files"].label("resolved_files"),
            CodeRunRow.payload["science_choices"].label("science_choices"),
            CodeRunRow.payload["status"].as_string().label("status"),
            CodeRunRow.payload["artifacts"].label("artifacts"),
        )

    def preload_completed_code(self, entries):
        """Look up only the finished runs cited by findings in this projection."""
        identities = set()
        for entry in entries:
            kind = entry.get("record_type") if isinstance(entry, dict) else entry.record_type
            if kind != "finding":
                continue
            targets = ((entry.get("evidence_objects") or entry.get("cited_locations") or [])
                       if isinstance(entry, dict) else entry.evidence_objects)
            for target in targets:
                target = _dict(target)
                if target.get("kind") == "code" and target.get("id"):
                    identities.add(target["id"])
        if len(identities) < 2:
            return
        for row in self.session.execute(
            self._run_query().where(
                CodeRunRow.research_id == self.research_id,
                CodeRunRow.id.in_(identities),
                CodeRunRow.payload["status"].as_string() == "succeeded",
            )
        ).mappings():
            self.code_files[row["id"]] = row

    def code(self, identity, output):
        from grammosaic.research.code_basis import declarations, used_files

        row = self.code_files.get(identity)
        if row is None:
            row = self.session.execute(self._run_query().where(
                CodeRunRow.id == identity, CodeRunRow.research_id == self.research_id
            )).mappings().first()
            if not row:
                return ()
            if row["status"] == "succeeded":
                self.code_files[identity] = row
        return used_files(row["resolved_files"] or (), declarations(row), output)


def resolve_material_dependencies(session, research, entry):
    """Return explicit and inferred exact references, without reading result tables."""
    return _resolve_material_dependencies(_FrozenReads(session, research), _dict(entry))


def _resolve_material_dependencies(reads, entry):
    result = _validate_dependencies(entry.get("material_dependencies", []), reads.adoption)
    # The original execution remains inspectable. Only explicit dependencies may
    # add live conditions to an otherwise historical statement.
    if entry.get("scope_basis") == "frozen":
        return result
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
        reads.adoption(reference)
        inferred[key] = {
            "adoption": reference.model_dump(),
            "aspects": list(aspects or ASPECTS),
            "reason": reason,
        }
        result.append(inferred[key])

    def preparation(identity):
        for reference in reads.preparation(identity):
            add(reference, f"Frozen adopted input used by preparation {identity}")

    def job(identity, binding=None):
        row = reads.job(identity)
        if row is None:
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

    def target(kind, identity, binding=None, output=None):
        key = (kind, identity, output)
        if not identity or key in visited:
            return
        visited.add(key)
        if kind == "common_sample":
            for reference in reads.sample(identity):
                add(reference, "判断依赖当前采用的共同样本条件。"
                    if entry.get("scope_basis") == "current"
                    else "样本采用条件已变。原读数仍可核对，尚需确认判断是否适用于当前范围。")
        elif kind == "preparation":
            preparation(identity)
        elif kind == "result":
            run_id = reads.result(identity)
            if run_id:
                job(run_id, binding)
        elif kind == "job":
            job(identity, binding)
        elif kind == "code":
            for item in reads.code(identity, output):
                metadata = item.get("provenance", {})
                if item.get("kind") == "artifact":
                    target("code", metadata.get("run_id"), output=metadata.get("artifact", {}).get("name"))
                elif item.get("kind") == "common_sample":
                    target("common_sample", item.get("sample_ref"))
                elif item.get("kind") == "preparation":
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
        if value["kind"] not in {"code", "common_sample"}:
            target(value["kind"], value["id"])
    for source in entry.get("evidence_objects") or entry.get("cited_locations") or ():
        source = _dict(source)
        if source["kind"] == "common_sample":
            target("common_sample", source["id"])
        elif source["kind"] == "code":
            target("code", source["id"], output=source.get("artifact_name") or
                   ("stdout" if source.get("pointer") == "/stdout" else None))
    return result


def enrich_dependencies(session, research, entries, *, live_uses=()):
    """Attach frozen provenance to projected finding dictionaries in place."""
    from grammosaic.research.memory_contracts import MaterialDependency

    reads = _FrozenReads(session, research)
    reads.preload_completed_code(entries)
    for entry in entries:
        value = _dict(entry)
        if value.get("record_type") == "finding":
            if value.get("id") in live_uses and value.get("scope_basis") == "frozen":
                value = {**value, "scope_basis": "current"}
            try:
                dependencies = _resolve_material_dependencies(reads, value)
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
