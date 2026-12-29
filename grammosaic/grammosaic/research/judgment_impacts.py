"""Small read projection of exact changed bases; no scientific verdict or recalculation."""

from collections import defaultdict

from grammosaic.data.measurements.models import ContentReference
from grammosaic.research.memory_contracts import JudgmentImpact


def needs_independent_review(entry):
    """Only direct evidence problems survive resolution of every projected cause."""
    return entry.status == "needs_review" and (
        bool(entry.review_reasons)
        or (
            not entry.pending_impacts
            and not any(c.judgment_review.outcome == "pending" for c in entry.judgment_checks)
        )
    )


def support_ids(entry):
    """A cited judgment supports a claim. A pointer to just one number does not."""
    cited = (
        ref.id for ref in entry.evidence_objects
        if ref.kind == "record" and not ref.pointer and ref.id != entry.supersedes
    )
    return tuple(dict.fromkeys([*entry.related_record_ids, *cited]))


def question_impacts(records, uses, qid, identity):
    """Trace open triggers up to, but never through, another use in this question.

    The global projection reports one example path per trigger. A parallel path
    may still need review, even if the example has been resolved in this question.
    Follow only triggers that remain open at every intervening record.
    """
    if not records[identity].pending_impacts:
        return []
    pending = [(identity, None)]
    visited = defaultdict(set)
    by_trigger = {}
    while pending:
        key, allowed = pending.pop()
        entry = records[key]
        inherited = set()
        for impact in entry.pending_impacts:
            trigger = impact.trigger_record_id
            if trigger in visited[key] or (allowed is not None and trigger not in allowed):
                continue
            visited[key].add(trigger)
            if impact.check_record_id:
                inherited.add(trigger)
            elif (qid, impact.dependency_record_id) not in uses:
                if key != identity:
                    impact = impact.model_copy(update={"check_record_id": key})
                by_trigger.setdefault(trigger, impact)
        if inherited:
            pending.extend(
                (parent, inherited) for parent in support_ids(entry)
                if parent in records and (qid, parent) not in uses
            )
    return list(by_trigger.values())


def _reference(value):
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    if not isinstance(value, dict) or not value.get("id") or not value.get("digest"):
        return None
    return value["id"], value["digest"]


