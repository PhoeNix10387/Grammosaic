"""Resolve exact adopted readings from saved execution identity metadata only.

Unsupported execution kinds and old records without frozen metadata yield no inferred
link. No current-material lookup, scientific artifact read, or recursive payload scan
is permitted here.
"""

from functools import cached_property

from sqlalchemy import select

from grammosaic.data.measurements.models import ContentReference
from grammosaic.research import code_basis
from grammosaic.research.code_record_links import RecordSelection, SelectionIndex
from grammosaic.research.evidence_parts import ChartMemberFocus
from grammosaic.research.material_versions import store_for
from grammosaic.research.memory_contracts import MATERIAL_ASPECTS
from grammosaic.storage.workspace import (
    CodeRunRow,
    CommonSampleRow,
)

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
    reads = FrozenReads(session, {"id": research_id})
    return _validate_dependencies(dependencies, reads.adoption)


class FrozenReads:
    """Retain verified scientific originals only for one owned projection."""

    def __init__(self, session, research):
        self.session = session
        self.research_id = research["id"] if isinstance(research, dict) else research.id
        self.adoptions = {}
        self.meanings = {}
        self.code_files = {}
        self.samples = {}
        self.editions = {}

    def columns(self, identity):
        """Read the saved column definitions once, without loading sample members."""
        ref = identity.removesuffix("/exact_glottocode")
        if ref not in self.samples:
            members = self.session.scalar(
                select(CommonSampleRow.basis["columns"]).where(
                    CommonSampleRow.research_id == self.research_id, CommonSampleRow.ref == ref
                )
            )
            self.samples[ref] = members or {}
        return self.samples[ref]

    def sample(self, identity, columns=None):
        return [
            c["adoption"] for k, c in self.columns(identity).items()
            if c.get("adoption") and (columns is None or k in columns)
        ]

    @cached_property
    def store(self):
        return store_for(self.session)

    @cached_property
    def links(self):
        return SelectionIndex(self.session)

    def adoption(self, reference):
        key = (reference.id, reference.digest)
        if key not in self.adoptions:
            self.adoptions[key] = self.store.adoption_content(self.research_id, reference)
        return self.adoptions[key]

    def meaning(self, reference):
        """Share the exact verified content across working and question-specific readings."""
        from grammosaic.research.adoption_changes import scientific_aspects

        key = (reference.id, reference.digest)
        if key not in self.meanings:
            self.meanings[key] = scientific_aspects(self.store, self.adoption(reference))
        return self.meanings[key]

    @staticmethod
    def _run_query():
        return select(
            CodeRunRow.id,
            code_basis.mount_fields(CodeRunRow, include_materials=True),
            CodeRunRow.payload["science_choices"].label("science_choices"),
            CodeRunRow.payload["status"].as_string().label("status"),
            CodeRunRow.payload["assessment"].label("assessment"),
            code_basis.array_fields(
                CodeRunRow, "artifacts", {"name": "name", "origin": "view.chart.source"}
            ),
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

    def code(self, identity):
        row = self.code_files.get(identity)
        if row is None:
            row = self.session.execute(self._run_query().where(
                CodeRunRow.id == identity, CodeRunRow.research_id == self.research_id
            )).mappings().first()
            if not row:
                return {}
            if row["status"] == "succeeded":
                self.code_files[identity] = row
        return row

    def _table_sources(self, identity, column, focus):
        """Follow a local coding table's verified projection, including crops and recodes."""
        from grammosaic.research.knowledge.projections import projections

        if identity not in self.editions:
            self.editions[identity] = list(
                projections(self.session, self.research_id, edition_id=identity)
            )
        for edge in self.editions[identity]:
            if edge.source.kind not in {"knowledge", "code"}:
                continue
            # A whole revised table may omit rows present in its parent.
            rows = list(focus.rows if focus.rows is not None else range(edge.rows))
            if not rows:
                # A verified projection still supplies the population for an
                # empty group. Never turn [] into a reference to every record.
                if (
                    focus.aggregate
                    and focus.rows is not None
                    and (not column or column in edge.fields)
                ):
                    source = edge.source
                    yield source.kind, source.id, source.artifact_name or column, focus
                continue
            target = edge.product.model_copy(update={"column": column, "row_indices": rows})
            for original, copied in edge.locations(target, reverse=True):
                selected = RecordSelection(
                    frozenset(original.row_indices) if original.row_indices else None,
                    uncertain=focus.uncertain or not copied,
                    aggregate=focus.aggregate,
                )
                output = original.artifact_name or original.column
                yield original.kind, original.id, output, selected

    def sources(self, entry, *, positions=False):
        """Walk only cited output edges, retained input identities and source charts."""
        entry = _dict(entry)
        queue = []
        visited = set()
        for address in entry.get("evidence_objects") or entry.get("cited_locations") or ():
            ref = _dict(address)
            if ref["kind"] == "common_sample":
                yield dict(
                    kind="common_sample",
                    sample_ref=ref["id"],
                    sample_reading=ref.get("sample_reading"),
                )
            elif positions and ref["kind"] == "knowledge":
                focus = RecordSelection.cited(ref)
                queue.append(("knowledge", ref["id"], ref.get("column"), focus))
            elif ref["kind"] in ("code", "input"):
                if ref.get("member_focus"):
                    group = ChartMemberFocus.model_validate(ref["member_focus"])
                    if rows := group.scope_rows():
                        # A member citation names an explicit source, sometimes in
                        # another run. Other groups plotted on the same mark do not
                        # become contributors through the chart's summary row.
                        selected = RecordSelection(frozenset(rows)) if positions else None
                        if group.upload:
                            # The upload is itself the original. There is no earlier run.
                            continue
                        queue.append(("code", group.run_id, group.artifact_name, selected))
                        continue
                output = ref.get("artifact_name") or (
                    "stdout" if ref.get("pointer") == "/stdout" else None
                )
                focus = RecordSelection.cited(ref) if positions else None
                queue.append((ref["kind"], ref["id"], output, focus))
        for kind, identity, output, focus in queue:
            if not identity or (kind, identity, output, focus) in visited:
                continue
            visited.add((kind, identity, output, focus))
            if kind == "knowledge":
                queue.extend(self._table_sources(identity, output, focus))
                continue
            run = self.code(identity)
            if kind == "input":
                files = (
                    (m, {}) for m in run.get("resolved_files", []) if m["name"] == output
                )
            else:
                files = code_basis.bound_inputs(run, output)
                for artifact in run.get("artifacts", []):
                    if output and artifact["name"] != output:
                        continue
                    if source := artifact.get("origin"):
                        if focus:
                            queue.extend(
                                ("code", *origin) for origin in focus.chart_sources(
                                    self.links, identity, artifact["name"], source
                                )
                            )
                        else:
                            queue.append((
                                "code", source.get("run_id") or identity,
                                source["artifact_name"], None,
                            ))
            for item, use in files:
                picked = None
                if focus:
                    picked = focus.on_input(self.links, identity, item, use)
                    # A declared empty group has no old contributors, but a change
                    # of pairing may put its first member into the population.
                    if picked.rows == frozenset() and not picked.aggregate:
                        continue
                if item["kind"] in ("artifact", "chart_members"):
                    queue.append(
                        (
                            "code", item["run_id"],
                            item.get("artifact_name") or item.get("view"), picked,
                        )
                    )
                    continue
                if (
                    picked and item["kind"] == "knowledge" and item.get("edition_id")
                    and not item.get("borrowed") and not item.get("edition_input")
                ):
                    queue.append(("knowledge", item["edition_id"], None, picked))
                    continue
                binding = {**item, "input_run": identity, "pairing_side": use.get("pairing_side")}
                if picked:
                    binding["selection"] = picked
                if item["kind"] == "prediction_frame":
                    binding["assessment"] = run.get("assessment")
                yield binding


def resolve_material_dependencies(session, research, entry):
    """Return explicit and inferred exact references, without reading result tables."""
    return _resolve_material_dependencies(FrozenReads(session, research), _dict(entry))


def _resolve_material_dependencies(reads, entry, *, live_override=False):
    result = _validate_dependencies(entry.get("material_dependencies", []), reads.adoption)
    # The original execution remains inspectable. Only explicit dependencies may
    # add live conditions to an otherwise historical statement.
    if entry.get("scope_basis") == "frozen" and not live_override:
        return result
    seen = {(d["adoption"]["id"], d["adoption"]["digest"]) for d in result}
    inferred = {}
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

    for item in reads.sources(entry):
        if sample := item.get("sample_ref"):
            columns = None
            if item.get("population") == "eligible":
                # An eligible frame does not require values in all joint columns.
                columns = {item["target_column"], *(item.get("predictor_columns") or [])}
            for reference in reads.sample(sample,columns):
                add(reference, "判断依赖当前采用的共同样本条件。"
                    if live_override or entry.get("scope_basis") == "current"
                    else "样本采用条件已变。原读数仍可核对，尚需确认判断是否适用于当前范围。")
        elif item.get("kind") in {"materials","context","sample","observations"}:
            for material in item.get("materials") or ():
                if material.get("adoption"):
                    add(
                        material["adoption"],
                        "判断依据的是代码分析实际采用的材料。",
                        material.get("aspects")
                        or (
                            ["measurement", "interpretations"]
                            if item["kind"] == "observations"
                            else None
                        ),
                    )
    return list(inferred.values()) if live_override else [*result, *inferred.values()]


def enrich_dependencies(session, research, entries, *, live_uses=(), reads=None):
    """Enrich readings in place and return conditions inferred only for a live use.

    A frozen count keeps its declared dependencies. Applying it to today's sample
    elsewhere must never change the content matched against its original receipt.
    """
    from grammosaic.research.memory_contracts import MaterialDependency

    reads = reads or FrozenReads(session, research)
    reads.preload_completed_code(entries)
    live_only = {}
    for entry in entries:
        value = _dict(entry)
        if value.get("record_type") == "finding":
            override = value.get("id") in live_uses and value.get("scope_basis") == "frozen"
            try:
                dependencies = _resolve_material_dependencies(reads, value, live_override=override)
            except (KeyError, ValueError):
                # Invalid saved bindings remain inspectable. Never substitute
                # today's adoption or make one broken finding block all memory.
                reasons = list(
                    dict.fromkeys(
                        [
                            *value.get("review_reasons", []),
                            "原判断采用的材料记录无法读取，需要核实其依据。",
                        ]
                    )
                )
                status = "superseded" if value.get("status") == "superseded" else "needs_review"
                if isinstance(entry, dict):
                    entry.update(status=status, review_reasons=reasons)
                else:
                    entry.status, entry.review_reasons = status, reasons
                continue
            if override:
                live_only[value["id"]] = [
                    MaterialDependency.model_validate(d) for d in dependencies
                ]
            elif isinstance(entry, dict):
                entry["material_dependencies"] = dependencies
            else:
                entry.material_dependencies = [
                    MaterialDependency.model_validate(d) for d in dependencies
                ]
    return live_only
