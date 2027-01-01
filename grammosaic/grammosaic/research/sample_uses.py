"""On-demand links from frozen samples, materials and originals to their uses in one study."""

from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Literal

from pydantic import Field
from sqlalchemy import func, select, true

from grammosaic.data.measurements.models import ContentReference
from grammosaic.platform.contracts import Model
from grammosaic.research import code_basis, inquiry
from grammosaic.research.comparison_target import Weighting
from grammosaic.research.estimate_contract import Allocation
from grammosaic.research.evidence_parts import SampleReading
from grammosaic.research.memory_contracts import record_reading
from grammosaic.research.objects import RecordTarget
from grammosaic.research.records import read_record_relations
from grammosaic.storage import workspace as storage


class SampleQuestionUse(Model):
    question_id: str
    text: str
    purpose: str
    role: str | None = None
    table: inquiry.AnalysisReading | None = None


class SampleAnalysis(Model):
    analysis_id: str
    title: str
    attached_refs: list[str]
    questions: list[SampleQuestionUse]


class SampleOutput(Model):
    """One published output for which this input was explicitly specified."""

    name: str
    source_rows_column: str | None = None
    pairing_side: Literal["baseline", "scenario", "both"] | None = None
    selected_rows: int | None = None


class SampleMount(Model, frozen=True):
    """Original named input, not a claim that a later script reused its weights."""

    run_id: str
    name: str


class SampleInput(Model):
    sample_ref: str
    kind: str
    name: str
    weighting: Allocation | None = None
    sample_reading: SampleReading | None = None
    scenario_ref: str | None = None
    population: Literal["joint", "eligible"] | None = None
    source: inquiry.AnalysisFile | None = None
    origins: list[SampleMount] = Field(default_factory=list, exclude_if=lambda v: not v)
    selected_rows: int | None = None
    pointer: str | None = None
    outputs: list[SampleOutput] = Field(default_factory=list)


class MaterialRunInput(Model):
    """One exact material version in a mount, possibly through a named intermediate."""

    name: str
    adoption: ContentReference
    title: str
    source: inquiry.AnalysisFile | None = None
    outputs: list[SampleOutput] = Field(default_factory=list)


class OriginalRunInput(Model):
    """One uploaded original or study coding edition reachable from this mount."""

    name: str
    title: str
    target: RecordTarget
    source: inquiry.AnalysisFile | None = None
    outputs: list[SampleOutput] = Field(default_factory=list)


class SampleRun(Model):
    run_id: str
    title: str
    analysis_id: str | None
    status: code_basis.RunStatus
    sample_selection: str | None = None
    weighting: str | None = None
    inputs: list[SampleInput]
    materials: list[MaterialRunInput] = Field(default_factory=list)
    originals: list[OriginalRunInput] = Field(default_factory=list)


class SampleCitation(Model):
    record_id: str
    title: str
    status: str
    sample_ref: str
    role: Literal["target", "evidence"]
    target_reading: SampleReading | None = None


class SampleReuse(Model):
    sample_ref: str
    from_ref: str
    scenario_ref: str | None = None


class SampleDesignUse(Model):
    design_ref: str
    joint_ref: str
    use: str
    sample_ref: str
    weighting: Weighting
    question_id: str | None = None
    question_version: int | None = None


class SampleLinks(Model):
    analyses: list[SampleAnalysis] = Field(default_factory=list)
    runs: list[SampleRun] = Field(default_factory=list)
    citations: list[SampleCitation] = Field(default_factory=list)
    reuse: list[SampleReuse] = Field(default_factory=list)
    designs: list[SampleDesignUse] = Field(default_factory=list)


def _designs(session, study, refs):
    design = storage.SampleDesignRow
    uses = func.json_each(design.description, "$.receipt.uses").table_valued("key", "value")

    def field(path):
        return func.json_extract(uses.c.value, "$." + path)

    query = (
        select(
            design.ref.label("design_ref"),
            design.joint_ref,
            field("label").label("use"),
            field("sample_ref").label("sample_ref"),
            field("weighting").label("weighting"),
            field("target.question_id").label("question_id"),
            field("target.question_version").label("question_version"),
        )
        .select_from(design)
        .join(uses, true())
        .where(design.research_id == study)
        .order_by(design.ref, uses.c.key)
    )
    for row in session.execute(query).mappings():
        if row["joint_ref"] in refs and row["sample_ref"] in refs:
            yield SampleDesignUse(**row)


