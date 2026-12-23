"""Question-specific review follows actual inputs, contributing rows and denominators."""

import json
import zlib
from functools import cache

from sqlalchemy import select

from grammosaic.app.storage import PairingScenarioPage
from grammosaic.research.evidence_parts import SampleReading
from grammosaic.research.judgment_dependencies import _FrozenReads
from grammosaic.research.judgment_state import ReviewCause
from grammosaic.research.objects import RecordTarget
from grammosaic.research.pairing_authority import decisions_in_force


def _contains(reading, index, values, contrast):
    if not reading:
        return True
    if reading.member_index is not None:
        return reading.member_index == index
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


def _affects(mount, reading, contrast, past, current, weights):
    from .sample_diagnosis import selected_for_review

    for change, left, right in _differences(past, current):
        if mount.get("population") == "eligible":
            # A gap in an auxiliary or in the target does not discard the social record.
            return "原始记录的语言对应已变，需核对辅助资料和检验分组。"
        for side in (left, right):
            if reading and reading.audit:
                if selected_for_review(side["audit"], change["original_site_index"], reading.audit):
                    return "这组选区内的对应已变，需核对入选对象和缺失原因。"
            elif side["values"] is not None and _contains(
                reading, change["original_index"], side["values"], contrast
            ):
                return "这项判断所用的配对或分母已变，需核对采用新条件后的结果。"
    if (
        reading
        and reading.weighting == "equal_language"
        and any(
            _contains(reading, row["original_index"], row["values"], contrast) for row in weights
        )
    ):
        return "同一语言对应的其他社会有变，这条记录分到的权重已变。"
    return None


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


def check_pairings(session, study, events, uses, records, dependencies, *, reads=None):
    recent, _ = decisions_in_force(events)
    if not recent:
        return
    from .comparison_target import comparison_for

    reads = reads or _FrozenReads(session, {"id": study})
    relevant = {qid for qid, _ in recent}

    @cache
    def sources(identity):
        return [item for item in reads.sources(records[identity]) if item.get("sample_ref")]

    @cache
    def load(scenario, view):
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
            event = recent.get((qid, sample_ref))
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
            contrast = (
                comparison_for(session, study, reading.design, sample_ref).get("contrast")
                if reading and reading.design
                else None
            )
            prior = mount.get("scenario_ref")
            unsure = False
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
                unsure = role == "uncertain"
            reason = _affects(
                mount,
                reading,
                contrast,
                load(prior, "review"),
                load(scenario, "review"),
                load(scenario, "reweighted")
                if reading and reading.weighting == "equal_language"
                else [],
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
                        else "原始观测没有变化，需确认这项计算是否使用了已改动的对应关系。"
                    ),
                )
            )
