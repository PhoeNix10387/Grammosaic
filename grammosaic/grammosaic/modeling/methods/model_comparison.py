"""Saved-result comparison and independent inputs on one frozen common support."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Literal, NamedTuple

from pydantic import JsonValue
from research_methods.comparison import (
    PairedScoreSemantics,
    paired_elpd_difference,
    same_observations,
)

from grammosaic.data.samples.frozen_review import FrozenPreparationReader
from grammosaic.data.samples.readable_utils import key

from . import additive_contracts as c
from . import additive_service as service
from .additive_support import collect_support
from .relationship_types import ViewModel


class ModelDifference(ViewModel):
    field: str
    old: JsonValue
    new: JsonValue


class ELPDDifference(ViewModel):
    language_object_key: str
    y: Literal[0, 1]
    elpd_new_minus_old: float
    old_pareto_k: float | None
    new_pareto_k: float | None


class ModelComparison(ViewModel):
    old: c.ResultView
    new: c.ResultView
    comparable: bool
    reasons: list[str]
    differences: list[ModelDifference]
    elpd_new_minus_old: float | None
    paired_se: float | None
    score_semantics: PairedScoreSemantics | None = None
    pointwise: list[ELPDDifference]
    limitations: list[str]


LIMITATIONS = [
    "语言级 LOO 评估其余语言仍可用时预测一条语言，不是新语系预测或因果验证。",
    "评分条件于冻结的测量、加工和输入，不是在每个留出折重新学习加工流程。",
    "配对标准误不额外解决跨语言依赖或 INLA 近似误差；反复选择配置存在选择偏差。",
    "两模型没有参数差的联合后验；关系及其区间分别读取，不能任意配对抽样。",
    "p_LOO 是有效预测复杂度，不是参数计数；高或非有限 Pareto k 的语言需检查。",
]


def _social(spec):
    return spec.parameters.spatial is not None or any(
        term.source_role == "society"
        or (term.source_role is None and spec.society_collection_id is not None)
        for term in spec.terms
    )


def _sample_rows(rows, y_id):
    """Only observation/support identity, independent of model blocks and row ordering."""
    return sorted(
        [
            dict(
                language_object_key=r["language_object_key"],
                society_object_key=r["society_object_key"],
                original_language_id=r["original_language_id"],
                original_society_id=r["original_society_id"],
                y=r["y"],
                weight=r["weight"],
                outcome=r["original_cells"][y_id],
                correspondence_ids=sorted(r["correspondence_ids"]),
            )
            for r in rows
        ],
        key=lambda r: (r["language_object_key"], r["society_object_key"] or ""),
    )


def common_sample(reader, specifications):
    """Intersect required actual support before estimating any model's design/scales."""
    if len(specifications) < 2:
        raise ValueError("At least two model specifications required")
    specs = [c.parse_specification(s) for s in specifications]
    first = specs[0]
    outcome = (first.source_preparation_id, first.y_id, first.y_codes, first.observation_model)
    if any(
        (s.source_preparation_id, s.y_id, s.y_codes, s.observation_model) != outcome
        for s in specs[1:]
    ):
        raise ValueError("Common models require the same prepared source and Y event")
    facts = [collect_support(reader, s) for s in specs]
    languages = set.intersection(*[{r["language_object_key"] for r in f["rows"]} for f in facts])
    social = [f for s, f in zip(specs, facts, strict=True) if _social(s)]
    if social:
        if len({s.society_collection_id for s in specs if _social(s)}) != 1:
            raise ValueError("Common models require the same society collection")
        pairs = set.intersection(
            *[
                {(r["language_object_key"], r["society_object_key"]) for r in f["rows"]}
                for f in social
            ]
        )
        pairs = {p for p in pairs if p[0] in languages}
        rows = [
            r
            for r in social[0]["rows"]
            if (r["language_object_key"], r["society_object_key"]) in pairs
        ]
    else:
        rows = [r for r in facts[0]["rows"] if r["language_object_key"] in languages]
    if not rows:
        raise ValueError("No jointly eligible model sample")
    counts = Counter(r["language_object_key"] for r in rows)
    rows = [dict(r, weight=1 / counts[r["language_object_key"]]) for r in rows]
    contributions = _sample_rows(rows, first.y_id)
    payload = dict(
        source_preparation_id=first.source_preparation_id,
        y_id=first.y_id,
        y_codes=first.y_codes,
        contributions=contributions,
    )
    return dict(id=key("relationship-common-sample", payload), **payload)


