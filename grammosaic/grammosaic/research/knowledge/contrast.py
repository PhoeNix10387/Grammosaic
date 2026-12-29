"""Change the coding on shared units before changing coverage. No model is fitted."""

from __future__ import annotations

import json
import math
from collections import Counter
from typing import Literal

from pydantic import Field, model_validator
from research_methods import compare_sensitivity

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.comparison_target import GroupContrast
from grammosaic.research.knowledge import tables
from grammosaic.research.knowledge.identity import KeyAlignment, read_pair
from grammosaic.research.knowledge.models import Index, Text
from grammosaic.research.sample_comparison import keyed_support
from grammosaic.storage.workspace import StudyKnowledgeRow


class Frame(Model):
    id: Text = Field(description="Exact saved coding edition.")
    label: Text
    outcome: Text
    group: GroupContrast | None = Field(
        default=None, description="Comparison minus reference. Omit for a single proportion."
    )
    language: Text | None = Field(
        default=None,
        description=(
            "Column of language identifiers for counting distinct identifiers, not independent "
            "units."
        ),
    )
    assignment: Text | None = Field(
        default=None, description="Optional column of assignments distinct from the unit key."
    )
    weight: Text | None = Field(
        default=None, description="One per row by default. Otherwise a nonnegative contribution."
    )
    where: dict[Text, str] = Field(
        default_factory=dict,
        description="Exact inclusion conditions before checking group or outcome availability.",
    )


class Contribution(Model):
    stage: Literal["left", "left_shared", "changed_with_left_weights", "right_shared", "right"]
    group: Literal["reference", "focal"] | None = None
    numerator: bool = False


class Contrast(Model):
    question: Text = Field(
        description="What proportion or difference uses the same unit and event?"
    )
    event: str = Field(
        description=(
            "Shared event code. An empty string requires an explicit outcome label in both "
            "editions. Keep other observed outcomes in the denominator."
        ),
    )
    left: Frame
    right: Frame
    key_alignment: KeyAlignment | None = Field(
        default=None,
        description=(
            "Without a shared key space or a justified alignment, read each side separately."
        ),
    )
    changed_conditions: list[Text] = Field(
        default_factory=list,
        description="List joint changes such as source and criterion. Do not infer a cause.",
    )
    contribution: Contribution | None = Field(
        default=None,
        description=(
            "Inspect a stage's observed units. Use numerator=true for events only. Combine with "
            "view=members or a narrower subset."
        ),
    )
    view: Literal[
        "summary",
        "changes",
        "shared",
        "left_only",
        "right_only",
        "group_changed",
        "excluded",
        "members",
    ] = "summary"
    offset: Index = 0
    limit: int = Field(default=20, ge=1, le=150)

    @model_validator(mode="after")
    def same_target(self):
        if (self.left.group is None) != (self.right.group is None):
            raise ValueError("Compare the same quantity on both sides.")
        if self.left.label == self.right.label:
            raise ValueError("Use two distinct labels.")
        if self.contribution and self.contribution.group and not self.left.group:
            raise ValueError("There are no groups in this proportion.")
        return self


