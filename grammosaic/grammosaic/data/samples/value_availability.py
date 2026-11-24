"""Authoritative per-variable flags and subset availability on existing frozen data."""

from collections import defaultdict
from typing import Literal

from pydantic import Field

from grammosaic.data.samples.analysis_wide_reader import WideQuery
from grammosaic.data.samples.frozen_groups import unknown_groups, within_groups
from grammosaic.data.samples.frozen_review_types import FrozenBinding, ReviewModel
from grammosaic.data.samples.measurement_metadata import declared_type, source_database
from grammosaic.data.samples.readable_utils import key

VERSION = "variable-value-availability-v1"
Status = Literal[
    "usable",
    "outside_category_selection",
    "transform_undefined",
    "no_pair",
    "no_observation",
    "null_value",
    "empty_value",
    "source_missing",
    "unknown",
    "not_applicable",
    "uncertain",
    "mixed",
    "undetermined",
    "multiple_original_observations",
]


class ValueAvailability(ReviewModel):
    status: Status
    usable: bool | None


class VariableAvailability(ReviewModel):
    variable_id: str
    role: Literal["response", "predictor"]
    unit: Literal["original_language_record", "original_society_record"]
    source_declared_type: str | None
    code_availability: dict[str, ValueAvailability]


class PairAvailability(ReviewModel):
    language_id: str
    society_id: str | None
    cells: dict[str, ValueAvailability]
    common_usable: bool | None
    contribution_eligible: bool | None
    reasons: list[str]


class LanguageAvailability(ReviewModel):
    language_id: str
    common_usable: bool | None
    eligible: bool | None
    inclusion: Literal["retained", "mixed", "lost", "unknown", "not_applicable"]
    paired_societies: int = Field(ge=0)
    eligible_societies: int | None = Field(ge=0)
    unknown_societies: int = Field(ge=0)


class ValueAvailabilityReview(ReviewModel):
    version: Literal["variable-value-availability-v1"] = VERSION
    review_id: str
    binding: FrozenBinding
    query: WideQuery
    response_variable_id: str
    selected_x_ids: list[str]
    reference_languages: int
    variables: list[VariableAvailability]
    pairs: list[PairAvailability]
    languages: list[LanguageAvailability]
    known_eligible_languages: int
    unknown_language_inclusion: int
    estimation_checked: Literal[False] = False
    conditions: list[str]


def _any(values):
    if any(value is True for value in values):
        return True
    return None if any(value is None for value in values) else False


