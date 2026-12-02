"""Resolve original owned evidence without guessing aliases or jumping revisions."""

import json
import re

from sqlalchemy import select, text

from grammosaic.app.evidence.frozen_reviews import (
    REVIEW_ARTIFACTS,
    original_relationship_focus,
    validate_review_artifact,
)
from grammosaic.app.evidence.navigation_contracts import NavigationOut
from grammosaic.app.evidence.references import resolve, resolve_owned, resolve_source, source_reference
from grammosaic.app.research.contracts.continuity import (
    CodePosition,
    DataPosition,
    DiagnosticPosition,
    InterpretationPosition,
    ReferencePosition,
    RelationshipPosition,
    SourcePosition,
    VisualizationPosition,
)
from grammosaic.app.storage import ArtifactRow
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.modeling.methods.relationship_types import ArtifactLocation


def canonical_parts(reference):
    if reference.count("#") > 1:
        raise ConflictError("Invalid canonical reference")
    root, separator, pointer = reference.partition("#")
    if not root or separator and not pointer.startswith("/"):
        raise ConflictError("Invalid canonical reference")
    if re.search(r"~(?![01])", pointer):
        raise ConflictError("Invalid JSON pointer escape")
    return root, pointer


def pointed(value, pointer):
    """Reuse the evidence pointer reader, with strict canonical syntax checked first."""
    canonical_parts("value#" + pointer)
    try:
        return resolve({"value": {"status": "ok", "value": value}}, "value#/value" + pointer)
    except (KeyError, ValueError, IndexError, TypeError) as error:
        raise ConflictError("Original reference location is unavailable") from error