def _frame(side, row, frame, event):
    info, records, index = side
    required = set(frame.where) | {
        v
        for v in (
            frame.outcome,
            frame.language,
            frame.assignment,
            frame.weight,
            frame.group and frame.group.column,
        )
        if v
    }
    if missing := required - set(info["fields"]):
        raise InvalidInputError("编码表未包含指定的字段 " + ", ".join(sorted(missing)))

    unavailable = tables.undetermined_codes(info)
    if unavailable(frame.outcome, event):
        if event == "":
            raise InvalidInputError("选择空串事件时，两版结果列都须为空串命名，不可列为未定。")
        raise InvalidInputError("所选事件列为未定值。请核对编码说明。")
    if frame.group and any(
        unavailable(frame.group.column, k) for k in (frame.group.comparison, frame.group.reference)
    ):
        raise InvalidInputError("分组和参照值必须是可判定的类别。")
    included = {}
    candidates = {}
    reasons = Counter()
    present = set()
    languages_before = set()
    for key, i in index.items():
        r = records[i]
        labels = []
        if any(r[k] != v for k, v in frame.where.items()):
            labels.append("outside_selection")
        group = None
        if frame.group:
            value = r[frame.group.column]
            if value == frame.group.comparison:
                group = "focal"
            elif value == frame.group.reference:
                group = "reference"
            else:
                labels.append(
                    "undetermined_group"
                    if unavailable(frame.group.column, value)
                    else "other_group"
                )

        def optional(name, record=r):
            if name and record[name].strip() and not unavailable(name, record[name]):
                return record[name]
            return None

        language = optional(frame.language)
        if not labels and language:
            languages_before.add(language)
        value = r[frame.outcome]
        if unavailable(frame.outcome, value):
            labels.append("undetermined_outcome")
            value = None
        weight = 1.0
        if frame.weight:
            raw = optional(frame.weight)
            if raw is None:
                labels.append("missing_weight")
                weight = None
            else:
                try:
                    weight = float(raw)
                    if not math.isfinite(weight) or weight < 0:
                        raise ValueError
                except ValueError as exc:
                    raise InvalidInputError(f"第 {i + 1} 条记录的权重不是非负有限数。") from exc
        unit = dict(
            unit_key=json.dumps(key, ensure_ascii=False),
            group=group,
            language_id=language,
            assignment_key=optional(frame.assignment),
            value=value,
            weight=weight,
        )
        candidates[key] = {
            **unit,
            "index": i,
            "excluded_by": labels,
            "key": [r[k] for k in info["key"]],
        }
        reasons.update(labels)
        if labels:
            continue
        included[key] = unit
        if language:
            present.add(language)
    summary = dict(
        id=row.id,
        title=row.title,
        revision=row.revision,
        unit=info["unit"],
        key=info["key"],
        key_meanings=info["key_meanings"],
        key_namespace=info["key_namespace"],
        scope=row.payload.get("scope"),
        rows=len(records),
        criteria=frame.model_dump(mode="json", exclude_none=True),
        outcome_meaning=info["fields"][frame.outcome],
        empty_string_is_category=not unavailable(frame.outcome, ""),
        group_meaning=info["fields"][frame.group.column] if frame.group else None,
        considered=sum(
            not set(c["excluded_by"]).intersection(
                {"outside_selection", "other_group", "undetermined_group"}
            )
            for c in candidates.values()
        ),
        included=len(included),
        excluded=len(records) - len(included),
        overlapping_reasons=dict(reasons),
    )
    if frame.language:
        summary.update(
            considered_language_ids=len(languages_before),
            language_ids=len(present),
            missing_language_ids=sum(r["language_id"] is None for r in included.values()),
        )
    labels = {(s["column"], s["code"]): s["label"] for s in info.get("labels", [])}
    if (frame.outcome, event) in labels:
        summary["outcome_label"] = labels[frame.outcome, event]
    if frame.group:
        summary["group_labels"] = {
            role: labels[frame.group.column, code]
            for role, code in (
                ("focal", frame.group.comparison),
                ("reference", frame.group.reference),
            )
            if (frame.group.column, code) in labels
        }
    return summary, candidates, included


def _estimate(result, label, units, *, stage, origin, weight_origin):
    return dict(
        stage=stage,
        label=label,
        origin=origin,
        weight_origin=weight_origin,
        units=len(units),
        language_ids=len({r["language_id"] for r in units.values() if r["language_id"]})
        if units and any(r["language_id"] for r in units.values())
        else None,
        status=result["status"],
        estimate=result["estimate"],
        groups=result["groups"],
    )


def _pages(query, frames, support, rows):
    if query.view == "summary" and not query.contribution:
        return {}
    if support is None and (
        query.view not in {"summary", "members", "excluded"}
        or (query.contribution and query.contribution.stage not in {"left", "right"})
    ):
        # No answer to an overlap query is different from a known empty set.
        return {"records": [], "matched": None, "next_offset": None}
    by_key = {}
    for status, keys in (support or {}).items():
        if status == "shared":
            continue
        for identity in keys:
            by_key.setdefault(tuple(json.loads(identity)), []).append(status)
    items = []
    total = 0
    for key in sorted(frames[0][1].keys() | frames[1][1].keys()):
        flags = by_key.get(key, [])
        a, b = (key in frame[2] for frame in frames)
        if query.contribution:
            focus = query.contribution
            if focus.stage not in {"left", "right"} and not (a and b):
                continue
            included = frames[0 if focus.stage in {"left", "left_shared"} else 1][2].get(key)
            if (
                not included
                or (focus.group and included["group"] != focus.group)
                or (focus.numerator and included["value"] != query.event)
            ):
                continue
        if not {
            "summary": a or b,
            "members": a or b,
            "shared": a and b,
            "changes": bool(flags),
            "left_only": a and not b,
            "right_only": b and not a,
            "group_changed": "group_changed" in flags,
            "excluded": any(key in f[1] and key not in f[2] for f in frames),
        }[query.view]:
            continue
        total += 1
        if not query.offset < total <= query.offset + query.limit:
            continue
        item = {"key": list(key[1:]), "changes": flags}
        for side, frame, row in zip(("left", "right"), frames, rows, strict=True):
            if candidate := frame[1].get(key):
                info = {k: v for k, v in candidate.items() if k != "unit_key"}
                if isinstance(row, StudyKnowledgeRow):
                    info["target"] = {
                        "kind": "knowledge",
                        "id": row.id,
                        "row_indices": [info["index"]],
                    }
                item[side] = info
        items.append(item)
    end = query.offset + query.limit
    return {"records": items, "matched": total, "next_offset": end if end < total else None}


