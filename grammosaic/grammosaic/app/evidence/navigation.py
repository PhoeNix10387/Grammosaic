"""Resolve original owned evidence without guessing aliases or jumping revisions."""

import json
import re

from sqlalchemy import func, select, text

from grammosaic.app.evidence.navigation_contracts import NavigationOut
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.evidence_readings import resolve_owned
from grammosaic.research.publication import resolve_source, source_reference
from grammosaic.research.workbench.continuity import (
    CodePosition,
    ReferencePosition,
    SourcePosition,
    VisualizationPosition,
)
from grammosaic.storage.workspace import ArtifactRow, EventRow, TaskRow


def canonical_parts(reference):
    if reference.count("#") > 1:
        raise ConflictError("Invalid canonical reference")
    root, separator, pointer = reference.partition("#")
    if not root or separator and not pointer.startswith("/"):
        raise ConflictError("Invalid canonical reference")
    if re.search(r"~(?![01])", pointer):
        raise ConflictError("Invalid JSON pointer escape")
    return root, pointer


class NavigationService:
    def __init__(self, research, tasks, config):
        self.research = research
        self.database = research.database
        self.tasks = tasks
        self.config = config

    @staticmethod
    def _inherited_from(session, task, root):
        """Find the producing task named by this attempt, never a matching sibling."""
        records = select(EventRow.payload["data"]).where(
            EventRow.task_id == task.id,
            EventRow.generation == task.generation,
            EventRow.payload["kind"].as_string() == "evidence_inherited",
        )
        for data in session.scalars(records):
            if root in data["result_refs"]:
                return data["from_task"]
        raise NotFoundError

    def _artifact(self, session, owner, research_id, task_id, reference):
        task = self.tasks.owned(session, owner, research_id, task_id)
        if task.payload.get("input", {}).get("id") != research_id:
            raise ConflictError("Task snapshot differs from its owned research")
        if reference.startswith("source:"):
            try:
                source = json.loads(reference.removeprefix("source:"))
            except ValueError as error:
                raise ConflictError("Invalid original source reference") from error
            if not isinstance(source, dict) or set(source) != {
                "document_id",
                "release",
                "identity",
            }:
                raise ConflictError("Invalid original source identity")
            from grammosaic.research.source_locations import located_source

            matches = []
            for row in session.scalars(select(ArtifactRow).where(ArtifactRow.task_id == task.id)):
                located = located_source(row.payload)
                if located and all(located.get(key) == value for key, value in source.items()):
                    matches.append(row.payload)
            if not matches:
                raise NotFoundError
            artifact = matches[0]
            if artifact.get("research_id") != research_id:
                raise ConflictError("Original source evidence belongs to another research")
            try:
                value = resolve_source(reference, self.config)
            except (ValueError, KeyError, FileNotFoundError) as error:
                raise ConflictError("Original source reference is unavailable") from error
            return task, task, artifact, value
        root, pointer = canonical_parts(reference)
        if re.fullmatch(r"E\d+(?:[A-Za-z0-9_.-]*)", root):
            # Historical handles were transient invocation-order registers. SQL row order
            # does not prove their mapping. A canonical reference is required.
            return task, task, None, None
        producer = task
        row = session.get(ArtifactRow, (task.id, root))
        if row is None:
            # A follow-up can cite an earlier read without copying its receipt.
            # The return position still belongs to the discussion that cited it.
            source_id = self._inherited_from(session, task, root)
            producer = self.tasks.owned(session, owner, research_id, source_id)
            if producer.payload.get("input", {}).get("id") != research_id:
                raise ConflictError("Original task snapshot differs from its owned research")
            row = session.get(ArtifactRow, (producer.id, root))
        if row is None:
            raise NotFoundError
        if (
            row.payload.get("result_ref") != root
            or row.payload.get("status") != "ok"
            or row.payload.get("research_id") != research_id
        ):
            raise ConflictError("Original evidence is not a successful bound artifact")
        try:
            value = resolve_owned(self.research, owner, research_id, row.payload, reference)
        except (KeyError, ValueError, IndexError, TypeError) as error:
            raise ConflictError("Original canonical reference cannot be resolved") from error
        return task, producer, row.payload, value

    def validate_position(self, session, owner, research_id, position):
        self.research.owned(session, owner, research_id)
        if isinstance(position, VisualizationPosition):
            from grammosaic.storage.workspace import VisualizationRow

            row = session.get(VisualizationRow, position.visualization_id)
            if row is None or row.research_id != research_id:
                raise NotFoundError("本研究中没有该领域视图")
            observed = position.observation_material_id
            if (
                observed is not None
                and observed != "__common__"
                and observed not in row.payload["material_ids"]
            ):
                raise ConflictError("所观察的材料不属于原领域视图。")
            if (
                position.coverage is not None
                or position.missing_pattern is not None
                or position.object_keys is not None
            ):
                from grammosaic.app.research.discussions import (
                    coverage_members,
                    missing_pattern_members,
                )
                from grammosaic.research.visualizations import (
                    read_payload,
                    validate_selected_objects,
                )

                data = read_payload(row.payload).data
                if position.object_keys is not None:
                    validate_selected_objects(data, position.object_keys)
                if position.missing_pattern is not None:
                    missing_pattern_members(data, position)
                elif position.coverage is not None:
                    coverage_members(data, position)
            return
        if isinstance(position, CodePosition):
            from grammosaic.research.code import validate_reading

            validate_reading(
                session,
                research_id,
                position.run_id,
                position.artifact_name,
                position.row_indices,
                position.selection_ids,
                member_focus=position.member_focus.model_dump() if position.member_focus else None,
            )
            return
        task, _, artifact, _ = self._artifact(
            session, owner, research_id, position.task_id, position.reference
        )
        if artifact is None:
            raise ConflictError("Use the permanent reference for this observation")
        if isinstance(position, SourcePosition):
            target = self._target(session, owner, research_id, task, artifact, position.reference)
            if not isinstance(target, SourcePosition) or any(
                getattr(target, field) != getattr(position, field)
                for field in ("document_id", "release", "identity")
            ):
                raise ConflictError("Source reading identity differs from original evidence")
            self._validate_source_page(position)

    def _validate_source_page(self, position):
        from research_literature.search.knowledge_base import LiteratureKnowledgeBase

        try:
            with LiteratureKnowledgeBase(self.config.literature_root) as library:
                pages = library.page_count(position.document_id)
                # Native readings use the immutable passage identity already checked
                # above. Page 1 is only the unused default of the PDF viewer.
                if position.page > (pages if pages is not None else 1):
                    raise ValueError("Source page outside original document")
        except (KeyError, ValueError, FileNotFoundError) as error:
            raise ConflictError("Original source reading position is unavailable") from error

    def _target(self, session, owner, research_id, task, artifact, reference=None):
        tool = artifact.get("tool")
        value = artifact.get("data", {}).get("value")

        if tool in {"workspace.visualize", "workspace.visualization.read"} or (
            tool == "workspace.reference"
            and isinstance(value, dict)
            and value.get("kind") == "visualization"
        ):
            from grammosaic.research.discussion_contracts import (
                VisualizationReference,
                VisualizationSnapshot,
            )
            from grammosaic.research.visualizations import VisualizationSummary

            if tool == "workspace.visualize":
                original = VisualizationSummary.model_validate(
                    {key: value[key] for key in VisualizationSummary.model_fields if key in value}
                )
                request = VisualizationReference.model_validate(value["reference"])
                if request.visualization_id != original.id or original.research_id != research_id:
                    raise ConflictError("领域视图回执与原视图不一致")
            else:
                snapshot = VisualizationSnapshot.model_validate(
                    {key: value[key] for key in VisualizationSnapshot.model_fields if key in value}
                )
                original, request = snapshot.value, snapshot.request
                if request.visualization_id != original.id or original.research_id != research_id:
                    raise ConflictError("领域视图引用与原视图不一致")
            target = VisualizationPosition(
                visualization_id=original.id,
                reading=request.reading or original.view,
                object_keys=request.object_keys,
                coverage=request.coverage,
                missing_pattern=request.missing_pattern,
                observation_material_id=request.observation_material_id,
            )
            self.validate_position(session, owner, research_id, target)
            return target
        if tool in {"literature.read", "literature.contents", "literature.quote", "literature.keyword", "literature.hybrid", "variables.source"}:
            from grammosaic.research.source_locations import located_source

            source = located_source(artifact, reference)
            if not source:
                return ReferencePosition(task_id=task.id, reference=artifact["result_ref"])
            target = SourcePosition(
                task_id=task.id,
                reference=reference or artifact["result_ref"],
                document_id=source["document_id"],
                release=source["release"],
                identity=source["identity"],
                page=source["page"] or 1,  # PDF viewer's initial page; HTML follows identity.
            )
            try:
                resolve_source(source_reference(target.model_dump()), self.config)
            except (ValueError, FileNotFoundError) as error:
                raise ConflictError("Original source version or location is unavailable") from error
            return target
        return ReferencePosition(task_id=task.id, reference=artifact["result_ref"])

    def resolve(self, owner, research_id, command):
        with self.database.session() as session:
            session.execute(text("BEGIN"))
            task, producer, artifact, value = self._artifact(
                session, owner, research_id, command.task_id, command.reference
            )
            if command.return_to:
                self.validate_position(session, owner, research_id, command.return_to)
            if artifact is None:
                return NavigationOut(
                    research_id=research_id,
                    task_id=task.id,
                    reference=command.reference,
                    status="unknown",
                    reason="unknown_alias_mapping",
                    return_to=command.return_to,
                ).model_dump(mode="json")
            target = self._target(session, owner, research_id, task, artifact, command.reference)
            if isinstance(target, ReferencePosition):
                target = target.model_copy(update={"reference": command.reference})
            from grammosaic.research.cited_objects import cited_objects

            origins = []
            if isinstance(target, ReferencePosition):
                origins = cited_objects(artifact, command.reference.partition("#")[2])
                for origin in origins:
                    if origin.kind == "code":
                        from grammosaic.research.code import validate_reading

                        validate_reading(
                            session,
                            research_id,
                            origin.id,
                            origin.artifact_name,
                            origin.row_indices,
                            origin.selection_ids,
                            member_focus=(
                                origin.member_focus.model_dump() if origin.member_focus else None
                            ),
                        )
            generations = {row.id: row.generation for row in (task, producer)}
            result = NavigationOut(
                research_id=research_id,
                task_id=task.id,
                reference=command.reference,
                status="resolved" if target else "unknown",
                reason=None if target else "unsupported_original_target",
                target=target,
                origins=origins,
                return_to=command.return_to,
                value=value,
            ).model_dump(mode="json")

        # Release the original read transaction before a fresh, narrow check:
        # progress can change a version, but rewrites can remove the target.
        with self.database.session() as latest:
            current = dict(latest.execute(
                select(TaskRow.id, TaskRow.generation).where(
                    TaskRow.id.in_(generations),
                    TaskRow.research_id == research_id,
                    func.coalesce(TaskRow.payload["withdrawn"].as_boolean(), False).is_(False),
                )
            ).all())
        if current != generations:
            raise ConflictError("这条消息已被修改或撤回，请打开当前研究中的引用。")
        return result
