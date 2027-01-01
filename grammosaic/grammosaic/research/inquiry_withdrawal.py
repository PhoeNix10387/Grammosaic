"""Withdraw exact contributions while retaining independent edits to the same study."""

from collections import defaultdict
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import func, select

from grammosaic.errors import ConflictError
from grammosaic.research.comparison_links import ResearchComparison
from grammosaic.research.inquiry import AnalysisUse, visible_revision
from grammosaic.research.objects import RecordTarget
from grammosaic.storage import workspace as db


def _link(item):
    if isinstance(item, str):
        return item
    if reference := item.get("measurement") or item.get("adoption"):
        return reference["id"], reference["digest"]
    if "target" in item and "purpose" in item:
        return RecordTarget.model_validate(item["target"]).location_key(), item.get("role")
    if "label" in item:
        return item["label"]
    if "kind" in item:
        # Two citations can select distinct rows, marks or files of the same run.
        return RecordTarget.model_validate(item).location_key()
    return AnalysisUse.model_validate(item).key()


def _reapply(previous, edited, base):
    """Replay what a later editor changed, never the entire inherited snapshot."""
    if previous == edited:
        return base
    if isinstance(previous, list) and isinstance(edited, list):
        base = base or []
        old = {_link(i): i for i in previous}
        kept = {_link(i): i for i in base}
        result = []
        for item in edited:
            key = _link(item)
            if key not in old:
                result.append(item)
                kept.pop(key, None)  # The editor may have independently restored it.
            elif key in kept:
                result.append(_reapply(old[key], item, kept[key]))
            elif item != old[key] and isinstance(item, dict) and "label" in item:
                raise ConflictError("另一窗口已修改即将撤回的比较备选。请保留原消息，另发更正。")
        # A removed link that the later editor never saw returns with the original.
        result.extend(item for key, item in kept.items() if key not in old)
        return result
    if isinstance(previous, dict) and isinstance(edited, dict) and isinstance(base, dict):
        if ("run_id" in edited and "artifact_name" in edited) or (
            "kind" in edited and "id" in edited
        ) or "focus" in edited or "through_event_id" in edited:
            # A location is indivisible. Ordered row/mark arrays cannot be merged
            # as a list of independent links from different revisions.
            return edited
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


def _check_comparison(content, version, retired, removed, artifacts):
    """An exact comparison cannot silently move to another question, design or source."""
    try:
        comparison = ResearchComparison.model_validate(content)
    except ValidationError as error:
        raise ConflictError("改写会破坏另一窗口修订的比较方案。请保留原消息，另发更正。") from error
    if (
        comparison.question_id in removed
        or (comparison.question_id, version) in retired
        or comparison.record_id in removed
        or (comparison.design and comparison.design.design_ref in removed)
        or any(
            _lost_original(source.model_dump(exclude_none=True), removed, artifacts)
            for source, _ in comparison.sources()
        )
    ):
        raise ConflictError(
            f"比较「{comparison.name}」依赖即将撤回的问题版本、判断、方案或资料。"
            "请保留原消息，另发更正。"
        )


def _replay_revision(previous, edited, base):
    if previous is None or previous == base:
        return edited
    result = _reapply(previous, edited, base)
    if edited["content"]["kind"] == "comparison":
        # A choice and its evidence cutoff belong to one actual revision.
        # Replaying an unrelated later edit must not redate a restored choice.
        chosen = result["content"].get("selection")
        if chosen:
            original = edited if chosen == edited["content"].get("selection") else base
            result["selection_snapshot"] = original["selection_snapshot"]
        else:
            result.pop("selection_snapshot", None)
        # bind_comparison freezes these together. Two different questions
        # can have the same version number, which a field diff would skip.
        keys = ("question_id", "design")
        if any(previous["content"].get(k) != edited["content"].get(k) for k in keys):
            for key in keys:
                if key in edited["content"]:
                    result["content"][key] = edited["content"][key]
                else:
                    result["content"].pop(key, None)
            result["compared_question_version"] = edited["compared_question_version"]
    return result


