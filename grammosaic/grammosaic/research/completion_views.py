"""Connect society-only missingness comparisons to original, contribution and draw tables."""

import json
from dataclasses import asdict
from itertools import batched
from statistics import mean

from research_methods.completion import Population, typed_identity
from research_methods.completion_analysis import Analysis, CompletionRange, bound_basis
from research_methods.completion_groups import event_frontier, validation_frame
from research_methods.results import save_results

from grammosaic.data.observation_units import SOCIETY

from .identification_views import range_items
from .prediction_codes import check_level
from .sample_views import _csv, _json, _out

_GROUP_METHODS = {
    "multilevel": "整组外推情景（多层二项模型）",
    "multilevel_shift": "整组外推情景（改变缺失组的事件概率）",
    "group_donor": "整组外推情景（同规模整组供体）",
}
_METHOD = {
    **_GROUP_METHODS,
    "observed": "只用原记录",
    "weighted": "按被记录机会加权",
    "donor": "供体多重插补",
    "conditional": "条件模型多重插补",
    "external": "另行生成的补值情景",
}
_LABELS = {
    "observed_share": "实测比例",
    "possible_min": "固定名单可能的最低比例",
    "possible_max": "固定名单可能的最高比例",
    "threshold": "待比较的比例",
    "to_reach": "达到该比例至少还需的事件数",
    "to_exceed": "超过该比例至少还需的事件数",
    "assumed_correlation": "假定的组内相关",
    "delta_log_odds": "缺失组事件对数优势的变化量",
    "holdout_groups": "整组留出的组数",
    "scored_groups": "得到预测的留出组数",
    "group_mae": "留出组实测与预测比例的平均绝对差",
    "simulation_attempts": "已知真值的模拟次数",
    "without_estimate": "模拟中无法估计的次数",
    "without_interval": "模拟中无区间的次数",
    "simulation_bias": "模拟估计偏差",
    "simulation_width": "模拟中可用区间的平均宽度",
    "coverage": "模拟中可用区间覆盖真值的比例",
    "delivered_coverage": "全部模拟中给出区间且覆盖真值的比例",
    "coverage_mcse": "给出且覆盖比例的模拟标准误",
    "eligible": "进入原始范围的社会",
    "known_inapplicable": "原记录中明确不适用",
    "minimum_applicable": "一份估计中最少有多少个社会适用",
    "maximum_applicable": "一份估计中最多有多少个社会适用",
    "changed_units": "改变假设后至少一次取值改变的社会",
    "changed_repetitions": "改变假设后取值不同的份数",
    "observed": "有记录",
    "missing": "原本缺值",
    "excluded": "范围外或不适用",
    "unit_count": "实际参与的社会",
    "members": "实际贡献条数",
    "completed": "每次补值的社会",
    "unsupported": "缺少支持",
    "completed_sets": "补全份数",
    "observed_events": "原记录中符合条件的社会",
    "imputed_events": "每份补全中预计新增的符合条件社会数（平均）",
    "observed_weight_sum": "被记录者的分析权重之和",
    "within_sets": "有可用抽样方差的份数",
    "missing_variance_share": "补值不确定性占总方差的比例",
    "cluster_count": "估计误差时采用的组数",
    "first_clusters": "第一种分组的组数",
    "second_clusters": "第二种分组的组数",
    "cluster_cells": "两种分组的组合数",
    "adjustable": "假设能影响的社会",
    "within_variance": "补全内部方差均值",
    "between_variance": "补全之间的方差",
    "mcse_point": "重复补全的模拟标准误",
    "mass": "区间标称水平",
    "contrast_point": "合并前使用的尺度上的估计",
    "extrapolated": "依赖外推补值的社会",
    "predictor_gaps": "辅助条件缺少联合支持的社会",
    "group_gaps": "组别或组内条件缺少支持的社会",
    "outside_row_space": "预测中有模型项无法由训练资料识别的社会",
    "prior_extrapolated": "依靠先验补足不可识别方向的社会",
    "design_rank": "补全模型训练矩阵的秩",
    "design_columns": "补全模型训练矩阵的列数",
    "constant_columns": "训练与待预测记录共同恒定的居中列数",
    "failed": "失败次数",
    "numerator": "观察到的事件数",
    "denominator": "观察分母",
    "effective": "重要性抽样有效数",
    "distinct": "不同的参数抽样数",
    "point": "估计",
    "lower": "区间下端",
    "upper": "区间上端",
}
_REASON = {
    "insufficient_observed_groups": "同层实测组不足两组",
    "insufficient_same_size_groups": "同层同规模实测组不足两组",
    "mixed_group_incompatible_with_perfect_dependence": "实测组内有不同结果，与完全相关假设冲突",
    "no_observed_group": "分组在训练资料中缺席或未知",
    "absent_auxiliary_pattern": "辅助资料缺失方式没有可比记录",
    "unseen_level": "辅助变量取值缺少参照",
    "unseen_combination": "没有同时满足这些条件的记录",
    "outside_joint_hull": "超出共同取值范围",
    "unseen_group_combination": "没有同组且符合这些类别条件的记录",
    "outside_group_hull": "超出同组同条件记录的联合取值范围",
    "outside_training_row_space": "训练资料无法识别该预测所需的模型项",
    "missing_predictor": "辅助测量缺失",
    "missing_group": "缺少分组",
    "insufficient_cell_donors": "同组供体不足",
    "insufficient_donors": "供体不足",
    "zero_chance": "该组没有观测",
    "unknown_chance": "缺少被记录的机会",
    "insufficient_target_variation": "已知记录不能支持类别差异的估计",
    "no_residual_scale": "已知值不能确定残差尺度",
}


