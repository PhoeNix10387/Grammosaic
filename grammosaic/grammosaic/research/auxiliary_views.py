"""Bind event comparisons to a mounted prediction frame and its frozen provenance."""

from research_methods.auxiliary_prediction import compare_auxiliary_predictions, score_auxiliary
from research_methods.holdouts import Holdout
from research_methods.method_references import method_references
from research_methods.results import save_results

from .prediction_codes import check_event, source_description
from .sample_views import _csv, _json, _out


def auxiliary_rows(record):
    """Nest only the declared predictor columns. Keep source evidence outside predictors."""
    audit = record["audit"]["measurement_sources"]
    for row in record["rows"]:
        sources = audit[row["unit_id"]]
        yield dict(
            unit_id=row["unit_id"],
            target=row["target"],
            predictors={k: row[k] for k in record["predictor_columns"]},
            bibliography={k: s["works"] for k, s in sources.items()},
            incomplete_bibliography=[k for k, s in sources.items() if s["status"] != "documented"],
            family=row["family"],
            area=row["area"],
            language=row["language"],
            society=row["society"],
            linked_languages=row.get("holdout_links", row)["linked_languages"],
            source_works=row.get("holdout_links", row)["source_works"],
        )


def _check_event(record, event):
    summary = record["audit"]["summary"]
    if "source_missing_markers" not in summary:
        raise ValueError("Remount the prediction frame with source missing markers")
    check_event(
        event,
        record["measurements"][record["target_column"]],
        summary["source_missing_markers"],
        [r["target"] for r in record["rows"] if r["target"] is not None]
        + list(summary.get("source_observed_codes", ())),
    )


def compare_frame(
    record, *, event, nominations, required_predictors, outer, inner, seeds, isolation
):
    """Keep eligible gaps in the audit and score only withheld known outcomes."""
    if set(nominations) != set(record["predictor_columns"]):
        raise ValueError("Declare each frozen predictor column using its column ID")
    _check_event(record, event)
    if record.get("isolate_with"):
        for design in (inner, outer):
            if {"linked_languages", "source_works"} - set(
                Holdout.model_validate(design).purge_links
            ):
                raise ValueError("Purge shared linked_languages and source_works in both designs")
    result = compare_auxiliary_predictions(
        auxiliary_rows(record),
        target=record["target_column"],
        event=event,
        nominations=nominations,
        required_predictors=required_predictors,
        outer=outer,
        inner=inner,
        seeds=seeds,
        isolation=isolation,
    )
    result["frame"] = {k: v for k, v in record.items() if k != "rows"}
    originals = {row["unit_id"]: row for row in record["rows"]}
    # Attach the original codes for inspection only after all blind predictions are complete.
    result["frame"]["records"] = {
        uid: dict(
            label=row["label"],
            object_key=row["object_key"],
            target=row["target"],
            predictors={k: row[k] for k in record["predictor_columns"]},
        )
        for uid, row in originals.items()
    }
    for case in result["cases"]:
        row = originals[case["unit_id"]]
        case.update(
            label=row["label"],
            object_key=row["object_key"],
            family=row["family"],
            area=row["area"],
            observed=row["target"],
        )
    return result


_COMPARISONS = {
    "strict": "训练中完整覆盖基准的筛选方案",
    "expanded": "实际用上新增资料的记录",
    "strategy": "逐条判断能否加入辅助资料的方案",
}
_LABELS = {
    "point": "平均概率平方误差之差",
    "baseline": "相同记录的固定基准误差",
    "alternative": "方案误差",
    "held_out": "留出次数",
    "paired": "成对评分次数",
    "units": "不同原始对象数",
    "bias": "预测比例减去实测比例",
    "base_bias": "固定基准的比例误差",
    "fallback": "新增资料不足而退回基准的次数",
    "no_selection": "未选中新增变量的次数",
    "unsupported": "基准也无法预测的次数",
    "outer_folds": "外层留出组总数（各次划分累计）",
    "using_folds": "成对评分中实际用上新增变量的留出组数",
    "using_rows": "成对评分中实际用上新增变量的次数",
}


def _paired(result, key):
    alternative = "strict" if key == "strict" else "point"
    indices = [
        i
        for i, r in enumerate(result["cases"])
        if r["base"] is not None
        and r[alternative] is not None
        and (key != "expanded" or r["source"] == "expanded")
    ]
    scored = score_auxiliary(
        dict(result["cases"][i], point=result["cases"][i][alternative]) for i in indices
    )
    full = result["summary"]
    added = {
        (f["seed"], f["fold"])
        for f in result["folds"]
        if set(f["selection"]["selected_predictors"]) - set(f["selection"]["required_predictors"])
    }
    used = []
    for index in indices:
        row = result["cases"][index]
        fold = (row["seed"], row["fold"])
        used_extra = fold in added if key == "strict" else row["source"] == "expanded"
        if used_extra:
            used.append(fold)
    values = dict(
        held_out=full["held_out"],
        paired=len(indices),
        outer_folds=len(result["folds"]),
        using_folds=len(set(used)),
        using_rows=len(used),
        units=scored["distinct_scored"],
        point=scored["paired_change"],
        baseline=scored["baseline_brier"],
        alternative=scored["strategy_brier"],
        bias=scored["strategy_bias"],
        base_bias=scored["baseline_bias"],
    )
    if key == "strategy":
        values.update({k: full[k] for k in ("fallback", "unsupported", "no_selection")})
    return (
        indices,
        values,
        dict(baseline=scored["baseline_calibration"], alternative=scored["strategy_calibration"]),
    )


