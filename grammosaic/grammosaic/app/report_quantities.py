"""Reader-facing labels for numeric evidence projected from immutable results."""

from grammosaic.app.report_figures import format_number


def _comparison_labels(context):
    designs = context.get("predictors") or {}
    labels = {}
    for side, label in (("left", "原方案"), ("right", "对照方案")):
        if side in designs:
            terms = "、".join(designs[side]) or "无测量预测项"
            label += f"（{terms}）"
        labels[side] = label
    return f"{labels['right']}减{labels['left']}"


def _holdout_warning(context, *, single=False):
    flagged = context.get("unreliable_holdouts") or {}
    if not flagged:
        return ""
    sides = (("left", "原方案"), ("right", "对照方案"))
    if single:
        affected = "和".join(label for key, label in sides if key in flagged)
        return f"{affected}对这门语言的留出预测不够可靠。"
    counts = "，".join(
        f"{label}有 {flagged[key]} 种语言的留出预测不够可靠"
        for key, label in sides if key in flagged
    )
    return f"{counts}，需谨慎解读这项比较。"


def quantity_text(reading):
    values = reading.values
    meaning = reading.semantics
    ctx = reading.context
    if reading.kind == "held_out_score_difference":
        delta = format_number(values["elpd_new_minus_old"])
        return (
            f'单独留出 {ctx["object_key"]} 时，{_comparison_labels(ctx)}的预测评分差为 {delta}。'
            + _holdout_warning(ctx, single=True)
        )
    if reading.kind == "paired_elpd_difference":
        unit = {"language": "种语言", "society_contribution": "条社会贡献记录"}.get(
            meaning["observation_unit"], "个留出对象"
        )
        parts = [f"逐一留出 {meaning['observations']} {unit}", _comparison_labels(ctx)]
        if "elpd_new_minus_old" in values:
            parts.append("预测总分差为 " + format_number(values["elpd_new_minus_old"]))
        if "paired_se" in values:
            se = values["paired_se"]
            parts.append(
                "配对标准误无法估计" if se is None else "配对标准误为 " + format_number(se)
            )
        return "，".join(parts) + "。" + _holdout_warning(ctx)

    difference = reading.kind == "category_probability_difference"
    factor = meaning.get("display_multiplier", 1)
    unit = " 个百分点" if meaning.get("display_unit") == "percentage_points" else ""

    def show(key):
        return format_number(values[key] * factor)

    outcome = ctx.get("outcome") or {}
    event = outcome.get("event") or {}
    event_name = (
        (event.get("definition") or event.get("label")) if isinstance(event, dict) else event
    )
    outcome_name = outcome.get("name") or outcome.get("variable_id")
    title = (
        f"{ctx['to_label']} 减 {ctx['from_label']} 的预测概率差"
        if difference
        else f"{ctx['label']} 的预测概率"
    )
    subject = (
        f"{outcome_name}（{event_name}）" if outcome_name and event_name else outcome_name or ""
    )
    population = f"纳入的 {ctx['languages']} 种语言" if ctx.get("languages") else "纳入的语言"
    parts = [f"{population}等权，{title}"]
    if subject:
        parts.insert(0, subject)
    interval = meaning.get("interval") or {}
    lower, upper = interval.get("lower_field"), interval.get("upper_field")
    if "median" in values:
        parts.append("后验中位数为 " + show("median") + unit)
    if len(values) == 1:
        for key, label in {
            "mean": "后验均值",
            "sd": "后验标准差",
            lower: "后验区间下端",
            upper: "后验区间上端",
        }.items():
            if key in values:
                parts.append(label + "为 " + show(key) + unit)
    if lower in values and upper in values:
        parts.append(
            f"这项估计的 {interval['mass']:.0%} 等尾后验区间为 {show(lower)} 至 {show(upper)}{unit}"
        )
    return "，".join(parts) + "。"