def fixed_observation_samples(reader, specifications):
    """Freeze equal observation identities, retaining each member's own outcome."""
    specs = [c.parse_specification(value) for value in specifications]
    if len({spec.y_id for spec in specs}) < 2:
        raise ValueError("Fixed observation samples require distinct outcomes")
    if len({(_social(spec), spec.society_collection_id) for spec in specs}) != 1:
        raise ValueError(
            "Fixed observation samples require the same observation unit and society collection"
        )
    supported = [
        collect_support(reader, spec, allow_alternate_response=True)["rows"] for spec in specs
    ]

    def identity(row):
        return row["language_object_key"], row["society_object_key"]

    pairs = set.intersection(*[{identity(row) for row in rows} for rows in supported])
    if not pairs:
        raise ValueError("No jointly eligible observations across the saved outcomes")
    counts = Counter(language for language, _ in pairs)
    members = [
        dict(
            source_preparation_id=spec.source_preparation_id,
            y_id=spec.y_id,
            y_codes=spec.y_codes,
            contributions=_sample_rows(
                [
                    dict(row, weight=1 / counts[row["language_object_key"]])
                    for row in rows
                    if identity(row) in pairs
                ],
                spec.y_id,
            ),
        )
        for spec, rows in zip(specs, supported, strict=True)
    ]
    first_support = observation_membership(members[0]["contributions"])
    if any(
        observation_membership(member["contributions"]) != first_support for member in members[1:]
    ):
        raise ValueError("Frozen observations differ in paired correspondence or weight")
    return dict(id=key("relationship-fixed-observation-sample", members), members=members)


def observation_membership(contributions):
    return [{k: v for k, v in row.items() if k not in {"y", "outcome"}} for row in contributions]


def verify_fixed_observation_member(sample, index, spec, rows):
    members = sample["members"]
    if sample["id"] != key("relationship-fixed-observation-sample", members):
        raise ValueError("Frozen observation sample identity differs")
    member = members[index]
    if (
        member["source_preparation_id"] != spec.source_preparation_id
        or member["y_id"] != spec.y_id
        or member["y_codes"] != spec.y_codes
        or member["contributions"] != _sample_rows(rows, spec.y_id)
    ):
        raise ValueError("Actual input differs from its frozen observation member")


def prepare_common_member_saved(
    source_directory,
    catalog_path,
    specifications,
    member_index,
    output_directory,
    *,
    resources,
    stop_requested=lambda: False,
    on_process_started=None,
):
    if type(member_index) is not int or not 0 <= member_index < len(specifications):
        raise ValueError("Common model member is outside the ordered specifications")
    if stop_requested():
        raise InterruptedError("Common model preparation stopped before source read")
    reader = FrozenPreparationReader.open(
        source_directory,
        catalog_path,
        expected_preparation_id=c.parse_specification(specifications[0]).source_preparation_id,
    )
    sample = common_sample(reader, specifications)
    return service.prepare_saved(
        source_directory,
        catalog_path,
        specifications[member_index],
        output_directory,
        resources=resources,
        stop_requested=stop_requested,
        on_process_started=on_process_started,
        common_sample=sample,
    )


def prepare_common_saved(
    source_directory, catalog_path, specifications, output_directories, **kwargs
):
    if len(output_directories) != len(specifications):
        raise ValueError("Each common model requires its own input directory")
    if len(specifications) < 2:
        raise ValueError("At least two model specifications required")
    if kwargs.get("stop_requested", lambda: False)():
        raise InterruptedError("Common model preparation stopped before source read")
    reader = FrozenPreparationReader.open(
        source_directory,
        catalog_path,
        expected_preparation_id=c.parse_specification(specifications[0]).source_preparation_id,
    )
    sample = common_sample(reader, specifications)
    return tuple(
        service.prepare_saved(
            source_directory, catalog_path, specification, output, common_sample=sample, **kwargs
        )
        for specification, output in zip(specifications, output_directories, strict=True)
    )