def project_impacts(entries, dispositions, *, reads=None, live_only=None):
    """Match explicit adoption chains, then propagate only along declared support.

    Completed checks stop precisely the considered triggers. A later successor is
    a different trigger, even when it repeats content seen in an earlier adoption.
    """
    by_id = {entry.id: entry for entry in entries}
    supports = {entry.id: support_ids(entry) for entry in entries}
    technical = {entry.id for entry in entries if needs_independent_review(entry)}

    def completed(checked, trigger):
        return (
            trigger in by_id
            and trigger not in technical
            and checked.get(trigger) not in (None, "pending")
        )

    events = []
    for entry in entries:
        operation = entry.operation or {}
        if operation.get("name") == "material_adoption_changed":
            before, after = operation.get("before", {}), operation.get("after", {})
            old, new = _reference(before.get("adoption")), _reference(after.get("adoption"))
            if old and new and old != new:
                events.append((entry, old, new, operation.get("changed_aspects", [])))

    def material_changes(dependencies):
        result = {}
        for dependency in dependencies:
            original = _reference(dependency.adoption)
            current = original
            dependency_impacts = {}
            # Follow actual saved transitions. Returning to the exact dependency
            # closes that historical cycle; a later departure has its own trigger.
            for event, old, new, aspects in events:
                if old != current:
                    continue
                current = new
                if current == original:
                    dependency_impacts.clear()
                    continue
                changed = sorted(set(aspects) & set(dependency.aspects))
                if changed:
                    dependency_impacts[event.id] = JudgmentImpact(
                        trigger_record_id=event.id,
                        kind="material_adoption",
                        material_id=old[0],
                        adoption=dependency.adoption,
                        changed_aspects=changed,
                        reason=dependency.reason,
                    )
            if dependency_impacts and reads is not None:
                try:
                    before = reads.meaning(dependency.adoption)
                    after = reads.meaning(ContentReference(id=current[0], digest=current[1]))
                except (KeyError, ValueError):
                    # A missing original cannot establish that the saved change was reversed.
                    remaining = set(dependency.aspects)
                else:
                    remaining = {a for a in dependency.aspects if before[a] != after[a]}
                dependency_impacts = {
                    key: impact.model_copy(
                        update={
                            "changed_aspects": [a for a in impact.changed_aspects if a in remaining]
                        }
                    )
                    for key, impact in dependency_impacts.items()
                    if remaining.intersection(impact.changed_aspects)
                }
            for key, impact in dependency_impacts.items():
                prior = result.get(key)
                if prior is not None:
                    impact.changed_aspects = sorted(
                        set(prior.changed_aspects + impact.changed_aspects)
                    )
                result[key] = impact
        return result

    impacts = {entry.id: {} for entry in entries}
    for entry in entries:
        # Read projections are transient; inherited reminders are recomputed from
        # the exact dependencies and reviews rather than becoming permanent facts.
        entry.pending_impacts = []
        if entry.status == "superseded" or entry.action == "retire":
            continue
        pending = "pending" in dispositions.get(entry.id, {}).values()
        entry.status = "needs_review" if entry.id in technical or pending else "active"
        if entry.operation is not None:
            continue
        impacts[entry.id] = material_changes(entry.material_dependencies)
        for dependency_id in supports[entry.id]:
            dependency = by_id.get(dependency_id)
            if dependency is None:
                impacts[entry.id][dependency_id] = JudgmentImpact(
                    trigger_record_id=dependency_id,
                    kind="supporting_record",
                    dependency_record_id=dependency_id,
                    reason="原判断明确依赖的记录无法读取。",
                )
                continue
            seen = {dependency.id}
            successor = by_id.get(dependency.superseded_by)
            while successor and successor.id not in seen:
                seen.add(successor.id)
                impacts[entry.id][successor.id] = JudgmentImpact(
                    trigger_record_id=successor.id,
                    kind="supporting_record",
                    dependency_record_id=dependency_id,
                    reason="原判断依赖的记录已修订或撤回。",
                )
                successor = by_id.get(successor.superseded_by)
            if dependency.action == "retire":
                impacts[entry.id][dependency.id] = JudgmentImpact(
                    trigger_record_id=dependency.id,
                    kind="supporting_record",
                    dependency_record_id=dependency_id,
                    reason="原判断依赖的记录已撤回。",
                )
            elif dependency.status != "superseded":
                # Two independent reviews of the same support are two distinct
                # causes, even if that support has no use in this question.
                for check in dependency.judgment_checks:
                    if check.judgment_review.outcome == "pending":
                        impacts[entry.id][check.record_id] = JudgmentImpact(
                            trigger_record_id=check.record_id,
                            kind="supporting_record",
                            dependency_record_id=dependency_id,
                            reason=check.judgment_review.reason,
                        )
                if dependency_id in technical:
                    impacts[entry.id][dependency_id] = JudgmentImpact(
                        trigger_record_id=dependency_id,
                        kind="supporting_record",
                        dependency_record_id=dependency_id,
                        reason="原判断依赖的记录仍需复核。",
                    )
    for identity, current in impacts.items():
        checked = dispositions.get(identity, {})
        for trigger in list(current):
            if completed(checked, trigger):
                del current[trigger]
    # Fixed point over explicit support. Suppression happens before propagation,
    # so a retained upstream judgment ends this affected branch.
    changed = True
    while changed:
        changed = False
        for entry in entries:
            if (
                entry.operation is not None
                or entry.status == "superseded"
                or entry.action == "retire"
            ):
                continue
            current = impacts[entry.id]
            checked = dispositions.get(entry.id, {})
            for dependency_id in supports[entry.id]:
                for trigger, impact in impacts.get(dependency_id, {}).items():
                    if trigger in current or completed(checked, trigger):
                        continue
                    current[trigger] = impact.model_copy(
                        update={
                            "dependency_record_id": dependency_id,
                            "check_record_id": impact.check_record_id or dependency_id,
                            "reason": "支撑这项结论的判断仍需复核。",
                        }
                    )
                    changed = True
    for entry in entries:
        entry.pending_impacts = list(impacts[entry.id].values())
        if entry.pending_impacts:
            entry.status = "needs_review"
    # Only the use in a new population has these extra dependencies. Its own
    # review state carries them to downstream judgments in that question.
    return {
        identity: [
            impact for trigger, impact in material_changes(dependencies).items()
            if not completed(dispositions.get(identity, {}), trigger)
        ]
        for identity, dependencies in (live_only or {}).items()
    }
