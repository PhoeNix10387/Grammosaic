"""The assistant and the workbench operate on the same saved research objects."""

import json
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from grammosaic.app.relationships.comparison import FixedObservationRead as FixedObservationRead
from grammosaic.app.relationships.comparison import FreezeObservations as FreezeObservations
from grammosaic.app.relationships.comparison import StartCommonSample
from grammosaic.app.report_narrative import (
    ReportClaim,
    ReportContentError,
    ReportDraft,
    ReportJudgmentUse,
    report_evidence,
    report_source_issues,
)
from grammosaic.app.research.discussion_contracts import ResearchPathReference
from grammosaic.assistant.tasks.context import (
    backend_research,
    model_research_state,
    research_content,
)
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.data.exploration.types import CoverageSelection
from grammosaic.errors import ConflictError
from grammosaic.platform.contracts import Model
from grammosaic.research.choices import (
    PlanUpdate,
    ProposeMeasurements,
    ProposePlan,
    RemoveRequirement,
    ResolveProposal,
    SaveRequirement,
)
from grammosaic.research.delegations import StartResearchDelegation
from grammosaic.research.inquiry import SaveInquiry as SaveInquiry
from grammosaic.research.judgment_state import DecideJudgment
from grammosaic.research.key_comparisons import ComparisonRef
from grammosaic.research.measurement_interpretations import SaveMeasurementInterpretation
from grammosaic.research.objects import (
    AddBagVariables,
    AddLiterature,
    ExcludeResearchObject,
    Measurement,
    Operation,
    PrepareWorkspacePlan,
    RecordTarget,
    RenameMaterial,
    ResearchExplorationQuery,
    SaveResearchGoal,
    SaveWorkspacePlan,
    StartWorkspacePlan,
)
from grammosaic.research.objects import (
    UpdateWorkspacePlanDependence as UpdateWorkspacePlanDependence,
)
from grammosaic.research.shelf_delivery import ShelfDeliveryUpdate
from grammosaic.research.visualizations import CreateVisualization, VisualizationView


class MeasurementsProposalTarget(Model):
    kind: Literal["measurements"]
    measurements: list[Measurement] = ProposeMeasurements.model_fields["measurements"]


class PlanProposalTarget(Model):
    kind: Literal["plan"]
    plan_id: str = ProposePlan.model_fields["plan_id"]
    expected_version: int = ProposePlan.model_fields["expected_version"]
    updates: list[PlanUpdate] = ProposePlan.model_fields["updates"]


class ProposalCreate(Operation):
    target: Annotated[MeasurementsProposalTarget | PlanProposalTarget, Field(discriminator="kind")]
    rationale: str = ProposePlan.model_fields["rationale"]
    evidence_refs: list[str] = ProposePlan.model_fields["evidence_refs"]


class LiteratureRemove(Model):
    work_id: str = Field(min_length=1)


class BagAdd(AddBagVariables):
    pass


class BagRemove(Model):
    material_id: str = Field(min_length=1)


class MaterialRename(RenameMaterial):
    material_id: str = Field(min_length=1)


class MeasurementReadingRequest(Model):
    material_id: str = Field(min_length=1)


class MeasurementInterpretationRequest(SaveMeasurementInterpretation):
    material_id: str = Field(min_length=1)


class ExclusionRestore(Operation):
    kind: Literal["material", "measurement"]
    id: str = Field(min_length=1)


class RequirementRemove(RemoveRequirement):
    requirement_id: str


class RequirementRead(Model):
    requirement_id: str = Field(min_length=1)


class ProposalResolve(ResolveProposal):
    proposal_id: str


class WorkspaceRead(Model):
    part: Literal["overview", "inquiry", "evidence", "judgments"] = "overview"
    question_id: str | None = None
    mode: Literal["current", "history", "changes"] = "current"
    target: RecordTarget | None = Field(default=None, description="For evidence, use one exact saved location.")


class AnalysisSave(Operation):
    analysis_id: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=200)
    question: str = Field(max_length=20000)


class PlanRead(Model):
    plan_id: str = Field(
        description="Editable workspace plan ID: plans[].id from workspace.read; "
        "analysis_plan_id belongs to the separate analysis.plan reader."
    )
    part: Literal["overview", "method", "definition"] = "overview"


class PlanSave(SaveWorkspacePlan):
    analysis_id: str | None = Field(
        default=None,
        description="Exact analysis ID from workspace.read for a related method or comparison; "
        "null forms an analysis automatically when saving new work. "
        "Existing method ownership is preserved.",
    )
    plan_id: str | None = Field(
        default=None,
        description="For a new method or comparison model, use JSON null and "
        "expected_version=null. An existing plan_id edits that plan as a new revision; "
        "it preserves the original method and result ownership. "
        "Use analysis_id to place a new method in an existing analysis.",
    )
    expected_version: int | None = Field(
        default=None,
        ge=1,
        description="For a new method use JSON null together with plan_id=null. "
        "When editing an existing plan, use its current version from workspace.plan.read.",
    )


class CommonSampleStart(StartCommonSample):
    excerpt: str = Field(default="", description=(
        "Exact execution request excerpt from the current user message. "
        "With an active research delegation authorizing execution, use an empty string."
    ))


class PlanPrepare(PrepareWorkspacePlan):
    plan_id: str


class PlanStart(StartWorkspacePlan):
    plan_id: str


class DelegationStart(StartResearchDelegation):
    authorization_excerpt: str = Field(
        min_length=1,
        description="Exact passage from the actual researcher request explicitly asking you to "
        "autonomously carry out the research through its delivery. Interpret the request in "
        "context; expressing interest, requesting a local analysis or requesting only a report "
        "does not by itself delegate the whole study. Do not quote assistant or host text.",
    )


class ReportTextEdit(Model):
    claim_path: str | None = Field(
        default=None, description="Restrict a repeated excerpt to this passage or caption."
    )
    before: str = Field(min_length=1, description="A unique literal excerpt of saved report prose.")
    after: str = Field(
        description="Replacement prose; existing source and figure identities stay bound."
    )