def society_frame(record, *, kind, levels=()):
    """Use the eligible prediction_frame. Joint members alone cannot recover the gaps."""
    if record["unit"] != SOCIETY or record["population"] != "eligible":
        raise ValueError("Use an eligible society target. Keep language outcomes observation-only.")
    key, target = record["unit_key"], record["target_key"]
    levels = tuple(levels)
    markers = record["audit"].get("summary", {}).get("source_missing_markers", ())
    column = record.get("measurements", {}).get(record.get("target_column"), {})
    for level in levels:
        check_level(level, column, markers)
    rows = []
    statuses = {r["unit_id"]: r for r in record["audit"]["statuses"]}
    for value in record["rows"]:
        status = statuses[value[key]]
        rows.append(
            {
                **value,
                "status": "observed" if value[target] is not None else "missing",
                "target_status": status["target"],
                "source_applicability": status.get("applicability"),
                "exclusion_reasons": status.get("reasons", []),
                **{f"status.{k}": v for k, v in status["predictors"].items()},
            }
        )
    for i, entry in enumerate(record["audit"]["exclusions"]):
        rows.append(
            {
                key: entry.get("unit_id") or f"excluded.{i}",
                "object_key": entry.get("object_key"),
                "status": {
                    "not_applicable": "inapplicable",
                    "multiple_observations": "unresolved",
                    "category_eligibility_unknown": "unresolved",
                }.get(entry.get("status"), "excluded"),
                "target_status": entry.get("status"),
                "source_applicability": entry.get("applicability"),
                "exclusion_reasons": entry.get("reasons"),
            }
        )
    return Population.from_rows(rows, kind=kind, levels=levels, target=target, key=key)


def _link(name, role, note, rows=None):
    return dict(role=role, note=note, source=dict(file=name, rows=rows))


def _prediction_fields(scenario, key):
    check = scenario.details.get("prediction_support", {}).get(key)
    if not check:
        return {}
    return dict(
        predictor_issue=_REASON.get(check["predictor_issue"]),
        group_issue=_REASON.get(check["group_issue"]),
        row_space_residual=check["row_space_residual"],
        unidentified_terms="、".join(t["label"] for t in check["outside_terms"]),
        extrapolated=key in scenario.details["extrapolation"] and key not in scenario.unsupported,
    )


def _typed_codes(frame):
    """A blank CSV cell means missing. Keep distinct scalar categories distinct."""
    return len({type(v) for v in frame.levels}) > 1 or any(
        isinstance(v, str) and not v.strip() for v in frame.levels
    )


