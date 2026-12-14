"""Owned, atomic CAS around the assistant's existing derived research memory.

No second memory store, live browser target, source reading, or model execution.
"""

import hashlib
import json
import re
from uuid import uuid4

from sqlalchemy import select, text

from grammosaic.app.evidence.frozen_reviews import REVIEW_ARTIFACTS, validate_review_artifact
from grammosaic.app.evidence.references import resolve
from grammosaic.app.relationships.assistance import freeze_focus
from grammosaic.app.research.contracts.analysis import RelationshipFocus
from grammosaic.app.research.memory_contracts import MemoryCorrection, MemorySnapshot
from grammosaic.app.storage import (
    ArtifactRow,
    MemoryRow,
    ReceiptRecord,
    RelationshipRevisionRow,
    TaskRow,
)
from grammosaic.assistant.tasks.memory import snapshot
from grammosaic.assistant.tasks.store import located_source
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.memory_contracts import MemoryEntry


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()


def _object(value):
    if not isinstance(value, dict):
        raise ConflictError("Original memory source object is malformed")
    return value


class HostMemoryService:
    def __init__(self, researches):
        self.researches = researches

    def _target(self, session, research_id, target):
        if target is None:
            return None
        value = RelationshipFocus.model_validate(target, strict=True).model_dump(mode="json")
        freeze_focus(session, research_id, {"center": "analysis", **value})
        return value

    def _snapshot(self, session, research, target):
        target_value = self._target(session, research.id, target)
        memory = snapshot(session, research, discussion_target=target_value)
        # Compare the displayed records and research lifecycle, not every byte of
        # unrelated historical scientific specifications and tool payloads.
        material = {
            "research_id": research.id,
            "owner": research.owner_id,
            "version": research.version,
            "memory": memory.model_dump(mode="json"),
            "sources": [
                [identity, generation, status in {"cancelled", "stopped", "interrupted"}]
                for identity, generation, status in session.execute(
                    select(TaskRow.id, TaskRow.generation, TaskRow.status)
                    .where(
                        TaskRow.research_id == research.id,
                        TaskRow.id.in_(
                            {item.source_task for item in memory.entries if item.source_task}
                        ),
                    )
                    .order_by(TaskRow.id)
                )
            ],
            "discussion_target": target_value,
        }
        return MemorySnapshot(
            **memory.model_dump(),
            snapshot_token="memory-snapshot-v1:" + _digest(material),
            discussion_target=target,
            discussion_scope="explicit" if target is not None else "unknown",
        )

    def read(self, owner, research_id, *, discussion_target=None):
        with self.researches.database.session() as session:
            # Explicit SQLite read transaction gives the multi-query projection one
            # coherent source snapshot even if a worker finishes concurrently.
            session.execute(text("BEGIN"))
            research = self.researches.owned(session, owner, research_id)
            return self._snapshot(session, research, discussion_target)

    def _source(self, session, research_id, entry):
        if not entry.source_task:
            return
        task = session.get(TaskRow, entry.source_task)
        if task is None or task.research_id != research_id:
            raise NotFoundError("Original memory task not found")
        frozen = _object(task.payload.get("input") or {})
        if frozen.get("id") != research_id:
            raise ConflictError("Original memory task frozen research identity is inconsistent")
        # Corrections retain saved artifact bytes, including evidence read from an
        # earlier task in this research. Never substitute another research's source.
        for reference in entry.evidence_refs:
            if reference.startswith("source:"):
                # Public source locator is retained without opening a live release.
                try:
                    locator = json.loads(reference.removeprefix("source:"))
                    if (
                        not isinstance(locator, dict)
                        or set(locator) != {"release", "document_id", "identity"}
                        or not all(isinstance(v, str) and v for v in locator.values())
                    ):
                        raise ValueError
                except (ValueError, TypeError) as exc:
                    raise ConflictError("Original source locator is malformed") from exc
                matched = False
                for row in session.scalars(
                    select(ArtifactRow).where(ArtifactRow.task_id == task.id)
                ):
                    original = _object(row.payload)
                    try:
                        source = located_source(original)
                    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
                        raise ConflictError("Original saved source artifact is malformed") from exc
                    if source and all(source.get(key) == v for key, v in locator.items()):
                        if (
                            original.get("research_id") != research_id
                            or original.get("result_ref") != row.ref
                        ):
                            raise ConflictError("Original source artifact is not owned and bound")
                        matched = True
                if not matched:
                    raise NotFoundError("Original source locator has no saved owned artifact")
                continue
            if (
                reference.count("#") > 1
                or reference.endswith("#")
                or re.search(r"~(?![01])", reference.partition("#")[2])
            ):
                raise ConflictError("Original memory reference is malformed")
            root = reference.partition("#")[0]
            artifact = session.get(ArtifactRow, (task.id, root))
            if artifact is None:
                # Match the research-scoped lookup used by saved_evidence.
                artifact = session.scalar(
                    select(ArtifactRow)
                    .join(TaskRow)
                    .where(TaskRow.research_id == research_id, ArtifactRow.ref == root)
                    .order_by(TaskRow.id)
                    .limit(1)
                )
            if artifact is None:
                raise NotFoundError("Original owned memory artifact not found")
            artifact_task = session.get(TaskRow, artifact.task_id)
            if (
                artifact_task is None
                or artifact_task.research_id != research_id
                or _object(artifact_task.payload.get("input") or {}).get("id") != research_id
            ):
                raise ConflictError("Original artifact task research identity is inconsistent")
            value = _object(artifact.payload)
            if value.get("research_id") != research_id or value.get("result_ref") != root:
                raise ConflictError("Original memory artifact identity does not match its task")
            try:
                resolve({root: value}, reference)
            except (KeyError, IndexError, ValueError, TypeError) as exc:
                raise ConflictError("Original memory evidence location is unavailable") from exc
            tool = value.get("tool")
            if not isinstance(tool, str):
                raise ConflictError("Original memory artifact tool identity is malformed")
            if tool in REVIEW_ARTIFACTS:
                validate_review_artifact(session, research_id, artifact_task, value)
                continue
            if tool.startswith("analysis."):
                from grammosaic.app.evidence.frozen_reviews import original_relationship_focus

                focus = original_relationship_focus(session, research_id, value)
                if tool == "analysis.plan":
                    revision = session.get(
                        RelationshipRevisionRow, (focus.analysis_plan, focus.analysis_revision)
                    )
                    if revision is None or value["data"]["value"]["plan"] != revision.payload:
                        raise ConflictError(
                            "Original plan evidence differs from its saved revision"
                        )

    def correct(self, owner, research_id, body: MemoryCorrection):
        body = MemoryCorrection.model_validate(body, strict=True)
        request_hash = _digest(
            ["host-memory-correction-v1", research_id, body.model_dump(mode="json")]
        )
        with self.researches.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            research = self.researches.owned(session, owner, research_id)
            receipt = session.get(ReceiptRecord, (owner, body.operation_id))
            if receipt is not None:
                if receipt.request_hash != request_hash:
                    raise ConflictError("Operation ID reused with different memory content")
                # A successful retry returns the original frozen receipt, not a
                # refreshed snapshot or new authority from subsequent changes.
                return MemorySnapshot.model_validate(receipt.result, strict=True)
            current = self._snapshot(session, research, body.discussion_target)
            if (
                body.snapshot_token != current.snapshot_token
                or body.expected_version != current.version
            ):
                raise ConflictError("Research memory snapshot changed; reread before correction")
            prior = None
            if body.action != "note":
                prior = next((e for e in current.entries if e.id == body.entry_id), None)
                if prior is None:
                    raise NotFoundError("Memory entry not found")
                if prior.kind == "decision":
                    raise ConflictError(
                        "Research decisions must be changed through the research; "
                        "add a note instead"
                    )
                if prior.status == "superseded":
                    raise ConflictError(
                        "Memory entry was already superseded; correct the latest entry"
                    )
                if prior.question_uses:
                    raise ConflictError("请在相应研究问题中修订判断，其他问题可以保留各自的解释。")
                self._source(session, research_id, prior)
            if not body.text.strip():
                raise ConflictError("A correction or reason is required")
            if prior and prior.id.startswith("requirement:"):
                from grammosaic.research.choices import (
                    SaveRequirement,
                    save_requirement,
                    withdraw_requirement,
                )
                from grammosaic.research.objects import ChoiceOrigin
                from grammosaic.research.records import touch

                identity, version = prior.id.removeprefix("requirement:").rsplit(":", 1)
                requirement = next(
                    (r for r in research.payload["requirements"] if r["id"] == identity), None
                )
                if requirement is None or requirement["version"] != int(version):
                    raise ConflictError("Professional guidance changed; reread before correction")
                origin = ChoiceOrigin(actor="user")
                if body.action == "retire":
                    withdraw_requirement(
                        research, identity, int(version), origin, reason=body.text.strip()
                    )
                else:
                    save_requirement(
                        research,
                        SaveRequirement(
                            operation_id=body.operation_id,
                            requirement_id=identity,
                            expected_version=int(version),
                            text=body.text.strip(),
                            targets=requirement["targets"],
                        ),
                        origin,
                        references=requirement.get("references", []),
                    )
                touch(session, research)
                session.flush()
                result = self._snapshot(session, research, body.discussion_target)
                session.add(
                    ReceiptRecord(
                        owner_id=owner,
                        operation_id=body.operation_id,
                        request_hash=request_hash,
                        result=result.model_dump(mode="json"),
                    )
                )
                session.commit()
                return result
            item = MemoryEntry(
                id=str(uuid4()),
                kind="researcher_note",
                status="active",
                text=("Rejected / no longer applicable: " if body.action == "retire" else "")
                + body.text.strip(),
                source_task=prior.source_task if prior else None,
                source_revision=prior.source_revision if prior else None,
                evidence_refs=prior.evidence_refs if prior else [],
                supersedes=prior.id if prior else None,
                action=body.action,
                content=body.text.strip(),
                bindings=prior.bindings if prior else [],
                basis=prior.basis if prior else "researcher_decision",
                scope_basis=prior.scope_basis if prior else "unspecified",
                evidence_scope=prior.evidence_scope if prior else None,
                qualification=prior.qualification if prior else None,
                limitations=prior.limitations if prior else [],
                title=prior.title if prior else "专业指导",
                summary=body.text.strip(),
                record_type=prior.record_type if prior else "expert_guidance",
                judgment_kind=prior.judgment_kind if prior else None,
                research_question=prior.research_question if prior else None,
                origin={"actor": "user"},
                targets=prior.targets if prior else [],
                related_record_ids=prior.related_record_ids if prior else [],
                challenges_record_ids=prior.challenges_record_ids if prior else [],
                material_dependencies=prior.material_dependencies if prior else [],
                reconsider_when=prior.reconsider_when if prior else None,
                concern=prior.concern if prior else None,
                closure_review=prior.closure_review if prior else None,
                motivates=prior.motivates if prior else [],
            )
            from grammosaic.research.records import touch

            touch(session, research)
            item.created_at = research.updated_at
            session.add(
                MemoryRow(
                    id=item.id,
                    research_id=research_id,
                    revision=current.version + 1,
                    payload=item.model_dump(),
                )
            )
            session.flush()
            result = self._snapshot(session, research, body.discussion_target)
            session.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=body.operation_id,
                    request_hash=request_hash,
                    result=result.model_dump(mode="json"),
                )
            )
            session.commit()
            return result