def _runs(session, study):
    """Only relation fields. Never materialize scripts, input values or result files."""
    run = storage.CodeRunRow
    choices = run.payload["science_choices"]
    query = (
        select(
            run.id,
            run.payload["title"].as_string().label("title"),
            run.payload["status"].as_string().label("status"),
            run.payload["assessment"]["unit"].as_string().label("assessment"),
            func.json_array_length(run.payload, "$.case_results").label("case_results"),
            choices["sample_selection"].as_string().label("sample_selection"),
            choices["weighting"].as_string().label("weighting"),
            choices["calculation_inputs"].label("calculation_inputs"),
            code_basis.array_fields(run, "artifacts", {"name": "name"}),
            code_basis.array_fields(run, "input_manifest", {"name": "name"}),
            code_basis.array_fields(run, "source_refs", {"name": "name", "locations": "locations"}),
            code_basis.array_fields(
                run,
                "resolved_files",
                {
                    "kind": "kind",
                    "name": "name",
                    "rows": "rows",
                    "sha256": "sha256",
                    "upload_id": "provenance.upload.id",
                    "upload_sha256": "provenance.upload.sha256",
                    "edition_id": "provenance.edition_id",
                    "edition_input": "provenance.input_name",
                    "borrowed": "provenance.borrowed",
                    "run_id": "provenance.run_id",
                    "artifact_name": "provenance.artifact.name",
                    "pointer": "provenance.selection.pointer",
                    "sample_ref": "provenance.sample_ref",
                    "scenario_ref": "provenance.scenario_ref",
                    "sample_reading": "provenance.sample_reading",
                    "weighting": "provenance.weighting",
                    "population": "provenance.population",
                    "materials": "provenance.materials",
                },
            ),
        )
        .where(run.research_id == study)
        .order_by(run.payload["created_at"].as_string(), run.id)
    )
    for row in session.execute(query).mappings():
        yield {**row, "science_choices": {"calculation_inputs": row["calculation_inputs"]}}


def _value_inputs(run, refs):
    """A value reference must address a real named input and a saved local sample."""
    names = {item["name"] for item in run["input_manifest"]}
    for ref in run["source_refs"]:
        name = ref["name"]
        if not isinstance(name, str) or name not in names or not isinstance(ref["locations"], list):
            continue
        for raw in ref["locations"]:
            try:
                target = RecordTarget.model_validate(raw)
            except ValueError:
                continue
            if target.kind == "common_sample" and target.id in refs:
                yield SampleInput(
                    name=name,
                    kind="value",
                    sample_ref=target.id,
                    sample_reading=target.sample_reading,
                    pointer=target.pointer,
                    weighting=target.sample_reading.weighting if target.sample_reading else None,
                )


@dataclass(frozen=True)
class _Original:
    kind: Literal["upload", "knowledge"]
    id: str
    sha256: str

    def target(self):
        # An edition id already identifies the revision. Upload addresses include the digest.
        return RecordTarget(
            kind=self.kind, id=self.id, version=self.sha256 if self.kind == "upload" else None
        )


def _original_titles(session, record, edition_ids):
    """Match both identity and mounted bytes against this study's own originals."""
    titles = {
        _Original("upload", item["id"], item["sha256"]): item["filename"]
        for item in record.payload.get("files", [])
    }
    if not edition_ids:
        return titles
    edition = storage.StudyKnowledgeRow
    digest = edition.payload["table"]["sha256"].as_string()
    query = select(edition.id, digest, edition.title).where(
        edition.research_id == record.id,
        edition.id.in_(edition_ids),
        edition.kind == "coding",
        digest.is_not(None),
    )
    for identity, sha256, title in session.execute(query):
        titles[_Original("knowledge", identity, sha256)] = title
    return titles


