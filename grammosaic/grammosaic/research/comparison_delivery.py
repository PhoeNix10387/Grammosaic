"""Read the ordered members of one saved common-sample execution."""

from collections import Counter
from typing import Literal

from research_methods.comparison import PairedScoreSemantics

from grammosaic.app.relationships.comparison import ModelResultReference
from grammosaic.app.storage import PreparationRow, RelationshipJobRow, RelationshipResultRow
from grammosaic.errors import AssetUnavailableError, ConflictError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import ResultDiscussion

ACTIVE = {"queued", "running"}
TERMINAL = {"stopped", "interrupted", "stale"}


class ComparisonLOO(Model):
    status: Literal["complete", "uncomputed"]
    observations: int | None = None
    reliable: bool | None = None
    bad_pareto_k_count: int | None = None
    nonfinite_pareto_k_count: int | None = None


class PairedComparisonReading(Model):
    comparable: bool
    reasons: list[str]
    elpd_new_minus_old: float | None
    paired_se: float | None
    score_semantics: PairedScoreSemantics | None = None
    limitations: list[str]
    old_loo: ComparisonLOO
    new_loo: ComparisonLOO


class CommonSampleBranch(Model):
    plan_id: str
    label: str
    role: Literal["baseline", "alternative"]
    status: Literal["ready", "pending", "failed", "stopped", "interrupted", "stale"]
    reason: str | None = None
    result: ResultDiscussion | None = None
    loo: ComparisonLOO | None = None
    comparison: PairedComparisonReading | None = None


class CommonSampleReading(Model):
    outcome_name: str | None = None
    baseline_description: str | None = None
    preparation_job_id: str
    sample_id: str | None
    contributions: int | None
    languages: int | None
    branches: list[CommonSampleBranch]


def common_delivery(session, value):
    prepared = session.get(PreparationRow, value["preparation_job_id"])
    if prepared is None:
        return None
    plans = [value["plan"], value["comparison_plan"], *value.get("comparison_alternatives", [])]
    return _read_branches(session, prepared, plans)


def _read_branches(session, prepared, plans, *, include_published=False):
    from grammosaic.app.relationships.service import published_result_matches

    payload = prepared.payload
    sample_id = payload.get("comparison_sample_id")
    inputs = payload.get("comparison_input_job_ids", [])
    preparation_error = (
        "；".join(issue["message"] for issue in payload.get("public_issues", []))
        or payload.get("analysis_error")
        or payload.get("error")
    )
    branches = []
    for index, plan in enumerate(plans):
        job = session.get(RelationshipJobRow, inputs[index]) if index < len(inputs) else None
        if job:
            bound = job.binding.get("common_sample", {})
            if (
                job.kind != "input"
                or job.research_id != prepared.research_id
                or (job.binding.get("plan") or {}).get("workspace_plan", {}).get("id") != plan["id"]
                or bound.get("sample_id") != sample_id
                or bound.get("preparation_job_id", prepared.id) != prepared.id
                or bound.get("member_index", index) != index
            ):
                job = None
        run_id = job.payload.get("run_job_id") if job else None
        run = session.get(RelationshipJobRow, run_id) if run_id else None
        if run and (
            run.kind != "run"
            or run.research_id != prepared.research_id
            or run.plan_id != job.plan_id
            or run.payload.get("input_job_id") != job.id
        ):
            run = None
        branch = {
            "plan_id": plan["id"],
            "plan": plan["title"],
            "role": "alternative" if index else "baseline",
            "status": "failed",
        }
        branches.append(branch)
        current = run or job
        result_fields = ("result_handle", "input_id", "content_result_id")
        if include_published and run and run.payload.get("result_handle"):
            result = session.get(RelationshipResultRow, run.payload["result_handle"])
            saved = result is not None and published_result_matches(run, result)
        else:
            saved = not include_published and run and run.status == "succeeded"
        if saved and all(run.payload.get(key) for key in result_fields):
            branch["status"] = "ready"
            branch["result"] = {
                "kind": "result",
                **{key: run.payload[key] for key in result_fields},
            }
            if include_published and (
                run.status == "running" and run.payload.get("postprocessing_stage") == "loo"
            ):
                branch["status"] = "pending"
                branch["reason"] = "拟合结果已保存，正在计算留一预测评分。"
            elif include_published and run.payload.get("loo_error"):
                branch["reason"] = run.payload["loo_error"]
        elif (current and current.status in ACTIVE) or (
            not inputs
            and not preparation_error
            and not payload.get("analysis_stopped")
            and prepared.status in {*ACTIVE, "ready"}
        ):
            branch["status"] = "pending"
        else:
            status = current.status if current else prepared.status
            if status in TERMINAL:
                branch["status"] = status
            elif payload.get("analysis_stopped") and current is None:
                branch["status"] = "stopped"
            branch["reason"] = (
                (current and current.payload.get("error"))
                or preparation_error
                or "没有可读取的保存结果。"
            )
    return {
        "preparation_job_id": prepared.id,
        "sample_id": sample_id,
        "contributions": payload.get("comparison_contribution_count"),
        "languages": payload.get("comparison_language_count"),
        "branches": branches,
    }


