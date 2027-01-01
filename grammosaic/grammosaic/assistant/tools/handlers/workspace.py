"""The assistant and the workbench operate on the same saved research objects."""

import json
from typing import Literal

from pydantic import Field, model_validator

from grammosaic.app.report_narrative import report_evidence, report_source_issues
from grammosaic.assistant.tasks.context import (
    backend_research,
    model_research_state,
    research_content,
)
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.data.exploration.types import CoverageSelection
from grammosaic.platform.contracts import Model
from grammosaic.research.choices import (
    ProposeMeasurements as ProposeMeasurements,
)
from grammosaic.research.choices import (
    RemoveRequirement,
    ResolveProposal,
    SaveRequirement,
)
from grammosaic.research.claims import ClaimBasis, ScopeBasis
from grammosaic.research.delegations import StartResearchDelegation
from grammosaic.research.discussion_contracts import ResearchPathReference
from grammosaic.research.inquiry import QuestionReading
from grammosaic.research.inquiry import SaveInquiry as SaveInquiry
from grammosaic.research.judgment_state import DecideJudgment
from grammosaic.research.key_comparisons import ComparisonRef
from grammosaic.research.measurement_interpretations import SaveMeasurementInterpretation
from grammosaic.research.objects import (
    AddBagVariables,
    AddLiterature,
    ExcludeResearchObject,
    MissingScope,
    Operation,
    RecordTarget,
    RenameMaterial,
    ResearchExplorationQuery,
    SaveResearchGoal,
    SelectionReading,
)
from grammosaic.research.report_content import (
    ReportClaim,
    ReportContentError,
    ReportDraft,
    ReportJudgmentUse,
    SourceUse,
)
from grammosaic.research.shelf_delivery import ShelfDeliveryUpdate
from grammosaic.research.study_audit import AuditKind, AuditRevision
from grammosaic.research.visualizations import CreateVisualization, VisualizationView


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
    adoption_digest: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$",
        description="Use adoption.digest to reopen this exact saved version, scope and codes.",
    )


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
    part: Literal["overview", "inquiry", "evidence", "judgments", "audit"] = "overview"
    audit_kind: AuditKind = Field(
        default="records",
        description="Audit records, inquiry revisions or code runs, including failures.",
    )
    audit_revision: AuditRevision | None = Field(
        default=None, description="For revisions only, copy from read to reopen one original."
    )
    offset: int = Field(default=0, ge=0, le=2**63 - 1, description="Audit page next_offset.")
    limit: int = Field(default=10, ge=1, le=50)
    question_id: str | None = None
    mode: Literal["current", "history", "changes"] = "current"
    target: RecordTarget | QuestionReading | None = Field(
        default=None,
        description=(
            "For evidence, use an original location or copy the issued question_use target."
        ),
    )
    member_offset: int = Field(
        default=0, ge=0,
        description="For evidence on selected output rows, use member_page.next_offset to "
        "read the next linked common-sample members without changing the target.",
    )


class AnalysisSave(Operation):
    analysis_id: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=200)
    question: str = Field(max_length=20000)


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
        default=None, description="Omit for a unique excerpt. Otherwise copy a passages key "
        "from reading=revision exactly, including for captions and section headings. "
        "Use title only for the document title."
    )
    before: str = Field(min_length=1, description="A unique literal excerpt of saved report prose.")
    after: str = Field(
        description="Replacement prose; existing source and figure identities stay bound."
    )