def edit_report_text(document, edits):
    """Apply user-facing text edits to an owned authored draft, retaining all other fields."""
    draft = ReportDraft.model_validate(document)
    fields = [(draft, "title")]
    for claim in draft.claims():
        fields.extend([(claim, "text"), (claim, "qualification")])
    for finding in draft.findings:
        fields.append((finding, "title"))
        fields.extend(
            (item, "caption")
            for item in [
                *finding.figures,
                *finding.artifacts,
                *finding.visualizations,
            ]
        )
    caption_change = None
    paths = dict(draft.located_parts())
    for edit in edits:
        matches = [
            (obj, key, value)
            for obj, key in fields
            if (edit.claim_path is None or paths.get(edit.claim_path) is obj)
            and edit.before in (value := getattr(obj, key))
        ]
        if len(matches) != 1 or matches[0][2].count(edit.before) != 1:
            raise ToolFailure(
                "invalid_input", "Each before excerpt must occur exactly once in authored prose."
            )
        obj, key, value = matches[0]
        replacement = value.replace(edit.before, edit.after, 1)
        if not replacement and key in {"title", "text"}:
            raise ToolFailure("invalid_input", "A report title or claim text must remain nonempty.")
        setattr(obj, key, replacement)
        if len(edits) == 1 and key == "caption":
            caption_change = (value, replacement)
    return draft, caption_change


class ReportCitationEdit(Model):
    claim_path: str = Field(
        min_length=1, description="Local passage or caption path issued by the report reader."
    )
    evidence_refs: list[str] | None = None
    analysis_fact_refs: list[str] | None = None
    comparison_refs: list[ComparisonRef] | None = None
    judgment_uses: list[ReportJudgmentUse] | None = None
    source_refs: list[str] | None = Field(
        default=None, description="Replace this claim's source readings. Omit to retain."
    )
    method_references: list[str] | None = Field(
        default=None, description="Replace this claim's method citation URLs. Omit to retain."
    )


class ReportGenerate(Model):
    citation_edits: list[ReportCitationEdit] | None = Field(default=None, min_length=1,
        description="With report_id and complete=false, replace only the specified reference lists on selected passages. Can accompany text_edits.")
    report: ReportDraft | None = None
    text_edits: list[ReportTextEdit] | None = Field(default=None, min_length=1,
        description="With report_id and complete=false, revise only these passages of the saved "
        "author draft. Omit report. Preserves other text, figures and citations.")
    report_id: str | None = Field(
        default=None,
        min_length=1,
        description="Saved draft to revise with text_edits or citation_edits, or the exact checked report "
        "to publish with complete=true.",
    )
    closure_record_id: str | None = Field(
        default=None,
        description="Existing shared record with the current scientific closure_review. "
        "Required for completing a whole-study mandate; save it with research.record.save first. "
        "Use related_record_ids there to link the findings, concerns and guidance reviewed. "
        "An incomplete review belongs to an interim report, not final completion.",
    )
    complete: bool = Field(
        default=False,
        description="True publishes the latest reviewed report_id for the current request "
        "and completes its whole-study mandate if applicable. "
        "False saves a private draft for your own evidence and readability check.",
    )


class ReportProgress(Operation):
    plan_id: str | None = None


class ReportRead(Model):
    report_id: str = Field(min_length=1)
    reading: Literal["body", "figures", "draft", "details", "html"] = Field(
        default="body",
        description="Read rendered body and captions by default, with folded summaries visible. "
        "Use figures for saved figure labels, captions and numerical support "
        "without rendering code. "
        "Use draft for the saved ReportDraft to edit, details for all expanded text and saved "
        "records, or html for original markup. Readability scope excludes author records.",
    )


class ScopeOptionsRead(Model):
    kind: Literal["language", "society"]
    query: str = ""
    parent_id: str | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=30, ge=1, le=100)


class TransformRead(Model):
    variable_id: str
    reading: Literal["overview", "product", "comparison"] = "overview"


class ReductionRead(Model):
    calculation_id: str = Field(min_length=1)


class ExplorationRead(Model):
    query: ResearchExplorationQuery


class ExplorationCompare(Model):
    left: ResearchExplorationQuery
    right: ResearchExplorationQuery
    detail: Literal["overview", "shared", "left_only", "right_only"] = "overview"


class MissingColumnReason(Model):
    column_id: str
    reason: str


class MissingRecordsRead(Model):
    selection_ref: str = Field(
        min_length=1, description="Issued missing-selection members address."
    )
    view: Literal["records", "members", "groups"] = Field(
        default="records",
        description="Read original rows, list selected site names, or compare groups.",
    )
    order: Literal["selected_count", "loss_fraction"] | None = Field(
        default=None,
        description="Group order: count in selection, or selected fully lost / eligible.",
    )
    object_key: str | None = Field(default=None, description="Original member for a records read.")
    dimension: Literal["family", "area", "source"] | None = Field(
        default=None, description="Filter group rows by classification, Area or measurement source."
    )
    unit: Literal["language", "society"] | None = Field(
        default=None, description="Endpoint counted in group rows."
    )

    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=1, ge=1, le=100)


class VisualizationRead(Model):
    coverage: CoverageSelection | None = Field(
        default=None,
        description="Select one saved grouped-coverage cell. Omit coverage (or use null) "
        "to read the overall view; group_key=null selects the unknown group, not all groups.",
    )
    visualization_id: str = Field(min_length=1)
    missing_pattern: list[MissingColumnReason] | None = Field(default=None,
        description="Read the selected saved missingness pattern by column and reason. An empty list denotes the common sample.")
    observation_material_id: str | None = Field(default=None,
        description="Saved material supplying the observed column, or __common__ for common availability.")
    object_keys: list[str] | None = Field(default=None, min_length=1)
    reading: VisualizationView | None = None
    deliver: bool = Field(
        default=False,
        description="Show an open-in-workbench delivery for this saved view and exact selection.",
    )