def _saved_code(value, typed):
    if not typed or value is None:
        return value
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _contributions(analysis):
    scenario = analysis.scenario
    frame = scenario.population
    typed = _typed_codes(frame)
    included = set(analysis.included) if analysis.sets else set()
    for i, row in enumerate(analysis.members):
        key = row["unit_id"]
        p = scenario.chances.get(key)
        weight = row.get(analysis.design["weight"], 1.0)
        reason = scenario.unsupported.get(key)
        yield dict(
            member_id=row["member_id"],
            unit_id=key,
            original_row=frame.positions[key],
            label=frame.row(key).get("label"),
            observed=_saved_code(frame.values[key], typed),
            included=i in included,
            observed_applicable=analysis.is_applicable(frame.values[key])
            if frame.values[key] is not None
            else None,
            base_weight=weight,
            observation_probability=p,
            weight=(weight / p if p else weight) if i in included else None,
            reason=_REASON.get(reason, reason),
            **_prediction_fields(scenario, key),
            **{
                "field." + col: v
                for col, v in row.items()
                if col not in ("unit_id", "member_id")
                and (row["member_id"] != key or col not in frame.row(key))
            },
        )


def _repetitions(analysis):
    s = analysis.scenario
    typed = _typed_codes(s.population)
    for i, rep in enumerate(s.repetitions):
        for k, value in rep.values.items():
            donor = rep.donors.get(k)
            yield dict(
                repetition=i + 1,
                original_row=s.population.positions[k],
                unit_id=k,
                label=s.population.row(k).get("label"),
                imputed_value=_saved_code(value, typed),
                applicable=analysis.is_applicable(value),
                donor_unit=donor,
                donor_original_row=s.population.positions.get(donor),
            )


def _details(out, stem, analysis, originals):
    s = analysis.scenario
    frame = s.population
    yield _link(originals, "frame", "原始资料与适用范围")
    if s.method in _GROUP_METHODS:
        for role, note, keys in [
            ("observations", "原来有实测值的社会", frame.observed),
            ("recipients", "情景接收者的原始缺口", s.completed_keys),
            (
                "donors",
                "实际提供补值的社会",
                dict.fromkeys(k for d in s.repetitions for k in d.donors.values()),
            ),
        ]:
            if keys:
                yield _link(originals, role, note, [frame.positions[k] for k in keys])
    if analysis.included and analysis.sets:
        indices = [frame.positions[k] for k in analysis.included_keys]
        yield _link(originals, "members", "参与计算的原记录", indices)
    if s.unsupported:
        yield _link(
            originals, "unsupported", "没有支持的记录", [frame.positions[k] for k in s.unsupported]
        )
    if analysis.members:
        file = f"{stem}.members.csv"
        _csv(out / file, list(_contributions(analysis)))
        yield _link(file, "contributions", "贡献与权重")
    if analysis.sets:
        file = f"{stem}.estimates.json"
        _json(
            out / file,
            [
                dict(repetition=i + 1, **(dict(error=r) if isinstance(r, str) else asdict(r)))
                for i, r in enumerate(analysis.sets)
            ],
        )
        yield _link(file, "estimates", "每份估计与分母" if s.repetitions else "核对分母")
    for i, part in enumerate(batched(_repetitions(analysis), 25000), 1):
        name = f"{stem}.draws-{i}.csv"
        _csv(out / name, part)
        yield _link(name, "imputations", f"情景补值（第 {i} 表）")
    source = f"{stem}.design.json"
    _json(
        out / source,
        dict(
            levels=frame.levels,
            kind=frame.kind,
            key=frame.key,
            target=frame.target,
            csv_target_encoding="json_scalar" if _typed_codes(frame) else "plain",
            procedure=s.method,
            analysis=analysis.design,
            settings=s.details,
            unsupported=s.unsupported,
            exclusions=frame.exclusions,
            failures=[
                dict(repetition=i + 1, error=draw.error)
                for i, draw in enumerate(s.repetitions)
                if draw.error
            ],
        ),
    )
    yield _link(source, "design", "计算假设及诊断")


