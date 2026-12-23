"""Trace prediction performance back to forecasts and the original units held out."""

import json

from research_methods.results import save_results

from .sample_views import _csv, _json

_LABELS = {
    "units": "目标对象",
    "test": "实际留出",
    "supported": "两种方法均可预测",
    "baseline_supported": "仅用总体分布可预测",
    "baseline_all": "参照误差（全部）",
    "baseline_paired": "参照误差（可比）",
    "loss_paired": "加入辅助信息后的误差",
    "point": "平均误差减少量",
    "not_tested": "未留出",
    "folds": "划分次数",
    "failed_folds": "计算失败次数",
}
_METRICS = {
    "numeric": "平均绝对误差",
    "categorical": "多类别概率平方误差",
    "ordinal": "有序类别累积概率平方误差",
}
_AXES = {"area": "地区", "family": "语系", "language": "语言", "society": "社会"}


def write_assessment(out, run, frame, plans):
    task = run.assessment
    # Native projections keep the route back to the observed entities even if
    # the grouping design did not need that axis. These identity keys stay on the host.
    identities = [k for k in ("label", "society", "language", "object_key") if k in frame[0]]
    ordered = [*identities, task.target, *task.available[0], *task.audit, task.unit]
    for target in task.recovery:
        ordered.extend(sorted(target.fields))
    for design in task.designs:
        ordered.extend(design.blocks + design.within + design.purge_links)
    columns = dict.fromkeys(ordered)
    safe = [
        {
            k: json.dumps(r[k], ensure_ascii=False) if isinstance(r.get(k), list) else r.get(k)
            for k in columns
        }
        for r in frame
    ]
    bound = run.resolved_files[0]
    isolation = bound.provenance.get("isolate_with") if bound.kind == "prediction_frame" else None
    if isolation:
        for item, unit in zip(safe, frame, strict=True):
            for field in ("linked_languages", "source_works"):
                if any(field in design.purge_links for design in task.designs):
                    item["purge_" + field] = json.dumps(
                        unit["holdout_links"][field], ensure_ascii=False
                    )
    _csv(out / "assessment.members.csv", safe)
    _json(
        out / "assessment.design.json",
        dict(
            study=task.model_dump(mode="json"),
            excluded=task.available[1],
            source_name=run.resolved_files[0].name,
            source_sha256=bound.sha256,
            **(
                {
                    "isolate_with": isolation,
                    "sample_ref": bound.provenance["sample_ref"],
                    "scenario_ref": bound.provenance["scenario_ref"],
                }
                if isolation
                else {}
            ),
        ),
    )
    metric = _METRICS[task.kind]
    strategy = (
        "每次只在训练资料里重新选择辅助变量"
        if task.strategy == "training_selection"
        else "固定一组辅助变量"
    )
    origin = (
        "辅助信息据声明事先选定，结果只评价本次保存的预测程序。"
        if task.origin == "declared_in_advance"
        else "本次为探索性检验，选择辅助信息时可能已看过部分答案。"
    )
    reference = (
        "按训练资料中的中位数预测" if task.kind == "numeric" else "按训练资料中的类别比例预测"
    )
    measure = f"{metric}减少量"
    summaries = []
    items = []
    plotted = []
    selections = []
    for i, plan in enumerate(plans):
        name = plan["name"]
        base = f"assessment-{i + 1}"
        scope = origin
        if isolation and task.designs[i].purge_links:
            scope += "按原配对和所选情景共同隔离共享资料，无法核实关联的对象未参加该项检验。"
        summary = plan["summary"]
        rows = plan["cases"]
        labels = _LABELS.copy()
        for j, (k, total) in enumerate(summary["audit"].items()):
            key = f"shared_{j}"
            summary[key] = total
            labels[key] = f"训练中见过同一{_AXES.get(k, k)}的对象"
            missing = sum(frame[r["position"]].get(k) is None for r in rows)
            if missing:
                summary[f"unassigned_{j}"] = missing
                labels[f"unassigned_{j}"] = f"无法核对{_AXES.get(k, k)}的留出对象"
        summaries.append(summary)
        details = f"{base}.json"
        # This host-written audit survives a failed assessment. Expose it only
        # after the full set of fold outcomes has been written and closed.
        staging = out / f".{details}.tmp"
        _json(staging, {k: v for k, v in plan.items() if k not in {"cases", "summary", "recovery"}})
        staging.replace(out / details)
        relations = [
            dict(role="design", source=dict(file="assessment.design.json"), note="候选及采用依据"),
            dict(role="folds", source=dict(file=details), note="各次训练与检验的划分和选择"),
        ]
        issues = []
        if rows:
            forecasts = f"{base}.csv"
            _csv(
                out / forecasts,
                (
                    {
                        k: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v
                        for k, v in row.items()
                    }
                    for row in rows
                ),
            )
            relations.append(
                dict(
                    role="predictions", source=dict(file=forecasts), note="逐项预测与未能预测的原因"
                )
            )
            for axis, num in summary["audit"].items():
                if num:
                    matched = [c["position"] for c in rows if axis in c["shared"]]
                    relations.append(
                        dict(
                            role="overlap",
                            source=dict(file="assessment.members.csv", rows=matched),
                            note=f"同一{_AXES.get(axis, axis)}在训练中出现",
                        )
                    )
        if plan["not_tested"]:
            relations.append(
                dict(
                    role="untested",
                    source=dict(file="assessment.members.csv", rows=sorted(plan["not_tested"])),
                    note="未参与检验的原始记录",
                )
            )
        if summary["failed_folds"]:
            issues.append(
                dict(
                    affects="calculation",
                    message=f"有 {summary['failed_folds']} 次执行失败，未从检验人数中扣除。",
                )
            )
        if summary["supported"] < len(rows) or not rows:
            issues.append(
                dict(
                    affects="prediction",
                    message=f"共留出 {len(rows)} 项，其中 {summary['supported']} 项可以同时比较。",
                )
            )
        if summary["improvement"] is not None:
            actual = [
                c["position"]
                for c in rows
                if c["loss"] is not None and c["baseline_loss"] is not None
            ]
            plotted.append(
                dict(
                    id=i + 1,
                    design=name,
                    improvement=summary["improvement"],
                    paired=len(actual),
                    test=len(rows),
                )
            )
            selections.append(
                dict(
                    id=str(i + 1),
                    label=name,
                    unit=measure,
                    sources=[
                        dict(artifact_name="assessment.csv", row_indices=[len(plotted) - 1]),
                        dict(artifact_name="assessment.members.csv", row_indices=actual),
                        dict(
                            artifact_name=forecasts,
                            row_indices=[j for j, c in enumerate(rows) if c["loss"] is not None],
                        ),
                    ],
                )
            )
            relations.extend(
                [
                    dict(
                        role="denominator", source=dict(file="assessment.members.csv", rows=actual)
                    ),
                    dict(role="figure", source=dict(file="assessment.view.json")),
                ]
            )
        fields = {key: ("improvement" if key == "point" else key) for key in labels}
        items.append(
            dict(
                key=name,
                label=name,
                kind="validation",
                unit=measure,
                target=run.title,
                contrast="加入辅助信息后，预测误差减少了多少？正数表示预测更准，负数表示误差增加。",
                method=f"{reference}作为参照。{strategy}。",
                scope=f"{scope}每个有记录且两种方法都能预测的对象计一次。这里的准确程度未必适用于原本缺测的对象。",
                source=dict(file="assessment.summary.json", pointer=f"/{i}"),
                fields=fields,
                labels=labels,
                point_status="reported" if summary["improvement"] is not None else "not_estimable",
                relations=relations,
                diagnostics=issues,
                references=task.references,
            )
        )
        for n, (target, report) in enumerate(
            zip(task.recovery, plan.get("recovery", []), strict=True)
        ):
            items.append(_recovery_item(out, task, i, n, name, target, report, details, scope))
    _json(out / "assessment.summary.json", summaries)
    if plotted:
        _csv(out / "assessment.csv", plotted)
        _json(
            out / "assessment.view.json",
            dict(
                title=run.title,
                primary=True,
                description=f"{metric}越小越好。图中为参照减候选，正数表示比{reference}更准。"
                f"每种检验只比较双方都能预测的对象，各自的留出范围可能不同。{origin}"
                f"共 {len(plans)} 种检验，{len(plotted)} 种可以比较。",
                chart=dict(
                    kind="scatter",
                    source=dict(artifact_name="assessment.csv"),
                    x="design",
                    y="improvement",
                    x_scale="category",
                    point_key="id",
                    x_label="要预测的对象",
                    y_label=measure,
                    row_unit="一次检验",
                    category_order=[x["design"] for x in plotted],
                ),
                selections=selections,
            ),
        )
    save_results(out / "assessment.science.json", title=run.title, items=items)