def _remove_links(content, removed, artifacts):
    if content["kind"] == "concept":
        return content
    uses = []
    for use in content["uses"]:
        if use["analysis_id"] in removed:
            continue
        table = use.get("table")
        if table and any(
            source["run_id"] in removed or (source["run_id"], source["artifact_name"]) in artifacts
            for source in (table, table.get("member_focus")) if source
        ):
            # Never reinterpret a withdrawn citation as a statement about the
            # entire analysis, or collapse it into another use of that analysis.
            continue
        uses.append(use)
    if links := content.get("material_uses"):
        content = {
            **content,
            "material_uses": [i for i in links if i["adoption"]["id"] not in removed],
        }
    if links := content.get("evidence_uses"):
        content = {
            **content,
            "evidence_uses": [
                link for link in links if not _lost_original(link["target"], removed, artifacts)
            ],
        }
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
    # Resolve all question addresses before inspecting frozen comparisons of them.
    for key, chain in sorted(
        revisions.items(), key=lambda pair: pair[1][0].payload["content"]["kind"] == "comparison"
    ):
        base = previous = high = None
        for item in chain:
            payload = item.payload
            original = {
                k: payload[k]
                for k in ("content", "compared_question_version", "selection_snapshot")
                if k in payload
            }
            withdrawn = item.id in removed or key in removed
            if not withdrawn:
                base = _replay_revision(previous, original, base)
                content = base["content"]
                if content["kind"] == "comparison":
                    _check_comparison(
                        content, base.get("compared_question_version"), retired, removed, artifacts
                    )
                else:
                    base = {**base, "content": _remove_links(content, removed, artifacts)}
            elif (
                key in removed
                and item.id not in removed
                and original["content"]["kind"] == "comparison"
            ):
                raise ConflictError("另一窗口已修订即将撤回的比较。请保留原消息，另发更正。")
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
                        payload={**payload, **base},
                    )
                )
    return retired


def _lost_original(target, removed, artifacts):
    if group := target.get("member_focus"):
        if upload := group.get("upload"):
            if upload["file_id"] in removed:
                return True
        elif group["run_id"] in removed or (group["run_id"], group["artifact_name"]) in artifacts:
            return True
    return target["id"] in removed or (
        target["kind"] == "code" and (target["id"], target.get("artifact_name")) in artifacts
    )


def restore_links(session, rid, removed, artifacts):
    """Follow actual versions, uses and decision predecessors, not shared analysis membership."""
    retired = _restore_revisions(session, rid, removed, artifacts)

    def lost(target):
        if not target:
            return False
        return _lost_original(target, removed, artifacts) or (
            target["kind"] == "inquiry"
            and target.get("version")
            and (target["id"], int(target["version"])) in retired
        )

    row = db.JudgmentChangeRow
    # Decision links point backwards. One pass also retires reviews of withdrawn uses.
    for item in session.scalars(select(row).where(row.research_id == rid).order_by(row.sequence)):
        payload = item.payload
        decision = payload["decision"]
        if (
            decision["kind"] == "knowledge"
            and decision.get("previous_id") in removed
            and decision.get("edition_id") not in removed
            and decision["question_id"] not in removed
            and item.id not in removed
        ):
            raise ConflictError(
                f"「{decision['purpose']}」已有后续采用决定，改写会撤回它依据的旧版。"
                "请保留原消息，另发更正。"
            )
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
                    "edition_id",
                )
            )
            or (decision.get("question_id"), payload.get("question_version")) in retired
            or any(pair in retired for pair in payload["concept_versions"].items())
            or payload.get("adoption_id") in removed
            or removed.intersection(decision.get("addressed", ()))
            or any(lost(cause.get("source")) for cause in payload.get("reviewed", ()))
            or any(lost(e["source"]) for e in decision.get("evidence_roles", ()))
            or any(lost(decision.get(k)) for k in ("source", "basis", "replacement"))
        ):
            removed.add(item.id)
            session.delete(item)
