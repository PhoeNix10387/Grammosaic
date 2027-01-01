"""Optional workbench views of repeated designs and their original members."""

import csv
import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from statistics import fmean

from research_methods.results import save_results
from research_methods.sampling import frame_records

_DRAW_LABELS = {
    "frame_rows": "原表记录",
    "units": "独立抽取的单位数",
    "strata": "抽样层数",
    "attempts": "尝试次数",
    "proposed": "成功抽出样本的次数",
    "accepted": "符合条件的样本数",
    "estimated": "能估计的轮次",
    "rejected": "抽出后未通过条件的次数",
    "not_estimable": "取得样本但无法估计的轮次",
    "infeasible": "无法按设计抽取的次数",
    "without_sample": "未取得合格样本的轮次",
    "mandatory_in_proposal": "设计中每次必选的单位数",
    "zero_chance_in_proposal": "设计中没有入样机会的单位数",
    "never_in_accepted": "实际未进入任何合格样本的单位数",
    "mean_among_estimated": "可估计轮次的均值",
    "minimum": "可估计轮次的最小值",
    "maximum": "可估计轮次的最大值",
    "point": "原记录估计",
    "lower": "区间下限",
    "upper": "区间上限",
}


def _out(directory, prefix):
    if not re.fullmatch(r"[\w-]+", prefix):
        raise ValueError("Use a plain prefix")
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    return out


def _csv(path, records):
    with path.open("x", encoding="utf-8", newline="") as stream:
        names = (
            dict.fromkeys(k for row in records for k in row)
            if isinstance(records, Sequence)
            else None
        )
        records = iter(records)
        first = next(records)
        writer = csv.DictWriter(stream, fieldnames=names or first.keys())
        writer.writeheader()
        writer.writerow(first)
        writer.writerows(records)