def review_value_availability(reader, query=None) -> ValueAvailabilityReview:
    """Evaluate selected variables before pagination, without priors, input creation or R."""
    reader.check()
    binding = reader.binding()
    if binding.state != "verified" or reader.catalog is None:
        raise ValueError("Verified source preparation and adopted catalog required")
    query = WideQuery() if query is None else WideQuery.model_validate(query).model_copy(deep=True)
    chosen = list(reader._variables) if query.variable_ids is None else query.variable_ids
    if len(chosen) != len(set(chosen)) or any(v not in reader._variables for v in chosen):
        raise ValueError("Unknown or repeated selected variable")
    yid = reader.source.response_variable_id
    if yid is None or source_database(reader._variables[yid]) not in {"grambank", "wals"}:
        raise ValueError("One frozen language response required")
    xs = sorted(v for v in chosen if v != yid)
    social_x = any(reader._variables[v].description.object_kind == "society" for v in xs)
    identifiers = [yid, *xs]
    query.variable_ids = identifiers
    options = reader.options(identifiers)
    if any(unknown_groups(query.scope, options.groups).values()):
        raise ValueError("Unknown group in original preparation")
    rows, multiple = reader.table.rows, reader.header.multiple_observations
    reference = {r["language_id"] for r in rows}
    language_keys = {o.object_id: o.object_key for o in reader.source.population.languages}
    context = reader.catalog_contexts()
    by_pair = defaultdict(list)
    for row in rows:
        if within_groups(
            query.scope,
            row["family_root"],
            row["society_area"],
            context[language_keys[row["language_id"]]].get("glottocode"),
        ):
            by_pair[row["language_id"], row["society_id"]].append(row)
    pairs = []
    for (lid, sid), originals in sorted(
        by_pair.items(), key=lambda item: (item[0][0], item[0][1] is None, item[0][1] or "")
    ):
        cells, reasons = {}, []
        for vid in identifiers:
            native = lid if reader._variables[vid].description.object_kind == "language" else sid
            statuses = {"usable" if vid == yid else r[vid + "__status"] for r in originals}
            if native is not None and native in multiple.get(vid, []):
                status, usable = "multiple_original_observations", None
            elif len(statuses) != 1:
                raise ValueError("Conflicting saved statuses without original observation conflict")
            else:
                status = next(iter(statuses))
                usable = status == "usable"
            cells[vid] = ValueAvailability(status=status, usable=usable)
            if usable is not True:
                reasons.append("variable:" + vid + ":" + status)
        common = (
            None
            if any(c.usable is None for c in cells.values())
            else all(c.usable for c in cells.values())
        )
        eligible = common if xs else None
        if social_x and sid is None:
            eligible = False
            reasons.append("pairing:no_pair")
        pairs.append(
            PairAvailability(
                language_id=lid,
                society_id=sid,
                cells=cells,
                common_usable=common,
                contribution_eligible=eligible,
                reasons=reasons,
            )
        )
    by_language = defaultdict(list)
    for pair in pairs:
        by_language[pair.language_id].append(pair)
    languages = []
    for lid, group in sorted(by_language.items()):
        paired = [p for p in group if p.society_id is not None]
        support = paired if social_x else group
        known = sum(p.contribution_eligible is True for p in support)
        unknown = sum(p.contribution_eligible is None for p in support) if xs else 0
        state = (
            "not_applicable"
            if not xs
            else "unknown"
            if unknown
            else "lost"
            if known == 0
            else "retained"
            if known == len(support)
            else "mixed"
        )
        languages.append(
            LanguageAvailability(
                language_id=lid,
                common_usable=_any([p.common_usable for p in group]),
                eligible=_any([p.contribution_eligible for p in group]) if xs else None,
                inclusion=state,
                paired_societies=len(paired),
                eligible_societies=None
                if not xs or unknown
                else sum(p.contribution_eligible is True for p in paired),
                unknown_societies=sum(p.contribution_eligible is None for p in paired) if xs else 0,
            )
        )
    from grammosaic.data.measurements.selection import selected_code

    adoptions = {a.measurement.id: a for a in reader.header.execution_input.materials}

    def included(vid, code_id):
        original = next(
            (
                c.code
                for c in reader.header.measurements[vid].value_domain.categories
                if str(c.code) == code_id
            ),
            code_id,
        )
        return selected_code(original, adoptions[vid].included_codes)

    variable_options = []
    for vid in identifiers:
        is_y = vid == yid
        variable_options.append(
            VariableAvailability(
                variable_id=vid,
                role="response" if is_y else "predictor",
                unit="original_language_record"
                if reader._variables[vid].description.object_kind == "language"
                else "original_society_record",
                source_declared_type=declared_type(reader._variables[vid].description),
                code_availability={
                    o.code_id: ValueAvailability(
                        status=(
                            "outside_category_selection"
                            if o.semantic == "substantive" and not included(vid, o.code_id)
                            else "usable"
                            if o.semantic == "substantive"
                            else o.semantic
                        ),
                        usable=o.semantic == "substantive" and included(vid, o.code_id),
                    )
                    for o in options.codes
                    if o.variable_id == vid
                },
            )
        )
    reader.check()
    return ValueAvailabilityReview(
        review_id=key(VERSION, binding.model_dump(mode="json"), query.model_dump(mode="json")),
        binding=binding,
        query=query,
        response_variable_id=yid,
        selected_x_ids=xs,
        reference_languages=len(reference),
        variables=variable_options,
        pairs=pairs,
        languages=languages,
        known_eligible_languages=sum(language.eligible is True for language in languages),
        unknown_language_inclusion=sum(language.inclusion == "unknown" for language in languages),
        conditions=[
            "Y始终为原准备的有效Y参照；未选X不影响本次状态，空变量列表为仅看Y。",
            "语言层X按原语言取值；社会层X须在同一固定配对社会共同可用。"
            "纯语言准备不要求社会记录，混合准备的语言纳入需有完整贡献。",
            "usable同时要求原值有效与单一原观察；重复观察为未确定，不自动选首条或排除。",
            "此处只判断固定配对中的测量共同可用性；坐标与谱系要求由实际启用的模型组件检查。",
            "标签表示资料候选完整性；二值编码映射、表示、尺度、先验与可识别性由原支持检查判断。",
            "当前scope的Area是社会Area；只改变查看范围，不改原方案／配对／输入／结果。",
        ],
    )