def _comparability(old_meta, old_rows, new_meta, new_rows):
    reasons = []
    old_spec, new_spec = [c.parse_specification(m["specification"]) for m in (old_meta, new_meta)]
    if (old_spec.y_id, old_spec.y_codes, old_spec.observation_model) != (
        new_spec.y_id,
        new_spec.y_codes,
        new_spec.observation_model,
    ):
        reasons.append("Y 事件定义或观察单位不同。")
    if old_meta["likelihood"] != new_meta["likelihood"]:
        reasons.append("评估任务／似然不同。")
    old_sample = effective_sample(old_meta, old_rows)
    new_sample = effective_sample(new_meta, new_rows)
    if not same_observations(old_sample, new_sample):
        reasons.append("实际语言、Y 观察身份、社会贡献或语言内权重不同；需在共同样本重新拟合。")
    old_roles, new_roles = [
        {t.variable_id: t.source_role for t in spec.terms} for spec in (old_spec, new_spec)
    ]
    common_ids = old_roles.keys() & new_roles.keys()
    mixed_grain = _social(old_spec) != _social(new_spec)
    for vid in sorted(common_ids | ({old_spec.y_id} & {new_spec.y_id})):
        if old_meta.get("derived_products", {}).get(vid) != new_meta.get(
            "derived_products", {}
        ).get(vid):
            reasons.append(f"{vid} 的冻结加工定义／来源不同。")

        if vid == old_spec.y_id:
            continue  # Outcome identity and coding are checked in the effective sample.

        def cells(rows, variable_id=vid):
            # On shared support a language-only predictor is repeated across the
            # other model's societies. Keep *every distinct* source/value per language.
            return {
                (
                    r["language_object_key"],
                    None if mixed_grain else r["society_object_key"],
                    json.dumps(r["original_cells"].get(variable_id), sort_keys=True),
                )
                for r in rows
            }

        role_changed = None not in (old_roles[vid], new_roles[vid]) and (
            old_roles[vid] != new_roles[vid]
        )
        if role_changed or cells(old_rows) != cells(new_rows):
            reasons.append(f"{vid} 的冻结测量值或观察来源不同。")
    return reasons


def effective_sample(meta, rows):
    """A declared comparison support must agree with this model's actual input."""
    spec = c.parse_specification(meta["specification"])
    actual = _sample_rows(rows, spec.y_id)
    sample = meta.get("comparison_sample")
    if sample is None:
        return actual
    payload = {name: value for name, value in sample.items() if name != "id"}
    if (
        sample["id"] != key("relationship-common-sample", payload)
        or sample["source_preparation_id"] != spec.source_preparation_id
        or sample["y_id"] != spec.y_id
        or sample["y_codes"] != spec.y_codes
    ):
        raise ValueError("Frozen comparison sample identity differs")
    declared = sample["contributions"]
    if _social(spec):
        if declared != actual:
            raise ValueError("Actual social contributions differ from comparison sample")
    else:

        def outcomes(values):
            result = {}
            for row in values:
                outcome = (row["y"], row["original_language_id"], row["outcome"])
                language = row["language_object_key"]
                if language in result and result[language] != outcome:
                    raise ValueError("Inconsistent comparison outcome observations")
                result[language] = outcome
            return result

        if outcomes(actual) != outcomes(declared):
            raise ValueError("Actual language observations differ from comparison sample")
    return declared


class ComparisonMember(NamedTuple):
    meta: dict
    rows: list[dict]
    result: service.SavedResult
    input: c.InputView