def _json(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _weight_reading(info):
    """Describe supplied weights, without inferring how the caller allocated them."""

    def counts(scope):
        return (
            scope["input_rows"],
            scope["contributing_rows"],
            scope["contributing_languages"],
            {
                reason: (group["rows"], group["shared_languages"])
                for reason, group in scope["excluded"].items()
            },
        )

    def describe(name, scope, weights):
        total, used = scope["input_rows"], scope["contributing_rows"]
        part = (
            f"{name}计入 {used} 条记录"
            if total == used
            else f"{name}从 {total} 条记录中计入 {used} 条"
        )
        outside = scope["excluded"]["other_group"]
        part += weights
        if outside["rows"]:
            part += f"。另有 {outside['rows']} 条属于其他组"
            if n := outside["shared_languages"]:
                part += f"，其中 {n} 种语言也出现在本次比较中"
        return part + "。"

    scopes = {key: side["weight_scope"] for key, side in info["support"].items()}
    if len(scopes) == 2:
        before, after = scopes["baseline"], scopes["alternative"]
        a, b = before["contributing_weight"], after["contributing_weight"]
        if a is not None and b is not None and counts(before) == counts(after):
            return describe("两种方案均", before, f"，原方案权重合计 {a:.6g}，对照方案为 {b:.6g}")
    parts = []
    for endpoint, scope in scopes.items():
        name = "原方案" if endpoint == "baseline" else "对照方案"
        weight = scope["contributing_weight"]
        parts.append(
            describe(name, scope, f"，权重合计 {weight:.6g}" if weight is not None else "")
        )
    return "".join(parts)


def _inference_reading(design, summary, source):
    """Use the stored calculation rather than deriving intervals from chart bins."""
    if not (info := design.get("inference")):
        return dict(scope="每轮成功得到的估计。范围反映给定设计下的变化。"), []
    meaning = info["interpretation"]
    direction = "对照方案减原方案。" if info["endpoint"] == "delta" else ""
    conditions = (
        "参照组沿用各方案的实测值，只重抽比较组。"
        if info["reference_mode"] == "fixed"
        else "同一语言的记录随该语言一同入样。"
    )
    summary["point"] = info["observed"]
    level = f"{100 * info['confidence_level']:g}%"
    fields = {
        "weighting": "沿用每条记录的输入权重，选取两组后不重新分配。"
        if info["contrast"] is not None
        else "沿用每条记录的输入权重。",
        "scope": f"{direction}{_weight_reading(info)}按语言重抽。{conditions}"
        f"能比较的轮次占 {summary['estimated']}/{design['repeats']}。",
        "interval_method": f"按语言配对重抽的 {level} 百分位区间",
    }
    if info["interval"] is not None:
        summary["lower"], summary["upper"] = info["interval"]
        fields["interval_status"] = "reported"
        return fields, []
    if meaning == "identity":
        fields["interval_status"] = "not_requested"
        fields.pop("interval_method")
        fields["scope"] += " 两个方案的估计输入完全相同，相减必为零。"
        return fields, []
    message = {
        "insufficient_independent_units": "至少一侧不足两种语言，无法估计语言间的波动。",
        "collapsed_percentiles": "重抽的两个百分位相同，不能据此断定总体差异没有波动。",
        "insufficient_estimable_replicates": "可估计的轮次不足两轮，无法形成重抽区间。",
    }[meaning]
    fields["interval_status"] = "unsupported"
    return fields, [dict(affects="interval", message=message, source=source)]


def write_review_draw(frame, series, *, target, purpose, prefix="review", directory="outputs"):
    """Save one draw_units selection before collecting any replies or estimating a quantity.

    Return the JSON record. Join replies on the CSV's unit key (read as text). Rows
    are zero-based locations in the bound input. A blank inclusion is unknown even
    when the probability of entering an unconstrained proposal is available.
    """
    if not all(isinstance(v, str) and v.strip() for v in (target, purpose)):
        raise ValueError("Describe the review target and purpose")
    if series.design["repeats"] != 1 or any(
        d.state not in {"selected", "rejected", "infeasible"} for d in series.draws
    ):
        raise ValueError("Supply one unestimated draw_units plan with repeats=1")
    series.check_frame(frame)
    out = _out(directory, prefix)
    metadata = out / f"{prefix}.json"
    units = out / f"{prefix}.units.csv"
    if metadata.exists():
        raise FileExistsError(metadata)
    record = dict(
        target=target,
        purpose=purpose,
        units_file=units.name,
        design=series.design,
        summary=series.summary,
        attempts=[
            dict(attempt=d.attempt, state=d.state, rows=d.rows, reason=d.reason)
            for d in series.draws
        ],
    )
    # An infeasible draw on an empty frame still has a schema and a recorded reason.
    with units.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ("unit", "stratum", "rows", "selected", "selections", "inclusion", "proposal_inclusion")
        )
        for row in series.units:
            writer.writerow(
                (
                    row["unit"],
                    json.dumps(row["stratum"], ensure_ascii=False),
                    json.dumps(row["rows"]),
                    row["accepted"],
                    row["selections"],
                    row["inclusion"],
                    row["proposal_inclusion"],
                )
            )
    _json(metadata, record)
    return record


