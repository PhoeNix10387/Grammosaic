"""Resolve a comparison against its saved question, design and frozen sample."""

from sqlalchemy import select

from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.storage.workspace import InquiryRevisionRow, SampleDesignRow


def current_question(session, study, question_id):
    if not question_id:
        return None
    revision = InquiryRevisionRow
    question = session.scalar(
        select(revision).where(
            revision.research_id == study,
            revision.subject_id == question_id,
            revision.payload["content"]["kind"].as_string() == "question",
        ).order_by(revision.version.desc()).limit(1)
    )
    if question is None:
        raise NotFoundError("请指定本研究中需要比较的问题。")
    return question


def question_version(session, study, question_id):
    question = current_question(session, study, question_id)
    return question.version if question else None


def comparison_for(session, study, binding, sample_ref=None):
    row = session.get(SampleDesignRow, (study, binding.design_ref))
    if row is None:
        raise NotFoundError("本研究中未找到这份样本形成方案。")
    design = row.description["receipt"]
    use = next((u for u in design["uses"] if u["label"] == binding.use), None)
    if use is None:
        raise InvalidInputError("Use a label from this frozen design.")
    refs = {use["sample_ref"]}
    if use["unit"] == design["joint"]["unit"]:
        refs.add(design["joint"]["sample_ref"])
    if sample_ref and sample_ref.partition("/")[0] not in refs:
        raise InvalidInputError("Use this comparison's frozen sample or its joint support.")
    return {
        **binding.model_dump(),
        **use["target"],
        "weighting": use["weighting"],
        "planned_sample_ref": use["sample_ref"],
    }


def required_categories(reading):
    """The categories a rate or a whole contrast needs, independent of observed counts."""
    if reading.cell and reading.metric in {
        "joint_proportion", "row_proportion", "column_proportion"
    }:
        yield from zip(reading.axes, reading.cell, strict=True)
    if spec := reading.estimate:
        # Reading one side, a contributor or a filtered list does not assert a difference.
        if spec.part != "compared" or spec.search or spec.parent_index is not None:
            return
        yield spec.contrast.column, spec.contrast.reference
        yield spec.contrast.column, spec.contrast.comparison
        if spec.category is not None:
            yield spec.outcome_id, spec.category


def category_check(session, study):
    """Check only named categories, sharing adopted inputs within this single projection."""
    from functools import cache

    from grammosaic.data.exploration.measurement_reading import display_codes
    from grammosaic.data.measurements.selection import selected_code
    from grammosaic.research.judgment_dependencies import FrozenReads
    from grammosaic.research.material_versions import saved_adoption
    from grammosaic.research.question_materials import adopted_versions
    from grammosaic.storage.workspace import ResearchRecord

    reads = FrozenReads(session, {"id": study})

    @cache
    def materials():
        return {m["id"]: m for m in session.get(ResearchRecord, study).payload["materials"]}

    @cache
    def bindings(question_id):
        question = current_question(session, study, question_id)
        return adopted_versions(question.payload["content"].get("material_uses"))

    @cache
    def question_for(sample, design_ref, label):
        from grammosaic.research.comparison_target import DesignUse

        binding = DesignUse(design_ref=design_ref, use=label)
        return comparison_for(session, study, binding, sample).get("question_id")

    @cache
    def selection(question_id, column):
        material = materials()[column]
        if question_id and (reference := bindings(question_id).get(column)):
            material = {**material, "adoption": reference}
        adopted = saved_adoption(reads.store, study, material)
        if not adopted:
            raise InvalidInputError("无法核对材料采用版本。")
        if adopted.included_codes is None:
            return {}, None
        definition = reads.store.definition(adopted.measurement)
        codes = display_codes((item.code for item in definition.value_domain.categories), column)
        return codes, adopted.included_codes

    def excluded(target):
        reading = target.sample_reading
        required = list(required_categories(reading))
        question_id = None
        if required and reading.design:
            question_id = question_for(target.id, reading.design.design_ref, reading.design.use)
        missing = []
        for column, label in required:
            # A public coverage table never followed this study's adoptions.
            if not reads.columns(target.id)[column].get("adoption"):
                continue
            codes, allowed = selection(question_id, column)
            if allowed is not None and not selected_code(codes[label], allowed):
                missing.append((column, label))
        return missing

    return excluded


def read_comparison(service, owner, study, binding, sample_ref):
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        return comparison_for(session, study, binding, sample_ref)


def resolve_selection(service, owner, study, selection):
    """An explicit alternative is allowed. Keep the planned convention alongside it."""
    if selection.design is None:
        if selection.weighting is None:
            selection = selection.model_copy(update={"weighting": "members"})
        return selection, None
    target = read_comparison(service, owner, study, selection.design, selection.sample_ref)
    if selection.weighting is None:
        selection = selection.model_copy(update={"weighting": target["weighting"]})
    return selection, target