class NavigationService:
    def __init__(self, research, tasks, relationships, config):
        self.research = research
        self.database = research.database
        self.tasks = tasks
        self.relationships = relationships
        self.config = config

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
            from grammosaic.assistant.tasks.store import located_source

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
            return task, artifact, value
        root, pointer = canonical_parts(reference)
        if re.fullmatch(r"E\d+(?:[A-Za-z0-9_.-]*)", root):
            # Historical handles were transient invocation-order registers. SQL row order
            # does not prove their mapping. A canonical reference is required.
            return task, None, None
        row = session.get(ArtifactRow, (task.id, root))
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
        return task, row.payload, value

    def prepare_diagnostic(self, owner, research_id, request):
        """Read outside the writer lock; return the original binding's DB-only check."""
        from grammosaic.app.research.discussions import freeze_discussion

        reviews = self.research.frozen_reviews
        if request.kind == "wide":
            original = reviews._before(owner, research_id, request.preparation_job_id, request.read)
        elif request.kind == "inclusion":
            original = self.research.inclusions._snapshot(
                owner, research_id, request.job_id, request.read
            )
        _, view = freeze_discussion(self.research, owner, research_id, request, {})

        def check(session):
            if request.kind == "wide":
                reviews._unchanged(
                    session, owner, research_id, request.preparation_job_id, original
                )
            elif request.kind == "inclusion":
                row = self.relationships._job(
                    session, owner, research_id, request.job_id, "inclusion"
                )
                if original != (row.generation, row.payload, row.binding):
                    raise ConflictError("Original inclusion changed during reading")
            else:
                self.relationships.validate_focus(session, owner, research_id, view)

        return check

    def validate_position(self, session, owner, research_id, position, *, diagnostic_check=None):
        self.research.owned(session, owner, research_id)
        if isinstance(position, VisualizationPosition):
            from grammosaic.app.storage import VisualizationRow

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
                from grammosaic.research.visualizations import read_payload, validate_selected_objects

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
            )
            return
        if isinstance(position, DataPosition):
            from grammosaic.app.research.discussions import freeze_discussion

            if diagnostic_check:
                diagnostic_check(session)
            else:
                freeze_discussion(self.research, owner, research_id, position.request, {})
            return
        if isinstance(position, DiagnosticPosition):
            from grammosaic.app.research.discussions import freeze_discussion

            if position.focus is not None:
                self.relationships.validate_focus(
                    session, owner, research_id, position.focus.model_dump()
                )
            if diagnostic_check is not None:
                diagnostic_check(session)
            else:
                freeze_discussion(self.research, owner, research_id, position.request, {})
            return
        if isinstance(position, RelationshipPosition):
            focus = position.focus
            self.relationships.validate_focus(session, owner, research_id, focus.model_dump())
            if position.mode == "plan":
                return
            if position.mode == "result":
                result = self.relationships.result(
                    owner,
                    research_id,
                    focus.analysis_result,
                    focus.analysis_input_id,
                    focus.analysis_content_result_id,
                )
                if position.contrast_index is not None and position.contrast_index >= len(
                    result["value"]["contrasts"]
                ):
                    raise ConflictError("Selected comparison is absent from the original result")
                if position.category_difference_selection is not None:
                    from grammosaic.app.research.discussions import selected_category_differences

                    selected_category_differences(result["value"], position.category_difference_selection)
                if position.family_comparison is not None:
                    self.relationships.family_comparison(
                        owner,
                        research_id,
                        focus.analysis_result,
                        focus.analysis_input_id,
                        focus.analysis_content_result_id,
                        position.family_comparison,
                    )
            elif position.mode == "input":
                self.relationships.input(
                    owner, research_id, focus.analysis_input_job, focus.analysis_input_id
                )
            elif position.mode == "contributions":
                from grammosaic.app.relationships.contracts import ContributionRequest

                self.relationships.contributions(
                    owner,
                    research_id,
                    focus.analysis_input_job,
                    ContributionRequest(
                        input_id=focus.analysis_input_id,
                        offset=position.offset,
                        limit=position.limit,
                        scope=position.scope,
                    ),
                )
            elif position.mode == "measurement":
                self.relationships.measurement(
                    owner,
                    research_id,
                    focus.analysis_input_job,
                    focus.analysis_input_id,
                    position.variable_id,
                )
            elif position.mode == "location":
                canonical_parts("location#" + position.location.pointer)
                self.relationships.location(
                    owner,
                    research_id,
                    focus.analysis_input_job,
                    position.location,
                    result_handle=focus.analysis_result,
                )
        elif isinstance(position, InterpretationPosition):
            task = self.tasks.owned(session, owner, research_id, position.task_id)
            if task.payload.get("input", {}).get("id") != research_id:
                raise ConflictError("Interpretation task belongs to another research snapshot")
            from grammosaic.assistant.tasks.interpretation_memory import interpretation_provenance

            descriptor = next(
                (
                    item
                    for item in interpretation_provenance(task.id, task.payload)
                    if item["pointer"] == position.pointer
                ),
                None,
            )
            if descriptor is None:
                raise ConflictError("Unsupported original interpretation location")
            selected = pointed(task.payload, position.pointer)
            self._validate_nested_refs(session, owner, research_id, task.id, selected)
            self._validate_nested_refs(session, owner, research_id, task.id, descriptor["parent"])
        else:
            task, artifact, _ = self._artifact(
                session, owner, research_id, position.task_id, position.reference
            )
            if artifact is None:
                raise ConflictError("Unknown original E alias mapping; use a canonical reference")
            # A generic reading position must not bypass the original analysis binding
            # checks merely because its UI destination is an evidence card.
            target, _ = self._target(session, owner, research_id, task, artifact)
            if isinstance(position, SourcePosition):
                if not isinstance(target, SourcePosition) or any(
                    getattr(target, field) != getattr(position, field)
                    for field in ("document_id", "release", "identity")
                ):
                    raise ConflictError("Source reading identity differs from original evidence")
                self._validate_source_page(position)

    def _validate_source_page(self, position):
        from research_literature.search.knowledge_base import LiteratureKnowledgeBase

        try:
            with (
                LiteratureKnowledgeBase(self.config.literature_root) as library,
                library.reader(position.document_id) as reader,
            ):
                document = reader.get("documents", position.document_id)
                if position.page > len(document["pages"]):
                    raise ValueError("Source page outside original document")
        except (KeyError, ValueError, FileNotFoundError) as error:
            raise ConflictError("Original source reading position is unavailable") from error

    def _validate_nested_refs(self, session, owner, research_id, task_id, value):
        if isinstance(value, dict):
            for key, part in value.items():
                if key in {"fact_refs", "analysis_fact_refs", "evidence_refs"}:
                    for reference in part:
                        _, artifact, _ = self._artifact(
                            session, owner, research_id, task_id, reference
                        )
                        if artifact is None:
                            raise ConflictError("Interpretation contains an unknown original alias")
                        self._target(
                            session,
                            owner,
                            research_id,
                            self.tasks.owned(session, owner, research_id, task_id),
                            artifact,
                        )
                elif key in {"result_ref", "plan_ref"}:
                    _, artifact, _ = self._artifact(session, owner, research_id, task_id, part)
                    if artifact is None:
                        raise ConflictError("Interpretation contains an unknown original alias")
                    self._target(
                        session,
                        owner,
                        research_id,
                        self.tasks.owned(session, owner, research_id, task_id),
                        artifact,
                    )
                else:
                    self._validate_nested_refs(session, owner, research_id, task_id, part)
        elif isinstance(value, list):
            for part in value:
                self._validate_nested_refs(session, owner, research_id, task_id, part)

    def _target(self, session, owner, research_id, task, artifact):
        tool = artifact.get("tool")
        value = artifact.get("data", {}).get("value")
        from grammosaic.app.evidence.data_reviews import OUTPUTS, position

        if tool in {"workspace.visualize", "workspace.visualization.read"} or (
            tool == "workspace.reference"
            and isinstance(value, dict)
            and value.get("kind") == "visualization"
        ):
            from grammosaic.app.research.discussion_contracts import (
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
            return target, None
        if tool in OUTPUTS:
            target = position(session, research_id, task, artifact)
            return target or ReferencePosition(
                task_id=task.id, reference=artifact["result_ref"]
            ), None
        if tool in REVIEW_ARTIFACTS:
            validate_review_artifact(session, research_id, task, artifact)
            return ReferencePosition(task_id=task.id, reference=artifact["result_ref"]), None
        if tool in {
            "workspace.report.read",
            "workspace.report.progress",
            "workspace.reduction.read",
            "analysis.model_comparison",
        } or (
            tool == "workspace.reference"
            and isinstance(value, dict)
            and value.get("kind") in {"report", "comparison", "reduction"}
        ):
            # These artifacts are original saved readings, not current browser targets.
            # _artifact already checks task/research ownership and the exact canonical
            # pointer; the generic reader exposes that frozen value without a new read.
            return ReferencePosition(task_id=task.id, reference=artifact["result_ref"]), None
        if tool == "literature.read":
            from grammosaic.assistant.tasks.store import located_source

            source = located_source(artifact)
            target = SourcePosition(
                task_id=task.id,
                reference=artifact["result_ref"],
                document_id=source["document_id"],
                release=source["release"],
                identity=source["identity"],
                page=source["page"],
            )
            try:
                resolve_source(source_reference(target.model_dump()), self.config)
            except (ValueError, FileNotFoundError) as error:
                raise ConflictError("Original source version or location is unavailable") from error
            return target, None
        if tool not in {
            "analysis.plan",
            "analysis.input",
            "analysis.result",
            "analysis.contributions",
            "analysis.measurement",
            "analysis.location",
        }:
            return None, None
        if not isinstance(value, dict) or not isinstance(artifact.get("input"), dict):
            raise ConflictError("Original analysis artifact or request is malformed")
        focus = original_relationship_focus(session, research_id, artifact)
        self.relationships.validate_focus(session, owner, research_id, focus.model_dump())
        args = artifact.get("input", {})
        mode = tool.removeprefix("analysis.")
        source = None
        kwargs = {}
        if mode == "plan":
            if args.get("plan_id") != focus.analysis_plan:
                raise ConflictError("Evidence request differs from the original plan")
            plan = value.get("plan", {})
            if (
                plan.get("id") != focus.analysis_plan
                or plan.get("revision") != focus.analysis_revision
                or plan.get("research_id") != research_id
                or plan.get("specification", {}).get("version") != focus.analysis_contract
            ):
                raise ConflictError("Evidence plan differs from the original task revision")
        elif mode == "input":
            if (
                args.get("input_job_id") != focus.analysis_input_job
                or value.get("job", {}).get("id") != focus.analysis_input_job
                or value.get("value", {}).get("input_id") != focus.analysis_input_id
                or value.get("value", {}).get("contract") != focus.analysis_contract
                or value.get("plan", {}).get("id") != focus.analysis_plan
                or value.get("plan", {}).get("revision") != focus.analysis_revision
            ):
                raise ConflictError("Evidence input differs from the original task binding")
        elif mode == "result":
            if (
                args.get("result_id") != focus.analysis_result
                or value.get("input", {}).get("input_id") != focus.analysis_input_id
                or value.get("input", {}).get("contract") != focus.analysis_contract
                or value.get("result_id") != focus.analysis_content_result_id
            ):
                raise ConflictError("Evidence result differs from the original task binding")
        else:
            if (
                args.get("input_job_id") != focus.analysis_input_job
                or value.get("input_id") != focus.analysis_input_id
            ):
                raise ConflictError("Evidence read differs from the original task input")
            if mode == "contributions":
                kwargs = {
                    "offset": value["offset"],
                    "limit": value["limit"],
                    "scope": value.get("scope"),
                }
                if value["offset"] != args.get("offset", 0) or value["limit"] != args.get(
                    "limit", 20
                ):
                    raise ConflictError("Contribution page differs from the original request")
                if value.get("scope") is not None:
                    expected_scope = args.get("scope") or {
                        "family_roots": None,
                        "society_areas": None,
                    }
                    if value["scope"] != expected_scope:
                        raise ConflictError("Contribution scope differs from the original request")
            elif mode == "measurement":
                variable_id = value.get("variable_id", value.get("variable", {}).get("id"))
                kwargs["variable_id"] = variable_id
                if variable_id is None or variable_id != args.get("variable_id"):
                    raise ConflictError("Measurement differs from the original request")
                source = ArtifactLocation.model_validate(value["source"])
            elif mode == "location":
                source = ArtifactLocation.model_validate(value["location"])
                if source.model_dump() != args.get("location"):
                    raise ConflictError("Artifact location differs from the original request")
                kwargs["location"] = source
        target = RelationshipPosition(focus=focus, mode=mode, **kwargs)
        self.validate_position(session, owner, research_id, target)
        if source and mode != "location":
            self.validate_position(
                session,
                owner,
                research_id,
                RelationshipPosition(focus=focus, mode="location", location=source),
            )
        return target, source

    def resolve(self, owner, research_id, command):
        with self.database.session() as session:
            session.execute(text("BEGIN"))
            task, artifact, value = self._artifact(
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
            target, source = self._target(session, owner, research_id, task, artifact)
            if isinstance(target, ReferencePosition):
                target = target.model_copy(update={"reference": command.reference})
            # A fact pointer remains relative to its saved ResultView; the issued canonical
            # reference is not written back into the saved artifact or scientific locator.
            if artifact.get("tool") == "analysis.result":
                pointer = canonical_parts(command.reference)[1]
                for fact in artifact["data"]["value"].get("facts", []):
                    if pointer == "/data/value" + fact["pointer"]:
                        parent = fact["pointer"]
                        while parent:
                            selected = pointed(artifact["data"]["value"], parent)
                            if isinstance(selected, dict) and selected.get("source"):
                                source = ArtifactLocation.model_validate(selected["source"])
                                break
                            parent = parent.rpartition("/")[0]
                        if source is None:
                            continue
                        location = RelationshipPosition(
                            focus=target.focus, mode="location", location=source
                        )
                        self.validate_position(session, owner, research_id, location)
            # Public M readers use their own sessions. Recheck owned identities after those
            # reads so a concurrent stop/generation change cannot produce a usable target.
            with self.database.session() as latest:
                current_task = self.tasks.owned(latest, owner, research_id, task.id)
                if (current_task.version, current_task.generation) != (
                    task.version,
                    task.generation,
                ):
                    raise ConflictError("Original task changed while resolving evidence")
                if target:
                    self.validate_position(latest, owner, research_id, target)
                if source:
                    self.validate_position(
                        latest,
                        owner,
                        research_id,
                        RelationshipPosition(focus=target.focus, mode="location", location=source),
                    )
                if command.return_to:
                    self.validate_position(latest, owner, research_id, command.return_to)
            return NavigationOut(
                research_id=research_id,
                task_id=task.id,
                reference=command.reference,
                status="resolved" if target else "unknown",
                reason=None if target else "unsupported_original_target",
                target=target,
                source=source,
                return_to=command.return_to,
                value=value,
            ).model_dump(mode="json")