def write_draws(
    frame,
    series,
    *,
    quantity,
    targets,
    baseline=None,
    neutral=None,
    references=(),
    prefix="sampling",
    directory="outputs",
):
    """Link SamplingSeries by display name to the same frame and separate study targets.

    Baseline and neutral are optional common reference values. No differences or
    confidence intervals are inferred from the distribution across samples.
    """
    frame = frame_records(frame)
    if (
        not series
        or not frame
        or set(series) != set(targets)
        or any(
            not isinstance(name, str) or not name.strip()
            for name in (quantity, *targets, *targets.values())
        )
    ):
        raise ValueError("Name a target for each design on the supplied frame")
    out = _out(directory, prefix)
    table = f"{prefix}.draws.csv"
    members = f"{prefix}.members.csv"
    metadata = f"{prefix}.sampling.json"
    designs, items = [], []
    references = list(references)
    fixed = []
    for name, study in series.items():
        design = study.design
        study.check_frame(frame)
        if any(draw.state == "selected" for draw in study.draws):
            raise ValueError(f"Apply estimate_draws to the selected units of {name} first.")
        index = len(designs)
        values = [d.estimate for d in study.draws if d.estimate is not None]
        summary = dict(
            **study.summary,
            mean_among_estimated=fmean(values) if values else None,
            minimum=min(values, default=None),
            maximum=max(values, default=None),
        )
        extra_relations = []
        if "fixed_rows" in design:
            design = dict(design)
            records = design.pop("fixed_rows")
            # Fixed references are never included among sampled positions.
            key = len(fixed)
            if fixed and records is fixed[-1]:
                key -= 1
            else:
                fixed.append(records)
            design["fixed_index"] = key
            extra_relations.append(
                dict(role="fixed_reference", source=dict(file=metadata, pointer=f"/fixed/{key}"))
            )
        designs.append(
            dict(
                scheme=name, target=targets[name], design=design, summary=summary, units=study.units
            )
        )
        fields, issue = _inference_reading(
            design, summary, dict(file=metadata, pointer=f"/designs/{index}/design/inference")
        )
        if summary["estimated"] < design["repeats"]:
            issue.append(
                dict(
                    affects="calculation",
                    message=(
                        f"计划 {design['repeats']} 轮，{summary['without_sample']} 轮未取得样本，"
                        f"{summary['not_estimable']} 轮已抽到样本但未取得估计。"
                    ),
                    source=dict(file=table),
                )
            )
        has_point = summary["point"] is not None if "point" in summary else bool(values)
        items.append(
            dict(
                key=name,
                label=name,
                kind="resampling",
                target=targets[name],
                method=quantity,
                **fields,
                source=dict(file=metadata, pointer=f"/designs/{index}/summary"),
                fields={field: field for field in summary},
                labels={field: _DRAW_LABELS[field] for field in summary if field in _DRAW_LABELS},
                point_status=None if has_point else "not_estimable",
                relations=[
                    dict(
                        role="design",
                        source=dict(file=metadata, pointer=f"/designs/{index}/design"),
                    ),
                    dict(
                        role="inclusion",
                        source=dict(file=metadata, pointer=f"/designs/{index}/units"),
                    ),
                    dict(role="draws", source=dict(file=table), note=name),
                    dict(role="members", source=dict(file=members)),
                    *extra_relations,
                ],
                diagnostics=issue,
                references=[
                    *design["references"],
                    *(ref for ref in references if ref not in design["references"]),
                ],
            )
        )
    _csv(out / members, frame)
    _csv(
        out / table,
        (
            dict(
                scheme=name,
                draw=f"{d.repeat}-{d.attempt}",
                quantity=quantity,
                estimate=d.estimate,
                reason=d.reason,
                member_rows=json.dumps(d.rows, separators=(",", ":")),
                baseline=baseline,
                neutral=neutral,
                repeat=d.repeat,
                attempt=d.attempt,
                state=d.state,
            )
            for name, study in series.items()
            for d in study.draws
        ),
    )
    _json(out / metadata, dict(designs=designs, **({"fixed": fixed} if fixed else {})))
    return save_results(out / f"{prefix}.science.json", title=quantity, items=items)