def _numbers(a):
    s = a.scenario
    f = s.population
    result = a.summary
    transformed = a.design["exponentiate"]
    point = result.get("transformed_estimate") if transformed else result["estimate"]
    interval = result.get("transformed_interval") if transformed else result["interval"]
    row = dict(
        point=point,
        eligible=len(f.values),
        observed=len(f.observed),
        missing=len(f.missing),
        excluded=len(f.exclusions),
        unit_count=len(a.included_keys) if a.sets else None,
        members=len(a.included) if a.sets else None,
        unsupported=len(s.unsupported),
        failed=result["failed"],
        completed=len(s.completed_keys),
        completed_sets=len(s.repetitions),
    )
    if transformed:
        row["contrast_point"] = result["estimate"]
    if interval is not None:
        row.update(lower=interval[0], upper=interval[1], mass=result["interval_mass"])
    if s.repetitions:
        for key in ("within_variance", "between_variance", "mcse_point", "missing_variance_share"):
            row[key] = result.get(key)
        row["within_sets"] = sum(
            not isinstance(r, str) and r.variance is not None and not r.problem for r in a.sets
        )
    # Number of groups is not recoverable from the reference degrees of freedom.
    if len(a.cluster_counts) == 1:
        row["cluster_count"] = a.cluster_counts[0]
    elif len(a.cluster_counts) == 3:
        row["first_clusters"], row["second_clusters"], row["cluster_cells"] = a.cluster_counts
    if s.method in _GROUP_METHODS:
        row.update(
            extrapolated=len(s.completed_keys),
            assumed_correlation=s.details.get("correlation"),
            delta_log_odds=s.details.get("log_odds"),
        )
    if s.method == "weighted" and a.sets and not a.design["custom"] and not a.design["contrast"]:
        row["observed_weight_sum"] = (
            sum(cell["weighted_denominator"] for cell in a.sets[0].counts)
            if not isinstance(a.sets[0], str)
            else None
        )
    if a.design["inapplicable"]:
        row["known_inapplicable"] = sum(not a.is_applicable(f.values[k]) for k in f.observed)
        if a.sets and not result["failed"]:
            n = len(a.included_keys)
            actual = [n - len(item.inapplicable_keys) for item in a.sets]
            row.update(minimum_applicable=min(actual), maximum_applicable=max(actual))
    if a.design["event"] is not None:
        row["observed_events"] = sum(a.is_event(v) for v in f.values.values())
        if s.repetitions and not any(d.error for d in s.repetitions):
            row["imputed_events"] = mean(
                sum(a.is_event(v) for v in d.values.values()) for d in s.repetitions
            )
    if s.details.get("shift") or s.details.get("log_odds"):
        row["adjustable"] = s.details["adjustable"]
    if delta := s.details.get("changed_draws"):
        row["changed_units"] = len(delta["by_unit"])
        row["changed_repetitions"] = delta["repetitions"]
    if s.method == "conditional":
        checks = s.details["prediction_support"]
        outside = {k for k, v in checks.items() if v["outside_terms"]}
        row.update(
            extrapolated=len(s.details["extrapolation"].keys() - s.unsupported.keys()),
            predictor_gaps=sum(bool(v["predictor_issue"]) for v in checks.values()),
            group_gaps=sum(bool(v["group_issue"]) for v in checks.values()),
            outside_row_space=len(outside),
            prior_extrapolated=len(outside - s.unsupported.keys()),
            design_rank=s.details.get("rank"),
            design_columns=s.details.get("columns"),
            constant_columns=len(s.details["omitted_columns"]),
        )
    if "effective_proposals" in (info := s.details.get("numerics", {})):
        row.update(effective=info["effective_proposals"], distinct=info["distinct_parameters"])
    if (
        s.method == "observed"
        and a.design["event"] is not None
        and a.sets
        and not isinstance(a.sets[0], str)
        and len(a.sets[0].counts) == 1
        and not a.design["weight"]
        and len(a.included) == len(a.included_keys)
    ):
        cell = a.sets[0].counts[0]
        row.update(numerator=cell["numerator"], denominator=cell["denominator"])
    return {k: v for k, v in row.items() if v is not None}


