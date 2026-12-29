"""Question-specific review follows actual inputs, contributing rows and denominators."""

import json
import zlib
from functools import cache

from sqlalchemy import select

from grammosaic.data.exploration.sampling import allocate_rows, member_frame
from grammosaic.research.evidence_parts import SampleReading
from grammosaic.research.judgment_dependencies import FrozenReads
from grammosaic.research.judgment_state import ReviewCause
from grammosaic.research.objects import RecordTarget
from grammosaic.research.pairing_authority import decisions_in_force
from grammosaic.research.sample_estimate import (
    _selection,
    _weights,
    allocation_range,
    language_positions,
)
from grammosaic.storage.workspace import PairingScenarioPage


def _contains(reading, index, values, contrast):
    if not reading:
        return True
    if reading.member_index is not None:
        return reading.member_index == index
    if estimate := reading.estimate:
        if estimate.part in {"removed", "reweighted", "shared_languages", "repeated_languages"}:
            return True
        group = str(values[estimate.contrast.column])
        if estimate.part in {"compared", "other_group"}:
            compared = group in {estimate.contrast.reference, estimate.contrast.comparison}
            return compared if estimate.part == "compared" else not compared
        side = estimate.part.removesuffix("_event")
        if group != getattr(estimate.contrast, side):
            return False
        return not estimate.part.endswith("_event") or (
            str(values[estimate.outcome_id]) == estimate.category
        )
    if not reading.cell:
        if contrast:
            return str(values.get(contrast["column"])) in {
                contrast["reference"],
                contrast["comparison"],
            }
        return True
    if reading.metric == "joint_proportion":
        return True
    x, y = (str(values.get(axis)) for axis in reading.axes)
    row, column = reading.cell
    if reading.metric == "row_proportion":
        return row == x
    if reading.metric == "column_proportion":
        return column == y
    return (row, column) == (x, y)


def _differences(past, current):
    """Compare either two alternatives or an alternative and the fixed assignment."""
    old = {change["society_key"]: change for change in past}
    new = {change["society_key"]: change for change in current}
    for k in sorted(old.keys() | new.keys()):
        row = old.get(k) or new[k]
        left = old[k]["after"] if k in old else row["before"]
        right = new[k]["after"] if k in new else row["before"]
        if left["language"] != right["language"]:
            yield row, left, right


def _audit_change(mount, reading, past, current):
    from .sample_diagnosis import selected_for_review

    for change, left, right in _differences(past, current):
        if mount.get("population") == "eligible":
            # A gap in an auxiliary or in the target does not discard the social record.
            return "原始记录的语言对应已变，需核对辅助资料和检验分组。"
        for side in (left, right):
            if selected_for_review(side["audit"], change["original_site_index"], reading.audit):
                return "这组选区内的对应已变，需核对入选对象和缺失原因。"
    return None


def _member_versions(past, current):
    """Apply each trial to the same original rows, including unchanged language peers."""

    def key(row):
        return row["language_key"], row["society_key"]

    base = {key(r): r for rows in (past, current) for r in rows if r["original_index"] is not None}

    def resolve(trial):
        rows = base.copy()
        for row in trial:
            if row["in_scenario"]:
                rows[key(row)] = row
            else:
                rows.pop(key(row))
        return list(rows.values())

    return resolve(past), resolve(current)


def _allocate(rows, reading, exact):
    """Use all peers of the affected languages, then assign the inspected weights."""
    weighting = reading.weighting if reading else "members"
    active = [i for i, r in enumerate(rows) if not exact or r["exact"]]
    if weighting == "members":
        return dict.fromkeys(active, 1)
    frame = member_frame(rows)
    if weighting == "equal_language_within_group":
        for item, row in zip(frame, rows, strict=True):
            item["group"] = row["values"][reading.estimate.contrast.column]
    scoped = allocation_range(rows, active, reading.estimate)
    if not scoped:
        return dict.fromkeys(active, 0.0)
    return _weights(allocate_rows(frame, weighting, scoped), active)