def edit_report_text(document, edits):
    """Apply user-facing text edits to an owned authored draft, retaining all other fields."""
    from grammosaic.app.report_edits import wording

    draft = ReportDraft.from_saved(document)
    caption_change = None
    fields = list(wording(draft))
    for edit in edits:
        scoped = [item for item in fields if edit.claim_path in (None, item.path)]
        if not scoped:
            candidates = [item for item in fields if edit.before in item.value]
            hint = "Read revision and use an exact passages key."
            if len(candidates) == 1 and candidates[0].value.count(edit.before) == 1:
                hint = f"The excerpt occurs only at claim_path={candidates[0].path!r}."
            raise ToolFailure(
                "invalid_input", f"Unknown report text path {edit.claim_path!r}. {hint}",
            )
        matches = [
            (item.part, item.field, item.value)
            for item in scoped if edit.before in item.value
        ]
        if len(matches) != 1 or matches[0][2].count(edit.before) != 1:
            raise ToolFailure(
                "invalid_input", "Each before excerpt must occur exactly once in authored prose."
            )
        obj, key, value = matches[0]
        replacement = value.replace(edit.before, edit.after, 1)
        if not replacement.strip() and (
            key in {"title", "text", "locator"} or (
                key == "translation" and getattr(obj, "kind", None) == "example"
            )
        ):
            raise ToolFailure("invalid_input", "A report title or claim text must remain nonempty.")
        setattr(obj, key, replacement)
        if len(edits) == 1 and key == "caption":
            caption_change = (value, replacement)
    return draft, caption_change


class ReportCitationEdit(Model):
    claim_path: str = Field(
        min_length=1, description="Exact passage or caption key from reading=revision, passages."
    )
    basis: ClaimBasis | None = Field(
        default=None, description="Correct the basis of this passage. Omit to retain."
    )
    scope_basis: ScopeBasis | None = Field(
        default=None, description="Cite current adoption or describe only the frozen reading."
    )
    evidence_refs: list[str] | None = None
    comparison_refs: list[ComparisonRef] | None = None
    result_refs: list[str] | None = None
    judgment_uses: list[ReportJudgmentUse] | None = None
    source_use: SourceUse | None = Field(
        default=None,
        description="Prose only. Omit to retain the source's role or send null to clear it.",
    )
    source_refs: list[str] | None = Field(
        default=None, description="Replace this claim's source readings. Omit to retain."
    )
    method_references: list[str] | None = Field(
        default=None, description="Replace this claim's method citation URLs. Omit to retain."
    )


class ReportGenerate(Model):
    suggestion: str | None = Field(
        default=None, min_length=1,
        description="Optional maintenance only. Explain what new evidence changes and what "
        "stands. Send with local edits to the maintained, published primary report. "
        "This proposes changes for the researcher, never publishes or closes a mandate. "
        "Omit for requested delivery. Do not propose edits for a trial or extra support alone.",
    )
    citation_edits: list[ReportCitationEdit] | None = Field(
        default=None, min_length=1,
        description="With report_id and complete=false, correct selected claims' basis or "
        "references. Omitted fields stay intact. Can accompany text_edits.",
    )
    report: ReportDraft | None = None
    revision_of: str | None = Field(default=None, min_length=1,
        description="With a full replacement report, identify the exact previous edition or draft. "
        "Omit for an independent work. Local edits already use report_id as their base.")
    text_edits: list[ReportTextEdit] | None = Field(default=None, min_length=1,
        description="With report_id and complete=false, revise only these passages of the saved "
        "author draft. Omit report. Preserves other text, figures and citations.")
    report_id: str | None = Field(
        default=None,
        min_length=1,
        description="Saved draft to revise with text_edits or citation_edits, "
        "or the exact checked report to publish with complete=true.",
    )
    closure_record_id: str | None = Field(
        default=None,
        description="For a mandated final report, select the current scientific closure_review "
        "when saving the draft, then publish that reviewed edition with the same ID "
        "to complete the mandate. To bind a saved draft submit just report_id and "
        "closure_record_id with complete=false. "
        "Save the review with research.record.save first. "
        "Use related_record_ids there to link the findings, concerns and guidance reviewed. "
        "An incomplete review belongs to an interim report, not final completion.",
    )
    complete: bool = Field(
        default=False,
        description="True publishes the latest reviewed report_id for the current request. "
        "False saves a private draft for your own evidence and readability check.",
    )


