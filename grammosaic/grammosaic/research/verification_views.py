"""Expose source-check plans as scientific readings without adopting any hypothetical value."""

from dataclasses import asdict
from fractions import Fraction

from research_methods.results import save_results
from research_methods.sampling import frame_records

from .sample_views import _csv, _json, _out


def _numbers(value):
    if isinstance(value, Fraction):
        return float(value)
    if isinstance(value, dict):
        return {k: _numbers(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_numbers(v) for v in value]
    return value


def write_checks(
    frame, study, plans, *, title, unit, cost_unit, directory="outputs", prefix="checks", **options
):
    """Map labels to tuples of Check objects using a common domain and optional joint model."""
    frame = frame_records(frame)
    if not plans or not frame or not cost_unit.strip():
        raise ValueError("Provide the original frame, check plans and a common cost unit")
    out = _out(directory, prefix)
    originals, table = prefix + ".members.csv", prefix + ".json"
    _csv(out / originals, frame)
    items, results = [], []
    for i, (label, checks) in enumerate(plans.items()):
        checks = tuple(checks)
        result = study.assess(*checks, **options)
        positions = result["rows"]
        if positions and max(positions) >= len(frame):
            raise ValueError("Check locations must refer to the supplied original frame")
        outcomes = result["outcomes"]
        summary = dict(
            cost=result["cost"],
            answers=len(outcomes),
            resolved=sum(o["direction"] != "unresolved" for o in outcomes),
            newly_decisive=result["newly_decisive"],
            threshold=result["threshold"],
            repeated=len(result["repeated_keys"]),
            fixed=len(result["fixed_keys"]),
            undefined=result["before"]["undefined"],
        )
        if result["explanations_separated"] is not None:
            summary["separated"] = result["explanations_separated"]
        if result["guaranteed_gain"] is not None:
            summary["gain"] = result["guaranteed_gain"]
            summary.update(
                before_lower=result["before"]["lower"], before_upper=result["before"]["upper"]
            )
            if len(checks) > 1:
                summary["additional"] = result["gain_over_best_single"]
        if result["expected_gain"] is not None:
            summary["expected"] = result["expected_gain"]
        results.append(
            {
                **summary,
                "cost_unit": cost_unit,
                "detail": result,
                "facts": [
                    asdict(u) for u in study.domain.unknowns if any(u.key in c.keys for c in checks)
                ],
            }
        )
        relations = [
            dict(
                role="design",
                note="各项查证结果会怎样改变判断",
                source=dict(file=table, pointer=f"/{i}/detail/outcomes"),
            ),
            dict(
                role="design",
                note="来源、条件与核查记录",
                source=dict(file=table, pointer=f"/{i}/detail"),
            ),
        ]
        if positions:
            relations.append(
                dict(
                    role="uncertain",
                    note="待核实的原记录",
                    source=dict(file=originals, rows=positions),
                )
            )
        labels = dict(
            cost=f"查证成本（{cost_unit}）",
            answers="可行回答组合",
            resolved="查后可判定与阈值关系的组合",
            newly_decisive="原先无法判断、查后能判断的组合",
            separated="能区分备选解释的组合",
            threshold="判断阈值",
            before_lower="核查前下限",
            before_upper="核查前上限",
            repeated="已知或多处涉及的事实数",
            fixed="已采用的事实数",
            undefined="无法计算的情形数",
            additional=f"比本组最佳单项多保证缩窄（{unit}）",
            gain=f"至少缩窄（{unit}）",
            expected=f"模型下平均缩窄（{unit}）",
        )
        note = "以取得可采用的证据为前提。组合数不代表概率，查不到时范围不变。"
        if result["guaranteed_gain"] is None:
            note += " 部分情形下无法计算，不能保证缩窄范围。"
        if result["model"]:
            note += " 概率假设为" + result["model"] + "。"
        if result["repeated_keys"]:
            note += " 多次涉及同一事实只计一次信息，查证成本按实际行动累加。"
        items.append(
            dict(
                key=label,
                label=label,
                kind="source_check",
                unit=unit,
                target=result["target"],
                contrast=note,
                scope=result["assumptions"],
                method="按联合回答重新划分可行情形",
                source=dict(file=table, pointer=f"/{i}"),
                fields={k: k for k in summary},
                labels={k: labels[k] for k in summary},
                relations=relations,
                references=study.domain.references,
            )
        )
    _json(out / table, _numbers(results))
    return save_results(out / (prefix + ".science.json"), title=title, items=items)
