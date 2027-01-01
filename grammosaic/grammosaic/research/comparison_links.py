"""A versioned question-level link between checks, never a second store of their estimates."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import select

from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.code_basis import RunStatus
from grammosaic.research.comparison_binding import comparison_for, question_version
from grammosaic.research.comparison_target import DesignUse
from grammosaic.research.exploration_choices import ExplorationChoice
from grammosaic.research.objects import RecordTarget
from grammosaic.storage import workspace as s

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Condition = Annotated[Text | None, Field(exclude_if=lambda value: value is None)]


class ComparisonConditions(Model):
    """Name only the relevant dimensions of the reference or alternative."""

    membership: Condition = None
    pairing: Condition = None
    measurement: Condition = None
    groups: Condition = None
    contributions: Condition = None
    weights: Condition = None
    dependence: Condition = None
    method: Condition = None
    other: Condition = None


class ComparisonSource(RecordTarget):
    kind: Literal["analysis", "common_sample", "code"]


class ComparisonCase(Model):
    label: Text
    changes: ComparisonConditions = Field(
        default_factory=ComparisonConditions,
        description="State the relevant conditions and omit or use null for the rest. Interpret joint changes together.",
    )
    different_target: Text | None = Field(
        default=None,
        description="Describe a new target separately, without subtracting estimates.",
    )
    sources: list[ComparisonSource] = Field(
        default_factory=list,
        description="Analyses, samples or results, including failed runs. Omit for proposals.",
    )
    limitation: Text | None = None


class ResearchComparison(Model):
    kind: Literal["comparison"]
    name: Text
    question_id: Text
    record_id: Text | None = Field(
        default=None, description="Exact finding under examination, if already recorded."
    )
    reason: Text
    selection: ExplorationChoice | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="For a consequential discovery or prediction only. Explain why in reason.",
    )
    target: Text = Field(
        description="Population, unit, denominator, event and direction as relevant."
    )
    design: DesignUse | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="Use an existing frozen target for this question. Target text explains it.",
    )
    baseline: ComparisonCase
    alternatives: list[ComparisonCase] = Field(min_length=1)

    @property
    def cases(self):
        return (self.baseline, *self.alternatives)

    def sources(self):
        for case in self.cases:
            for source in case.sources:
                yield source, case.label
        if self.selection:
            yield from self.selection.sources()

    @model_validator(mode="after")
    def distinct_cases(self):
        if self.baseline.different_target:
            raise ValueError("The reference defines the target for this comparison")
        if len({case.label for case in self.cases}) != len(self.cases):
            raise ValueError("Identify each case by a distinct label")
        return self


class ComparisonRun(Model):
    id: str
    title: str
    status: RunStatus
    created_at: str
    analysis_id: str | None = None
    sample_refs: list[str] = Field(
        default_factory=list,
        description="Mounted samples. A mount alone does not establish actual use.",
    )


def bind_comparison(session, study, content: ResearchComparison, prior, *, service):
    """Check new references at save time. A new comparison never adopts a judgment."""
    from grammosaic.research import code
    from grammosaic.research.code_views import verify_selections
    from grammosaic.research.records import read_basis_records, validate_targets

    before = prior.content if prior else None
    if before and before.question_id == content.question_id and before.design == content.design:
        version = prior.compared_question_version
    else:
        version = question_version(session, study.id, content.question_id)
        if content.design:
            target = comparison_for(session, study.id, content.design)
            if target.get("question_id") and target["question_id"] != content.question_id:
                raise InvalidInputError("请引用当前问题的比较方案。研究问题可以共用原始样本。")
            version = target.get("question_version", version)
    if content.record_id and (not before or content.record_id != before.record_id):
        finding = read_basis_records(session, study, {content.record_id}).get(content.record_id)
        if finding is None or finding.record_type != "finding":
            raise NotFoundError("请指定这项研究中要核对的原判断。")

    prior_sources = (
        {a.model_dump_json() for c in before.cases for a in c.sources} if before else set()
    )
    selections = []
    for case in content.cases:
        for source in case.sources:
            if source.model_dump_json() in prior_sources:
                continue
            if source.version:
                raise InvalidInputError("比较需直接指向当前研究的分析、样本或运行。")
            if source.kind == "code":
                selections.append(source)
                code.validate_reading(
                    session,
                    study.id,
                    source.id,
                    source.artifact_name,
                    source.row_indices,
                    source.selection_ids,
                )
            else:
                if source.artifact_name or source.pointer:
                    raise InvalidInputError("只有计算产物可以指定原文件和文件中的位置。")
                validate_targets(session, study, [source])
    verify_selections(service, study, selections)
    return version


def comparison_runs(session, record, items):
    """Project current execution state and mounted sample identities without loading scripts."""
    from grammosaic.research.analyses import owner_of
    from grammosaic.research.code_basis import mount_fields

    ids = {
        src.id
        for item in items
        if isinstance(item.content, ResearchComparison)
        for src, _ in item.content.sources()
        if src.kind == "code"
    }
    if not ids:
        return []
    run = s.CodeRunRow
    where = (run.research_id == record.id, run.id.in_(ids))
    return [
        ComparisonRun(
            id=identity,
            title=title,
            status=status,
            created_at=created,
            analysis_id=owner_of(record, "code_run_ids", identity),
            sample_refs=list(dict.fromkeys(m["sample_ref"] for m in mounts if m.get("sample_ref"))),
        )
        for identity, title, status, created, mounts in session.execute(
            select(
                run.id,
                run.payload["title"].as_string(),
                run.payload["status"].as_string(),
                run.payload["created_at"].as_string(),
                mount_fields(run),
            )
            .where(*where)
            .order_by(run.id)
        )
    ]
