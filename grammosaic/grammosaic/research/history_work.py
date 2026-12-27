"""Saved operations and exact readings for the history and discussion indexes."""

from collections import defaultdict, deque
from urllib.parse import quote

from pydantic import Field
from sqlalchemy import func, select, true

from grammosaic.app import storage as s
from grammosaic.platform.contracts import Model
from grammosaic.research.activities import HistorySource
from grammosaic.research.objects import RecordTarget
from grammosaic.research.path import PathTarget


class HistoryUse(Model):
    """A present-day use, distinct from what happened at the time of a save."""

    question_id: str
    purpose: str
    role: str | None = None
    analysis_id: str | None = None
    reading: PathTarget | None = Field(default=None, exclude_if=lambda v: v is None)
    title: str | None = Field(default=None, exclude_if=lambda v: v is None)


class HistoryOriginal(Model):
    target: PathTarget
    title: str


class HistoryReadingSource(HistorySource):
    excerpt: str | None = None
    target: PathTarget | None = Field(default=None, exclude_if=lambda v: v is None)
    work_label: str | None = Field(default=None, exclude_if=lambda v: v is None)
    current_uses: list[HistoryUse] = Field(default_factory=list, exclude_if=lambda v: not v)
    base_materials: list[HistoryOriginal] = Field(default_factory=list, exclude_if=lambda v: not v)


class TurnLink(HistoryOriginal):
    """A particular original as cited in this revision, including removed links."""

    purpose: str
    role: str | None = None
    analysis_id: str | None = None
    removed: bool = Field(default_factory=bool, exclude_if=lambda v: not v)
    current_uses: list[HistoryUse] = Field(default_factory=list, exclude_if=lambda v: not v)

    def use_key(self):
        return self.target.location_key(), self.analysis_id, self.role, self.purpose


_SAVES = {
    "materials_added": "保存材料",
    "working_materials_saved": "保存材料",
    "transform_materials": "保存衍生测量",
    "save_code_measurement": "保存代码测量",
    "select_material_reduction_components": "保存降维分量",
    "material_categories_saved": "保存纳入类别",
    "material_scope_saved": "保存材料范围",
    "interpretation_updated": "修订材料解释",
}


def _operations(session, research_id):
    # A single operation can have several activity memberships. Only the original
    # registration has a payload; a later grouping cannot change the time or owner.
    row = s.ActivitySourceRow
    seen = set()
    for saved in session.scalars(
        select(row)
        .where(
            row.research_id == research_id,
            row.kind == "operation",
            row.payload["outcome"].as_string() == "succeeded",
            row.payload["operation"].as_string().in_([*_SAVES, "execute_code"]),
        )
        .order_by(row.created_at, row.id)
    ):
        if saved.source_id not in seen:
            seen.add(saved.source_id)
            yield saved


def _adoptions(entries):
    # Material versions also carry independent change records. Use the actual
    # before/after pair to retain these details in their operation, including
    # when a researcher later goes back to a previous interpretation.
    changes = defaultdict(deque)
    for entry in entries:
        op = entry.operation
        if not op or op.get("name") != "material_adoption_changed":
            continue
        before, after = op["before"]["adoption"], op["after"]["adoption"]
        changes[after["id"], before["digest"], after["digest"]].append(entry.id)
    return changes


def _material_source(study, original, saved, output):
    identity = original.ref.id
    adoption = output.get("adoption") or {}
    version = adoption.get("digest")
    if not version or adoption.get("id") != identity:
        return None
    origin = saved.payload.get("origin") or {}
    details = {
        "operation_ref": saved.source_id,
        **{
            key: origin[key]
            for key in ("message_event_id", "generation", "actor")
            if origin.get(key)
        },
    }
    if measurement := (output.get("measurement") or {}).get("id"):
        details["measurement_id"] = measurement
    return HistoryReadingSource(
        ref=original.ref,
        title=output.get("name") or original.title,
        work_label=_SAVES[saved.payload["operation"]],
        created_at=saved.created_at,
        task_id=saved.task_id,
        activity_ids=original.activity_ids,
        primary_activity_id=original.primary_activity_id,
        read=f"/api/researches/{study}/materials/{quote(identity, safe='')}/interpretation"
        f"?adoption_digest={version}",
        target=PathTarget(kind="material", id=identity, version=version),
        details=details,
    )