def _run_links(session, record, refs, owners):
    """Keep each original mount. Follow an intermediate file only by its declared output."""
    runs = {}
    inputs = {}
    consumers = defaultdict(list)
    outputs = defaultdict(list)
    pending = deque()
    available = defaultdict(list)
    by_sample = {}
    materials = defaultdict(list)
    originals = defaultdict(list)
    edition_ids = set()
    titles = {}
    for run in _runs(session, record.id):
        identity = run["id"]
        runs[identity] = run
        for value in _value_inputs(run, refs):
            available[identity].append(value)
        mounts = {item["name"]: item for item in run["resolved_files"]}
        for item, use in code_basis.bound_inputs(run):
            # Sibling CSV links use outputs/<name> rather than an external mount.
            mounts.setdefault(item["name"], item)
            outputs[identity, item["name"]].append(
                SampleOutput(
                    name=use["output"],
                    source_rows_column=use.get("source_rows_column"),
                    pairing_side=use.get("pairing_side"),
                    selected_rows=len(use["row_indices"]) if use.get("row_indices") else None,
                )
            )
        for name, item in mounts.items():
            key = identity, name
            if item.get("sample_ref") in refs:
                # The same sample can enter one output through several weight rules,
                # cells or scenarios. Keep following each mount, even after a merge.
                pending.append((key, SampleMount(run_id=identity, name=name)))
            elif item["kind"] in {"sample", "context", "materials"}:
                for material in item.get("materials") or ():
                    if adoption := material.get("adoption"):
                        version = adoption["id"], adoption["digest"]
                        titles[version] = material["name"]
                        pending.append((key, version))
            elif item["kind"] == "artifact":
                consumers[item["run_id"], item["artifact_name"]].append(key)
            elif item["kind"] == "upload":
                if item["upload_sha256"] != item["sha256"]:
                    continue
                pending.append((key, _Original("upload", item["upload_id"], item["sha256"])))
            elif item["kind"] == "knowledge":
                if item["borrowed"] or item["edition_input"] or not item["edition_id"]:
                    continue
                edition_ids.add(item["edition_id"])
                pending.append((key, _Original("knowledge", item["edition_id"], item["sha256"])))
            else:
                continue
            inputs[key] = item

    original_titles = _original_titles(session, record, edition_ids)
    seen = set()
    while pending:
        key, ref = pending.popleft()
        if (key, ref) in seen:
            continue
        seen.add((key, ref))
        identity, name = key
        item = inputs[key]
        source = None
        if item["kind"] == "artifact":
            source = inquiry.AnalysisFile(
                run_id=item["run_id"], artifact_name=item["artifact_name"]
            )
        if isinstance(ref, _Original):
            if ref not in original_titles:
                continue
            originals[identity].append(
                OriginalRunInput(
                    name=name,
                    title=original_titles[ref],
                    target=ref.target(),
                    source=source,
                    outputs=outputs[key],
                )
            )
        elif isinstance(ref, tuple):
            material_id, digest = ref
            materials[identity].append(
                MaterialRunInput(
                    name=name,
                    adoption=ContentReference(id=material_id, digest=digest),
                    title=titles[ref],
                    source=source,
                    outputs=outputs[key],
                )
            )
        else:
            sample_ref = inputs[ref.run_id, ref.name]["sample_ref"]
            if (key, sample_ref) not in by_sample:
                link = SampleInput(
                    sample_ref=sample_ref,
                    kind=item["kind"],
                    name=name,
                    source=source,
                    weighting=item.get("weighting"),
                    sample_reading=item.get("sample_reading"),
                    scenario_ref=item.get("scenario_ref"),
                    population=item.get("population"),
                    selected_rows=item.get("rows"),
                    pointer=item.get("pointer"),
                    outputs=outputs[key],
                )
                by_sample[key, sample_ref] = link
                available[identity].append(link)
            if source:
                by_sample[key, sample_ref].origins.append(ref)
        for output in outputs[key]:
            for consumer in consumers.get((identity, output.name), ()):
                pending.append((consumer, ref))

    for identity, run in runs.items():
        if identity in available or identity in materials or identity in originals:
            yield SampleRun(
                run_id=identity,
                title=run["title"],
                status=run["status"],
                analysis_id=owners.get(identity),
                inputs=available[identity],
                materials=materials[identity],
                originals=originals[identity],
                sample_selection=run["sample_selection"],
                weighting=run["weighting"],
            )


