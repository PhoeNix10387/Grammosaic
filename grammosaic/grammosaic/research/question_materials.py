"""A question can rely on a particular reading even as the working material changes."""

from functools import cache
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from grammosaic.data.measurements.models import ContentReference
from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.materials import require_available, saved_materials
from grammosaic.research.measurement_interpretations import read_version, store_for
from grammosaic.research.objects import Material

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class QuestionMaterial(Model):
    adoption: ContentReference = Field(
        description="Exact adoption from a registered material. Its id is the material ID."
    )
    purpose: Text
    role: Literal["adopted", "alternative", "candidate"] = "adopted"
    reason: Text | None = Field(default=None, exclude_if=lambda value: value is None)


def check_links(session, record, uses, previous):
    changed = [use for use in uses if use not in previous]
    if not changed:
        return
    store = store_for(session)
    materials = {item["id"]: item for item in record.payload["materials"]}
    for use in changed:
        original = materials.get(use.adoption.id)
        if not original or original.get("reference_only"):
            raise InvalidInputError("请选择本研究中已经保存的材料。")
        require_available(record.payload, [original])
        read_version(store, record.id, original, use.adoption)


def _adopted(links):
    uses = (QuestionMaterial.model_validate(entry) for entry in links or ())
    return {use.adoption.id: use.adoption for use in uses if use.role == "adopted"}


def question_inputs(session, record, question, selected):
    """Only explicit adoptions bind a computation. Never add columns via a question."""
    if not question:
        return None, {}
    adopted = _adopted(question.payload["content"].get("material_uses"))
    versions = {key: adopted[key] for key in selected if key in adopted}
    if not versions:
        return None, {}
    store = store_for(session)
    inputs = [
        read_version(store, record.id, item, versions[item["id"]])
        if item["id"] in versions
        else Material.model_validate(item)
        for item in saved_materials(record.payload, selected)
    ]
    return inputs, {key: ref.model_dump() for key, ref in versions.items()}


def check_materials(session, study, versions, uses, records, dependencies):
    """Follow the working material only where a question has not selected a version."""
    from .adoption_changes import scientific_aspects
    from .judgment_state import ReviewCause
    from .objects import RecordTarget

    @cache
    def history(qid):
        return [
            (item.version, _adopted(item.content.material_uses))
            for item in versions[qid].values()
            if item.content.kind == "question"
        ]

    @cache
    def meaning(identity, digest):
        store = store_for(session)
        ref = ContentReference(id=identity, digest=digest)
        return scientific_aspects(store, store.adoption_content(study, ref))

    def differs(left, right, aspects):
        if left == right:
            return False
        a, b = meaning(left.id, left.digest), meaning(right.id, right.digest)
        return any(a[key] != b[key] for key in aspects)

    def local_change(qid, dependency, selected):
        material = dependency.adoption.id
        revisions = history(qid)
        version = revisions[-1][0]
        try:
            if not differs(dependency.adoption, selected, dependency.aspects):
                return None
            # Anchor a review to the start of this scientific choice. Renaming a
            # question must not reopen it, but returning after a reversal must.
            for number, links in reversed(revisions[:-1]):
                prior = links.get(material)
                if not prior or differs(prior, selected, dependency.aspects):
                    break
                version = number
            kind = "material"
            reason = "本问题采用的材料条件与原判断的依据不同，请核对适用范围。"
        except (KeyError, ValueError):
            kind = "uncertain"
            reason = "无法核对本问题采用的材料版本与原判断的依据。"
        return ReviewCause(
            id=f"{qid}@{version}/{material}",
            kind=kind,
            source=RecordTarget(kind="inquiry", id=qid, version=str(version)),
            reason=reason,
        )

    for key, use in uses.items():
        qid, identity = key
        pos = use.position
        if pos.status == "history" or pos.scope_basis == "frozen":
            continue
        revisions = history(qid)
        selected = revisions[-1][1] if revisions else {}
        for impact in records[identity].pending_impacts:
            if (
                impact.kind != "material_adoption"
                or impact.material_id in selected
                or (qid, impact.dependency_record_id) in uses
            ):
                continue
            use.require(
                ReviewCause(
                    id=impact.trigger_record_id,
                    kind="material",
                    reason="共同样本的取值范围已变，需确认这条判断是否仍适用。"
                    if pos.scope_basis == "unspecified"
                    else "原判断据以计算的材料范围与当前采用的范围不同。",
                )
            )
        if not selected:
            continue
        # A parent explicitly applied here has its own disposition. Support
        # propagation will follow that decision, including a completed review.
        indirect = [
            parent for parent in dependencies[key]
            if (qid, parent) not in uses and records[parent].scope_basis != "frozen"
        ]
        for source in (identity, *indirect):
            for dependency in records[source].material_dependencies:
                reference = selected.get(dependency.adoption.id)
                if reference and (cause := local_change(qid, dependency, reference)):
                    use.require(cause)
