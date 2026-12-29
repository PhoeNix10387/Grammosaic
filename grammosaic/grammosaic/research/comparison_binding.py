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
