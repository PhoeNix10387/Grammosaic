"""Optional presentation of a research_methods.evaluation result inside a code run."""

import json

from research_methods.evaluation import SCORE_SUPPORT_FIELDS
from research_methods.method_references import method_references
from research_methods.results import save_results

from .sample_views import _csv, _json, _out

_AXES = {
    "area": "地区",
    "family": "语系",
    "language": "语言",
    "society": "社会",
    "linked_languages": "关联语言",
    "source_works": "来源文献",
}
_DIFFERENCES = {
    "scale": "计量尺度不同",
    "observation_unit": "观察单位不同",
    "outcome": "结果定义不同",
    "population": "目标总体不同",
    "members": "评分对象不同",
    "observations": "实际取值不同",
    "holdout": "留出方式不同",
    "fold_members": "各轮测试成员不同",
    "training_members": "各轮训练成员不同",
    "training_unknown": "无法核实训练成员是否一致",
    "information": "预测时可用的信息不同",
    "weights": "请先核对评分权重，本项比较仅支持每个对象等权计一次",
    "no_evaluation": "至少一方没有可评分的观察",
}
_SUPPORT = {
    "design": ("design", "留出与排除规则"),
    "folds": ("folds", "各轮训练、测试、另行排除及训练中缺少同组记录的成员"),
    "ineligible": ("untested", "无法评分的成员及原因"),
    "training_only": ("training", "只参与训练的成员及实测值"),
}


def _procedure(task, entry):
    if not (support := entry.get("refit_support")):
        return {
            "leave_one_out": "逐一留出预测",
            "leave_family_out": "按语系留出",
            "leave_area_out": "按地区留出",
        }.get(task["holdout"], task["holdout"])
    design = support["design"]
    blocks = design["blocks"]
    within = "和".join(_AXES.get(k, k) for k in design["within"])
    if blocks:
        label = f"按{_AXES.get(blocks[0], blocks[0])}整组留出"
    else:
        label = f"在各{within}内分层留出" if within else "按观察单位留出"
    if within:
        label += f"，要求训练中有相同{within}的记录"
    removed = [*blocks[1:], *design["purge_links"]]
    if removed:
        axes = "或".join(_AXES.get(k, k) for k in removed)
        label += f"，另从训练中排除与留出对象共享{axes}的记录"
    return label


def _encode(value):
    # Preserve typed identifiers, including NumPy scalars from the original frame.
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        default=lambda scalar: scalar.item(),
    )


def _write_folds(path, entries):
    """Store each distinct audit once, including when several candidates share it."""
    audits, index = {}, {}
    for label, entry in entries.items():
        if support := entry.get("refit_support"):
            position = audits.setdefault(_encode(support), len(audits))
            index[label] = position, tuple(k for k in _SUPPORT if support.get(k))
    if audits:
        with path.open("x", encoding="utf-8") as stream:
            stream.write("[")
            for i, audit in enumerate(audits):
                if i:
                    stream.write(",")
                stream.write(audit)
            stream.write("]")
    return index


def _evidence(baseline, name, docs, folds, index, methods):
    relations = []
    grouped = {}
    for label in (baseline, name):
        if label in docs:
            relations.append(dict(role="score", source=docs[label], note=label))
        if label in index:
            grouped.setdefault(index[label], []).append(label)
    for (position, keys), labels in grouped.items():
        for key in keys:
            role, note = _SUPPORT[key]
            relations.append(
                dict(
                    role=role,
                    source=dict(file=folds, pointer=f"/{position}/{key}"),
                    note=f"{'、'.join(labels)}的{note}",
                )
            )
    refs = []
    if "psis_loo" in methods:
        refs.extend(method_references("loo", "psis"))
    if grouped:
        refs.extend(method_references("blocked-validation", "prediction-leakage"))
    return relations, refs