def write_trials(
    frame,
    trials,
    *,
    title,
    quantity,
    member_unit,
    member_role,
    scope,
    excluded=False,
    language_key_column=None,
    society_key_column=None,
    measure=None,
    prefix="checks",
    directory="outputs",
    references=(),
):
    """Show one mark per estimable trial and trace the units actually changed.

    Each trial supplies a label, group, zero-based rows, estimate or reason,
    and optional scalar details. Quantity, scale and target must be common.
    Use excluded=True for deletion trials. No denominator is inferred from
    the remaining rows. A chart measure can state direction and weighting.
    """
    frame = frame_records(frame)
    binding = {
        name: key for name, key in (
            ("language_key_column", language_key_column),
            ("society_key_column", society_key_column),
        ) if key is not None
    }
    if any(not key or not any(key in row for row in frame) for key in binding.values()):
        raise ValueError("Identify the original object key columns in the supplied frame")
    if excluded:
        binding["member_role"] = "excluded"
    out = _out(directory, prefix)
    members = f"{prefix}.members.csv"
    table = f"{prefix}.csv"
    plotted = f"{prefix}-points.csv"
    chart = f"{prefix}.view.json"
    summary = f"{prefix}-summary.csv"
    rows, points, selections = [], [], []
    groups = {}
    for i, trial in enumerate(trials):
        group = trial["group"]
        estimate = trial["estimate"]
        reason = trial.get("reason")
        selected = list(trial["rows"])
        if (
            not group
            or not trial["label"]
            or any(type(index) is not int or not 0 <= index < len(frame) for index in selected)
            or len(selected) != len(set(selected))
        ):
            raise ValueError("Give a group, label and distinct original positions for each trial")
        if estimate is None:
            if not reason:
                raise ValueError("Write the reason the trial could not be estimated")
        elif not math.isfinite(estimate):
            raise ValueError("Use finite values or explicit failures")
        row = dict(
            trial=i + 1,
            group=group,
            label=trial["label"],
            estimate=estimate,
            reason=reason,
            member_role=member_role,
            member_rows=json.dumps(selected, separators=(",", ":")),
        )
        details = trial.get("details", {})
        if set(row).intersection(details):
            raise ValueError("Give additional columns distinct names")
        rows.append({**row, **details})
        indices, values = groups.setdefault(group, ([], []))
        indices.append(i)
        if estimate is None:
            continue
        values.append(estimate)
        mark = str(i + 1)
        points.append(dict(trial=mark, group=group, label=trial["label"], estimate=estimate))
        sources = [
            dict(artifact_name=plotted, row_indices=[len(points) - 1]),
            dict(artifact_name=table, row_indices=[i]),
        ]
        if selected:
            sources.append(
                dict(
                    artifact_name=members,
                    row_indices=selected,
                    sample_members=True,
                    member_unit=member_unit,
                    member_group=member_role,
                    **binding,
                )
            )
        selections.append(dict(id=mark, label=trial["label"], unit=quantity, sources=sources))
    if not rows or not frame:
        raise ValueError("Supply original members and all trials")
    _csv(out / members, frame)
    _csv(out / table, rows)
    if points:
        _csv(out / plotted, points)
        _json(
            out / chart,
            dict(
                title=title,
                primary=True,
                description=(
                    f"{scope}。每个点是一次试算，选中后可查{member_role}。"
                    f"共 {len(rows)} 次，{len(points)} 次得到估计。"
                ),
                chart=dict(
                    kind="scatter",
                    source=dict(artifact_name=plotted),
                    x="group",
                    y="estimate",
                    x_scale="category",
                    point_key="trial",
                    x_jitter=0.22,
                    x_label="比较条件",
                    row_unit="一次试算",
                    measure=measure,
                    y_label=quantity,
                    category_order=[k for k, (_, v) in groups.items() if v],
                ),
                selections=selections,
            ),
        )
    summaries, items = [], []
    for group, (indices, values) in groups.items():
        record = dict(
            group=group,
            attempts=len(indices),
            estimated=len(values),
            minimum=min(values, default=None),
            maximum=max(values, default=None),
        )
        items.append(
            dict(
                key=group,
                label=group,
                kind="sensitivity",
                unit=quantity,
                scope=scope,
                source=dict(file=summary, rows=[len(summaries)]),
                fields={field: field for field in record if field != "group"},
                point_status=None if values else "not_estimable",
                relations=[
                    dict(role="trials", source=dict(file=table, rows=indices)),
                    dict(role="members", source=dict(file=members), note=member_role),
                    *([dict(role="figure", source=dict(file=chart))] if values else []),
                ],
                diagnostics=[]
                if len(indices) == len(values)
                else [
                    dict(
                        affects="calculation",
                        message=f"共有 {len(indices) - len(values)} 次未能估计，原因见试算表。",
                        source=dict(
                            file=table, rows=[i for i in indices if rows[i]["estimate"] is None]
                        ),
                    )
                ],
                references=references,
            )
        )
        summaries.append(record)
    _csv(out / summary, summaries)
    return save_results(out / f"{prefix}.science.json", title=title, items=items)
