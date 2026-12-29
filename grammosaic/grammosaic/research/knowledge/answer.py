"""Attach a chosen source interpretation with its finding, in the answer transaction."""

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import aliased

from grammosaic.errors import GrammosaicError, InvalidInputError
from grammosaic.research.claims import reply_findings
from grammosaic.research.knowledge import store
from grammosaic.research.knowledge.models import ReadingDraft, SourceChoice
from grammosaic.research.objects import RecordTarget
from grammosaic.storage.workspace import StudyKnowledgeRow


def _choices(claim, locations):
    if claim.get("citation_status") == "unresolved":
        raise InvalidInputError("尚有未定位的出处。")
    seen = set()
    for ref in claim.get("evidence_refs") or ():
        targets = locations.get(ref) or []
        if not targets:
            raise InvalidInputError("找不到原件位置。")
        for item in targets:
            target = RecordTarget.model_validate(item)
            if target.kind not in {
                "measurement", "observation", "passage", "upload", "message", "input",
                "code", "common_sample", "record",
            }:
                raise InvalidInputError("请指明本次判读所依据的原始材料。")
            key = target.model_dump_json(exclude_none=True)
            if key not in seen:
                context = target.kind in {"code", "common_sample", "record"}
                yield SourceChoice(target=target, role="context" if context else "original")
                seen.add(key)


def prepare(ctx, output, locations):
    """No further model request. An unresolved address never creates a partial note."""
    prepared = {}
    skipped = False
    for index, claim in reply_findings(output):
        title = (claim.get("reading_title") or "").strip()
        if not title:
            continue
        try:
            draft = ReadingDraft(
                kind="annotation", title=title, statement=claim["text"],
                scope=(claim.get("qualification") or "").strip() or None,
                sources=list(_choices(claim, locations)),
            )
            resolved = store.prepare(ctx, draft)
            anchors, details, _ = resolved
            for anchor in anchors:
                if anchor.role == "context":
                    # Keep the exact calculation and selection navigable. Its rows and
                    # numbers are not the source text and belong to this analysis.
                    anchor.excerpt = None
                elif "local" in anchor.address and anchor.target.kind != "message":
                    raise InvalidInputError("这处回执尚未定位到具体原始资料。")
            if not any(a.role == "original" for a in anchors):
                raise InvalidInputError("计算结果本身不能充当原文。")
            details["claim_scope_basis"] = claim.get("scope_basis", "unspecified")
            prepared[index] = draft, resolved
        except (GrammosaicError, ValidationError, OSError):
            skipped = True
    return prepared, skipped


def _matching_note(session, study, draft, anchors, scope_basis):
    """Only reuse the very same assistant reading on the same original coordinates."""
    note = StudyKnowledgeRow
    successor = aliased(note)
    revised = select(successor.id).where(
        successor.research_id == study, successor.series == note.series,
        successor.revision > note.revision,
    ).exists()
    matches = session.execute(
        select(note, revised).where(
            note.research_id == study, note.kind == draft.kind,
            note.payload["recorded_by"].as_string() == "assistant",
            note.payload["statement"].as_string() == draft.statement,
        ).order_by(note.created_at.desc())
    )
    keys = sorted((a.key, a.role) for a in anchors)
    superseded = False
    for row, revised in matches:
        payload = row.payload
        if payload.get("scope") != draft.scope or payload.get("unresolved"):
            continue
        if sorted((a["key"], a["role"]) for a in payload["sources"]) != keys:
            continue
        if revised:
            # Neither relink a superseded edition nor recreate it as a new one.
            superseded = True
        elif payload.get("claim_scope_basis") == scope_basis:
            return row.id, False
    return None, superseded


def attach(session, service, task, prepared, locations):
    """Use the committed finding ID so shared citations cannot attach a sibling's note."""
    ctx = service, task.payload["owner"], task.research_id
    changed = set()
    skipped_revision = False
    for index, (draft, resolved) in prepared.items():
        identity, superseded = _matching_note(
            session, task.research_id, draft, resolved[0], resolved[1]["claim_scope_basis"]
        )
        if superseded:
            skipped_revision = True
            continue
        if identity is None:
            identity = store.insert(session, ctx, task, draft, resolved, changed=changed).id
        locations[f"task:{task.id}:claim:{index}"] = [dict(kind="knowledge", id=identity)]
    return skipped_revision