def write_auxiliary_comparison(result, *, title, prefix="auxiliary", directory="outputs"):
    """Expose three comparisons with exact paired rows and reusable host-side evidence."""
    out = _out(directory, prefix)
    data = prefix + ".json"
    cases = prefix + ".cases.csv"
    if result["cases"]:
        _csv(out / cases, result["cases"])
    frame = result["frame"]
    labels = dict(_LABELS)
    if frame.get("unit") == "original_society_record":
        labels["units"] = "不同社会记录数"
    elif frame.get("unit") == "original_language_record":
        labels["units"] = "不同语言记录数"
    design = result["design"]
    event = design["event"]
    measurement = frame["measurements"][frame["target_column"]]
    name = source_description(event, measurement.get("source_categories", ())) or (
        measurement.get("categories") or {}
    ).get(str(event))
    event_label = f"{name}（原码 {event}）" if name and name != str(event) else f"原码 {event!r}"
    scope = "目标及所有可用候选的书目" if design["isolation"] == "all" else "目标书目"
    shared = sum(len(f["shared_works"]) for f in result["folds"])
    items = []
    comparisons = {}
    for key, label in _COMPARISONS.items():
        indices, values, calibration = _paired(result, key)
        use = ""
        if indices:
            if values["using_rows"]:
                use = (
                    f"成对评分中有 {values['using_rows']} 次用上新增变量，"
                    f"来自 {values['outer_folds']} 个留出组中的 {values['using_folds']} 个。"
                )
            else:
                use = "可比较的记录全部沿用基准，无法据此评价新增变量的效果。"
        comparisons[key] = dict(values=values, calibration=calibration)
        relations = [
            dict(role=role, note=note, source=dict(file=data, pointer=pointer))
            for role, note, pointer in (
                ("design", "事件、候选依据、分组及隔离条件", "/design"),
                ("scenario", "冻结样本、配对方案和逐项书目依据", "/frame"),
                ("training", "各折的训练、留出、剔除及筛选依据", "/folds"),
                ("calibration", "两种预测的概率与实测比例", f"/comparisons/{key}/calibration"),
                ("excluded", "未参加留出检验的对象及原因", "/withheld"),
            )
        ]
        if result["cases"]:
            relations.append(
                dict(role="predictions", note="全部留出记录及预测依据", source=dict(file=cases))
            )
        if indices:
            relations.append(
                dict(role="members", note="逐条核对成对评分", source=dict(file=cases, rows=indices))
            )
        diagnostics = []
        if not indices:
            diagnostics.append(dict(affects="prediction", message="没有两种方法均可评分的记录。"))
        if indices and len({result["cases"][i]["y"] for i in indices}) == 1:
            diagnostics.append(
                dict(
                    affects="prediction",
                    message="成对记录中的事件结果都相同，无法检验两类的区分能力。",
                    source=dict(file=cases, rows=indices),
                )
            )
        if shared:
            diagnostics.append(
                dict(
                    affects="prediction",
                    message=f"共 {shared} 次留出与训练资料有相同书目键。请核对辅助资料来源。",
                    source=dict(file=data, pointer="/folds"),
                )
            )
        items.append(
            dict(
                key=key,
                label=label,
                kind="auxiliary_prediction",
                unit="概率平方误差之差",
                target=f"{frame['target_name']}，预测类别为{event_label}。",
                scope=f"{use}{design['outer']['name']}。隔离{scope}，书目键在各自资料版本内识别。重复留出按次计分。",
                method="在训练资料内筛选，以相同留出记录的固定基准为参照。",
                contrast="方案减去固定基准，负值表示误差降低。",
                source=dict(file=data, pointer=f"/comparisons/{key}/values"),
                fields={k: k for k, v in values.items() if v is not None},
                labels={k: labels[k] for k, v in values.items() if v is not None},
                point_status="reported" if indices else "not_estimable",
                interval_status="not_requested",
                relations=relations,
                diagnostics=diagnostics,
                references=method_references(
                    "blocked-validation",
                    "nested-selection",
                    "probability-score",
                    "prediction-leakage",
                ),
            )
        )
    _json(out / data, dict(result, comparisons=comparisons))
    return save_results(out / (prefix + ".science.json"), title=title, items=items)