def _base_materials(operation):
    """The transformation's original versions, without inferring its working filters."""
    for item in operation.get("inputs") or ():
        ref = item.get("adoption")
        if ref and ref["id"] == item.get("id"):
            yield HistoryOriginal(
                title=item["name"],
                target=PathTarget(kind="material", id=ref["id"], version=ref["digest"]),
            )


def saved_sources(session, record, sources, entries=()):
    """Return one projection per saved output and the work owning each rationale."""
    originals = {(item.ref.kind, item.ref.id): item for item in sources}
    changes = _adoptions(entries)
    saved_items, note_groups = [], {}
    consumed = set()
    for saved in _operations(session, record.id):
        op = saved.payload
        name = op["operation"]
        reason = f"operation:{record.id}:{saved.source_id}"
        outputs = op.get("outputs") or []
        if name == "execute_code":
            # A run is already a source, even if it produced ten artifacts.
            if outputs:
                note_groups[reason] = f"code:{outputs[0]['id']}"
            continue
        if name == "interpretation_updated":
            # The immutable adoption is part of the operation identity, even
            # when the optional prose rationale wasn't saved.
            material_id, _, digest = op["operation_id"].rpartition(":")
            if {"kind": "material", "id": material_id} not in op["targets"]:
                continue
            outputs = [{"id": material_id, "adoption": {"id": material_id, "digest": digest}}]
        before = {
            item.get("id"): item["adoption"]["digest"]
            for item in op.get("inputs") or ()
            if item.get("adoption")
        }
        group = f"operation:{saved.source_id}"
        for output in outputs:
            identity = output.get("id")
            if original := originals.get(("material", identity)):
                item = _material_source(record.id, original, saved, output)
                if not item:
                    continue
                version = item.target.version
                if name in {"material_categories_saved", "material_scope_saved"}:
                    if before.get(identity) == version:
                        continue
                    candidates = changes[identity, before.get(identity), version]
                elif name == "interpretation_updated":
                    candidates = next(
                        (
                            ids
                            for (mid, _, after), ids in changes.items()
                            if mid == identity and after == version and ids
                        ),
                        (),
                    )
                else:
                    candidates = ()
                if candidates:
                    note_groups[candidates.popleft()] = group
                consumed.add(("transform", item.details.get("measurement_id")))
            elif original := originals.get(("reduction", identity)):
                item = HistoryReadingSource(
                    **{
                        **original.model_dump(),
                        "created_at": saved.created_at,
                        "task_id": saved.task_id,
                        "title": output.get("name") or original.title,
                        "details": {"operation_ref": saved.source_id, **(op.get("origin") or {})},
                    },
                    work_label="完成降维",
                )
            else:
                continue
            if name == "transform_materials":
                item.base_materials = list(_base_materials(op))
            note_groups[reason] = group
            consumed.add((item.ref.kind, identity))
            saved_items.append(item)
    files = {value["id"]: value for value in record.payload.get("files", [])}
    for key, source in originals.items():
        if key in consumed:
            continue
        if source.ref.kind == "file" and (file := files.get(source.ref.id)):
            target = RecordTarget(kind="upload", id=file["id"], version=file["sha256"])
            saved_items.append(
                HistoryReadingSource(
                    **{
                        **source.model_dump(),
                        "title": file["filename"],
                        "created_at": file["created_at"],
                        "details": (
                            {"operation_ref": "archive:" + file["archive"]["id"]}
                            if file.get("archive")
                            else {}
                        ),
                    },
                    work_label="保存原件",
                    target=PathTarget(kind="evidence", id=target.id, location=target),
                )
            )
        else:
            saved_items.append(source)
    return saved_items, note_groups


def _target(location):
    if location.kind in {"code", "common_sample", "analysis"}:
        return PathTarget(**location.model_dump(exclude_none=True))
    return PathTarget(kind="evidence", id=location.id, location=location)


def _title(target, titles):
    return (
        target.artifact_name
        or titles.get((target.kind, target.id))
        or {
            "common_sample": "共同样本",
            "measurement": "测量定义",
            "passage": "文献原文",
            "input": "运行时输入",
            "observation": "原始观察",
            "upload": "上传原件",
            "knowledge": "资料原件",
        }.get(target.kind, "原件")
    )