def _has_sample_references(session, record):
    """Avoid projecting every judgment for studies with no sample addresses."""
    if any(
        target["kind"] == "common_sample"
        for requirement in record.payload.get("requirements", [])
        for version in [*requirement.get("history", []), requirement]
        for target in version.get("targets", [])
    ):
        return True
    for model, paths in (
        (storage.MemoryRow, ("$.targets", "$.cited_locations")),
        (storage.TaskRow, ("$.citation_locations",)),
    ):
        targets = func.json_tree(func.json_extract(model.payload, *paths)).table_valued(
            "key", "value"
        )
        match = (
            select(1)
            .select_from(model)
            .join(targets, true())
            .where(
                model.research_id == record.id,
                targets.c.key == "kind",
                targets.c.value == "common_sample",
            )
            .limit(1)
        )
        if session.scalar(match):
            return True
    return False


def _citations(session, record, refs):
    if not _has_sample_references(session, record):
        return
    # The shared reader applies supersession and sealed reply citations consistently.
    for entry in read_record_relations(session, record):
        for role, targets in (("target", entry.targets), ("evidence", entry.evidence_objects)):
            for target in targets:
                if target.kind == "common_sample" and target.id in refs:
                    yield SampleCitation(
                        record_id=entry.id,
                        title=entry.title or "",
                        status=record_reading(entry),
                        sample_ref=target.id,
                        role=role,
                        target_reading=target.sample_reading,
                    )


def sample_uses(session, record) -> SampleLinks:
    """Read the current display titles and question uses without inferring use from ownership."""
    sample = storage.CommonSampleRow
    refs = set()
    previous = {}
    for ref, exact, origin in session.execute(
        select(
            sample.ref,
            sample.basis["counts"]["exact_glottocode"]["count"].as_integer(),
            sample.basis["matching"]["reused_from"],
        )
        .where(sample.research_id == record.id)
        .order_by(sample.ref)
    ):
        refs.add(ref)
        if exact is not None:
            refs.add(ref + "/exact_glottocode")
        if origin:
            previous[ref] = origin
    analyses = record.payload.get("analyses", [])
    owners = {run: a["id"] for a in analyses for run in a.get("code_run_ids", [])}
    runs = list(_run_links(session, record, refs, owners))
    if not refs and not runs:
        return SampleLinks()
    active = {r.analysis_id for r in runs}
    questions = defaultdict(list)
    for item in inquiry.current_items(session, record.id):
        if item.content.kind != "question":
            continue
        for use in item.content.uses:
            questions[use.analysis_id].append(
                SampleQuestionUse(
                    question_id=item.id,
                    text=item.content.text,
                    purpose=use.purpose,
                    role=use.role,
                    table=use.table,
                )
            )
    linked = []
    for analysis in analyses:
        identity = analysis["id"]
        attached = [r for r in analysis.get("common_sample_refs", []) if r in refs]
        if attached or identity in active:
            linked.append(
                SampleAnalysis(
                    analysis_id=identity,
                    title=analysis["title"],
                    attached_refs=attached,
                    questions=questions[identity],
                )
            )

    return SampleLinks(
        analyses=linked,
        runs=runs,
        citations=list(_citations(session, record, refs)) if refs else [],
        reuse=[
            SampleReuse(
                sample_ref=ref,
                from_ref=origin["sample_ref"],
                scenario_ref=origin.get("scenario_ref"),
            )
            for ref, origin in previous.items()
            if origin["sample_ref"] in refs
        ],
        designs=list(_designs(session, record.id, refs)) if refs else [],
    )
