"""Withdraw exact contributions while retaining independent edits to the same study."""

from collections import defaultdict
from uuid import uuid4

from sqlalchemy import func, select

from grammosaic.app import storage as db
from grammosaic.research.inquiry import visible_revision


def _link(item):
    if isinstance(item, str):
        return item
    if "measurement" in item:
        return item["measurement"]["id"], item["measurement"]["digest"]
    return item["analysis_id"]


def _reapply(previous, edited, base):
    """Replay what a later editor changed, never the entire inherited snapshot."""
    if previous == edited:
        return base
    if isinstance(previous, list):
        old = {_link(i): i for i in previous}
        kept = {_link(i): i for i in base}
        result = []
        for item in edited:
            key = _link(item)
            if key not in old:
                result.append(item)
            elif key in kept:
                result.append(_reapply(old[key], item, kept[key]))
        # A removed link that the later editor never saw returns with the original.
        result.extend(i for i in base if _link(i) not in old)
        return result
    if isinstance(previous, dict) and isinstance(edited, dict) and isinstance(base, dict):
        result = dict(base)
        for key in previous.keys() | edited.keys():
            if key not in edited:
                result.pop(key, None)
            elif key not in previous:
                result[key] = edited[key]
            elif previous[key] != edited[key]:
                result[key] = _reapply(previous[key], edited[key], base.get(key))
        return result
    return edited


def _remove_links(content, removed, artifacts):
    if content["kind"] == "concept":
        return content
    uses = []
    for use in content["uses"]:
        if use["analysis_id"] in removed:
            continue
        table = use.get("table")
        if table and (
            table["run_id"] in removed or (table["run_id"], table["artifact_name"]) in artifacts
        ):
            use = {**use, "table": None}
        uses.append(use)
    return {
        **content,
        "concept_ids": [i for i in content["concept_ids"] if i not in removed],
        "related_ids": [i for i in content["related_ids"] if i not in removed],
        "uses": uses,
    }


def _restore_revisions(session, rid, removed, artifacts):
    row = db.InquiryRevisionRow
    revisions = defaultdict(list)
    for item in session.scalars(
        select(row).where(row.research_id == rid, visible_revision()).order_by(row.version)
    ):
        revisions[item.subject_id].append(item)
    removed.update(key for key, chain in revisions.items() if chain[0].id in removed)
    retired = set()
    for key, chain in revisions.items():
        base = previous = high = None
        for item in chain:
            payload = item.payload
            original = payload["content"]
            withdrawn = item.id in removed or key in removed
            if not withdrawn:
                current = (
                    _reapply(previous, original, base)
                    if previous is not None and previous != base
                    else original
                )
                base = _remove_links(current, removed, artifacts)
            previous = original
            if not withdrawn and original == base and high is None:
                continue
            # Preserve the address, not the withdrawn wording. Reusing this version
            # would let another window overwrite a different question on retry.
            retired.add((key, item.version))
            item.payload = {"withdrawn": True}
            if not withdrawn:
                if high is None:
                    high = session.scalar(
                        select(func.max(row.version)).where(
                            row.research_id == rid, row.subject_id == key
                        )
                    )
                high += 1
                session.add(
                    row(
                        id=uuid4().hex,
                        research_id=rid,
                        subject_id=key,
                        version=high,
                        payload={**payload, "content": base},
                    )
                )
    return retired


def restore_links(session, rid, removed, artifacts):
    """Follow actual versions, uses and decision predecessors, not shared analysis membership."""
    retired = _restore_revisions(session, rid, removed, artifacts)

    def lost(target):
        if not target:
            return False
        key = target["id"]
        return (
            key in removed
            or (target["kind"] == "code" and (key, target.get("artifact_name")) in artifacts)
            or (
                target["kind"] == "inquiry"
                and target.get("version")
                and (key, int(target["version"])) in retired
            )
        )

    row = db.JudgmentChangeRow
    # Decision links point backwards. One pass also retires reviews of withdrawn uses.
    for item in session.scalars(select(row).where(row.research_id == rid).order_by(row.sequence)):
        payload = item.payload
        decision = payload["decision"]
        if (
            item.id in removed
            or any(
                decision.get(k) in removed
                for k in (
                    "question_id",
                    "previous_id",
                    "record_id",
                    "resulting_record_id",
                    "analysis_id",
                )
            )
            or (decision.get("question_id"), payload.get("question_version")) in retired
            or any(pair in retired for pair in payload["concept_versions"].items())
            or payload.get("adoption_id") in removed
            or removed.intersection(decision.get("addressed", ()))
            or any(lost(cause.get("source")) for cause in payload.get("reviewed", ()))
            or any(lost(decision.get(k)) for k in ("source", "basis", "replacement"))
        ):
            removed.add(item.id)
            session.delete(item)