def mounted_weights(rows, reading, exact):
    """The script has access to all mounted members, even rows outside the contrast."""
    retain = reading.estimate and reading.estimate.retain_parent_weights
    weights = _allocate(rows, reading, exact and not retain)
    return {(rows[i]["language_key"], rows[i]["society_key"]): w for i, w in weights.items()}


def _contributions(rows, reading, contrast, exact, positions=None):
    """Compare contributors on the cited scope, allocating before filtering by side."""
    spec = reading and reading.estimate
    active = [i for i, r in enumerate(rows) if not exact or r["exact"]]
    if positions is not None:
        # Explicit links address the mounted members array. It can contain
        # members outside an estimate's two groups. Apply the script's actual
        # selection *after* assigning shares over the declared population.
        weights = _allocate(rows, reading, exact and not (spec and spec.retain_parent_weights))
        index = "exact_index" if exact else "original_index"
        return {
            (rows[i]["language_key"], rows[i]["society_key"]): weights[i]
            for i in active if rows[i][index] in positions
        }
    if spec and spec.part == "reweighted":
        full, restricted = _allocate(rows, reading, False), _allocate(rows, reading, True)
        weights = {i: (full[i], restricted[i]) for i in active if full[i] != restricted[i]}
        active = list(weights)
    elif spec and spec.part == "removed":
        active = [i for i, r in enumerate(rows) if not r["exact"]]
        weights = _allocate(rows, reading, False)
    else:
        weights = _allocate(rows, reading, exact and not (spec and spec.retain_parent_weights))
    if spec and spec.part in {"shared_languages", "repeated_languages"}:
        active = language_positions(rows, active, spec)
    if spec and spec.search:
        active = _selection(active, rows, spec.search)
    result = {}
    for i in active:
        row = rows[i]
        index = row["exact_index" if exact else "original_index"]
        if spec and spec.parent_index is not None and spec.parent_index != row["original_index"]:
            continue
        if _contains(reading, index, row["values"], contrast):
            result[row["language_key"], row["society_key"]] = weights[i]
    return result


def _eligible_link_role(mount, columns, current):
    """Can changing this correspondence alter a fixed original-unit assessment?"""
    from grammosaic.data.observation_units import SOCIETY

    target = columns.get(mount.get("target_column"), {}).get("unit")
    cross = {
        key
        for key in mount.get("predictor_columns") or ()
        if columns.get(key, {}).get("unit") != target
    }
    scheme = mount.get("assessment")
    if not scheme:
        # Raw frames expose links too. A file-level declaration alone cannot
        # tell us whether a free program used those fields.
        return "auxiliary" if cross else "uncertain"
    fields = {v["name"] for v in scheme.get("auxiliaries", ())}
    fields.update(scheme.get("audit", ()))
    for recovery in scheme.get("recovery", ()):
        fields.add(recovery.get("group"))
        fields.update(recovery.get("weight_by", ()))
    purged = set()
    for partition in scheme.get("designs", ()):
        fields.update(partition.get("blocks", ()))
        fields.update(partition.get("within", ()))
        purged.update(partition.get("purge_links", ()))
    if cross & fields:
        return "auxiliary"
    if target == SOCIETY and "language" in fields:
        return "grouping"
    shared = mount.get("isolate_with")
    if shared and current in {None, *shared}:
        # Both arms purge the very same union of possible links.
        purged.difference_update({"linked_languages", "source_works"})
    if (target == SOCIETY and purged & {"language", "linked_languages"}) or (
        "source_works" in purged and cross
    ):
        return "grouping"
    return None


def review_rows(session, study, scenario, view):
    if not scenario:
        return []
    rows = PairingScenarioPage
    return [
        item
        for page in session.scalars(
            select(rows.rows)
            .where(rows.research_id == study, rows.scenario_ref == scenario, rows.view == view)
            .order_by(rows.start)
        )
        for item in json.loads(zlib.decompress(page))
    ]


