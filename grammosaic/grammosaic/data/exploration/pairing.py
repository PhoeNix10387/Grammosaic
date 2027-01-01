"""Choose a correspondence independently of the values that will later be joined."""

import hashlib
import json

from grammosaic.data.exploration.types import ResolvedPairing, SampleMatchingBinding
from grammosaic.errors import ConflictError, InvalidInputError


def _installed(assets, source, collection):
    profile = assets.connections.decisions(source, collection)
    rows = profile["matches"]
    decisions = {
        row["society_object_id"]: dict(
            language_key=row["language_object_id"],
            state=row["state"],
            selected_candidate_id=row.get("selected_candidate_id"),
            qualification=row.get("qualification"),
        )
        for row in rows
    }
    if len(decisions) != len(rows):
        raise InvalidInputError("同一社会出现了多条采用记录，请先明确要使用的对应关系。")
    return profile["profile"]["profile_id"], decisions


def decision_table(assets, source, collection, societies, requested, reuse: ResolvedPairing | None):
    """Resolve a fixed table for the requested societies, keeping withheld decisions."""
    if reuse is None:
        profile_id, available = _installed(assets, source, collection)
        if not societies.keys() <= available.keys():
            raise InvalidInputError("Society has no decision in the installed matching")
    else:
        if source != reuse.language_source or collection != reuse.society_collection_id:
            raise ConflictError("原配对表与当前语言参照库或社会集不一致。")
        profile_id, available = reuse.profile_id, reuse.decisions

    # A new society outside the prior domain has no authority to acquire a default match.
    rows = {
        key: available.get(key)
        or dict(
            language_key=None,
            state="outside_reused_pairing",
            selected_candidate_id=None,
            qualification=None,
        )
        for key in societies
    }
    fingerprint = json.dumps(
        [getattr(assets, "id", None), profile_id, rows],
        sort_keys=True,
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    missing = sum(row["state"] == "outside_reused_pairing" for row in rows.values())
    binding = SampleMatchingBinding(
        language_source=source,
        society_collection_id=collection,
        population_id=profile_id,
        matching_id=profile_id,
        selection="frozen" if reuse else "explicit" if requested is not None else "default",
        table_ref="pairing:" + hashlib.sha256(fingerprint).hexdigest(),
        reused_from=reuse.origin if reuse else None,
        retained_decisions=len(rows) - missing if reuse else None,
        outside_table=missing if reuse else None,
    )
    assigned = {row["language_key"] for row in available.values() if row["language_key"]}
    return binding, rows, assigned


def ambiguous_language_sources(keys_by_source, anchor_source=None):
    """An adopted endpoint is exact. Crosswalks to it still require one-to-one codes."""
    ambiguous = {source for source, keys in keys_by_source.items() if len(keys) > 1}
    if anchor_source in ambiguous:
        # One foreign observation cannot be assigned to each same-code anchor.
        return keys_by_source.keys() - {anchor_source}
    return ambiguous


def link_endpoints(language_groups, society_groups, anchor_columns, decisions, assigned):
    """Keep the full code group for identity checks, but link each original separately."""
    by_anchor = {}
    for group in language_groups.values():
        keys = {key for v in anchor_columns for key, _ in group.get(v, [])}
        if not keys:
            # No anchor can authorize a link. Keep each other original visible once.
            originals = {}
            for column, entries in group.items():
                for key, records in entries:
                    originals.setdefault(key, {})[column] = [(key, records)]
            for key, original in originals.items():
                yield key, None, original, "matching_language_record_unavailable"
        for key in keys:
            by_anchor[key] = group
    linked = set()
    for society_key, group in society_groups.items():
        decision = decisions[society_key]
        language = decision["language_key"]
        language_group = by_anchor.get(language, {})
        reason = None
        if language is None:
            reason = decision["state"]
        elif not language_group:
            reason = "fixed_language_outside_scope"
        yield language, society_key, {**language_group, **group}, reason
        if language_group:
            linked.add(language)
    for language in by_anchor.keys() - linked:
        reason = "fixed_society_outside_scope" if language in assigned else "no_fixed_pair"
        yield language, None, by_anchor[language], reason