def _label(plan, baseline):
    baseline_terms = {term["variable_id"] for term in baseline["definition"]["terms"]}
    added = {term["variable_id"] for term in plan["definition"]["terms"]} - baseline_terms
    if len(added) == 1:
        identity = next(iter(added))
        for material in plan["variables"]:
            if material["measurement"]["id"] == identity:
                return f"{material['name']}（{identity.rsplit(':', 1)[-1]}）"
    return plan["title"]


def _baseline_reading(plan):
    definition = plan["definition"]
    names = {item["measurement"]["id"]: item["name"] for item in plan["variables"]}
    conditions = [names.get(term["variable_id"], term["variable_id"]) for term in definition["terms"]]
    parameters = definition.get("parameters") or {}
    family = definition.get("family_heterogeneity") or {}
    if parameters.get("phylogeny") is not None:
        conditions.append("语言的亲缘关系")
    if parameters.get("spatial") is not None:
        conditions.append("社会地点之间的距离")
    if family.get("intercept_prior") is not None:
        conditions.append("语系间的基准差异")
    # More elaborate designs retain their authored name as the fullest short description.
    description = plan["title"] if family.get("coefficient") or definition.get("family_decomposition") else (
        "考虑" + "、".join(conditions) if conditions else "仅估计共同的基准水平"
    )
    return {"outcome_name": names.get(definition.get("y_id")), "baseline_description": description}


def _result_reference(branch):
    result = branch.get("result")
    if result:
        return ModelResultReference(
            result_id=result["result_handle"],
            input_id=result["input_id"],
            content_result_id=result["content_result_id"],
        )
    return None


def read_common_sample(research, owner, research_id, preparation_job_id):
    """Project settled members and paired scores from their original saved artifacts."""
    from grammosaic.modeling.methods.model_comparison import (
        compare_member_scores,
        comparison_loo,
        effective_sample,
    )

    with research.database.session() as session:
        prepared = research.preparations._owned(session, owner, research_id, preparation_job_id)
        binding = prepared.binding.get("common_sample") or {}
        plans = binding.get("plans") or []
        if binding.get("fixed_observations") or len(plans) < 2:
            raise NotFoundError("没有此共同样本模型比较。")
        reading = _read_branches(session, prepared, plans, include_published=True)

    baseline = reading["branches"][0]
    baseline_member = None
    labels = [_label(plan, plans[0]) for plan in plans]
    label_counts = Counter(labels)
    for branch, label in zip(reading["branches"], labels, strict=True):
        branch["label"] = label if label_counts[label] == 1 else branch["plan"]
        branch.pop("plan")
        reference = _result_reference(branch)
        if reference is None or branch["status"] == "pending":
            continue
        try:
            member = research.relationships.comparison_member(owner, research_id, reference)
        except (ConflictError, AssetUnavailableError, NotFoundError):
            branch["reason"] = "无法核对原保存结果的评分。"
            continue
        branch["loo"] = _loo_reading(comparison_loo(member.result))
        if branch is baseline:
            baseline_member = member
            continue
        if baseline_member is None:
            branch["reason"] = (
                "等待基线保存后读取成对评分。"
                if baseline["status"] == "pending"
                else "基线结果无法读取，无法给出成对评分。"
            )
            continue
        try:
            comparison = compare_member_scores(baseline_member, member)
        except (ValueError, OSError, KeyError, TypeError):
            branch["reason"] = "无法从原保存产物核对这项成对评分。"
            continue
        branch["comparison"] = comparison_reading(comparison)
        if comparison["comparable"] and reading["languages"] is None:
            # Earlier paired executions recorded support in their sealed inputs.
            sample = effective_sample(baseline_member.meta, baseline_member.rows)
            reading["languages"] = len({row["language_object_key"] for row in sample})
            reading["contributions"] = len(sample)
    return {**reading, **_baseline_reading(plans[0])}


def comparison_reading(value):
    """Give the synthesis paired evidence without duplicating pointwise data."""
    reading = {
        key: value[key]
        for key in ("comparable", "reasons", "elpd_new_minus_old", "paired_se", "limitations")
    }
    if value.get("score_semantics"):
        reading["score_semantics"] = value["score_semantics"]
    for side in ("old", "new"):
        reading[side + "_loo"] = _loo_reading(value[side]["loo"])
    return reading


def _loo_reading(loo):
    result = loo.get("result") or {}
    return {
        "status": loo["status"],
        **{
            key: result[key]
            for key in (
                "observations",
                "reliable",
                "bad_pareto_k_count",
                "nonfinite_pareto_k_count",
            )
            if key in result
        },
    }