def _warnings(a):
    s = a.scenario
    if s.unsupported:
        yield (
            "membership",
            (
                "只针对有资料支持的部分，不能直接推广到全部社会。"
                if a.design["allow_partial"]
                else "有社会缺少支持，未估计完整总体。"
            ),
        )
    if a.design["inapplicable"]:
        yield (
            "membership",
            "按每份取值重新判断哪些社会适用。原始范围和进入比例分母的社会数分别记录。",
        )
    if s.details.get("omitted_support"):
        yield "membership", "筛选舍弃了对部分社会缺少支持的变量。请核对是否可以放宽这些比较条件。"
    if s.method in _GROUP_METHODS:
        yield (
            "prediction",
            "整组外推依赖可比性假设，补值不能作为独立实测证据。" + s.details["rationale"],
        )
    if s.method == "conditional":
        checks = s.details["prediction_support"]
        if problem := s.details.get("problem"):
            yield "calculation", _REASON.get(problem, problem)
        if any(v["group_issue"] for v in checks.values()):
            yield "membership", "部分社会缺少相同组别或组内条件的参照，详见贡献与权重表。"
        if any(
            (v["predictor_issue"] or v["group_issue"]) and k not in s.unsupported
            for k, v in checks.items()
        ):
            yield "prediction", "部分补值超出辅助变量或组内条件的联合取值范围，依赖模型外推。"
        for inferred in (False, True):
            terms = list(
                dict.fromkeys(
                    term["label"]
                    for k, v in checks.items()
                    if (k not in s.unsupported) == inferred
                    for term in v["outside_terms"]
                )
            )
            if terms:
                labels = "、".join(terms[:5]) + ("等" if len(terms) > 5 else "")
                action = "已按指定先验外推。" if inferred else "相应社会没有补值。"
                yield "prediction", f"训练资料无法识别涉及 {labels} 的部分预测方向。{action}"
        if omitted := s.details["omitted_columns"]:
            names = "、".join(term["label"] for term in omitted[:5])
            yield "calculation", f"{names} 等列在训练与待预测记录上共同恒定，居中后为零。"
    if s.details.get("log_odds") and not s.details.get("adjustable"):
        yield "calculation", "没有社会能因这次调整而改变事件概率，结果相同不能说明估计稳健。"
    if s.details.get("numerics", {}).get("few_effective_proposals"):
        yield "calculation", "有效候选抽样数少于补全份数，需复查数值精度和参数不确定性。"
    if a.summary["failed"]:
        yield "point", "存在计算失败的补全，未单独合并成功的结果。"
    if a.summary["status"] == "point_only":
        issues = {r.problem for r in a.sets if not isinstance(r, str) and r.problem}
        reasons = {
            "insufficient_groups": "有一种分组只剩一组，无法用组间差异估计误差。",
            "insufficient_cell_support": (
                "至少一个参与比较的分组只有一个独立单位，无法估计这一组的抽样波动。"
            ),
            "ambiguous_response_cluster": "同一原记录跨越多个组，无法把记录机会的校正分配到各组。",
            "unlinked_repeated_outcome": "同一观测被重复使用，两种分组都没有保留这种联系。",
            "missing_cluster": "部分记录缺少用于估计误差的组别。",
            "missing_or_crossed_cluster": "部分记录的组别缺失或同一原记录被分在不同组。",
            "invalid_sampling_variance": "按当前分组未能得到可靠的正方差，不能把误差当成零。",
        }
        detail = "".join(reasons.get(k, "") for k in sorted(issues))
        yield "interval", (detail or "抽样方差或相关分组缺乏支持。") + "只展示点估计。"


def _scope(a):
    s = a.scenario
    if s.method == "weighted":
        return "只用有记录的社会，依照被记录的机会调整其贡献。"
    if s.method == "observed" or not s.population.missing:
        return "只使用有记录的社会。"
    if s.unsupported and not a.design["allow_partial"]:
        return "没有为缺少支持的社会推断结果。"
    return "补值只用于本方案的计算，原始记录保持不变。"


def _target_members(analysis):
    """Match contributions by identity. Row order and descriptive columns are immaterial."""
    design = analysis.design
    fields = {"unit_id", *design["terms"]}
    fields.update(design[k] for k in ("strata", "weight") if design[k])
    if design["difference"]:
        fields.add(design["difference"][0])
    return {
        r["member_id"]: r if design["custom"] else {k: r.get(k) for k in fields}
        for r in analysis.members
    }