def revision_links(content, titles):
    """Use only addresses explicitly present in this edition."""
    if content.kind == "question":
        for use in content.uses:
            target = (
                use.table.target()
                if use.table
                else RecordTarget(kind="analysis", id=use.analysis_id)
            )
            yield TurnLink(
                target=_target(target),
                title=_title(target, titles),
                analysis_id=use.analysis_id,
                role=use.role,
                purpose=use.purpose,
            )
        for material in content.material_uses or ():
            identity = material.adoption.id
            yield TurnLink(
                target=PathTarget(kind="material", id=identity, version=material.adoption.digest),
                title=titles.get(("material", identity), "材料"),
                role=material.role,
                purpose=material.purpose,
            )
        for use in content.evidence_uses or ():
            yield TurnLink(
                target=_target(use.target),
                title=use.title or _title(use.target, titles),
                role=use.role,
                purpose=use.purpose,
            )
    elif content.kind == "comparison":
        for case in content.cases:
            for original in case.sources:
                yield TurnLink(
                    target=_target(original),
                    title=_title(original, titles),
                    purpose=case.label,
                )
    else:
        for reading in content.readings:
            measurement = RecordTarget(
                kind="measurement", id=reading.measurement.id, version=reading.measurement.digest
            )
            yield TurnLink(
                target=_target(measurement), title=measurement.id, purpose=reading.rationale
            )


def _identity(target):
    # An adoption, a table cell and a mark's denominator are part of the address.
    return target.location_key()


def _containers(target):
    """Index the collection separately from its exact cited part."""
    if target.kind == "code":
        yield "code", target.id, None
    elif target.kind == "analysis":
        yield "analysis", target.id, None
    elif target.kind == "common_sample" and target.sample_reading:
        if design := target.sample_reading.design:
            yield "design", design.design_ref, None
    elif target.kind == "evidence" and target.location.kind == "upload":
        yield "file", target.id, target.location.version


class QuestionUses:
    """Current uses for display and earlier uses for filtering the question's history."""

    def __init__(self):
        self.originals = defaultdict(set)
        self.current = defaultdict(list)
        self.observations = defaultdict(list)

    def _add(self, key, use, latest):
        self.originals[key].add(use.question_id)
        if latest and use not in self.current[key]:
            self.current[key].append(use)

    def index(self, question, links, *, latest):
        if not question:
            return
        for link in links:
            use = HistoryUse(
                question_id=question,
                role=link.role,
                purpose=link.purpose,
                analysis_id=link.analysis_id,
            )
            self._add(_identity(link.target), use, latest)
            reading = use.model_copy(update={"reading": link.target, "title": link.title})
            for key in _containers(link.target):
                self._add(key, reading, latest)
            location = link.target.location
            if location and location.source_record:
                sample = location.id.partition("/")[0]
                key = sample, location.source_record.column_id
                self.observations[key].append((reading, latest))

    def bind_materials(self, session, research_id):
        """Only the frozen column can identify the material containing a cited row."""
        if not self.observations:
            return
        sample = s.CommonSampleRow
        col = func.json_each(sample.basis, "$.columns").table_valued("key", "value")
        rows = session.execute(
            select(
                sample.ref,
                col.c.key,
                func.json_extract(col.c.value, "$.adoption.id"),
                func.json_extract(col.c.value, "$.adoption.digest"),
            )
            .select_from(sample)
            .join(col, true())
            .where(
                sample.research_id == research_id,
                sample.ref.in_({ref for ref, _ in self.observations}),
                func.json_extract(col.c.value, "$.working_copy_changes").is_(None),
            )
        )
        for ref, column, identity, version in rows:
            if not identity or not version:
                continue
            material = PathTarget(kind="material", id=identity, version=version)
            for reading, latest in self.observations.get((ref, column), ()):
                self._add(_identity(material), reading, latest)

    def apply(self, turn):
        related = set(turn.question_ids)
        for source in turn.sources:
            keys = []
            # A use of the entire analysis is separate from a use of one run.
            # Never copy a citation of another run across the analysis.
            if analysis := source.details.get("analysis_id"):
                keys.append(("analysis", analysis, None))
            if source.ref.kind == "code":
                keys.append(("code", source.ref.id, None))
            elif source.ref.kind == "file" and source.target:
                keys.append(("file", source.ref.id, source.target.location.version))
            elif source.target:
                keys.append(_identity(source.target))
            source.current_uses = [use for key in keys for use in self.current.get(key, ())]
            for key in keys:
                related.update(self.originals.get(key, ()))
        for note in turn.notes:
            related.update(scope.question_id for scope in note.scopes)
            for link in note.links:
                key = _identity(link.target)
                if note.kind == "sample_design":
                    key = ("design", link.target.design_ref, None)
                    related.update(self.originals.get(key, ()))
                link.current_uses = self.current.get(key, [])
        return related
