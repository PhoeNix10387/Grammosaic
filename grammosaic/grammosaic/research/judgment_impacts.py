"""Small read projection of exact changed bases; no scientific verdict or recalculation."""

from grammosaic.research.memory_contracts import JudgmentImpact

_PREFIX = "Changed basis requires judgment check: "


def _reference(value):
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    if not isinstance(value, dict) or not value.get("id") or not value.get("digest"):
        return None
    return value["id"], value["digest"]


def project_impacts(entries, dispositions, *, adoption_store=None, research_id=None):
    """Match explicit adoption chains, then propagate only along declared support.

    Completed checks stop precisely the considered triggers. A later successor is
    a different trigger, even when it repeats content seen in an earlier adoption.
    """
    by_id = {entry.id: entry for entry in entries}
    adopted_values = {}

    def values(reference):
        from grammosaic.data.measurements.models import ContentReference
        from grammosaic.research.adoption_changes import scientific_aspects

        if reference not in adopted_values:
            adoption = adoption_store.adoption_content(
                research_id, ContentReference(id=reference[0], digest=reference[1])
            )
            adopted_values[reference] = scientific_aspects(adoption_store, adoption)
        return adopted_values[reference]

    technical = {
        entry.id
        for entry in entries
        if entry.status == "needs_review"
        and (
            not entry.review_reasons
            or any(
                not reason.startswith(
                    (_PREFIX, "Explicit supporting record ", "Judgment check pending ", "Awaiting upstream judgment check: ")
                )
                for reason in entry.review_reasons
            )
        )
    }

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
    impacts = {entry.id: {} for entry in entries}
    for entry in entries:
        # Read projections are transient; inherited reminders are recomputed from
        # the exact dependencies and reviews rather than becoming permanent facts.
        entry.pending_impacts = []
        previous_reasons = entry.review_reasons
        entry.review_reasons = [
            reason
            for reason in entry.review_reasons
            if not reason.startswith(_PREFIX)
            and not reason.startswith("Explicit supporting record ")
            and not reason.startswith("Awaiting upstream judgment check: ")
        ]
        if entry.status == "needs_review" and previous_reasons and not entry.review_reasons:
            entry.status = "active"
        if entry.operation is not None or entry.status == "superseded" or entry.action == "retire":
            continue
        for dependency in entry.material_dependencies:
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
            if dependency_impacts and adoption_store is not None:
                original_values, current_values = values(original), values(current)
                remaining = {
                    aspect
                    for aspect in dependency.aspects
                    if original_values[aspect] != current_values[aspect]
                }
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
                prior = impacts[entry.id].get(key)
                if prior is not None:
                    impact.changed_aspects = sorted(
                        set(prior.changed_aspects + impact.changed_aspects)
                    )
                impacts[entry.id][key] = impact
        for dependency_id in entry.related_record_ids:
            dependency = by_id.get(dependency_id)
            if dependency is None:
                impacts[entry.id][dependency_id] = JudgmentImpact(
                    trigger_record_id=dependency_id,
                    kind="supporting_record",
                    dependency_record_id=dependency_id,
                    reason="Explicit supporting record is unavailable.",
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
                    reason="Explicit supporting record was revised or withdrawn.",
                )
                successor = by_id.get(successor.superseded_by)
            if dependency.action == "retire":
                impacts[entry.id][dependency.id] = JudgmentImpact(
                    trigger_record_id=dependency.id,
                    kind="supporting_record",
                    dependency_record_id=dependency_id,
                    reason="Explicit supporting record was withdrawn.",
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
            for dependency_id in entry.related_record_ids:
                dependency = by_id.get(dependency_id)
                for trigger, impact in impacts.get(dependency_id, {}).items():
                    if trigger in current or completed(checked, trigger):
                        continue
                    current[trigger] = impact.model_copy(
                        update={
                            "dependency_record_id": dependency_id,
                            "check_record_id": impact.check_record_id or dependency_id,
                            "reason": "Explicit supporting judgment requires this check.",
                        }
                    )
                    changed = True
                if (
                    dependency
                    and dependency.status == "needs_review"
                    and not impacts[dependency_id]
                    and dependency_id not in current
                    and not completed(checked, dependency_id)
                ):
                    current[dependency_id] = JudgmentImpact(
                        trigger_record_id=dependency_id,
                        kind="supporting_record",
                        dependency_record_id=dependency_id,
                        reason="Explicit supporting record needs review.",
                    )
                    changed = True
    for entry in entries:
        entry.pending_impacts = list(impacts[entry.id].values())
        if entry.pending_impacts:
            entry.status = "needs_review"
            entry.review_reasons.extend(
                (
                    f"Awaiting upstream judgment check: {impact.check_record_id}"
                    if impact.check_record_id and impact.trigger_record_id == entry.id
                    else f"Explicit supporting record {impact.trigger_record_id} "
                    "is unavailable or needs review."
                    if impact.kind == "supporting_record"
                    and impact.trigger_record_id == impact.dependency_record_id
                    else _PREFIX + impact.trigger_record_id
                )
                for impact in entry.pending_impacts
            )
