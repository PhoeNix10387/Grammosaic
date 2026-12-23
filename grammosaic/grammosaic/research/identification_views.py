"""Bind attainable ranges to their original frame, domains and extremal assignments."""

import json
from itertools import islice

from research_methods.identification import Interval, RangeResult
from research_methods.results import save_results
from research_methods.sampling import frame_records

from .sample_views import _csv, _json, _out

_METHOD = {
    "enumeration": "逐一核算全部组合",
    "random_search": "按种子随机试算",
    "linear": "按各项贡献的方向求端点",
    "fractional": "按可选贡献求分式极值",
    "ratio_difference": "分组重算分子和分母后取差值范围",
    "unresolved": "尚缺确定范围所需的依据",
}

_STATUS = {
    "identified": "取值唯一",
    "bounded": "可行范围",
    "explored": "仅试算所见",
    "conditional": "仅可计算的组合",
    "unresolved": "边界信息不足",
    "infeasible": "条件相互冲突",
    "undefined": "均无法计算",
}
_LABELS = {
    "range_status": "范围性质",
    "unknowns": "未知项",
    "configurations": "约束前组合数",
    "attempts": "实际核算",
    "evaluated": "得到结果",
    "excluded": "不符合约束",
    "undefined": "无法计算",
    "seed": "随机种子",
    "optimization_gap": "求解误差",
    "range_lower": "可行下界",
    "range_upper": "可行上界",
    "range_seen_lower": "试算最小值",
    "range_seen_upper": "试算最大值",
    "range_conditional_lower": "可计算组合的最小值",
    "range_conditional_upper": "可计算组合的最大值",
}

_REASONS = {
    "missing": "缺少观测",
    "coarsened": "只知范围",
    "eligibility": "适用性未知",
    "pairing": "配对有争议",
    "conflict": "记录有冲突",
    "frame": "资料之外的对象",
}
_NOTE = {
    "bounded": "这是给定条件下能达到的两个极值。没有为各种情况指定概率，也不表示置信水平。",
    "identified": "在给定条件下，所有可行取值都得到同一个结果。",
    "conditional": "有些允许的组合下无法计算。所列极值只适用于可以计算的组合。",
    "undefined": "允许的组合均无法计算这个量。",
    "infeasible": "没有同时符合全部条件的组合。",
    "explored": "只表示这次试算实际见到的结果。未试到的组合可能超出此范围。",
    "unresolved": "已有信息不足以给出完整范围。",
}


def _witnesses(result):
    for domain in result.unknowns:
        options = (
            {"lower": domain.lower, "upper": domain.upper}
            if isinstance(domain, Interval)
            else domain.options
        )
        row = dict(
            key=domain.key,
            kind=domain.kind,
            note=domain.note,
            member_rows=json.dumps(domain.rows),
            options=json.dumps(options, ensure_ascii=False, default=str),
        )
        for name, end in (("minimum", result.minimum), ("maximum", result.maximum)):
            if end and domain.key in end.assignment:
                row[name] = json.dumps(end.assignment[domain.key], ensure_ascii=False, default=str)
            else:
                row[name] = ""
        yield row


def _cases(result):
    keys = ["choice." + d.key for d in result.unknowns]
    for index, case in enumerate(result.cases):
        row = dict(case=index, state=case.state, reason=case.reason, value=case.value)
        row.update(
            (k, json.dumps(v, ensure_ascii=False)) for k, v in zip(keys, case.options, strict=True)
        )
        yield row


def _parts(out, name, result):
    records = _cases(result)
    # Smaller CSV parts work in a bounded workspace. Keep every attempted assignment.
    per_file = 25_000
    for start in range(0, len(result.cases), per_file):
        path = f"{name}.cases-{start // per_file + 1}.csv"
        _csv(out / path, islice(records, per_file))
        stop = min(start + per_file, len(result.cases))
        yield dict(
            role="configurations",
            source=dict(file=path),
            note=f"组合明细（第 {start + 1} 至 {stop} 条）",
        )


def write_ranges(
    frame,
    results: dict[str, RangeResult],
    *,
    title,
    unit,
    directory="outputs",
    prefix="range",
    references=(),
):
    """Preserve each labelled domain separately. Rows refer to the supplied full frame.

    Each value in a choice column is encoded as JSON. For rational calculations the
    endpoints and case estimates retain the exact fraction in their source records.
    """
    frame = frame_records(frame)
    out = _out(directory, prefix)
    originals = f"{prefix}.members.csv"
    if frame:
        _csv(out / originals, frame)
    items = range_items(out, prefix, frame, originals, results, unit, references)
    return save_results(out / f"{prefix}.science.json", title=title, items=items)