def _frontier(a, threshold):
    p = a.scenario.population
    if len(a.members) != len(p.values) or any(
        a.design[k]
        for k in ("weight", "contrast", "difference", "custom", "strata", "inapplicable")
    ):
        raise ValueError("Tipping counts require an equal-society binary share")
    values = event_frontier(p, event=a.design["event"], threshold=threshold)
    return dict(
        observed_share=values["observed_share"],
        possible_min=values["lower"],
        possible_max=values["upper"],
        threshold=threshold,
        to_reach=values["minimum_events_to_reach"],
        to_exceed=values["minimum_events_to_exceed"],
    )


def _holdout(a, check):
    s = a.scenario
    p = s.population
    settings = check["settings"]
    expected = dict(
        group=check["group"],
        event=settings["event"],
        strata=list(settings.get("strata", ())),
        seed=settings["seed"],
        imputations=settings.get("imputations", 30),
    )
    if s.method != "group_donor":
        expected.update(
            correlation=settings.get("correlation", 0.5),
            log_odds=settings.get("sensitivity_log_odds", 0)
            if s.method == "multilevel_shift"
            else 0,
        )
    folds = check["folds"]
    if (
        check["key"] != p.key
        or check["target"] != p.target
        or set(check["unobserved"]) != set(p.missing)
        or check["exclusions"] != p.exclusions
        or check["levels"] != [(type(v).__name__, v) for v in p.levels]
        or any(s.details[k] != v for k, v in expected.items())
        or type(s.details["event"]) is not type(settings["event"])
        or sorted(k for f in folds for k in f["test"]) != sorted(p.observed)
        or check["frame"]
        != validation_frame(
            p, group=expected["group"], strata=expected["strata"], purge_links=check["purge_links"]
        )
    ):
        raise ValueError("Use group holdouts for the same society frame and model")
    errors = [
        abs(f["methods"][s.method]["share_error"])
        for f in folds
        if "share_error" in f["methods"][s.method]
    ]
    return dict(
        holdout_groups=len(folds),
        scored_groups=len(errors),
        group_mae=mean(errors) if errors else None,
    )