class ReportRead(Model):
    report_id: str | None = Field(default=None, min_length=1, description=(
        "Owned edition or draft. Only audit before drafting may omit it."
    ))
    reading: Literal[
        "body", "figures", "draft", "revision", "details", "html", "audit", "trace"
    ] = Field(
        default="body",
        description="Read rendered body and captions by default, with folded summaries visible. "
        "Use figures for saved figure labels, captions and numerical support "
        "without rendering code. Use revision for addressed prose, captions and supporting "
        "references, including affected passages and possible repeated claims. "
        "Use draft for the saved ReportDraft to edit, details for all expanded text and saved "
        "records, or html for markup with a link to exact embedded bytes. "
        "Audit locates possible omissions across the "
        "study. Trace follows one passage back to its exact support and related uses.",
    )
    claim_path: str | None = Field(
        default=None, min_length=1, description="For trace, copy a path from revision or audit."
    )
    section: Literal[
        "questions", "records", "notes", "comparisons", "discussions", "runs", "files",
        "outline", "related",
    ] | None = Field(default=None, description=(
        "Optional audit directory, including outline for all positions in an edition. "
        "Trace pages authored table rows by default, or related for other cited passages."
    ))
    offset: int = Field(default=0, ge=0, le=2**63 - 1)
    limit: int = Field(default=12, ge=1, le=50)

    @model_validator(mode="after")
    def validate_reading(self):
        if self.reading != "audit" and not self.report_id:
            raise ValueError("Select a report_id or use audit before drafting.")
        if self.reading not in {"audit", "trace"} and (
            self.section or self.offset or self.limit != 12
        ):
            raise ValueError("Only audit and trace accept pages.")
        if self.section and (self.section == "related") != (self.reading == "trace"):
            raise ValueError("Use related for trace and other directories for audit.")
        if (self.reading == "trace") != bool(self.claim_path):
            raise ValueError("Give a claim_path only and always for trace.")
        return self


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