def _recovery_item(out, task, i, n, name, target, report, details, origin):
    """Expose a paired difference in estimand error separately from prediction accuracy."""
    summary = report["summary"]
    change = summary["paired"].get("observed", {}).get("absolute_error_change", {})
    step = change.get("mean")
    values = {
        "truth": report["original"]["estimate"],
        "attempts": summary["attempts"],
        "paired": change.get("n", 0),
        "point": -step if step is not None else None,
    }
    labels = dict(
        truth="遮盖前的实测值",
        attempts="遮盖次数",
        paired="两种做法都可估计",
        point="平均绝对误差减少量",
    )
    scale = 100 if target.event else 1
    for key in ("truth", "point"):
        if values[key] is not None:
            values[key] *= scale
    for k, label in (
        ("observed", "只用未遮去的实测"),
        ("weighted", "按记录机会加权"),
        ("baseline", "用训练资料总体值预测"),
        ("predicted", "使用候选预测"),
    ):
        if s := summary["methods"].get(k):
            values[k + "_failed"] = s["without_estimate"]
            labels[k + "_failed"] = label + "时无法估计的次数"
            if (mae := s["mae"]["mean"]) is not None:
                values[k + "_mae"] = scale * mae
                labels[k + "_mae"] = label + "时的平均绝对误差"
    filename = f"assessment-{i + 1}-recovery-{n + 1}.json"
    _json(out / filename, dict(target=target.model_dump(), values=values, **report))
    diagnostics = []
    if values["paired"] < values["attempts"]:
        diagnostics.append(
            dict(
                affects="point",
                message="并非每次遮盖都能恢复原来的比较。各方法的误差按各自可估计的次数计算，直接比较仅用共同可估计的轮次。",
            )
        )
    if target.group in task.available[0] or target.group in task.audit:
        diagnostics.append(
            dict(
                affects="prediction",
                message="分组信息可供预测程序使用，恢复的差异不能独立验证组间关系。",
            )
        )
    precision = "分别预计分子和适用分母，再计算比例。" if target.inapplicable else ""
    return dict(
        key=f"recovery-{i + 1}-{n + 1}",
        label=f"{target.name}（{name}）",
        kind="validation",
        unit="百分点" if target.event else "原量尺",
        target=target.name,
        contrast="与只用未遮去的记录相比，正数表示更接近原来的结果，负数表示离原结果更远。",
        method="每次只替换遮住的部分，其他已知记录保持原值。" + precision,
        scope=origin + "逐次比较同一批已知记录，不能据此验证真实缺失项。每次遮盖计一次。",
        source=dict(file=filename, pointer="/values"),
        fields={k: k for k, v in values.items() if v is not None},
        labels={k: v for k, v in labels.items() if values[k] is not None},
        point_status="reported" if step is not None else "not_estimable",
        diagnostics=diagnostics,
        relations=[
            dict(role="design", source=dict(file="assessment.design.json"), note="候选与分组依据"),
            dict(
                role="masks",
                source=dict(file=filename),
                note="每次遮盖的分母、两组结果和误差（原量尺）",
            ),
            dict(role="folds", source=dict(file=details), note="训练和遮盖对象"),
            dict(role="frame", source=dict(file="assessment.members.csv"), note="遮盖前的原始记录"),
        ],
        references=task.references,
    )
