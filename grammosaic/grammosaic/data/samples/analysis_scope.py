"""Explicit analytical quarantine; immutable source records remain available as evidence."""

RULE = "language-record-scope-v1"
QUARANTINED_GRAMBANK = frozenset({"cent2060", "east2449", "ocea1241", "poly1242"})
REASON = "quarantined_language_range_record"


def exclusion_reason(source, object_id):
    return REASON if source == "grambank" and object_id in QUARANTINED_GRAMBANK else None


def validate_language_scope(source, languages):
    excluded = sorted(o.object_id for o in languages if exclusion_reason(source, o.object_id))
    if excluded:
        raise ValueError(
            f"Matching population contains quarantined {source} range records: "
            f"{', '.join(excluded)}. Rebuild public read assets with {RULE} before preparation"
        )