class VisualizationRead(SelectionReading):
    missing_scope: MissingScope | None = Field(
        default=None,
        description="Use the displayed reference population and group for missing_pattern.",
    )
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
        from grammosaic.data.exploration.missing_records import (
            frozen_site_indices,
            read_missing_records,
        )
        from grammosaic.research.discussion_contracts import ExplorationSelection

        members = self._resolve_reference(ctx, args.selection_ref)
        if not isinstance(members, dict) or not members.get("missing_diagnosis"):
            raise ToolFailure(
                "invalid_reference", "Use the missing selection's issued members address."
            )
        diagnosis = members["missing_diagnosis"]
        identity = {"sample_ref": diagnosis["sample_ref"]} if diagnosis.get("sample_ref") else {}
        if args.view == "groups":
            if args.object_key is not None:
                raise ToolFailure("invalid_input", "object_key selects a records read.")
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
                    **identity,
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
            positions = frozen_site_indices(diagnosis, len(sites))
            rows = [
                (index, site)
                for index, site in zip(positions, sites, strict=True)
                if not args.object_key or args.object_key in site["object_keys"]
                or args.object_key in (site["language_key"], site["society_key"])
            ]
            stop = args.offset + args.limit
            return {
                "value": {
                    "view": "members",
                    **identity,
                    "total": len(rows),
                    "offset": args.offset,
                    "rows": [
                        {
                            **{k: site[k] for k in ("name", "language_key", "society_key")},
                            **({"site_index": index} if index is not None else {}),
                            **(
                                {k: site[k] for k in ("complete_societies", "weight")}
                                if site["language_key"] and site["society_key"] else {}
                            ),
                        }
                        for index, site in rows[args.offset : stop]
                    ],
                    "next_offset": stop if stop < len(rows) else None,
                }
            }
        page = read_missing_records(
            ExplorationSelection.model_validate(members),
            offset=args.offset,
            limit=args.limit,
            object_key=args.object_key,
            column_ids=diagnosis["sample_column_ids"],
        )
        return {"value": {**identity, **page.model_dump(mode="json")}}

    def workspace_visualization_read(self, ctx, args: VisualizationRead):
        from grammosaic.app.research.discussions import freeze_reference
        from grammosaic.research.analyses import analysis_for_object
        from grammosaic.research.discussion_contracts import VisualizationReference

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

        foundation = getattr(getattr(self.service, "evidence", None), "foundation", None)
        if foundation is None:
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

    def workspace_report_progress(self, ctx, args: Operation):
        from grammosaic.app.reports import generate_report

        if ctx.task_id is None or ctx.task_generation is None:
            raise ToolFailure("invalid_input", "Report generation requires a durable task")
        report = generate_report(
            self.service,
            ctx.owner,
            ctx.research_id,
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
            operation_id=args.operation_id,
        )
        return {"value": report.model_dump(mode="json", exclude={"html", "materials"})}

    def workspace_report_read(self, ctx, args: ReportRead):
        from grammosaic.app.reports import read_report_preview

        if args.reading in {"audit", "trace"}:
            from grammosaic.research.report_audit import audit
            from grammosaic.research.report_trace import trace
            from grammosaic.storage.workspace import TaskRow

            saved = read_report_preview(
                self.service, ctx.owner, ctx.research_id, args.report_id, discussion=True,
                include_drafts=True, include_html=False, narrative="editable",
            ) if args.report_id else None
            with self.service.database.session() as session:
                study = self.service.owned(session, ctx.owner, ctx.research_id)
                if args.reading == "trace":
                    return {"value": trace(
                        session, study, saved, args.claim_path, offset=args.offset,
                        limit=args.limit, section=args.section,
                    )}
                task = session.get(TaskRow, ctx.task_id) if ctx.task_id else None
                return {"value": audit(
                    session, study, task, saved, section=args.section,
                    offset=args.offset, limit=args.limit,
                )}
        editable = args.reading in {"revision", "draft"}
        report = read_report_preview(
            self.service,
            ctx.owner,
            ctx.research_id,
            args.report_id,
            discussion=True,
            include_drafts=True,
            include_html=not editable,
            narrative=(
                "editable" if editable
                else "omit" if args.reading in {"html", "figures"} else "draft_only"
            ),
        )
        value = report.model_dump(mode="json")
        if editable:
            from grammosaic.research.report_audit import earlier_reply_files
            from grammosaic.storage.workspace import TaskRow

            if args.reading == "revision":
                from grammosaic.assistant.workflows.report_reading import revision_reading

                value = revision_reading(value)
            else:
                for key in ("records", "results", "closure_record_id"):
                    value.pop(key, None)
            with self.service.database.session() as session:
                task = session.get(TaskRow, ctx.task_id) if ctx.task_id else None
                value.update(earlier_reply_files(session, ctx.research_id, task, report))
        elif args.reading in {"body", "details"}:
            from grammosaic.assistant.workflows.report_reading import (
                report_body,
                report_links,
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
                value.update(report_links(html))
            if report.publication == "draft":
                from grammosaic.research.report_audit import draft_checks

                with self.service.database.session() as session:
                    study = self.service.owned(session, ctx.owner, ctx.research_id)
                    value.update(draft_checks(session, study, report))
        elif args.reading == "figures":
            from grammosaic.assistant.workflows.report_reading import (
                report_figures,
                report_links,
            )

            value = {
                key: part
                for key, part in value.items()
                if key in {
                    "id", "research_id", "title", "created_at", "html",
                    "publication", "edition", "primary", "suggestion", "awaiting_researcher",
                    "judgment_updates", "evidence_updates",
                }
            }
            html = value.pop("html", None)
            if html is not None:
                value["figures"] = report_figures(html)
                value.update(report_links(html))
            value["reading_limits"] = (
                "Saved figure text and figure-local numerical support; unrelated appendices "
                "are excluded. Text cannot verify geometry, overlap or visual legibility. "
                "Use reading=html to inspect the original rendered document."
            )
        elif args.reading == "html":
            value = {
                key: part
                for key, part in value.items()
                if key in {
                    "id", "research_id", "title", "created_at", "html",
                    "publication", "edition", "primary", "suggestion", "awaiting_researcher",
                    "judgment_updates", "evidence_updates",
                }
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

        if args and args.part == "audit":
            from grammosaic.research import study_audit

            if args.question_id or args.target or args.mode != "current" or args.member_offset:
                raise ToolFailure(
                    "invalid_input", "Audit reads the study across questions and versions."
                )
            with self.service.database.session() as session:
                study = self.service.owned(session, ctx.owner, ctx.research_id)
                page = study_audit.read(
                    session, study, args.audit_kind, args.offset, args.limit, args.audit_revision
                )
                if isinstance(page, study_audit.AuditOriginal):
                    from grammosaic.assistant.tasks.choice_evidence import add_prior_delivery

                    add_prior_delivery(session, ctx.research_id, [page.original])
                return {"audit": page.model_dump(mode="json")}

        if args and args.part == "judgments":
            from grammosaic.assistant.tasks.discussion_scope import (
                basis_readers,
                include_sources,
                question_targets,
            )
            from grammosaic.research.discussion import question_basis, question_comparisons
            from grammosaic.research.inquiry import current_items
            from grammosaic.research.judgment_dependencies import FrozenReads
            from grammosaic.research.judgment_evolution import reading_context

            if not args.question_id:
                raise ToolFailure(
                    "invalid_input", "Choose the question_id from workspace.read(part='inquiry')."
                )
            with self.service.database.session() as session:
                research = self.service.owned(session, ctx.owner, ctx.research_id)
                reads = FrozenReads(session, research)
                items = current_items(session, research.id)
                view, question, local = reading_context(
                    session, research, args.question_id, args.mode, reads=reads, items=items
                )
                # The first pairing decision carries a required, explicitly null previous_id.
                result = view.model_dump(mode="json")
                if comparisons := question_comparisons(session, research.id, items, question.id):
                    result["comparisons"] = comparisons
                basis = question_basis(question, local)
                materials = research.payload["materials"]
                targets = [
                    target for answer in result["answers"] if answer["status"] != "history"
                    for target in [
                        *answer["evidence"],
                        *(item["source"] for item in answer.get("evidence_roles", ())),
                    ]
                ]
                include_sources(basis, [*question_targets(basis), *targets], reads)
            readers = basis_readers(
                basis, question.id, question.version, answer_targets=targets, materials=materials,
            )
            if adopted := readers.pop("adopted", None):
                result["basis_read"] = adopted["basis_read"]
            return {"judgments": {**result, **readers}}

        if args and args.part == "evidence":
            from grammosaic.research.evidence_trace import read_trace

            if not args.target:
                raise ToolFailure("invalid_input", "Choose one saved evidence target.")
            target = args.target
            if isinstance(target, QuestionReading):
                target = target.target(self.service, ctx.owner, ctx.research_id)
            trace = read_trace(
                self.service, ctx.owner, ctx.research_id, target,
                member_offset=args.member_offset,
            )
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

    def workspace_proposal_create(self, ctx, args: ProposeMeasurements):
        return self._workspace_write(ctx, "propose_measurements", args)

    def workspace_proposals_read(self, ctx, _):
        return {"items": self.service.proposals(ctx.owner, ctx.research_id)}

    def workspace_proposal_resolve(self, ctx, args):
        command = ResolveProposal.model_validate(args.model_dump(exclude={"proposal_id"}))
        result = self._workspace_write(ctx, "resolve_proposal", args.proposal_id, command)
        return result

    def _report_evidence(self, ctx, reference, *, record_sources=None):
        """Follow the same original and fragment as research records and the generic reader."""
        from grammosaic.research.evidence_readings import (
            citation_location,
            resolve,
            resolve_owned,
        )

        original = ctx.results[reference.partition("#")[0]]
        from grammosaic.research.knowledge.access import transient
        if transient(original,ctx.results):
            from grammosaic.errors import InvalidInputError

            raise InvalidInputError(
                "报告请引用本研究的具体版本或公开原件。个人资料须经同意另存到本研究后才能独立引用。"
            )
        artifact, source_reference = citation_location(
            original, lambda root: self.saved_result(ctx, root), reference
        )
        if artifact["tool"].startswith("literature.") or artifact["tool"] in {
            "code.artifact",
            "variables.read",
            "variables.source",
            "research.files",
            "knowledge.read",
            "knowledge.rows",
            "knowledge.compare",
            "knowledge.contrast",
            "web.fetch",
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
                    delegation = find(research, identity)
        else:
            delegation = current(self, ctx, False)
        cited_record_ids = set()
        evidence = {}
        if args.suggestion is not None:
            if (args.complete or args.closure_record_id or not args.suggestion.strip()
                    or not (args.text_edits or args.citation_edits)):
                raise ToolFailure(
                    "invalid_input", "Propose specific local edits without publication."
                )
            # Optional maintenance never gains the authority or scope of a standing mandate.
            delegation = None
        if args.complete:
            if (args.report is not None or args.revision_of or args.text_edits
                    or args.citation_edits or args.report_id is None):
                raise ToolFailure(
                    "invalid_input",
                    "Save with complete=false, review the saved body, "
                    "then use complete=true with report_id and no report prose.",
                )
            report = generate_report(
                self.service,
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
                }
            }
        caption_revision = None
        revision_of = args.revision_of
        base = None
        frozen = {}
        if revision_of and (args.report is None or args.report_id):
            raise ToolFailure("invalid_input", "Use revision_of with a full replacement report.")
        if revision_of:
            from grammosaic.app.reports import read_report

            original = read_report(
                self.service, ctx.owner, ctx.research_id, revision_of, as_base=True
            )
            frozen = {item.reference: item for item in original.materials.evidence}
        bind_closure = bool(args.report_id and args.closure_record_id and delegation)
        if args.text_edits or args.citation_edits or bind_closure:
            from grammosaic.app.reports import read_report

            if args.report_id is None or args.report is not None:
                raise ToolFailure(
                    "invalid_input",
                    "Revise a saved report with its report_id and edits. Leave report prose unset.",
                )
            base = read_report(
                self.service, ctx.owner, ctx.research_id, args.report_id, as_base=True
            )
            frozen = {item.reference: item for item in base.materials.evidence}
            if base.materials.narrative is None:
                raise ToolFailure("invalid_input", "The selected report has no authored narrative.")
            if bind_closure and base.authored_for_delegation_id != delegation["id"]:
                raise ToolFailure("invalid_input", "Select a draft from this research mandate.")
            revision_of = base.id
            draft, caption_change = edit_report_text(
                base.materials.narrative, args.text_edits or []
            )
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
                ):
                    if (values := getattr(edit, field)) is not None:
                        if not isinstance(claim, ReportClaim):
                            raise ToolFailure("invalid_input", f"{field} belongs on report prose.")
                        setattr(claim, field, list(dict.fromkeys(values)))
                for field in ("basis", "scope_basis"):
                    if (value := getattr(edit, field)) is not None:
                        if not isinstance(claim, ReportClaim):
                            raise ToolFailure("invalid_input", f"{field} belongs on report prose.")
                        setattr(claim, field, value)
                if "source_use" in edit.model_fields_set:
                    if not isinstance(claim, ReportClaim):
                        raise ToolFailure("invalid_input", "source_use belongs on report prose.")
                    claim.source_use = edit.source_use
                if edit.result_refs is not None:
                    claim.result_refs = list(dict.fromkeys(edit.result_refs))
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
        from grammosaic.assistant.tasks.web_sources import observed_reference
        from grammosaic.research.records import read_selected_records

        for claim in claims:
            if claim.source_refs:
                claim.source_refs = list(dict.fromkeys(
                    ref if ref in frozen else observed_reference(ctx.results, ref)
                    for ref in claim.source_refs
                ))
        all_refs = list(
            dict.fromkeys(
                ref for claim in claims for ref in (*claim.evidence_refs, *claim.source_refs)
            )
        )
        all_refs = list(
            dict.fromkeys(
                [
                    *all_refs,
                    *(
                        ref
                        for _, part in args.report.located_parts()
                        for ref in part.result_refs
                    ),
                ]
            )
        )
        new_refs = [ref for ref in all_refs if ref not in frozen]
        if new_refs:
            self.references(ctx, new_refs)
        record_sources = {}
        for reference in all_refs:
            if reference in frozen:
                evidence[reference] = frozen[reference]
                continue
            evidence[reference] = self._report_evidence(
                ctx, reference, record_sources=record_sources
            )
        cited_record_ids = {identity for identity, _ in record_sources.values()}
        cited_record_ids.update(args.report.judgment_record_ids())
        cited_record_ids.update(
            item.judgment_id for item in evidence.values() if item.judgment_id
        )
        if cited_record_ids:
            from grammosaic.research.report_judgments import same_original

            with self.service.database.session() as session:
                research = self.service.owned(session, ctx.owner, ctx.research_id)
                shared_records = read_selected_records(session, research, cited_record_ids)
            for identity, observed in record_sources.values():
                if not same_original(shared_records.get(identity), observed):
                    raise ToolFailure(
                        "invalid_reference", "Original research record identity changed."
                    )
        for claim in claims:
            self.validate_claim(ctx, claim, frozen=frozen)
        try:
            report = generate_report(
                self.service,
                ctx.owner,
                ctx.research_id,
                delegation_id=delegation["id"] if delegation is not None else None,
                task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
                cited_record_ids=cited_record_ids,
                narrative=args.report,
                evidence=list(evidence.values()),
                caption_revision=caption_revision,
                revision_of=revision_of,
                retain_paths=base is not None,
                wording_from=base.materials if (
                    base is not None and not args.citation_edits and not delegation
                ) else None,
                suggestion=args.suggestion,
                complete=args.complete,
                closure_record_id=args.closure_record_id,
            )
        except ReportContentError as error:
            raise ToolFailure("invalid_input", str(error)) from error
        summary = report.model_dump(mode="json", exclude={"html", "materials"})
        source_issues = report_source_issues(args.report, report.materials.evidence)
        if report.materials.closure_record_id:
            review = next(
                entry for entry in report.materials.records
                if entry.id == report.materials.closure_record_id
            )
            summary.update(
                closure_record_id=review.id, closure_outcome=review.closure_review.outcome,
            )
        if report.edition and report.edition.removed_paths:
            summary["revision_review"] = (
                "Some original passages were removed. Compare their citations and any manual "
                "edits with the new text. Nothing was reassigned by position or resemblance."
            )
        caption_changes = report._checked_caption_changes if caption_revision is not None else None
        return {
            "value": {
                **summary,
                "report_id": summary["id"],
                "complete": args.complete,
                **({"awaiting_researcher": True, "base_id": revision_of}
                   if args.suggestion else {}),
                **({"source_citation_issues": source_issues} if source_issues else {}),
                **({"checked_caption_changes": caption_changes} if caption_changes else {}),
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
                ctx.owner,
                ctx.research_id,
                args.material_id,
                adoption_digest=args.adoption_digest,
                include_current_material=True,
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
            and any(key in value for key in ("materials", "bag"))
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