def calculate(service, owner, study, query, *, assistant=False):
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        rows = [tables.accessible(session, owner, study, f.id) for f in (query.left, query.right)]
        private = [row.id for row in rows if not isinstance(row, StudyKnowledgeRow)]
        sides, identity = read_pair(session, rows, query.key_alignment)
        frames = [
            _frame(side, row, f, query.event)
            for side, row, f in zip(sides, rows, (query.left, query.right), strict=True)
        ]
        if assistant:
            from grammosaic.research.knowledge.access import track

            track(session, study, private, assistant)
    (left, _, a), (right, _, b) = frames
    result = dict(
        kind="coding_contrast",
        collection="personal" if private else "study",
        question=query.question,
        event=query.event,
        unit=left["unit"] if left["unit"] == right["unit"] else None,
        contrast="focal_minus_reference" if query.left.group else "proportion",
        left=left,
        right=right,
        changed_conditions=query.changed_conditions,
        **identity,
    )
    target = dict(
        target_key=query.question,
        statistic="proportion",
        category=query.event,
        contrast=("reference", "focal") if query.left.group else None,
    )
    try:
        if result["identity"]["status"] == "unresolved":
            stages = []
            for name, (frame, _, members) in zip(("left", "right"), frames, strict=True):
                endpoint = compare_sensitivity(
                    list(members.values()),
                    {},
                    empty_string_is_category=frame["empty_string_is_category"],
                    **target,
                )["baseline"]
                step = _estimate(
                    endpoint,
                    frame["criteria"]["label"],
                    members,
                    stage=name,
                    origin=name,
                    weight_origin=name,
                )
                stages.append(dict(step, scope="本表样本", show=True))
            return dict(
                result,
                stages=stages,
                membership=None,
                changes={},
                directions=[],
                joint_changes=[],
                fixed_outcome=None,
                status="unresolved_identity",
                delta_right_minus_left=None,
                ordered_changes=None,
                **_pages(query, frames, None, rows),
            )
        computed = compare_sensitivity(
            list(a.values()),
            {"second": list(b.values())},
            empty_string_is_category=(
                left["empty_string_is_category"] or right["empty_string_is_category"]
            ),
            **target,
        )
    except (ValueError, OverflowError) as error:
        raise InvalidInputError("不能按当前样本计算比例，请核对分组、成员与权重。") from error
    after = computed["alternatives"]["second"]
    parts = after["decomposition"]
    support = after["support"]
    shared = a.keys() & b.keys()
    first = {k: a[k] for k in shared}
    last = {k: b[k] for k in shared}
    stages = [
        _estimate(
            computed["baseline"],
            query.left.label,
            a,
            stage="left",
            origin="left",
            weight_origin="left",
        ),
        _estimate(
            parts["baseline_shared"],
            query.left.label,
            first,
            stage="left_shared",
            origin="left",
            weight_origin="left",
        ),
        _estimate(
            parts["alternative_values_and_groups_with_baseline_weights"],
            query.right.label,
            last,
            stage="changed_with_left_weights",
            origin="right",
            weight_origin="left",
        ),
        _estimate(
            parts["alternative_shared"],
            query.right.label,
            last,
            stage="right_shared",
            origin="right",
            weight_origin="right",
        ),
        _estimate(
            after, query.right.label, b, stage="right", origin="right", weight_origin="right"
        ),
    ]
    direction = Counter(
        (a[k]["group"], b[k]["group"]) for k in shared if a[k]["group"] != b[k]["group"]
    )
    counts = {k: len(v) for k, v in support.items() if k.endswith("_changed")}
    # A shared stage can coincide with an endpoint by design. Never decide
    # which stages to show by comparing rounded estimates.
    labels = [
        ("起始样本" if not shared or len(a) != len(shared) else "共同样本", True),
        ("共同样本", bool(shared) and len(a) != len(shared)),
        ("共同样本，沿用起始权重", bool(counts.get("weight_changed"))),
        ("共同样本", bool(shared) and len(b) != len(shared)),
        ("新样本" if not shared or len(b) != len(shared) else "共同样本", True),
    ]
    for step, (scope, show) in zip(stages, labels, strict=True):
        step.update(scope=scope, show=show)
    joint = [
        k
        for k in (
            "group_changed",
            "value_changed",
            "assignment_changed",
            "language_cluster_changed",
        )
        if counts.get(k)
    ]
    return dict(
        result,
        stages=stages,
        membership=keyed_support(a, b).model_dump(),
        changes=counts,
        directions=[{"from": x, "to": y, "count": n} for (x, y), n in sorted(direction.items())],
        joint_changes=joint,
        fixed_outcome=counts["value_changed"] == 0 if shared else None,
        status=parts["status"],
        delta_right_minus_left=after["delta"],
        ordered_changes={
            k: parts[k]
            for k in (
                "remove_baseline_only_delta",
                "values_and_groups_then_weights",
                "weights_then_values_and_groups",
                "interaction_delta",
                "add_alternative_only_delta",
            )
        },
        **_pages(query, frames, support, rows),
    )
