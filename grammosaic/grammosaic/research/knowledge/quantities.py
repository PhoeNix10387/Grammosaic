"""Freeze the same contrast, direction and supporting counts at every point of use."""

import re

from grammosaic.research.quantity_readings import CitedQuantity


def readings(reference, artifact, data, pointer):
    match = re.fullmatch(
        r"/data/value/stages/(\d+)(?:/estimate|/groups(?:/(\d+)(?:/[\w]+)?)?)?", pointer
    )
    if not match and pointer not in {"", "/data", "/data/value", "/data/value/stages"}:
        return []
    result = []
    for i, step in enumerate(data["stages"]):
        if not (i == int(match[1]) if match else step["show"]):
            continue
        if match and match[2] and int(match[2]) >= len(step["groups"]):
            continue
        frame = data[step["origin"]]
        weights = data[step["weight_origin"]]["criteria"]
        spec = frame["criteria"]
        groups = spec.get("group") or {}
        values = {"point": step["estimate"]}
        for group in step["groups"]:
            prefix = group["group"] + "_" if group["group"] else ""
            for name, field in (
                ("numerator", "observed_event_count"),
                ("denominator", "observed_units"),
                ("numerator_weight", "weighted_numerator"),
                ("denominator_weight", "weight_denominator"),
                ("contributing_units", "contributing_units"),
            ):
                values[prefix + name] = group[field]
        target = artifact.get("result_ref") or reference.partition("#")[0]
        result.append(
            CitedQuantity(
                kind="coding_contrast",
                reference=reference,
                values=values,
                semantics=dict(
                    label=step["label"],
                    scope=step["scope"],
                    unit=frame.get("unit", data["unit"]),
                    estimate=data["contrast"],
                    outcome=spec["outcome"],
                    event=data["event"],
                    outcome_meaning=frame["outcome_meaning"],
                    group_meaning=frame["group_meaning"],
                    outcome_label=frame.get("outcome_label"),
                    group_labels=frame.get("group_labels", {}),
                    group=groups,
                    weight=weights.get("weight"),
                ),
                context=dict(
                    target={"kind": "observation", "id": target, "pointer": "/data/value"},
                    stage=step["stage"],
                    edition=frame["id"],
                    revision=frame["revision"],
                    weight_edition=weights["id"],
                    language_ids=step["language_ids"],
                    conditions=data["changed_conditions"],
                    units=step["units"],
                    where=spec["where"],
                ),
            )
        )
    return result


def describe(q, numbers):
    m, ctx = q.semantics, q.context
    group = m["group"]

    def fraction(prefix):
        text = f"{numbers[prefix + 'numerator']}/{numbers[prefix + 'denominator']}"
        if m.get("weight"):
            num, den = numbers[prefix + "numerator_weight"], numbers[prefix + "denominator_weight"]
            weights = f"{num:.8g}/{den:.8g}" if None not in (num, den) else "超出数值范围"
            text += f"（按 {m['weight']} 加权为 {weights}）"
        return text

    code = '""' if m["event"] == "" else m["event"]
    event = f"{m['outcome']}={code}"
    if m.get("outcome_label"):
        event = f"{m['outcome_label']}（{event}）"
    label = f"{m['label']}（第 {ctx['revision']} 版，{m['scope']}，{ctx['units']} 个{m['unit']}"
    if ctx.get("language_ids") is not None:
        label += f"，{ctx['language_ids']} 个语言标识"
    label += f"），{event}"
    point = numbers["point"]
    value = "无法估计"
    if group:
        names = m["group_labels"]
        left = names.get("focal") or group["comparison"] + " 组"
        right = names.get("reference") or group["reference"] + " 组"
        label += (
            f"，按 {m.get('group_meaning') or group['column']} 分组，{left} {fraction('focal_')} "
            f"减 {right} {fraction('reference_')}"
        )
        if point is not None:
            value = f"{100 * point:+.2f} 个百分点"
    else:
        label += f" 的观察数为 {fraction('')}"
        if point is not None:
            value = f"{100 * point:.2f}%"
    return f"{label}，{value}"
