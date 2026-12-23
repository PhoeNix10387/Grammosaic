"""A comparison belongs to a question. Several comparisons may share frozen members."""

from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy import func, select

from grammosaic.app.storage import InquiryRevisionRow, SampleDesignRow
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model

Weighting = Literal["members", "equal_language"]
CountingUnit = Literal["language", "society", "pair"]


class GroupContrast(Model):
    column: str = Field(min_length=1)
    reference: str = Field(min_length=1)
    comparison: str = Field(min_length=1, description="Subtract the reference from this group.")

    @model_validator(mode="after")
    def different_sides(self):
        if self.reference == self.comparison:
            raise ValueError("Select two different groups.")
        return self


class DesignUse(Model):
    """One named comparison in an immutable sample design."""

    design_ref: str = Field(min_length=1)
    use: str = Field(min_length=1, description="Exact use label supplied by exploration.form.")


def question_version(session, study, question_id):
    if not question_id:
        return None
    revision = InquiryRevisionRow
    version = session.scalar(
        select(func.max(revision.version)).where(
            revision.research_id == study,
            revision.subject_id == question_id,
            revision.payload["content"]["kind"].as_string() == "question",
        )
    )
    if version is None:
        raise NotFoundError("请指定本研究中需要比较的问题。")
    return version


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