def check_pairings(session, study, events, uses, records, dependencies, *, reads=None):
    recent, _ = decisions_in_force(events)
    if not recent:
        return
    from .comparison_binding import comparison_for

    reads = reads or FrozenReads(session, {"id": study})
    relevant = {qid for qid, _ in recent}

    @cache
    def sources(identity):
        return [
            item for item in reads.sources(records[identity], positions=True)
            if item.get("sample_ref")
        ]

    @cache
    def load(scenario, view):
        return review_rows(session, study, scenario, view)

    @cache
    def members(prior, scenario):
        return _member_versions(load(prior, "review_members"), load(scenario, "review_members"))

    for (qid, identity), use in uses.items():
        if (
            qid not in relevant
            or use.position.status == "history"
            or use.position.scope_basis == "frozen"
        ):
            continue
        # An unassigned intermediate record has no separate disposition here.
        # Assigned parents propagate their own reviewed status via _support_checks.
        indirect = [
            parent
            for parent in dependencies[qid, identity]
            if (qid, parent) not in uses and records[parent].scope_basis != "frozen"
        ]
        for mount in (m for record in (identity, *indirect) for m in sources(record)):
            sample_ref = mount["sample_ref"]
            parent = sample_ref.removesuffix("/exact_glottocode")
            event = recent.get((qid, parent))
            if not event:
                continue
            scenario = (
                event.decision.scenario_ref if event.decision.disposition == "adopt" else None
            )
            reading = (
                SampleReading.model_validate(mount["sample_reading"])
                if mount.get("sample_reading")
                else SampleReading(weighting=mount["weighting"])
                if mount.get("weighting")
                else None
            )
            contrast = None
            if reading and reading.design and not reading.estimate:
                contrast = comparison_for(session, study, reading.design, sample_ref).get(
                    "contrast"
                )
            prior = mount.get("scenario_ref")
            selection = mount.get("selection")
            unsure = bool(selection and selection.uncertain)
            if mount["kind"] == "pairing_scenario":
                side = mount.get("pairing_side")
                if side == "baseline":
                    prior = None
                elif side == "both" and scenario in {prior, None}:
                    # Both versions are already compared by this product.
                    continue
                elif not side:
                    unsure = True
                    if prior == scenario:
                        prior = None
            if prior == scenario:
                continue
            if mount.get("population") == "eligible":
                role = _eligible_link_role(mount, reads.columns(sample_ref), scenario)
                if not role:
                    continue
                unsure = unsure or role == "uncertain"
            if mount.get("population") == "eligible" or reading and reading.audit:
                reason = _audit_change(
                    mount, reading, load(prior, "review"), load(scenario, "review")
                )
            else:
                positions = selection.rows if selection else None
                exact = parent != sample_ref
                previous, updated = members(prior, scenario)
                before = _contributions(previous, reading, contrast, exact, positions)
                after = _contributions(updated, reading, contrast, exact, positions)
                if before == after:
                    # A row map proves which original members contributed, but
                    # cannot establish where a newly eligible member would go.
                    if positions is None or not selection.aggregate:
                        continue
                    # A new peer can be shared only in conjunction with an older row.
                    added = {
                        (r["language_key"], r["society_key"])
                        for r in updated if r["original_index"] is None
                    }
                    if not added.intersection(_contributions(updated, reading, contrast, exact)):
                        continue
                    unsure = True
                reason = (
                    "同一语言对应的其他社会有变，这条记录分到的权重已变。"
                    if before.keys() == after.keys()
                    else "这项判断所用的配对或分母已变，需核对采用新条件后的结果。"
                )
            if not reason:
                continue
            if mount.get("input_run") and mount["kind"] != "common_sample":
                source = RecordTarget(
                    kind="input", id=mount["input_run"], artifact_name=mount["name"]
                )
            else:
                source = RecordTarget(kind="common_sample", id=sample_ref, sample_reading=reading)
            use.require(
                ReviewCause(
                    id=event.id,
                    kind="uncertain" if unsure else "condition",
                    source=source,
                    reason=reason
                    if not unsure
                    else (
                        "这项计算使用了配对对照文件，未说明采用哪一侧，需核实当前结果的依据。"
                        if mount["kind"] == "pairing_scenario"
                        else "现有记录不足以确认配对变更是否影响所引的行或图中选区。"
                        if selection and (selection.uncertain or selection.rows is not None)
                        else "原始观测没有变化，需确认这项计算是否使用了已改动的对应关系。"
                    ),
                )
            )
