"""Reproduce one addressed contrast on immutable members for tables, evidence and scripts."""

from collections import Counter
from fractions import Fraction
from math import fsum

from research_methods.sensitivity import estimate_contrast

from grammosaic.data.exploration.sampling import allocate_rows, member_frame
from grammosaic.errors import InvalidInputError
from grammosaic.research.comparison_target import comparison_codes
from grammosaic.research.estimate_contract import SampleEstimate
from grammosaic.research.evidence_parts import SampleReading


def _read_frame(columns, members, spec):
    target = spec.outcome_id
    axis = spec.contrast.column
    if target not in columns or axis not in columns:
        raise InvalidInputError("请从这张共同样本表中选择结果和分组测量。")
    if (spec.category is None) != (columns[target]["kind"] == "continuous"):
        raise InvalidInputError("比较比例时需要明确观察的类别。连续测量比较平均值。")
    group_codes = (spec.contrast.reference, spec.contrast.comparison)
    groups = comparison_codes(axis, columns[axis], members, group_codes, grouping=True)
    event, label = None, None
    if spec.category is not None:
        event, label = comparison_codes(target, columns[target], members, [spec.category])[0]
    frame = member_frame(members)
    for source, row in zip(members, frame, strict=True):
        observation = source["observation_ids"].get(target)
        # The same language outcome can support multiple societies; do not count
        # the pair or a common label as a new original observation.
        row.update(
            group=source["values"][axis],
            value=source["values"][target],
            observation=(source["object_keys"][target], str(observation))
            if observation is not None
            else source["object_keys"][target],
        )
    options = dict(
        statistic="mean" if event is None else "proportion",
        category=event,
        contrast=tuple(c for c, _ in groups),
        observation="observation",
        empty_string_is_category=event is not None
        and columns[target].get("empty_string_is_category") is True,
    )
    return frame, options, groups, label


def _calculate(allocation, options, positions=None):
    try:
        return estimate_contrast(allocation, positions=positions, **options)
    except (ValueError, KeyError, OverflowError) as exc:
        raise InvalidInputError(str(exc)) from exc


def allocation_range(members, positions, spec):
    """Filter by the declared contrast before sharing, never by a page or event."""
    if not spec or spec.allocation_scope == "sample":
        return positions
    axis = spec.contrast
    codes = {axis.reference, axis.comparison}
    return [i for i in positions if str(members[i]["values"][axis.column]) in codes]


def language_positions(members, positions, spec):
    """Keep all uses of a repeated entry, including those on the other side."""
    axis = spec.contrast
    by_side = {axis.reference: Counter(), axis.comparison: Counter()}
    indices = []
    for i in positions:
        row = members[i]
        code = str(row["values"][axis.column])
        if code in by_side and row["language_key"]:
            indices.append(i)
            by_side[code][row["language_key"]] += 1
    left, right = by_side.values()
    if spec.part == "shared_languages":
        wanted = left.keys() & right.keys()
    else:
        wanted = {k for k, count in (left + right).items() if count > 1}
    return [i for i in indices if members[i]["language_key"] in wanted]


def _weights(allocation, positions):
    weights = dict.fromkeys(positions, 0.0)
    weights.update(
        zip(allocation["rows"], (r["weight"] for r in allocation["members"]), strict=True)
    )
    return weights


def _languages(members, indices):
    return {members[i]["language_key"] for i in indices if members[i]["language_key"]}


def _side(data, members, name, label):
    return dict(
        side=name,
        code=str(data["group"]),
        label=label,
        estimate=data["estimate"],
        rows=len(data["rows"]),
        languages=len(_languages(members, data["rows"])),
        event_rows=data["observed_event_count"],
        weighted_numerator=data["weighted_numerator"],
        weight_denominator=data["weight_denominator"],
    )


def _selection(indices, members, text):
    if not text:
        return list(indices)
    search = text.strip().casefold()
    if not search:
        raise InvalidInputError("请给出要找的语言或社会名称。")
    fields = ("language_name", "society_name", "language_key", "society_key")
    return [
        i for i in indices if any(search in str(members[i].get(k) or "").casefold() for k in fields)
    ]


def _language_shares(members, selected, sides, weights):
    """Sum all selected contributions before paging. Here each share is a reciprocal."""
    if not selected or any(i not in sides for i in selected):
        return None
    languages = {members[i].get("language_key") for i in selected}
    if len(languages) != 1 or None in languages:
        return None
    first = members[selected[0]]
    return {
        "name": first.get("language_name") or first["language_key"],
        **{
            side: str(sum(Fraction(1, round(1 / weights[i])) for i in selected if sides[i] == side))
            for side in ("reference", "comparison")
        },
    }