class WorkspaceTools:
    def workspace_path_read(self, ctx, args: ResearchPathReference):
        from grammosaic.research.path import read_selection

        return {
            "value": read_selection(
                self.service,
                ctx.owner,
                ctx.research_id,
                node_id=args.node_id,
                edge_id=args.edge_id,
            ).model_dump(mode="json")
        }

    def workspace_visualize(self, ctx, args: CreateVisualization):
        from grammosaic.research.visualizations import create, sample_overview, summary

        if ctx.task_id is None or ctx.task_generation is None:
            raise ToolFailure("invalid_input", "Saving a research view requires a durable task")
        view = create(
            self.service,
            ctx.owner,
            ctx.research_id,
            args,
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
        )
        from grammosaic.research.analyses import analysis_for_object

        ctx.research = self.service.assistant_state(ctx.owner, ctx.research_id)
        return {
            "value": {
                **summary(view).model_dump(mode="json"),
                "analysis": analysis_for_object(
                    self.service, ctx.owner, ctx.research_id, "visualization_ids", view.id
                ),
                "reference": {
                    "kind": "visualization",
                    "visualization_id": view.id,
                    "object_keys": view.initial_object_keys,
                    "reading": view.view,
                },
                "sample": sample_overview(view),
            }
        }

    def exploration_missing_records(self, ctx, args: MissingRecordsRead):
        from grammosaic.app.research.discussion_contracts import ExplorationSelection
        from grammosaic.data.exploration.missing_records import read_missing_records

        members = self._resolve_reference(ctx, args.selection_ref)
        if not isinstance(members, dict) or not members.get("missing_diagnosis"):
            raise ToolFailure(
                "invalid_reference", "Use the missing selection's issued members address."
            )
        if args.view == "groups":
            if args.object_key is not None:
                raise ToolFailure("invalid_input", "object_key selects a records read.")
            diagnosis = members["missing_diagnosis"]
            rows = [
                row
                for row in diagnosis["distributions"]
                if (args.dimension is None or row["dimension"] == args.dimension)
                and (args.unit is None or row["unit"] == args.unit)
            ]
            if args.order == "loss_fraction":
                rows.sort(
                    key=lambda r: (
                        -(r["selected_not_included"] / r["eligible"] if r["eligible"] else -1),
                        -r["selected_not_included"],
                        r["label"],
                    )
                )
            else:
                rows.sort(key=lambda r: (-r["selected"], -r["eligible"], r["label"]))
            stop = args.offset + args.limit
            return {
                "value": {
                    "view": "groups",
                    "total": len(rows),
                    "offset": args.offset,
                    "rows": rows[args.offset : stop],
                    "next_offset": stop if stop < len(rows) else None,
                }
            }
        if args.dimension is not None or args.unit is not None or args.order:
            raise ToolFailure("invalid_input", "dimension, unit and order select a groups read.")
        if args.view == "members":
            sites = members["sample_sites"]
            if args.object_key:
                sites = [
                    s
                    for s in sites
                    if args.object_key in s["object_keys"]
                    or args.object_key in (s["language_key"], s["society_key"])
                ]
            stop = args.offset + args.limit
            return {
                "value": {
                    "view": "members",
                    "total": len(sites),
                    "offset": args.offset,
                    "rows": [
                        {k: site[k] for k in ("name", "language_key", "society_key")}
                        for site in sites[args.offset : stop]
                    ],
                    "next_offset": stop if stop < len(sites) else None,
                }
            }
        page = read_missing_records(
            ExplorationSelection.model_validate(members),
            offset=args.offset,
            limit=args.limit,
            object_key=args.object_key,
            column_ids=members["missing_diagnosis"]["sample_column_ids"],
        )
        return {"value": page.model_dump(mode="json")}

    def workspace_visualization_read(self, ctx, args: VisualizationRead):
        from grammosaic.app.research.discussion_contracts import VisualizationReference
        from grammosaic.app.research.discussions import freeze_reference
        from grammosaic.research.analyses import analysis_for_object

        reference = args.model_dump(exclude={"deliver", "missing_pattern"})
        if args.missing_pattern is not None:
            reasons = {item.column_id: item.reason for item in args.missing_pattern}
            if len(reasons) != len(args.missing_pattern):
                raise ToolFailure("invalid_input", "Select one reason per original column.")
            reference["missing_pattern"] = reasons
        value = freeze_reference(
            self.service,
            ctx.owner,
            ctx.research_id,
            VisualizationReference(**reference),
        )
        return {
            "value": {
                **value,
                **({"deliver": True} if args.deliver else {}),
                "analysis": analysis_for_object(
                    self.service,
                    ctx.owner,
                    ctx.research_id,
                    "visualization_ids",
                    args.visualization_id,
                ),
            }
        }

    def workspace_scope_options(self, ctx, args: ScopeOptionsRead):
        from grammosaic.research.material_scope import research_scope_options

        preparations = getattr(self.service, "preparations", None)
        foundation = getattr(getattr(self.service, "evidence", None), "foundation", None)
        if foundation is None and (preparations is None or preparations.assets is None):
            raise ToolFailure("service_unavailable", "Current source collection reader unavailable")
        options = research_scope_options(self.service)
        query = args.query.strip().casefold()
        if args.kind == "language":
            items = [node.model_dump(mode="json") for node in options.nodes]
            if args.parent_id is not None and args.parent_id not in {
                node.id for node in options.nodes
            }:
                raise ToolFailure("invalid_input", "Unknown classification parent")
            items = [
                item
                for item in items
                if (
                    (query and (query in item["id"].casefold() or query in item["name"].casefold()))
                    or (not query and item["parent_id"] == args.parent_id)
                )
                and (args.parent_id is None or item["parent_id"] == args.parent_id)
            ]
        else:
            if args.parent_id is not None:
                raise ToolFailure("invalid_input", "Society areas have no classification parent")
            items = [
                {"id": area, "name": area} for area in options.areas if query in area.casefold()
            ]
        return {
            "value": {
                "kind": args.kind,
                "items": items[args.offset : args.offset + args.limit],
                "total": len(items),
                "offset": args.offset,
                "limit": args.limit,
            }
        }

    def workspace_report_progress(self, ctx, args: ReportProgress):
        from grammosaic.app.reports import generate_report

        if ctx.task_id is None or ctx.task_generation is None:
            raise ToolFailure("invalid_input", "Report generation requires a durable task")
        report = generate_report(
            self.service,
            self.service.relationships,
            ctx.owner,
            ctx.research_id,
            args.plan_id,
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
            operation_id=args.operation_id,
        )
        return {"value": report.model_dump(mode="json", exclude={"html", "materials"})}

    def workspace_report_read(self, ctx, args: ReportRead):
        from grammosaic.app.reports import read_report_preview

        report = read_report_preview(
            self.service,
            ctx.owner,
            ctx.research_id,
            args.report_id,
            discussion=True,
            include_drafts=True,
        )
        value = report.model_dump(mode="json")
        if ctx.worker_scope and ctx.worker_scope.get("purpose") == "readability":
            from grammosaic.assistant.tasks.context import reader_report

            value = reader_report(value)
        if args.reading in {"body", "details"}:
            from grammosaic.assistant.workflows.report_reading import (
                report_body,
                report_source_links,
            )

            html = value.pop("html", None)
            value.pop("narrative", None)
            value.pop("materials", None)
            if args.reading == "body":
                value.pop("records", None)
                value.pop("results", None)
                value.pop("closure_record_id", None)
            if html is not None:
                value["body"] = report_body(html, include_details=args.reading == "details")
                value["source_links"] = report_source_links(html)
        elif args.reading == "figures":
            from grammosaic.assistant.workflows.report_reading import (
                report_figures,
                report_source_links,
            )

            value = {
                key: part
                for key, part in value.items()
                if key in {"id", "research_id", "title", "created_at", "html", "judgment_updates"}
            }
            html = value.pop("html", None)
            if html is not None:
                value["figures"] = report_figures(html)
                value["source_links"] = report_source_links(html)
            value["reading_limits"] = (
                "Saved figure text and figure-local numerical support; unrelated appendices "
                "are excluded. Text cannot verify geometry, overlap or visual legibility. "
                "Use reading=html to inspect the original rendered document."
            )
        elif args.reading == "draft":
            value.pop("html", None)
            value.pop("records", None)
            value.pop("results", None)
            value.pop("closure_record_id", None)
        elif args.reading == "html":
            value = {
                key: part
                for key, part in value.items()
                if key in {"id", "research_id", "title", "created_at", "html", "judgment_updates"}
            }
        return {"value": value}

    def _research_receipt(self, ctx, research, *, full=False):
        previous = research_content(ctx.research)
        current = research_content(research)
        ctx.research = backend_research(research)
        if full:
            return {
                "value": current,
                "reading": model_research_state(self.service, ctx.owner, ctx.research_id, research),
            }
        value = {key: current[key] for key in ("id", "version", "updated_at")}
        removed = {}
        for key, after in current.items():
            if key in value or previous.get(key) == after:
                continue
            before = previous.get(key)
            if isinstance(after, list) and isinstance(before, list):

                def object_id(item):
                    if not isinstance(item, dict):
                        return item
                    return (
                        item.get("id")
                        or item.get("work_id")
                        or (item.get("measurement") or {}).get("id")
                    )

                def identity(item):
                    key = object_id(item)
                    return (
                        (item.get("kind"), key)
                        if isinstance(item, dict) and key
                        else json.dumps(item, sort_keys=True)
                    )

                old = {identity(item): item for item in before}
                new = {identity(item): item for item in after}
                changed = [item for item in after if old.get(identity(item)) != item]
                if changed:
                    value[key] = changed
                deleted = [object_id(item) for item in before if identity(item) not in new]
                if deleted:
                    removed[key] = deleted
            else:
                value[key] = after
        if removed:
            value["removed"] = removed
        return {"value": value}

    def workspace_judgment_save(self, ctx, args: DecideJudgment):
        from grammosaic.research.judgment_decisions import save

        value = save(
            self.service, ctx.owner, ctx.research_id, args,
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
        )
        return {"value": value.model_dump(mode="json", exclude_none=True)}

    def workspace_inquiry_save(self, ctx, args: SaveInquiry):
        from grammosaic.research.inquiry import save

        value = save(
            self.service,
            ctx.owner,
            ctx.research_id,
            args,
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
        )
        return {"value": value}

    def workspace_analysis_save(self, ctx, args: AnalysisSave):
        from grammosaic.research.analyses import SaveAnalysis, save

        command = SaveAnalysis(**args.model_dump(exclude={"analysis_id"}))
        value = save(
            self.service,
            ctx.owner,
            ctx.research_id,
            command,
            args.analysis_id,
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
        )
        ctx.research = self.service.assistant_state(ctx.owner, ctx.research_id)
        return {"value": value}

    def workspace_goal_save(self, ctx, args: SaveResearchGoal):
        result = self._workspace_write(ctx, "save_goal", args)
        return result

    def workspace_delegation_start(self, ctx, args: DelegationStart):
        from grammosaic.research.delegations import start_research, task_request

        if ctx.task_id is None or ctx.task_generation is None:
            raise ToolFailure("invalid_input", "Research delegation requires a durable task")
        task_context = {"task_id": ctx.task_id, "generation": ctx.task_generation}
        with self.service.database.session() as session:
            self.service.owned(session, ctx.owner, ctx.research_id)
            task = self.service.check_task(session, ctx.research_id, task_context)
            request, _, _ = task_request(session, task)
            if not args.authorization_excerpt.strip() or args.authorization_excerpt not in request:
                raise ToolFailure(
                    "invalid_authorization",
                    "Quote the actual researcher's explicit autonomous research request. "
                    "A paraphrase, source text or host continuation cannot grant that authority.",
                )
        research = start_research(
            self.service,
            ctx.owner,
            ctx.research_id,
            StartResearchDelegation.model_validate(
                args.model_dump(exclude={"authorization_excerpt"})
            ),
            task_context=task_context,
        )
        return self._research_receipt(ctx, research)

    def workspace_delegation_materials(self, ctx, args: ShelfDeliveryUpdate):
        from grammosaic.research.shelf_delivery import update

        if ctx.task_id is None or ctx.task_generation is None:
            raise ToolFailure("invalid_input", "Shelf delivery requires a durable task")
        value = update(
            self.service,
            ctx.owner,
            ctx.research_id,
            args,
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
        )
        ctx.research = self.service.assistant_state(ctx.owner, ctx.research_id)
        return {"value": value}

    def workspace_requirement_read(self, ctx, args: RequirementRead):
        requirement = self.service.read_requirement(ctx.owner, ctx.research_id, args.requirement_id)
        return {
            "value": {
                **requirement,
                "record_id": f"requirement:{requirement['id']}:{requirement['version']}",
            }
        }

    def workspace_read(self, ctx, args):
        from grammosaic.app.reports import list_reports
        from grammosaic.research.visualizations import list_visualizations

        if args and args.part == "judgments":
            from grammosaic.research.judgment_evolution import read
            if not args.question_id:
                raise ToolFailure("invalid_input", "Choose the question_id from workspace.read(part='inquiry').")
            view = read(self.service, ctx.owner, ctx.research_id, args.question_id, args.mode)
            return {"judgments": view.model_dump(mode="json", exclude_none=True)}

        if args and args.part == "evidence":
            from grammosaic.research.evidence_trace import read_trace

            if not args.target:
                raise ToolFailure("invalid_input", "Choose one saved evidence target.")
            trace = read_trace(self.service, ctx.owner, ctx.research_id, args.target)
            return {"evidence": trace.model_dump(mode="json", exclude_none=True)}

        if args and args.part == "inquiry":
            from grammosaic.research.inquiry import overview

            with self.service.database.session() as session:
                record = self.service.owned(session, ctx.owner, ctx.research_id)
                return {"inquiry": overview(session, record).model_dump(mode="json")}

        research = self.service.assistant_state(ctx.owner, ctx.research_id)
        return {
            **self._research_receipt(ctx, research, full=True),
            "analyses": research.get("analyses", []),
            "relationship_plans": self.service.relationships.plans(
                ctx.owner, ctx.research_id, include_jobs=True
            ),
            "reports": [
                report.model_dump(mode="json")
                for report in list_reports(self.service, ctx.owner, ctx.research_id)
            ],
            "visualizations": [
                view.model_dump(mode="json")
                for view in list_visualizations(self.service, ctx.owner, ctx.research_id)
            ],
        }

    def workspace_requirement_save(self, ctx, args: SaveRequirement):
        result = self._workspace_write(ctx, "save_requirement", args)
        return result

    def workspace_requirement_remove(self, ctx, args):
        command = RemoveRequirement.model_validate(args.model_dump(exclude={"requirement_id"}))
        result = self._workspace_write(ctx, "remove_requirement", args.requirement_id, command)
        return result

    def workspace_proposal_create(self, ctx, args: ProposalCreate):
        values = {
            **args.model_dump(exclude={"target"}),
            **args.target.model_dump(exclude={"kind"}),
        }
        if args.target.kind == "measurements":
            command = ProposeMeasurements.model_validate(values)
            method = "propose_measurements"
        else:
            command = ProposePlan.model_validate(values)
            method = "propose_plan"
        return self._workspace_write(ctx, method, command)

    def workspace_proposals_read(self, ctx, _):
        return {"items": self.service.proposals(ctx.owner, ctx.research_id)}

    def workspace_proposal_resolve(self, ctx, args):
        command = ResolveProposal.model_validate(args.model_dump(exclude={"proposal_id"}))
        result = self._workspace_write(ctx, "resolve_proposal", args.proposal_id, command)
        return result

    def _plan_receipt(self, ctx, value):
        from grammosaic.modeling.methods.method_reading import method_reading
        from grammosaic.research.analyses import analysis_for_object

        reading = self.service.plan_reading(ctx.owner, ctx.research_id, value)
        return {
            "value": value,
            "analysis": analysis_for_object(
                self.service, ctx.owner, ctx.research_id, "workspace_plan_ids", value["id"]
            ),
            "reading": reading,
            "method": method_reading(value["definition"]),
            "method_readiness": reading["method_readiness"],
        }

    def workspace_plan(self, ctx, args):
        return self._plan_receipt(ctx, self.service.plan(ctx.owner, ctx.research_id, args.plan_id))

    def workspace_prepare_plan(self, ctx, args):
        command = PrepareWorkspacePlan.model_validate(args.model_dump(exclude={"plan_id"}))
        return self._workspace_write(ctx, "prepare_plan", args.plan_id, command)

    def workspace_start_plan(self, ctx, args):
        from grammosaic.assistant.tasks.autoresearch import current

        current(self, ctx)
        command = StartWorkspacePlan.model_validate(args.model_dump(exclude={"plan_id"}))
        try:
            return self._workspace_write(ctx, "start_plan", args.plan_id, command)
        except ConflictError as error:
            if isinstance(error.__cause__, ValidationError):
                # An incomplete method is correctable tool feedback, not a
                # changed research identity that invalidates the entire turn.
                raise ToolFailure("invalid_input", str(error)) from error
            raise

    def _report_evidence(self, ctx, reference, *, record_sources=None):
        """Follow the same original and fragment as research records and the generic reader."""
        from grammosaic.app.evidence.references import (
            citation_location,
            resolve,
            resolve_owned,
        )

        original = ctx.results[reference.partition("#")[0]]
        artifact, source_reference = citation_location(
            original, lambda root: self.saved_result(ctx, root), reference
        )
        if artifact["tool"].startswith("literature.") or artifact["tool"] in {
            "code.artifact",
            "variables.read",
            "variables.source",
            "research.files",
            "web.fetch",
            "analysis.model_comparison",
            "analysis.result",
            "workspace.reference",
            "research.record.read",
            "exploration.sample",
            "data.connections",
            "research.record.save",
            "workspace.read",
            "research.history",
            "data.read",
            "exploration.read",
            "code.read",
            "analysis.input",
        }:
            projected = report_evidence(
                source_reference,
                artifact,
                resolve({source_reference.partition("#")[0]: artifact}, source_reference),
                literature=getattr(ctx, "research", {}).get("literature", []),
            )
            if record_sources is not None and artifact["tool"] in {
                "research.record.read",
                "research.record.save",
            }:
                value = artifact["data"]["value"]
                if projected.judgment_id or value.get("record_type") != "finding":
                    record_id = artifact.get("input", {}).get("record_id") or value["id"]
                    record_sources[reference] = (record_id, value)
            if reference != source_reference:
                return projected.model_copy(
                    update={"reference": reference, "source_reference": source_reference}
                )
            return projected
        return report_evidence(
            reference,
            original,
            resolve_owned(self.service, ctx.owner, ctx.research_id, original, reference),
        )

    def workspace_generate_report(self, ctx, args):
        from grammosaic.app.reports import generate_report
        from grammosaic.assistant.tasks.autoresearch import current

        delegation = None
        if args.complete:
            from grammosaic.research.delegations import find

            with self.service.database.session() as session:
                research = self.service.owned(session, ctx.owner, ctx.research_id)
                task = self.service.check_task(
                    session,
                    ctx.research_id,
                    {"task_id": ctx.task_id, "generation": ctx.task_generation},
                )
                identity = task.payload.get("delegation_id")
                if identity is not None:
                    candidate = find(research, identity)
                    if candidate["deliverable"] == "research":
                        delegation = candidate
        else:
            delegation = current(self, ctx, False)
        if args.complete and delegation is not None and getattr(self, "runtime", None) is not None:
            from grammosaic.assistant.tasks.reviewers import require_handled

            require_handled(self.runtime, ctx)
        cited_bindings = []
        cited_record_ids = set()
        evidence = {}
        if args.complete:
            if args.report is not None or args.text_edits or args.citation_edits or args.report_id is None:
                raise ToolFailure(
                    "invalid_input",
                    "Save with complete=false, review the saved body, "
                    "then use complete=true with report_id and no report prose.",
                )
            report = generate_report(
                self.service,
                self.service.relationships,
                ctx.owner,
                ctx.research_id,
                delegation_id=delegation["id"] if delegation is not None else None,
                task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
                complete=True,
                report_id=args.report_id,
                closure_record_id=args.closure_record_id,
            )
            summary = report.model_dump(mode="json", exclude={"html", "materials"})
            return {
                "value": {
                    **summary,
                    "report_id": report.id,
                    "complete": True,
                    "fulfilled_result_ids": report.materials.fulfilled_result_ids,
                }
            }
        caption_revision = None
        if args.text_edits or args.citation_edits:
            from grammosaic.app.reports import read_report_preview

            if args.report_id is None or args.report is not None:
                raise ToolFailure(
                    "invalid_input",
                    "Revise a saved report with its report_id and edits. Leave report prose unset.",
                )
            base = read_report_preview(
                self.service,
                ctx.owner,
                ctx.research_id,
                args.report_id,
                discussion=True,
                include_html=False,
                include_drafts=True,
            )
            if base.narrative is None:
                raise ToolFailure("invalid_input", "The selected report has no authored narrative.")
            draft, caption_change = edit_report_text(base.narrative, args.text_edits or [])
            claims_by_path = dict(draft.located_parts())
            for edit in args.citation_edits or []:
                claim = claims_by_path.get(edit.claim_path)
                if claim is None:
                    raise ToolFailure(
                        "invalid_input",
                        f"Unknown claim_path {edit.claim_path!r}. Available: {', '.join(claims_by_path)}",
                    )
                for field in (
                    "source_refs",
                    "method_references",
                    "evidence_refs",
                    "analysis_fact_refs",
                ):
                    if (values := getattr(edit, field)) is not None:
                        if not isinstance(claim, ReportClaim):
                            raise ToolFailure("invalid_input", f"{field} belongs on report prose.")
                        setattr(claim, field, list(dict.fromkeys(values)))
                if edit.comparison_refs is not None:
                    claim.comparison_refs = edit.comparison_refs
                if edit.judgment_uses is not None:
                    claim.judgment_uses = edit.judgment_uses
            if caption_change is not None and not args.citation_edits:
                caption_revision = (base.id, *caption_change)
            args = args.model_copy(update={"report": draft, "report_id": None})
        if args.report is None or args.report_id is not None:
            raise ToolFailure(
                "invalid_input", "Saving a report requires report prose and no report_id."
            )
        claims = args.report.claims()
        if claims:
            from grammosaic.app.research.discussions import artifact_binding
            from grammosaic.app.storage import RelationshipJobRow, RelationshipResultRow
            from grammosaic.assistant.tasks.web_sources import observed_reference
            from grammosaic.research.memory_contracts import MemoryBinding
            from grammosaic.research.records import read_selected_records

            for claim in claims:
                if claim.source_refs:
                    claim.source_refs = list(dict.fromkeys(
                        observed_reference(ctx.results, ref) for ref in claim.source_refs
                    ))
            all_refs = list(
                dict.fromkeys(
                    ref
                    for claim in claims
                    for ref in (*claim.evidence_refs, *claim.analysis_fact_refs, *claim.source_refs)
                )
            )
            if all_refs:
                self.references(ctx, all_refs)
            record_sources = {}
            for reference in all_refs:
                evidence[reference] = self._report_evidence(
                    ctx, reference, record_sources=record_sources
                )
            cited_record_ids = {identity for identity, _ in record_sources.values()}
            cited_record_ids.update(args.report.judgment_record_ids())
            cited_record_ids.update(
                item.judgment_id for item in evidence.values() if item.judgment_id
            )
            if cited_record_ids:
                from grammosaic.app.report_judgments import same_original

                with self.service.database.session() as session:
                    research = self.service.owned(session, ctx.owner, ctx.research_id)
                    shared_records = read_selected_records(session, research, cited_record_ids)
                for identity, observed in record_sources.values():
                    if not same_original(shared_records.get(identity), observed):
                        raise ToolFailure(
                            "invalid_reference", "Original research record identity changed."
                        )
                for record in shared_records.values():
                    for binding in record.bindings:
                        if binding not in cited_bindings:
                            cited_bindings.append(binding)
            seen_claims = set()
            for claim in claims:
                references = list(dict.fromkeys([*claim.evidence_refs, *claim.analysis_fact_refs]))
                self.validate_claim(ctx, claim)
                identity = claim.model_dump_json()
                if identity in seen_claims:
                    continue
                seen_claims.add(identity)
                bindings = []
                for root in dict.fromkeys(reference.partition("#")[0] for reference in references
                                          if reference not in record_sources):
                    artifact = ctx.results[root]
                    binding = artifact_binding(artifact)
                    if binding and binding not in bindings:
                        bindings.append(binding)
                    # Comparison and selected derived readers preserve result references,
                    # rather than the analysis.result envelope's binding.
                    if artifact["tool"] == "analysis.model_comparison":
                        selections = [artifact["input"][side] for side in ("left", "right")]
                    elif artifact["tool"] in {
                        "analysis.family_options",
                        "analysis.family_comparison",
                    }:
                        selections = [artifact["input"]]
                    elif artifact["tool"] == "analysis.predictive":
                        original = artifact["input"]
                        selections = (
                            [
                                {
                                    "result_id": original["result_id"],
                                }
                            ]
                            if original["kind"] == "posterior"
                            else []
                        )
                    else:
                        selections = []
                    if (
                        artifact["tool"]
                        in {
                            "analysis.measurement",
                            "analysis.contributions",
                            "analysis.location",
                            "analysis.predictive",
                        }
                        and not binding
                        and not selections
                    ):
                        selections = [artifact["input"]]
                    for selection in selections:
                        # Identity-only stored envelopes; do not reopen scientific artifacts.
                        with self.service.database.session() as session:
                            self.service.owned(session, ctx.owner, ctx.research_id)
                            result = (
                                session.get(RelationshipResultRow, selection["result_id"])
                                if selection.get("result_id")
                                else None
                            )
                            job_id = result.run_id if result else selection.get("input_job_id")
                            job = session.get(RelationshipJobRow, job_id) if job_id else None
                            if job is None or job.research_id != ctx.research_id:
                                raise ToolFailure(
                                    "invalid_reference",
                                    "Original analysis identity is unavailable.",
                                )
                            saved = result.payload if result else job.payload
                            if result and (
                                job.payload.get("input_id") != saved.get("input_id")
                                or job.payload.get("input_job_id") != saved.get("input_job_id")
                                or job.payload.get("content_result_id")
                                != saved.get("content_result_id")
                                or job.payload.get("result_handle") != result.id
                                or job.generation != saved.get("generation")
                            ):
                                raise ToolFailure(
                                    "invalid_reference", "Original analysis identity changed."
                                )
                            plan = job.binding["plan"]
                            original = {
                                "analysis_contract": plan["specification"]["version"],
                                "analysis_plan": plan["id"],
                                "analysis_revision": plan["revision"],
                                "analysis_input_job": saved["input_job_id"] if result else job.id,
                                "analysis_input_id": saved["input_id"],
                                "analysis_result": result.id if result else None,
                                "analysis_content_result_id": saved["content_result_id"]
                                if result
                                else None,
                            }
                        if original not in bindings:
                            bindings.append(original)
                for binding in bindings:
                    binding = MemoryBinding.model_validate(binding)
                    if binding not in cited_bindings:
                        cited_bindings.append(binding)
        try:
            report = generate_report(
                self.service,
                self.service.relationships,
                ctx.owner,
                ctx.research_id,
                delegation_id=delegation["id"] if delegation is not None else None,
                task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
                cited_bindings=cited_bindings,
                cited_record_ids=cited_record_ids,
                narrative=args.report,
                evidence=list(evidence.values()),
                caption_revision=caption_revision,
                complete=args.complete,
                closure_record_id=args.closure_record_id,
            )
        except ReportContentError as error:
            raise ToolFailure("invalid_input", str(error)) from error
        summary = report.model_dump(mode="json", exclude={"html", "materials"})
        source_issues = report_source_issues(args.report, report.materials.evidence)
        caption_changes = report._checked_caption_changes if caption_revision is not None else None
        return {
            "value": {
                **summary,
                "report_id": summary["id"],
                "complete": args.complete,
                **({"source_citation_issues": source_issues} if source_issues else {}),
                **({"checked_caption_changes": caption_changes} if caption_changes else {}),
                "fulfilled_result_ids": sorted(
                    {
                        binding.analysis_result
                        for binding in cited_bindings
                        if binding.analysis_result is not None
                    }
                ),
            }
        }

    def workspace_transform_read(self, ctx, args: TransformRead):
        if args.reading == "overview":
            from grammosaic.research.transforms import read_overview

            value = read_overview(self.service, ctx.owner, ctx.research_id, args.variable_id)
            return {
                "value": {
                    **value,
                    "details_read": {
                        "tool": "workspace.transform.read",
                        "arguments": {"variable_id": args.variable_id, "reading": "product"},
                    },
                }
            }
        if args.reading == "comparison":
            from grammosaic.research.transforms import compare

            return {
                "value": compare(
                    self.service, ctx.owner, ctx.research_id, args.variable_id
                ).model_dump(mode="json")
            }
        product = self.service.transform(ctx.owner, ctx.research_id, args.variable_id)
        return {"value": product.model_dump(mode="json")}

    def workspace_reduction_read(self, ctx, args: ReductionRead):
        fit = self.service.reduction(ctx.owner, ctx.research_id, args.calculation_id)
        return {"value": fit.model_dump(mode="json")}

    def exploration_compare(self, ctx, args):
        from grammosaic.research.sample_comparison import compare_explorations

        value = compare_explorations(
            self.service, ctx.owner, ctx.research_id, args.left, args.right
        ).model_dump(mode="json")
        # Keep complete membership readable without repeating it in the overview.
        if args.detail == "overview":
            value = {
                k: v for k, v in value.items() if k not in {"shared", "left_only", "right_only"}
            }
        else:
            value = {
                k: v
                for k, v in value.items()
                if k not in {"shared", "left_only", "right_only"} or k == args.detail
            }
        return {"value": value}

    def exploration_read(self, ctx, args):
        original = self.service.read_exploration(ctx.owner, ctx.research_id, args.query).model_dump(
            mode="json"
        )
        topology = original["topology"]
        # This tool reads source observations; visualization closure can contain
        # thousands of nodes independently of the requested observation page.
        summary = {
            key: topology[key]
            for key in (
                "read_assets_id",
                "glottolog_source",
                "glottolog_table_content_id",
                "language_count",
                "unknown_language_count",
            )
        }
        summary.update(
            node_count=len(topology["nodes"]),
            edge_count=len(topology["edges"]),
            roots=[
                {"glottocode": node["glottocode"], "name": node["name"]}
                for node in topology["nodes"]
                if node["parent_id"] is None
            ],
        )
        # Coverage counts are useful to the assistant; drawing indices refer to
        # the complete sample_sites and are read through an exact coverage reference.
        original["descriptive"]["grouped_coverage"] = [
            {
                **dimension,
                "rows": [
                    {
                        **{
                            key: value
                            for key, value in row.items()
                            if key not in {"candidate_site_indices", "cells"}
                        },
                        "cells": [
                            {
                                key: value
                                for key, value in cell.items()
                                if not key.endswith("_site_indices")
                            }
                            for cell in row["cells"]
                        ],
                    }
                    for row in dimension["rows"]
                ],
            }
            for dimension in original["descriptive"]["grouped_coverage"]
        ]
        return {"value": {**original, "topology": summary}}

    def measurement_reading(self, ctx, args):
        return {
            "value": self.service.measurement_reading(
                ctx.owner, ctx.research_id, args.material_id
            ).model_dump(mode="json")
        }

    def measurement_interpret(self, ctx, args):
        if ctx.task_id is None or ctx.task_generation is None:
            raise ToolFailure("invalid_input", "Interpretation writes require a durable task")
        command = SaveMeasurementInterpretation.model_validate(
            args.model_dump(exclude={"material_id"})
        )
        result = self.service.save_measurement_interpretation(
            ctx.owner,
            ctx.research_id,
            args.material_id,
            command,
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
        )
        ctx.research = self.service.assistant_state(ctx.owner, ctx.research_id)
        return {
            "value": {
                "material_id": result.material_id,
                "measurement_ref": result.measurement_ref.model_dump(),
                "interpretation_refs": [ref.model_dump() for ref in result.interpretation_refs],
                "statement": command.statement,
                "changed_codes": [rule.code for rule in command.category_rules],
                "effect": (
                    "Current research exploration only; "
                    "source facts and saved calculations are unchanged"
                ),
            }
        }

    def _workspace_write(self, ctx, method, *args, **kwargs):
        # The shared application operation checks the original task generation in
        # the same short transaction as the object write.
        if ctx.task_id is None or ctx.task_generation is None:
            raise ToolFailure("invalid_input", "Workspace writes require a durable task")
        value = getattr(self.service, method)(
            ctx.owner,
            ctx.research_id,
            *args,
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
            **kwargs,
        )
        if (
            isinstance(value, dict)
            and value.get("id") == ctx.research_id
            and any(key in value for key in ("materials", "bag", "plans", "trial"))
        ):
            return self._research_receipt(ctx, value)
        ctx.research = self.service.assistant_state(ctx.owner, ctx.research_id)
        return {"value": value}

    def literature_add(self, ctx, args: AddLiterature):
        from grammosaic.assistant.tasks.web_sources import observed_reference
        from grammosaic.research.bibliography import source_fields

        def observed(ref):
            return observed_reference(ctx.results, ref) if ref else ref

        args = args.model_copy(update={
            "source_ref": observed(args.source_ref),
            "other_readings": [r.model_copy(update={"source_ref": observed(r.source_ref)})
                               for r in args.other_readings],
            "basis_refs": [observed(ref) for ref in args.basis_refs],
            "same_work_as": observed(args.same_work_as),
        })
        retained = []
        result = self._workspace_write(ctx, "add_literature", args, retained=retained)
        source = {"kind": "literature", "id": retained[0]["work_id"]}
        result["value"]["retained_source"] = {
            **source_fields(retained[0]),
            "release": retained[0]["release"],
            "work_id": retained[0]["work_id"],
            "readings": [
                {"source_ref": item["source_ref"], "scope": item["scope"],
                 **({"location": item["location"]} if item.get("location") else {}),
                 **({"locator": {k: v for k, v in item["locator"].items() if v}}
                    if item.get("locator") else {}),
                 "read": {"tool": "literature.read", "arguments": {"source_ref": item["source_ref"]}}}
                for item in retained[0].get("readings", []) if item.get("source_ref")
            ],
            "activity_source": source,
            "read": {"tool": "workspace.activity.source", "arguments": source},
        }
        return result

    def literature_remove(self, ctx, args: LiteratureRemove):
        result = self._workspace_write(ctx, "remove_literature", args.work_id)
        return result

    def bag_add(self, ctx, args):
        adopted_ids = []
        result = self._workspace_write(
            ctx,
            "add_variables",
            args.variables,
            restore_excluded=args.restore_excluded,
            material_ids=args.material_ids,
            adopted_ids=adopted_ids,
        )
        materials = {item["id"]: item for item in ctx.research["materials"]}
        result["value"]["adopted_materials"] = [
            {
                "name": materials[identity]["name"],
                "measurement": materials[identity]["measurement"],
                "reference": {"kind": "material", "material_id": identity},
                "record_target": {"kind": "material", "id": identity},
                "activity_source": {"kind": "material", "id": identity},
            }
            for identity in adopted_ids
        ]
        return result

    def bag_remove(self, ctx, args):
        result = self._workspace_write(ctx, "remove_variable", args.material_id)
        return result

    def material_exclude(self, ctx, args: ExcludeResearchObject):
        result = self._workspace_write(ctx, "exclude_object", args)
        return result

    def material_rename(self, ctx, args: MaterialRename):
        command = RenameMaterial.model_validate(args.model_dump(exclude={"material_id"}))
        result = self._workspace_write(ctx, "rename_material", args.material_id, command)
        return result

    def exclusion_restore(self, ctx, args: ExclusionRestore):
        command = Operation.model_validate(args.model_dump(exclude={"kind", "id"}))
        result = self._workspace_write(ctx, "restore_exclusion", args.kind, args.id, command)
        return result

    def workspace_freeze_observations(self, ctx, args):
        result = self._workspace_write(ctx, "freeze_plan_observations", args)
        result["value"]["read"] = {
            "tool": "workspace.plan.frozen_observations",
            "arguments": {"preparation_job_id": result["value"]["preparation"]["id"]},
        }
        return result

    def workspace_frozen_observations(self, ctx, args):
        value = self.service.frozen_plan_observations(
            ctx.owner, ctx.research_id, args.preparation_job_id
        )
        for member in value["members"]:
            job = member["input_job"]
            if job and job["status"] == "ready":
                member["reads"] = [
                    {"tool": tool, "arguments": {"input_job_id": job["id"]}}
                    for tool in ("analysis.input", "analysis.contributions")
                ]
        return {"value": value}

    def workspace_start_common_sample(self, ctx, args):
        from grammosaic.assistant.tasks.actions import read_user_request

        auto = (
            getattr(self, "autoresearch", False) is True
            or getattr(self, "research_delegation", False) is True
        )
        if auto:
            from grammosaic.assistant.tasks.autoresearch import current

            current(self, ctx)
        message = None if auto else read_user_request(self, ctx)
        if not auto and (message is None or not args.excerpt or args.excerpt not in message.text):
            raise ToolFailure(
                "invalid_input",
                "Common-sample fitting requires the actual current user execution request",
            )
        command = StartCommonSample.model_validate(args.model_dump(exclude={"excerpt"}))
        return self._workspace_write(ctx, "start_common_sample", command)

    def workspace_save_plan(self, ctx, args):
        command = SaveWorkspacePlan.model_validate(args.model_dump(exclude={"plan_id"}))
        result = self._workspace_write(ctx, "save_plan", command, args.plan_id)
        return self._plan_receipt(ctx, result["value"])

    def workspace_update_plan_dependence(self, ctx, args):
        return self._workspace_write(ctx, "update_plan_dependence", args)