def write_score_comparison(
    result,
    *,
    baseline,
    title,
    prefix="evaluation",
    directory="outputs",
    sources=None,
    glottocodes=None,
):
    """Save the available comparisons, with both sides' diagnostics and selectable records.

    Input names are the intended display labels. sources, if supplied, maps these names to
    original result locations (file, optional run_id and selector). No estimation takes place.
    """
    out = _out(directory, prefix)
    task = result["task"]
    unit = {"language": "语言", "society": "社会"}.get(
        task["observation_unit"], task["observation_unit"]
    )
    count_unit = {"language": "种语言", "society": "个社会"}.get(
        task["observation_unit"], "个观察单位"
    )
    procedure = _procedure(task, result)
    if result["direction"] != "candidate_minus_baseline":
        raise ValueError("Expected candidate-minus-baseline scores")
    candidates = {**result["comparisons"], **result["side_by_side"]}
    if baseline in candidates:
        raise ValueError("Give candidates and baseline distinct labels")
    table = f"{prefix}.csv"
    details = f"{prefix}-points.csv"
    chart = f"{prefix}.view.json"
    folds = f"{prefix}-folds.json"
    index = _write_folds(out / folds, {baseline: result, **candidates})
    estimates, points, selections, items = [], [], [], []
    docs = sources or {}
    weighting = "每个评分对象等权计一次，汇总逐项边际预测密度的自然对数。"
    for i, (name, pair) in enumerate(result["comparisons"].items()):
        first = len(points)
        for p in pair["pointwise"]:
            record = dict(
                candidate_label=name,
                baseline_label=baseline,
                evaluation_unit=task["observation_unit"],
                observation_key=p["key"],
                observed=p["y"],
                fold=p["fold"],
                candidate_fold=p["candidate_fold"],
                baseline=p["baseline"],
                candidate=p["candidate"],
                difference=p["difference"],
            )
            # CSV text alone cannot distinguish a code like "1" from the number 1.
            record["observation_json"] = _encode(
                {k: record[k] for k in ("observation_key", "observed", "fold", "candidate_fold")}
            )
            if glottocodes is not None:
                record.update(glottocode=glottocodes.get(p["key"]))
            for side in ("baseline", "candidate"):
                for col in SCORE_SUPPORT_FIELDS:
                    record[f"{side}_{col}"] = p[side + "_support"].get(col)
            points.append(record)
        indices = list(range(first, len(points)))
        delta = pair["total"]
        se = pair["paired_se"]
        estimates.append(
            dict(
                candidate=name,
                baseline=baseline,
                outcome=task["outcome"],
                scale=task["scale"],
                population=task["population"],
                holdout=task["holdout"],
                procedure=procedure,
                evaluation_unit=task["observation_unit"],
                count=pair["count"],
                direction=result["direction"],
                metric=result["quantity"],
                baseline_total=result["baseline_total"],
                candidate_total=result["baseline_total"] + delta,
                difference=delta,
                baseline_method=result["baseline_method"],
                candidate_method=pair["method"],
                baseline_review=len(pair["review"]["baseline"]),
                candidate_review=len(pair["review"]["candidate"]),
            )
        )
        method = "正数表示候选对留出资料的预测总分较高。"
        fields = dict(point="difference", unit_count="count")
        if se is not None:
            estimates[-1].update(paired_se=se, minus_one_se=delta - se, plus_one_se=delta + se)
            fields["se"] = "paired_se"
            method += "标准误按观察单位独立计算。"
        selections.append(
            dict(
                id=f"contrast:{i}",
                label=f"{name} 与 {baseline}",
                unit="预测总分之差",
                sources=[
                    dict(artifact_name=table, row_indices=[i]),
                    dict(
                        artifact_name=details,
                        row_indices=indices,
                        sample_members=True,
                        member_unit=unit,
                    ),
                ],
            )
        )
        restricted = []
        for side, label in [("baseline", baseline), ("candidate", name)]:
            keys = set(pair["review"][side])
            if keys:
                restricted.append(
                    dict(
                        affects="prediction",
                        message=(
                            f"“{label}”有 {len(keys)} 项预测需要复核，请查看诊断后再解释分差。"
                        ),
                        source=dict(
                            file=details,
                            rows=[j for j in indices if points[j]["observation_key"] in keys],
                        ),
                    )
                )
        evidence, refs = _evidence(
            baseline, name, docs, folds, index, (result["baseline_method"], pair["method"])
        )
        items.append(
            dict(
                key=name,
                label=name,
                kind="prediction_comparison",
                target=task["outcome"],
                unit="对数预测密度之和的差（ELPD 差）",
                contrast=f"{name} 减去 {baseline}",
                scope=f"{task['population']}。{procedure}，按{unit}计算。{task['scale']}。",
                method=method,
                weighting=weighting,
                source=dict(file=table, rows=[i]),
                diagnostics=restricted,
                references=refs,
                fields=fields,
                relations=[
                    dict(role="contributions", source=dict(file=details, rows=indices)),
                    dict(role="figure", source=dict(file=chart)),
                    *evidence,
                ],
            )
        )
    if estimates:
        _csv(out / table, estimates)
        _csv(out / details, points)
        bars = any("paired_se" not in entry for entry in estimates)
        config = dict(
            kind="bar" if bars else "point_interval",
            source=dict(artifact_name=table),
            x="candidate",
            y="difference",
            x_label="候选",
            row_unit="一次配对比较",
            y_label="预测总分差（ELPD 差）",
            measure=dict(
                unit="difference",
                decimals=2,
                focal="候选方案",
                reference=baseline,
                estimate="预测总分差",
                interval=None if bars else "standard_error",
                scope=(
                    f"{procedure}，对同一批 {len(indices)} {count_unit} 评分。"
                    "正数表示候选方案预测得更好。"
                ),
            ),
            denominator_columns=[],
        )
        if not bars:
            config.update(lower="minus_one_se", upper="plus_one_se")
        needs_review = any(entry["diagnostics"] for entry in items)
        view = dict(
            title=title,
            primary=True,
            chart=config,
            selections=selections,
            description=(
                f"{procedure}，对同一批 {len(indices)} {count_unit} 评分。"
                f"用每项的预测总分减去“{baseline}”的总分。"
                "正数表示候选的留出预测总分较高。"
                + ("" if bars else f"线段向两侧各延伸一个配对标准误，按{unit}相互独立计算。")
                + ("部分预测需复核，详见各项诊断。" if needs_review else "")
            ),
        )
        _json(out / chart, view)
    if side := result["side_by_side"]:
        dest = f"{prefix}-separate.json"
        base = dict(
            name=baseline,
            task=task,
            procedure=procedure,
            method=result["baseline_method"],
            count=result.get("baseline_count"),
            total=result["baseline_total"],
        )
        separate = []
        for pos, (name, entry) in enumerate(side.items()):
            condition = _procedure(entry["task"], entry)
            separate.append(
                dict(
                    name=name,
                    procedure=condition,
                    **{k: v for k, v in entry.items() if k != "refit_support"},
                )
            )
            reason = "，".join(_DIFFERENCES.get(k, k) for k in entry["differences"])
            evidence, refs = _evidence(
                baseline, name, docs, folds, index, (base["method"], entry["method"])
            )
            items.append(
                dict(
                    key=name,
                    label=name,
                    kind="separate_target",
                    scope=f"“{baseline}”采用{procedure}。本项采用{condition}。{reason}，不计算分差。",
                    target=entry["task"]["outcome"],
                    weighting=None if "weights" in entry["differences"] else weighting,
                    source=dict(file=dest, pointer=f"/candidates/{pos}"),
                    fields=dict(unit_count="count", total="total"),
                    labels=dict(unit_count="评分对象数", total="本项对数预测总分"),
                    point_status="not_estimable" if entry["total"] is None else None,
                    references=refs,
                    relations=[
                        dict(
                            role="design",
                            source=dict(file=dest, pointer="/baseline"),
                            note=f"“{baseline}”的任务、评分对象数与总分",
                        ),
                        *evidence,
                    ],
                )
            )
        _json(out / dest, dict(baseline=base, candidates=separate))
    if items:
        return save_results(out / f"{prefix}.science.json", title=title, items=items)