def range_items(out, prefix, frame, originals, results, unit, references):
    """Describe attainable endpoints on an existing original-unit axis."""
    bounds = f"{prefix}.bounds.json"
    summaries = []
    items = []
    if not results:
        raise ValueError("Provide at least one result or state what makes it unresolved")
    for i, (label, result) in enumerate(results.items()):
        name = f"{prefix}-{i + 1}"
        summary = result.summary()
        summary["description"] = _STATUS[result.status]
        summaries.append(summary)
        rows = sorted({j for d in result.unknowns for j in d.rows})
        if rows and rows[-1] >= len(frame):
            raise ValueError(f"An original position for {label} is outside the frame")
        relations = []
        for arm, roles in result.frame_roles.items():
            for role, indices in roles.items():
                if not indices:
                    continue
                if min(indices) < 0 or max(indices) >= len(frame):
                    raise ValueError("Event bounds require the original frame in its saved order")
                arm_name = {"comparison": "比较组", "reference": "参照组", "rate": "研究范围"}[arm]
                description = {
                    "event": "符合条件",
                    "other": "其他适用记录",
                    "inapplicable": "不适用",
                    "missing": "适用但未记录",
                    "eligibility": "适用性未知",
                    "unresolved": "无法确定",
                    "conflict": "记录冲突",
                    "unpaired": "未建立对应",
                    "excluded": "范围之外",
                }[role]
                relations.append(
                    dict(
                        role=f"{arm}_{role}",
                        source=dict(file=originals, rows=list(indices)),
                        note=f"{arm_name}的{description}",
                    )
                )
        if result.method == "ratio_difference" and result.minimum:
            path = f"{name}.sides.csv"
            _csv(
                out / path,
                [
                    {"extreme": side, "arm": arm, **values}
                    for side, endpoint in (("minimum", result.minimum), ("maximum", result.maximum))
                    for arm, values in endpoint.sides.items()
                ],
            )
            relations.append(
                dict(
                    role="components",
                    source=dict(file=path),
                    note="两端各自的比较组与参照组分子、分母",
                )
            )
        if result.unknowns:
            domains = f"{name}.domains.csv"
            _csv(out / domains, _witnesses(result))
            relations.append(
                dict(role="domains", source=dict(file=domains), note="可选取值与极值对应的假设")
            )
        if rows:
            relations.append(
                dict(
                    role="uncertain", source=dict(file=originals, rows=rows), note="涉及的原始记录"
                )
            )
        if frame:
            relations.append(dict(role="frame", source=dict(file=originals), note="全部原始记录"))
        relations.extend(_parts(out, name, result))
        status = result.status
        fields = {"range_status": "description", "unknowns": "unknowns"}
        labels = _LABELS.copy()
        if len(summary["reasons"]) == 1:
            labels["unknowns"] = _REASONS[next(iter(summary["reasons"]))]
        elif summary["reasons"]:
            for reason, count in summary["reasons"].items():
                field = f"uncertainty_{reason}"
                fields[field] = field
                labels[field] = _REASONS[reason]
                summary[field] = count
        for key in (
            "configurations",
            "attempts",
            "evaluated",
            "excluded",
            "undefined",
            "seed",
            "optimization_gap",
        ):
            if key in summary:
                fields[key] = key
        for key in (
            "lower",
            "upper",
            "conditional_lower",
            "conditional_upper",
            "seen_lower",
            "seen_upper",
        ):
            if key in summary:
                fields["range_" + key] = key
        items.append(
            dict(
                key=label,
                label=label,
                kind="identification",
                unit=unit,
                target=result.target,
                source=dict(file=bounds, pointer=f"/{i}"),
                fields=fields,
                labels={key: labels[key] for key in fields},
                method=_METHOD[result.method],
                scope=result.assumptions,
                relations=relations,
                diagnostics=[
                    dict(
                        affects="calculation",
                        severity="note" if result.bounds else "warning",
                        message=" ".join([_NOTE[status], *result.needs]),
                    )
                ],
                references=[*result.references, *references],
            )
        )
    _json(out / bounds, summaries)
    return items
