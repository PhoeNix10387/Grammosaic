"""Optional presentation of a research_methods.evaluation result inside a code run."""

import csv
import json
import re
from pathlib import Path

from research_methods.evaluation import SCORE_SUPPORT_FIELDS
from research_methods.method_references import method_references
from research_methods.results import save_results


def _table(path, records):
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)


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
    if not re.fullmatch(r"[\w-]+", prefix):
        raise ValueError("Use a plain prefix")
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    task = result["task"]
    unit = {"language": "语言", "society": "社会"}.get(
        task["observation_unit"], task["observation_unit"]
    )
    count_unit = {"language": "种语言", "society": "个社会"}.get(
        task["observation_unit"], "个观察单位"
    )
    procedure = {
        "leave_one_out": "逐一留出预测",
        "leave_family_out": "按语系留出",
        "leave_area_out": "按地区留出",
    }.get(task["holdout"], task["holdout"])
    if result["direction"] != "candidate_minus_baseline":
        raise ValueError("Expected candidate-minus-baseline scores")
    table = f"{prefix}.csv"
    details = f"{prefix}-points.csv"
    chart = f"{prefix}.view.json"
    estimates, points, selections, items = [], [], [], []
    docs = sources or {}
    for i, (name, pair) in enumerate(result["comparisons"].items()):
        if name == baseline:
            raise ValueError("Give candidates and baseline distinct labels")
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
            record["observation_json"] = json.dumps(
                {k: record[k] for k in ("observation_key", "observed", "fold", "candidate_fold")},
                ensure_ascii=False, allow_nan=False, default=lambda scalar: scalar.item(),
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
                evaluation_unit=task["observation_unit"],
                count=pair["count"],
                direction=result["direction"],
                metric=result["quantity"],
                baseline_total=result["baseline_total"],
                candidate_total=result["baseline_total"] + delta,
                difference=delta,
                paired_se=se,
                minus_one_se=delta - se if se is not None else None,
                plus_one_se=delta + se if se is not None else None,
                baseline_method=result["baseline_method"],
                candidate_method=pair["method"],
                baseline_review=len(pair["review"]["baseline"]),
                candidate_review=len(pair["review"]["candidate"]),
            )
        )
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
        refs = []
        if "psis_loo" in (result["baseline_method"], pair["method"]):
            refs = method_references("loo", "psis")
        items.append(
            dict(
                key=name,
                label=name,
                kind="prediction_comparison",
                target=task["outcome"],
                unit="对数预测密度之和的差（ELPD 差）",
                contrast=f"{name} 减去 {baseline}",
                scope=f"{task['population']}。{procedure}，按{unit}计算。{task['scale']}。",
                method="正数表示候选对留出资料的预测总分较高。标准误按观察单位独立计算。",
                source=dict(file=table, rows=[i]),
                diagnostics=restricted,
                references=refs,
                fields=dict(point="difference", se="paired_se", unit_count="count"),
                relations=[
                    dict(role="contributions", source=dict(file=details, rows=indices)),
                    dict(role="figure", source=dict(file=chart)),
                    *[
                        dict(role="score", source=docs[k], note=k)
                        for k in (baseline, name)
                        if k in docs
                    ],
                ],
            )
        )
    if estimates:
        _table(out / table, estimates)
        _table(out / details, points)
        bars = estimates[0]["paired_se"] is None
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
                f"对同一批 {len(indices)} {count_unit}{procedure}，"
                f"用每项的预测总分减去“{baseline}”的总分。"
                "正数表示候选的留出预测总分较高。"
                + ("" if bars else f"线段向两侧各延伸一个配对标准误，按{unit}相互独立计算。")
                + ("部分预测需复核，详见各项诊断。" if needs_review else "")
            ),
        )
        with (out / chart).open("x", encoding="utf-8") as stream:
            json.dump(view, stream, ensure_ascii=False, allow_nan=False)
    if side := result["side_by_side"]:
        dest = f"{prefix}-separate.json"
        with (out / dest).open("x", encoding="utf-8") as stream:
            json.dump(
                dict(baseline=task, candidates=list(side.values())), stream, ensure_ascii=False
            )
        labels = dict(
            scale="计量尺度",
            observation_unit="观察单位",
            outcome="结果定义",
            population="目标总体",
            members="观察对象",
            observations="实际取值",
            holdout="留出方式",
            fold_members="分组成员",
        )
        for pos, (name, entry) in enumerate(side.items()):
            reason = "、".join(labels.get(k, k) for k in entry["differences"])
            items.append(
                dict(
                    key=name,
                    label=name,
                    kind="separate_target",
                    scope=f"与“{baseline}”的{reason}不同，单独查看，不计算分差。",
                    target=entry["task"]["outcome"],
                    source=dict(file=dest, pointer=f"/candidates/{pos}"),
                    fields=dict(unit_count="count"),
                    relations=[dict(role="design", source=dict(file=dest, pointer="/baseline"))],
                )
            )
    if items:
        return save_results(out / f"{prefix}.science.json", title=title, items=items)
