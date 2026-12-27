"""A comparison belongs to a question. Several comparisons may share frozen members."""

from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy import select

from grammosaic.app.storage import InquiryRevisionRow, SampleDesignRow
from grammosaic.data.exploration.measurement_reading import display_codes
from grammosaic.data.measurements.selection import selected_code
from grammosaic.data.measurements.semantics import compile_value_interpretation
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model

Weighting = Literal["members", "equal_language"]
CountingUnit = Literal["language", "society", "pair"]


class GroupContrast(Model):
    column: str = Field(min_length=1)
    reference: str = Field(min_length=1, pattern=r"\S")
    comparison: str = Field(
        min_length=1, pattern=r"\S", description="Subtract the reference from this group."
    )

    @model_validator(mode="after")
    def different_sides(self):
        if self.reference == self.comparison:
            raise ValueError("Select two different groups.")
        return self


def comparison_domain(variable):
    """Retain source labels separately from codes usable for an event or group.

    A category may be absent from every observed row and still define a genuine
    zero event. The reading and the selection determine eligibility, not counts.
    """
    definition = variable.measurement
    if (
        variable.distribution_kind == "continuous"
        or not definition
        or not definition.value_domain.categories
    ):
        return {}
    readings = variable.adopted_interpretations or (
        [variable.interpretation] if variable.interpretation else []
    )
    interpret = compile_value_interpretation(definition, readings)
    codes = display_codes((c.code for c in definition.value_domain.categories), variable.column_id)
    unavailable = {}
    for label, code in codes.items():
        reading = interpret(value=code, code=code, physical_state="present")
        if reading.semantic != "substantive":
            unavailable[label] = reading.semantic
        elif not selected_code(code, variable.included_codes):
            unavailable[label] = "outside_selection"
    domain = {"unavailable_codes": unavailable} if unavailable else {}
    if "" in codes:
        domain["empty_string_is_category"] = "" not in unavailable
    return domain


def comparison_levels(column, info, members, *, exact):
    """Keep source labels visible, including legitimate zero events and excluded codes."""
    if info is None or info["kind"] == "continuous":
        raise InvalidInputError("Select a categorical column from the sample overview.")
    # The comparison reads the parent frame before restricting to exact pairs.
    # Keep those method limits separate from the interpretation of an individual code.
    parent = display_codes((row["values"][column] for row in members), column)
    empty_event = info.get("empty_string_is_category") is True and "" in info["categories"]
    roles = {}
    if "" in parent:
        roles["group"] = "observed_empty_code"
        if not empty_event:
            roles["event"] = "observed_empty_code"
    if any(code and not code.strip() for code in parent):
        roles = {"event": "observed_whitespace_code", "group": "observed_whitespace_code"}

    observed = parent
    if exact:
        observed = display_codes(
            (r["values"][column] for r in members if r.get("qualification") == "exact_glottocode"),
            column,
        )
    labels = {**{code: code for code in sorted(observed)}, **info["categories"]}
    reasons = dict(info.get("unavailable_codes", {}))
    for code in labels:
        if code and not code.strip():
            reasons.setdefault(code, "whitespace_code")
        elif code == "" and not empty_event:
            reasons.setdefault(code, "undeclared_empty_code")
    return {
        "levels": labels,
        **({"unavailable_codes": reasons} if reasons else {}),
        **({"unavailable_roles": roles} if roles else {}),
    }


def require_comparison_codes(column, info, requested, *, observed=()):
    if ("" in requested or "" in observed) and info.get("empty_string_is_category") is not True:
        raise InvalidInputError("Select an explicitly adopted empty event code.")
    for code in requested:
        reason = info.get("unavailable_codes", {}).get(code)
        if reason == "outside_selection":
            raise InvalidInputError(
                f"Code {code!r} is outside the selected categories of {column}. "
                "Choose a sample including this category."
            )
        if reason:
            raise InvalidInputError(
                f"Code {code!r} in {column} is treated as {reason} by the adopted reading. "
                "It cannot define an event or group. Inspect the source or use a different reading."
            )


def comparison_codes(column, info, members, requested, *, grouping=False):
    """Resolve original codes and labels on the frozen column, including zero events."""
    if grouping and info["kind"] == "continuous":
        raise InvalidInputError("Use a categorical grouping column for a contrast.")
    observed = display_codes((row["values"][column] for row in members), column)
    labels = info.get("categories") or {}
    if "" in requested or "" in observed:
        if grouping:
            raise InvalidInputError("Use nonempty group codes.")
        if "" not in labels:
            raise InvalidInputError("The frozen outcome does not establish an empty event code.")
    if any(code and not code.strip() for code in (*requested, *observed)):
        raise InvalidInputError("A whitespace-only code cannot identify an outcome or group.")
    require_comparison_codes(info["name"], info, requested, observed=observed)
    for code in requested:
        if code not in labels and code not in observed:
            raise InvalidInputError(
                f"Unknown code {code!r} for {info['name']}. "
                "Read exploration.sample with view=levels and column_id."
            )
    return [(observed.get(code, code), labels.get(code) or code) for code in requested]


class DesignUse(Model):
    """One named comparison in an immutable sample design."""

    design_ref: str = Field(min_length=1)
    use: str = Field(min_length=1, description="Exact use label supplied by exploration.form.")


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