def write_completions(
    analyses: dict[str, Analysis],
    *,
    title,
    unit,
    bounds=None,
    notes=None,
    threshold=None,
    group_validation=None,
    calibration_by_method=None,
    directory="outputs",
    prefix="completion",
    references=(),
):
    """Compare a single frame, keeping bounds separate from sampling uncertainty."""
    if not analyses:
        raise ValueError("Provide a named society comparison")
    base = next(iter(analyses.values()))
    frame = base.scenario.population
    if not frame.rows:
        raise ValueError("Provide the original records, including excluded societies")
    if any(a.scenario.population != frame for a in analyses.values()):
        raise ValueError("Use one original society frame for a comparison")
    # Outcome coding and the contribution axis define the comparison. Changing
    # matching rules or variance clusters does not change the estimand.
    identity = (
        "event_codes",
        "inapplicable_codes",
        "difference",
        "strata",
        "standard",
        "weight",
        "terms",
        "contrast",
        "link",
        "exponentiate",
        "custom",
    )
    target_members = _target_members(base)
    for a in analyses.values():
        scenario = a.scenario
        if scenario.method in _GROUP_METHODS and typed_identity(
            scenario.details["event"]
        ) != typed_identity(a.design["event"]):
            raise ValueError("Use the modeled event when presenting group shifts and validation")
        if (
            a.estimand != base.estimand
            or any(typed_identity(a.design[k]) != typed_identity(base.design[k]) for k in identity)
            or typed_identity(_target_members(a)) != typed_identity(target_members)
        ):
            raise ValueError("Compare the same estimand, coding, scale and contributions")
    if any(b.target != base.estimand for b in (bounds or {}).values()):
        raise ValueError("Use a range for the same estimand")
    for b in (bounds or {}).values():
        if isinstance(b, CompletionRange) and (
            b.population != frame or b.basis != bound_basis(base)
        ):
            raise ValueError("Use an attainable range from this population and contribution design")
    if notes and set(notes) - analyses.keys():
        raise ValueError("Attach notes to a named scenario")
    frontier = _frontier(base, threshold) if threshold is not None else {}
    if set(calibration_by_method or {}) - analyses.keys():
        raise ValueError("Attach simulation checks to a named scenario")
    out = _out(directory, prefix)
    if group_validation is not None:
        if not any(a.scenario.method in _GROUP_METHODS for a in analyses.values()):
            raise ValueError("Supply whole-group analyses for this check")
        validation_file = prefix + ".holdouts.json"
        _json(out / validation_file, group_validation)
    originals = prefix + ".originals.csv"
    original_rows = frame.rows
    if _typed_codes(frame):
        original_rows = [
            {
                **row,
                frame.target: _saved_code(
                    frame.values.get(row[frame.key], row.get(frame.target)), True
                ),
            }
            for row in frame.rows
        ]
    _csv(out / originals, original_rows)
    items = []
    rows = []
    table = prefix + ".summary.json"
    for i, (label, a) in enumerate(analyses.items()):
        s = a.scenario
        row = _numbers(a)
        row.update(frontier)
        extra = []
        diagnostics = list(_warnings(a))
        if frontier and frontier["to_exceed"] is None:
            text = "达不到" if frontier["to_reach"] is None else "至多达到"
            diagnostics.append(("membership", f"即使所有缺口都符合事件条件，也{text}指定比例。"))
        if group_validation is not None and s.method in _GROUP_METHODS:
            row.update(_holdout(a, group_validation))
            extra.append(_link(validation_file, "holdouts", "逐组遮盖、训练、排除及真值评分"))
        if (c := (calibration_by_method or {}).get(label)) is not None:
            if not c.get("procedure") or typed_identity(c["procedure"]) != typed_identity(
                a.summary["procedure"]
            ):
                raise ValueError("Use simulation checks from the same procedure and settings")
            if c["estimand"] != a.estimand or c["nominal"] != a.summary["interval_mass"]:
                raise ValueError("Use simulation checks for the same target and interval mass")
            file = f"{prefix}-{i + 1}.calibration.json"
            _json(out / file, c)
            extra.append(_link(file, "calibration", "已知真值的模拟检验"))
            row.update(
                simulation_attempts=c["attempts"],
                without_estimate=c["without_estimate"],
                without_interval=c["without_interval"],
                simulation_bias=c["bias"]["mean"],
                simulation_width=c["width"]["mean"],
                coverage=c["coverage"]["mean"],
                delivered_coverage=c["delivered_and_covered"]["mean"],
                coverage_mcse=c["delivered_and_covered"]["mcse"],
            )
        row = {k: v for k, v in row.items() if v is not None}
        rows.append({**row, "analysis_scale": a.summary, "scenario": s.method, "label": label})
        note = (notes or {}).get(label)
        interval = (
            "合并每份估计的抽样方差和各份估计之间的变动。"
            if s.repetitions
            else "单次估计的抽样区间。"
        )
        if grouping := a.design["cluster"]:
            names = {"language": "语言", "society": "社会", "area": "地区", "family": "语系"}
            if isinstance(grouping, tuple):
                first, second = (names.get(c, c) for c in grouping)
                interval += f"同时考虑同一{first}和同一{second}内的关联，重合部分只计一次。"
            else:
                interval += f"按{names.get(grouping, grouping)}分组估计误差。"
        items.append(
            dict(
                key=label,
                label=label,
                kind="society_completion",
                unit=unit,
                target=a.estimand,
                contrast=note,
                source=dict(file=table, pointer=f"/{i}"),
                fields={k: k for k in row},
                labels={k: _LABELS[k] for k in row},
                point_status="reported" if "point" in row else "not_estimable",
                interval_status="reported" if "lower" in row else "unavailable",
                interval_method=interval if "lower" in row else None,
                method=_METHOD[s.method],
                scope=_scope(a),
                relations=[*_details(out, f"{prefix}-{i + 1}", a, originals), *extra],
                diagnostics=[dict(affects=k, message=msg) for k, msg in diagnostics],
                references=[*a.references, *references],
            )
        )
    if bounds:
        items.extend(range_items(out, prefix, frame.rows, originals, bounds, unit, references))
    _json(out / table, rows)
    return save_results(out / (prefix + ".science.json"), title=title, items=items)
