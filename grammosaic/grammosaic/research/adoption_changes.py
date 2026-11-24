"""Persist actual changes of a research material, independently of optional reasons."""

from uuid import uuid4

from sqlalchemy.orm import object_session

from grammosaic.app.storage import MemoryRow
from grammosaic.data.measurements.models import ContentReference
from grammosaic.data.measurements.semantics import code_key
from grammosaic.research.memory_contracts import MemoryEntry


def scientific_aspects(store, adoption):
    """Compare adopted meaning, excluding attribution and adoption rationale."""
    return {
        "measurement": adoption.measurement,
        "interpretations": [
            store.interpretation(ref).model_dump(
                mode="json", exclude={"id", "research_id", "author"}
            )
            for ref in adoption.interpretations
        ],
        "scope": adoption.scope,
        "included_codes": (
            None
            if adoption.included_codes is None
            else sorted({code_key(code) for code in adoption.included_codes})
        ),
        "representation": adoption.representation,
    }


def change_readings(session, research_id, operation):
    """Load exact before/after meanings only when this change is explicitly opened."""
    from grammosaic.research.measurement_interpretations import store_for

    store = store_for(session)
    readings = {}
    for side in ("before", "after"):
        adopted = store.adoption_content(
            research_id, ContentReference.model_validate(operation[side]["adoption"])
        )
        readings[side] = {
            "adoption": adopted.model_dump(mode="json"),
            "measurement": store.definition(adopted.measurement).model_dump(mode="json"),
            "interpretations": [
                store.interpretation(ref).model_dump(mode="json") for ref in adopted.interpretations
            ],
        }
    return readings


def category_change_receipt(session, research_id, before_material, after_material):
    """Describe exact saved adoption differences without loading the record directory."""
    from sqlalchemy import select

    from grammosaic.research.measurement_interpretations import store_for

    store = store_for(session)
    before_ref, after_ref = before_material["adoption"], after_material["adoption"]
    before = store.adoption_content(research_id, ContentReference.model_validate(before_ref))
    after = store.adoption_content(research_id, ContentReference.model_validate(after_ref))
    old, new = scientific_aspects(store, before), scientific_aspects(store, after)
    changed = [key for key in old if old[key] != new[key]]
    change_id = None
    if before_ref != after_ref and before.material_id == after.material_id:
        change_id = session.scalar(
            select(MemoryRow.id)
            .where(
                MemoryRow.research_id == research_id,
                MemoryRow.payload["operation"]["name"].as_string() == "material_adoption_changed",
                MemoryRow.payload["operation"]["after"]["adoption"]["id"].as_string()
                == after_ref["id"],
                MemoryRow.payload["operation"]["after"]["adoption"]["digest"].as_string()
                == after_ref["digest"],
                MemoryRow.payload["operation"]["before"]["adoption"]["digest"].as_string()
                == before_ref["digest"],
            )
            .order_by(MemoryRow.revision.desc())
            .limit(1)
        )
    return {
        "before": {
            "material_id": before_material["id"],
            "adoption": before_ref,
            "included_codes": before.included_codes,
        },
        "after": {
            "material_id": after_material["id"],
            "adoption": after_ref,
            "included_codes": after.included_codes,
        },
        "changed_aspects": changed,
        "unchanged_aspects": [key for key in old if key not in changed],
        "adoption_change_record_id": change_id,
    }


def record_change(record, material, previous, *, origin=None):
    """Record scientific differences; a new material or name edit is not a correction."""
    reference = material["adoption"]
    if not previous or previous == reference:
        return
    session = object_session(record)
    from grammosaic.research.measurement_interpretations import store_for
    from grammosaic.research.records import revision
    from grammosaic.research.workspace import now

    store = store_for(session)
    before = store.adoption_content(record.id, ContentReference.model_validate(previous))
    after = store.adoption_content(record.id, ContentReference.model_validate(reference))
    if before.material_id != after.material_id:
        return
    old_values, new_values = scientific_aspects(store, before), scientific_aspects(store, after)
    changed = [name for name in old_values if old_values[name] != new_values[name]]
    labels = {
        "measurement": "测量定义",
        "interpretations": "材料解释",
        "scope": "材料范围",
        "included_codes": "比较纳入类别",
        "representation": "数值表示",
    }
    summary = (
        "、".join(labels[name] for name in changed) + "已更新" if changed else "材料采用说明已更新"
    )
    identity = "adoption-change:" + str(uuid4())
    item = MemoryEntry(
        id=identity,
        kind="decision",
        record_type="reason",
        title=summary,
        summary=summary,
        content=summary,
        text=summary,
        basis="program_fact",
        origin=origin,
        created_at=now(),
        targets=[{"kind": "material", "id": material["id"]}],
        operation={
            "name": "material_adoption_changed",
            "outcome": "succeeded",
            "before": {"material_id": material["id"], "adoption": previous},
            "after": {"material_id": material["id"], "adoption": reference},
            "changed_aspects": changed,
        },
    )
    session.add(
        MemoryRow(
            id=identity,
            research_id=record.id,
            revision=revision(session, record.id) + 1,
            payload=item.model_dump(mode="json"),
        )
    )
    session.flush()