def project_estimate(sample, query, *, comparison=None, mount=False):
    """The mounted population stays complete; positions always address the original frame."""
    spec = query.estimate
    exact = bool(sample["match_filter"])
    if (spec.retain_parent_weights or spec.part in {"removed", "reweighted"}) and not exact:
        raise InvalidInputError("请先选择仅保留精确配对，才能核查限定前后的贡献。")
    if comparison:
        for field in ("outcome_id", "category", "contrast"):
            if field in comparison and comparison[field] != spec.model_dump()[field]:
                raise InvalidInputError("结果、事件或比较方向与所选方案不同。请另列为一项比较。")
    members = sample.pop("members")
    frame, options, groups, label = _read_frame(sample["columns"], members, spec)
    if spec.allocation_scope == "compared" and query.weighting != "equal_language":
        raise InvalidInputError("在两组并集内平分时，请选择 equal_language。")
    active = list(range(len(members)))
    parent = allocate_rows(frame, query.weighting, allocation_range(members, active, spec))
    before = _weights(parent, active)
    full = _calculate(parent, options)
    allocation, result, weights = parent, full, before
    removed, changed = [], []
    effect = None
    if exact:
        active = [i for i, m in enumerate(members) if m.get("qualification") == "exact_glottocode"]
        included = set(active)
        removed = [i for i in range(len(members)) if i not in included]
        scoped = allocation_range(members, active, spec)
        retained = _calculate(parent, options, scoped)
        allocation = allocate_rows(frame, query.weighting, scoped)
        weights = _weights(allocation, active)
        changed = [i for i in active if before[i] != weights[i]]
        redistributed = _calculate(allocation, options)
        effect = dict(
            full=full["estimate"],
            retained=retained["estimate"],
            redistributed=redistributed["estimate"],
            removed=len(removed),
            reweighted=len(changed),
        )
        result = retained if spec.retain_parent_weights else redistributed
    chosen = before if spec.retain_parent_weights else weights
    sides = ("reference", "comparison")
    lookup = {
        "compared": result["rows"],
        "removed": removed,
        "reweighted": changed,
        "other_group": result["excluded_rows"]["other_group"],
    }
    if spec.allocation_scope == "compared":
        compared = set(result["rows"])
        lookup["other_group"] = [i for i in active if i not in compared]
    if spec.part in {"shared_languages", "repeated_languages"}:
        lookup[spec.part] = language_positions(members, result["rows"], spec)
    by_index = {}
    summary = []
    for name, data, (_, display) in zip(sides, result["groups"], groups, strict=True):
        summary.append(_side(data, members, name, display))
        lookup[name] = data["rows"]
        lookup[name + "_event"] = data.get("event_rows", [])
        by_index.update(dict.fromkeys(data["rows"], name))
    selected = _selection(lookup[spec.part], members, spec.search)
    if spec.parent_index is not None:
        if spec.parent_index not in selected:
            raise InvalidInputError("这一条原始记录不在所选组别或范围内。")
        selected = [spec.parent_index]
    event_rows = set(lookup["reference_event"] + lookup["comparison_event"])
    receipt = SampleEstimate(
        statistic=result["statistic"],
        event_label=label,
        direction=result["direction"],
        estimate=result["estimate"],
        groups=summary,
        allocation_rows=len(result["allocation"]["rows"]),
        compared_rows=len(result["rows"]),
        language_count=len(_languages(members, result["rows"])),
        shared_languages=len(
            _languages(members, lookup["reference"]) & _languages(members, lookup["comparison"])
        ),
        shared_observations=result["observations"]["shared"],
        other_group=len(lookup["other_group"]),
        selected_rows=len(selected),
        restriction=effect,
        selected_language=_language_shares(members, selected, by_index, chosen)
        if spec.search
        else None,
        method_references=allocation["method_references"] if query.weighting != "members" else [],
    )
    reading = SampleReading(weighting=query.weighting, design=query.design, estimate=spec)
    sample.update(
        estimate=receipt.model_dump(mode="json"),
        sample_reading=reading.model_dump(mode="json", exclude_none=True),
        total_weight=fsum(chosen[i] for i in active),
        weighting=query.weighting,
    )
    if formation := sample.get("formation"):
        formation["weighting"] = query.weighting
        for stage in formation["stages"]:
            if stage["stage"] == "joint_usable":
                stage["total_weight"] = sample["total_weight"]

    def contribution(i):
        weight = chosen.get(i, before[i])
        return dict(
            **{k: v for k, v in members[i].items() if k != "weight"},
            parent_index=i,
            original_weight=before[i],
            selected_weight=weights.get(i),
            weight=weight,
            share_denominator=round(1 / weight) if weight else None,
            side=by_index.get(i),
            event=i in event_rows if spec.category is not None and i in by_index else None,
        )

    if mount:
        sample["members"] = [contribution(i) for i in active]
        sample["selection_parent_indices"] = selected
        sample["estimate_parent_indices"] = lookup
        if spec.part == "removed":
            sample["removed_members"] = [contribution(i) for i in selected]
    elif query.view == "members":
        page = selected[query.offset : query.offset + query.limit]
        sample.update(members=[contribution(i) for i in page], offset=query.offset)
    return sample
