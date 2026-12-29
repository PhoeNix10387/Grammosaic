"""Scientific record content shared by delegated delivery and independent review."""

import hashlib
import json

from grammosaic.research.reading import current_requirements


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


SCIENTIFIC_FIELDS = (
    "id",
    "status",
    "action",
    "judgment_kind",
    "research_question",
    "summary",
    "content",
    "text",
    "basis",
    "evidence_scope",
    "qualification",
    "limitations",
    "targets",
    "evidence_refs",
    "evidence_objects",
    "material_dependencies",
    "quantity_readings",
    "key_comparisons",
    "judgment_review",
    "judgment_checks",
    "pending_impacts",
    "related_record_ids",
    "challenges_record_ids",
    "concern",
    "closure_review",
    "review_reasons",
    "reconsider_when",
)


def record_basis(records, record):
    """Current explicit support and objections; unrelated notes do not change coverage."""
    from grammosaic.assistant.tasks.memory import select_entries
    from grammosaic.research.memory_contracts import MemoryEntry

    entries = [MemoryEntry.model_validate(value) for value in records]
    related = select_entries(
        entries,
        record_ids=[record["id"]],
        include_global=False,
        scoped=True,
        include_related_concerns=False,
    )
    return [
        {key: value.get(key) for key in SCIENTIFIC_FIELDS
         if key != "evidence_scope" or value.get(key) is not None}
        for value in sorted(
            (item.model_dump(mode="json") for item in related), key=lambda v: v["id"]
        )
    ]


def record_stamp(research, records, record):
    related = record_basis(records, record)
    targets = {
        (target["kind"], target["id"])
        for item in related
        for target in [*item["targets"], *(item.get("evidence_objects") or [])]
    }
    guidance = [
        item
        for item in current_requirements(research.get("requirements", []))
        if not item.get("targets")
        or any((target["kind"], target["id"]) in targets for target in item["targets"])
    ]
    return fingerprint([{"goal": research.get("question"), "expert_guidance": guidance}, related])