def read_comparison_member(
    input_directory, result_directory, *, input_id, result_id, for_comparison_scores=True
) -> ComparisonMember:
    """Verify one original fit and read only the information used for pairing."""
    meta = service.read_input(
        input_directory, expected_input_id=input_id, for_comparison_scores=for_comparison_scores
    )
    result = service.read_result(
        result_directory,
        expected_input_id=input_id,
        expected_result_id=result_id,
        for_comparison_scores=for_comparison_scores,
    )
    cards = json.loads((Path(input_directory) / "codebooks.json").read_text())
    view = service._input_view(meta, cards)
    service._check_result_input(view, result)
    rows = json.loads((Path(input_directory) / "contributions.json").read_text())
    return ComparisonMember(meta=meta, rows=rows, result=result, input=view)


def comparison_loo(result):
    if result.loo is None:
        return {"status": "uncomputed", "result": None}
    return {
        "status": "complete",
        "result": result.loo.model_dump(exclude={"pointwise"}, mode="json"),
    }


def _score_members(old, new):
    reasons = _comparability(old.meta, old.rows, new.meta, new.rows)
    if old.result.loo is None or new.result.loo is None:
        reasons.append("至少一个原结果尚未保存语言级 PSIS-LOO；读取比较不补算。")
    scored = {
        "comparable": not reasons,
        "reasons": reasons,
        "elpd_new_minus_old": None,
        "paired_se": None,
        "pointwise": [],
        "limitations": LIMITATIONS,
    }
    if reasons:
        return scored
    tasks = [
        (
            member.meta["specification"]["y_id"],
            member.meta["specification"]["y_codes"],
            member.meta["likelihood"],
            member.result.loo.observation_unit,
            member.result.loo.method,
        )
        for member in (old, new)
    ]
    return {
        **scored,
        **paired_elpd_difference(
            old.result.loo.pointwise,
            new.result.loo.pointwise,
            old_task=tasks[0],
            new_task=tasks[1],
            key="language_object_key",
            observation_unit=old.result.loo.observation_unit,
        ),
    }


def compare_member_scores(old, new):
    """Compare the same paired PSIS quantities exposed by the detailed reader."""
    scored = _score_members(old, new)
    scored.pop("pointwise")
    return {
        **scored,
        "old": {"loo": comparison_loo(old.result)},
        "new": {"loo": comparison_loo(new.result)},
    }


def _model_differences(old_meta, new_meta):
    metas = (old_meta, new_meta)
    differences = []
    for field in (
        "terms",
        "intercept_prior",
        "parameters",
        "family_heterogeneity",
        "family_decomposition",
    ):
        old, new = [m["specification"][field] for m in metas]
        if old != new:
            differences.append(ModelDifference(field=field, old=old, new=new))
    old_terms, new_terms = [m["terms"] for m in metas]
    if old_terms != new_terms:
        differences.append(ModelDifference(field="resolved_terms", old=old_terms, new=new_terms))
    return differences


def compare_prediction_scores(old: ComparisonMember, new: ComparisonMember):
    """Read the relation between frozen fits, keeping its support and per-language evidence."""

    def endpoint(member):
        return {
            "loo": comparison_loo(member.result),
            "input": member.input.model_dump(
                mode="json",
                include={
                    "input_id": True,
                    "specification": True,
                    "outcome": True,
                    "sample": True,
                    "measurements": {"__all__": {"variable_id", "name"}},
                },
            ),
        }

    return {
        **_score_members(old, new),
        "differences": [
            item.model_dump(mode="json") for item in _model_differences(old.meta, new.meta)
        ],
        "old": endpoint(old),
        "new": endpoint(new),
    }


def compare_saved_results(
    old_input_directory,
    old_result_directory,
    new_input_directory,
    new_result_directory,
    *,
    old_input_id,
    old_result_id,
    new_input_id,
    new_result_id,
) -> ModelComparison:
    views, members = [], []
    for inp, res, iid, rid in (
        (old_input_directory, old_result_directory, old_input_id, old_result_id),
        (new_input_directory, new_result_directory, new_input_id, new_result_id),
    ):
        member = read_comparison_member(
            inp, res, input_id=iid, result_id=rid, for_comparison_scores=False
        )
        members.append(member)
        views.append(
            service.result_view(member.input, member.result, inp, res, expected_result_id=rid)
        )
    return ModelComparison(
        old=views[0],
        new=views[1],
        differences=_model_differences(members[0].meta, members[1].meta),
        **_score_members(*members),
    )
