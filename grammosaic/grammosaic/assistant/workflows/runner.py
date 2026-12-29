"""One research decision loop with domain delivery checks and host-bound tools."""

import asyncio
import json
from typing import Annotated, Literal

from pydantic import Field, ValidationError
from research_data.source_catalog import MEASUREMENT_SOURCES

from grammosaic import policy
from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tasks.interjections import InterruptionDisposition
from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.dispatcher import SELF_RESOLVING_READS, ToolFailure
from grammosaic.assistant.tools.native_bindings import (
    NativeBindings,
    computation_inputs,
    direct_readers,
    has_upload_source,
    receipt_inputs,
)
from grammosaic.assistant.tools.types import supports_read, tool_effect
from grammosaic.assistant.variables.batch import Screening, SearchQuery
from grammosaic.assistant.workflows.capabilities import SkillID
from grammosaic.assistant.workflows.conversation import open_local_conversation
from grammosaic.assistant.workflows.delivery import (
    DeliveryText,
    NextStepDraft,
    Report,
    ResearchDelivery,
    TaskRequirements,
)
from grammosaic.assistant.workflows.independent_calls import independent_calls
from grammosaic.assistant.workflows.research_guidance import research_instructions
from grammosaic.assistant.workflows.sample_coverage import CoverageChoice, coverage_figure
from grammosaic.assistant.workflows.segment_supply import (
    segment_evidence_index,
    segment_feedback,
)
from grammosaic.assistant.workflows.tool_feedback import (
    compact,
    evidence_reading,
    review_feedback,
)
from grammosaic.platform.contracts import Model
from grammosaic.research.activity_organization import ActivityUpdate
from grammosaic.research.delegations import DeliveryChange
from grammosaic.research.discussion import DirectionReceipt, DiscussionUpdate
from grammosaic.research.evidence_readings import reading_target

_WORKSPACE_FUNCTIONS = {
    "code__workspace", "code__edit", "code__execute", "code.workspace", "code.edit", "code.execute",
}


def _code_repair_failure(run):
    failure = run["failure"]
    locations = failure.get("locations") or []
    location = f"（{locations[-1]['name']} 第 {locations[-1]['line']} 行）" if locations else ""
    reason = " ".join(failure["message"].split())[:300]
    if reason.startswith("KeyError:"):
        reason = "找不到键 " + reason.removeprefix("KeyError:").strip()
    error = ToolFailure(
        "code_repair_failed",
        f"脚本 {failure['entry']} 运行失败{location}，助手未完成修复。"
        f"错误为 {reason}。可在脚本运行中查看完整日志和已保存的产物。",
    )
    error.args = (f"{error.message} (run_id={run['id']})",)
    return error


def saved_work_identity(value):
    """Retain saved identity and disposition without repeating the scientific body."""
    return {
        field: value[field]
        for field in (
            "id",
            "report_id",
            "record_type",
            "kind",
            "title",
            "status",
            "action",
            "supersedes",
            "superseded_by",
            "complete",
        )
        if field in value
    }


class CallStep(Model):
    kind: Literal["tool"]
    name: str
    arguments: dict[str, c.JsonValue]


class ToolsStep(Model):
    kind: Literal["tools"]
    names: list[str]
    keep_readings: list[str] | None = Field(default=None, description=(
        "Optional complete set of issued reading handles to keep open for extended comparison "
        "in this segment. May accompany other calls in one decision. Null leaves the selection "
        "unchanged; [] releases it."
    ))


class SkillStep(Model):
    kind: Literal["skill"]
    name: SkillID
    part: str = Field(
        default="entry", description="Use entry to list sections, or name one directly."
    )


class StageRevision(Model):
    quote: str = Field(min_length=1, description="Unique verbatim excerpt from the earlier stage.")
    reason: str = Field(
        min_length=1, description="What changed the answer, in the researcher's language."
    )


class FinishStep(Model):
    kind: Literal["finish"]
    stage_revision: StageRevision | None = Field(
        default=None,
        description="Only when new evidence corrects a stage answer in this task. "
        "Explain the correction in the reply too.",
    )
    delivery_change: DeliveryChange | None = Field(
        default=None,
        description="Only when this new researcher message changes the products owed on the "
        "existing mandate. Leave null for a local question, a reminder or a status update.",
    )
    wait_groups: Literal["all"] | list[list[str]] | None = Field(
        default=None,
        description="With wait_background, use 'all' to interpret pending calculations together, "
        "or group run IDs by the decision they inform. Ungrouped results may return separately. "
        "Failures return promptly. Steps with submitted downstream calculations advance "
        "automatically.",
    )
    interrupted_work_disposition: InterruptionDisposition = Field(
        default="continue",
        description="Disposition of the original request after this reply. Continue if earlier "
        "work remains requested; fulfilled if this reply actually delivers the whole remaining "
        "original request. Superseded requires the researcher's change of direction replacing "
        "the original request. Stopped requires the researcher explicitly withdrawing it.",
    )
    disposition: Literal[
        "continue", "answer", "wait_background", "wait_researcher", "blocked", "deliver"
    ]
    # The workbench renders one ordered set of options. Describe it before the
    # prose that can refer to it, also in the compact discussion contract.
    next_steps: list[NextStepDraft] = Field(
        default_factory=list,
        description=(
            "Editable options, distinguished by what each could establish. Use sketch for "
            "different directions and mark any preference in place. Use [] while work continues, "
            "when no choice helps or when the reply needs a required question."
        ),
    )
    text: DeliveryText = Field(
        default=None,
        description=(
            "Answer in prose. Explain recommendations by exact title without repeating the "
            "option list. For a published report give its main answer and link to the detail."
        ),
    )
    report: Report | None = None
    sample_coverage: CoverageChoice | None = Field(default=None, description="For a request to show joint language–society coverage, publish the selected exploration reads as one workbench comparison. The host draws the figure. Use null for unrelated work.")
    direction: DiscussionUpdate | None = Field(
        default=None, description=(
            "Open the first question, focus to extend it or branch for a related one. "
            + c.QUESTION_SCOPE
        ),
    )
    activity_update: ActivityUpdate | None = Field(
        default=None,
        description="Record a changed question, comparison or interpretation on its activity and link its basis. "
        "Uses workspace.activity.update fields and saves with delivery. Null keeps the current organization.",
    )


class SearchStep(Model):
    kind: Literal["search"]
    purpose: Literal["support_answer", "candidate_list"] = Field(
        default="support_answer",
        description="Use candidate_list when delivering a list for the researcher to review. "
        "Use support_answer when checking definitions or data availability for another question.",
    )
    question: str = Field(
        min_length=1,
        description=(
            "Resolved current question including the user's clarification; no new constructs"
        ),
    )
    queries: list[SearchQuery] = Field(
        min_length=1,
        description=f"Search {', '.join(MEASUREMENT_SOURCES)} with one query group per complete "
        "research concept: one coherent semantic formulation and separate source keywords. "
        "Natural phrasing and hypothetical measurement wording are ways to compose that "
        "single formulation, not parallel synonym queries; hypothetical wording must not "
        "add qualifiers to the requested concept. Keep substantively different "
        "measurement directions distinguishable; supplement a search when results expose "
        "a gap or useful source terminology. Preserve requested qualifiers; "
        "do not equate source variable labels with the construct or broaden it to get hits. "
        "Read materials/discovery for concept formulation and candidate review as needed.",
    )


class ScreeningStep(Screening):
    kind: Literal["screen"]


class AnswerStep(Model):
    kind: Literal["answer"]
    text: str = Field(min_length=1)


class Decision(Model):
    step: Annotated[
        CallStep
        | SkillStep
        | ToolsStep
        | FinishStep
        | SearchStep
        | ScreeningStep
        | AnswerStep,
        Field(discriminator="kind"),
    ]


class ResearchAgent(NativeBindings, ResearchDelivery):
    def __init__(
        self, tools, invocation, requirements=None, *, skills=None,
        open_conversation=open_local_conversation, thread_addresses=None,
    ):
        self.open_conversation = open_conversation
        self.tools, self.ctx = tools, invocation
        self.skills = skills if skills is not None else SkillRegistry()
        self.loaded_parts = set()
        self._stage_tools = set()
        self._stage_delivered = False
        self._pending_actions = set()
        self.reference_kinds = {ref["kind"] for ref in invocation.references if ref.get("kind")}
        self._stage_objects = set()
        self.discussion_objects = set()
        self._opened_controls = set()
        self._tool_profiles = {}
        self._execution_profile = None
        self._defer_upload_execution = False
        self._writing_links = {}
        self._writing_literature = []
        self.requirements = requirements or TaskRequirements()
        if getattr(invocation, "worker_scope", None) is not None:
            from grammosaic.assistant.tools.worker_scope import allowed_worker_tools, stage_tools

            permitted = allowed_worker_tools(
                tools.tools, invocation.worker_scope.get("allow_computation", False)
            ) & set(invocation.worker_scope["allowed_tools"])
            permitted = stage_tools(invocation.worker_scope, permitted)
            self.requirements.allowed_tools = sorted(
                permitted & set(self.requirements.allowed_tools or [])
            )
            self.requirements.discoverable_tools = sorted(permitted)
        if self.requirements.allowed_tools is not None and (
            set(self.requirements.allowed_tools) - set(tools.tools)
        ):
            raise ValueError("Host task names an unregistered tool")
        if set(self.requirements.discoverable_tools) - set(tools.tools):
            raise ValueError("Host discovery names an unregistered tool")
        if "code.execute" in (self.requirements.allowed_tools or []):
            self.open_tools(["code.execute"])
        self.before_reading_step = None
        self.save_reply = None
        self.pending_code_at_decision = set()
        self.inherited_code = set()
        self.started_code = set()
        self.read_code = set()
        self.emit = lambda kind, data: True
        self.on_skill_load = None
        self.delivery = None
        self.active_skills = []
        self._native_order = []
        self.brief_delivery = False
        from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles

        self.handles = EvidenceHandles()
        if thread_addresses:
            self.handles.restore_addresses(thread_addresses)
        for value in invocation.results.values():
            self.handles.register(value)

    def record_decision(self, metrics, call_id, **outcome):
        """Link the outcome to one function within the already recorded model response."""
        event = {"function_call_id": call_id, **outcome}
        if model_call := metrics.get("call_id"):
            event["model_call_id"] = model_call
        if callback := metrics.get("callback_id"):
            event["callback_id"] = callback
        self.emit("decision", event)

    def current_delegation(self):
        if getattr(self.ctx, "worker_scope", None) is not None:
            return None
        return next(
            (
                item
                for item in self.ctx.research.get("delegations", [])
                if item.get("task_id") == self.ctx.task_id
                and item.get("status") in {"active", "delivering", "waiting", "needs_input"}
            ),
            None,
        )

    def refresh_delegated_tools(self):
        """A saved authorization takes effect in this turn, without restarting the loop."""
        from grammosaic.assistant.tasks.autoresearch import RESEARCH_ONLY

        if self.current_delegation() is not None and not getattr(
            self.tools, "report_review_resume", False
        ):
            self.tools.research_delegation = True
            self.activate("research", "delegation")
            self.brief_delivery = False
            self.requirements.discoverable_tools = sorted(
                set(self.requirements.discoverable_tools) | (RESEARCH_ONLY & set(self.tools.tools))
            )

    def interrupted_delegation(self):
        """An interjection can settle the linked request, without taking its tool authority."""
        link = getattr(self, "interrupted_work", None)
        if not link:
            return None
        return next((
            item for item in self.ctx.research.get("delegations", [])
            if item.get("task_id") == link["task_id"] and item.get("status") in {
                "active", "waiting", "delivering", "needs_input",
            }
        ), None)

    def optional_controls(self):
        if self.ctx.worker_scope is not None:
            return set()
        focused = bool(self.reference_kinds) and self.requirements.allowed_tools is not None
        visible = set(self._opened_controls)
        if self._can_link_findings() and self._has_direction_target():
            visible.add("finish.direction")
        if self.requirements.background_delivery:
            visible.discard("search_variables")
        elif not focused or "variables.keyword" in self.requirements.allowed_tools:
            visible.add("search_variables")
        return visible

    def _can_set_direction(self):
        allowed = self.requirements.allowed_tools
        return self.ctx.worker_scope is None and not self.requirements.background_delivery and (
            allowed is None or "workspace.inquiry.save" in allowed
            or "workspace.inquiry.save" in self.requirements.discoverable_tools
        )

    def _can_link_findings(self):
        return self._can_set_direction() and "workspace.judgment.save" in self.permitted_routes()

    def _has_direction_target(self):
        """Offer links in the same reply as the reading, independent of the user's wording."""
        if self._stage_tools & {
            "workspace.inquiry.save", "workspace.judgment.save", "research.record.save",
        }:
            return True
        if (self.reference_kinds | self.discussion_objects | self._stage_objects) & {
            "analysis", "chart", "visualization", "code", "exploration", "common_sample",
        }:
            return True
        return any(
            item.get("status") == "ok" and item.get("tool") in {
                "code.artifact", "exploration.read", "workspace.analysis.save", "chart.save",
                "research.record.save", "workspace.inquiry.save", "workspace.judgment.save",
            }
            for item in self.ctx.results.values()
        )

    def native_surface(self, *, hosted=False):
        """Registered tool contracts become native functions without a decision union."""
        from grammosaic.assistant.tools.native_schema import (
            control_parameters,
            function_parameters,
            opening_question,
            tool_instructions,
        )

        functions, dispatch = [], {}

        def add(name, parameters, step, description=""):
            if name in dispatch:
                raise ValueError("Native function name collision: " + name)
            dispatch[name] = step
            functions.append(
                {
                    "type": "function",
                    "name": name,
                    "description": description,
                    "strict": not hosted,
                    "parameters": function_parameters(parameters, strict=not hosted),
                }
            )

        permitted = self.permitted_routes()
        for name in self.tools.tools:
            if name not in permitted:
                continue
            if (
                self.requirements.allowed_tools is not None
                and name not in self.requirements.allowed_tools
            ):
                continue
            parameters = self.tool_schema(name)
            description = tool_instructions(self, name, parameters, permitted, hosted=hosted)
            add(name.replace(".", "__"), parameters, {"kind": "tool", "name": name}, description)
        if permitted or self.brief_delivery:
            parameters = control_parameters(ToolsStep)
            description = (
                "Capability routes or exact function names to open together. "
                "Exposed functions can be called directly."
            )
            if hosted:
                # Only the locally assembled reading segment can pin a reading.
                parameters["properties"].pop("keep_readings")
            else:
                description += " Use [] when only setting keep_readings."
            parameters["properties"]["names"]["description"] = description
            add("tools", parameters, {"kind": "tools"})
        skill = control_parameters(SkillStep)
        if hosted:
            # Derive the menu from the same role-filtered registry as the reader.
            sections = " | ".join(
                item["id"] + ": " + ", ".join(item["parts"][1:])
                for item in self.skills.catalogue() if len(item["parts"]) > 1
            )
            skill["properties"]["part"]["description"] = (
                "Optional sections by guide. " + sections
            )
        add(
            "skill", skill, {"kind": "skill"},
            "Read a guide or a specific section directly, alongside other calls if useful. "
            "The default entry lists its sections.",
        )
        controls = self.optional_controls()
        if "search_variables" in controls:
            add(
                "search_variables",
                control_parameters(SearchStep),
                {"kind": "search"},
                "Which measurements capture the concept of interest? Search their definitions. For observations of a named language or society, use data.connections. If the researcher requests candidate "
                "recommendations, check the definitions and use publish_candidates for the "
                "relevant batch before ending the discussion.",
            )
        parameters = control_parameters(FinishStep)
        if not self._stage_delivered or self.ctx.worker_scope is not None:
            parameters["properties"].pop("stage_revision")
            parameters.get("$defs", {}).pop("StageRevision", None)
        mandate = self.current_delegation()
        agreement = mandate or self.interrupted_delegation()
        if not agreement or not getattr(self, "user_event_id", None) or (
            agreement.get("message_event_id") == self.user_event_id
        ):
            parameters["properties"].pop("delivery_change")
        if self.ctx.worker_scope is not None or len(self.pending_code_at_decision) < 2:
            parameters["properties"].pop("wait_groups")
        if not self._can_set_direction():
            parameters["properties"].pop("direction")
        if not getattr(self, "interrupted_work", None):
            parameters["properties"].pop("interrupted_work_disposition")
        if self.ctx.worker_scope is not None or not any(
            r.get("tool") == "exploration.read" and r.get("status") == "ok"
            for r in self.ctx.results.values()
        ):
            parameters["properties"].pop("sample_coverage")
            parameters.get("$defs", {}).pop("CoverageChoice", None)
        report = self.report_schema()
        definitions = report.pop("$defs", {})
        if self.ctx.worker_scope is not None or "knowledge.save" not in permitted:
            definitions["ReplyClaim"]["properties"].pop("reading_title", None)
        parameters.setdefault("$defs", {}).update(definitions)
        parameters["properties"]["report"] = {"anyOf": [report, {"type": "null"}]}
        # A cited attachment, a research decision and an activity are independent.
        # An explicit selection opens only that part of the delivery contract.
        if self.brief_delivery and "finish.activity" not in self._opened_controls:
            parameters["properties"].pop("activity_update")
        if self.brief_delivery and "finish.report" not in self._opened_controls:
            # A local answer can cite evidence directly. Keep specialized structured
            # attachments discoverable without making every reader carry their forms.
            report["properties"] = {
                key: report["properties"][key] for key in ("claims", "gaps")
            }
            attachment = (
                "Cited findings and gaps. Open finish.report for assessments, "
                "literature syntheses or proposals."
            )
            parameters["properties"]["report"]["description"] = attachment
        if self.ctx.worker_scope is None:
            report["properties"].pop("worker_output", None)
            for key in ("Report", "ReviewConcern", "WorkerOutput"):
                parameters["$defs"].pop(key, None)
        if self.ctx.worker_scope is not None:
            parameters["properties"]["report"] = {
                "type": "object",
                "additionalProperties": False,
                "properties": {"worker_output": {"$ref": "#/$defs/WorkerOutput"}},
                "required": ["worker_output"],
            }
            parameters["properties"].pop("activity_update", None)
            parameters["properties"].pop("next_steps", None)
            parameters["required"] = [
                key for key in parameters.get("required", []) if key not in {"activity_update", "next_steps"}
            ]
        parameters["properties"]["disposition"]["description"] = (
            "answer completes this discussion. deliver submits agreed work. Use continue for "
            "an answer ready now with further authorized work outstanding, never just for "
            "progress or suggestions. wait_background resumes submitted work without polling. "
            "wait_researcher needs a pending blocking research.ask here. "
            "blocked names another obstacle."
        )
        if self.ctx.worker_scope is not None:
            parameters["properties"]["disposition"]["description"] = (
                "Use answer for a completed internal assignment or blocked for a concrete obstacle. "
                "Return the actual reading and findings in report.worker_output."
            )
        description = (
            "Use finish with an explicit disposition for this ongoing mandate. "
            "Link requested tables and figures to their saved originals."
            if mandate else
            "Plain text suffices for ordinary answers. Use finish for an explicit outcome, "
            "editable options or linked research records."
        )
        if "workspace.report.generate" in permitted:
            description += (
                " Publish a requested document via workspace.report.generate."
            )
        if "direction" in parameters["properties"] and (
            not (hosted and self.brief_delivery) or "finish.direction" in controls
        ):
            description += (
                " Use finish.direction to link exact readings and findings to a research question."
            )
        if self.ctx.worker_scope is not None:
            description = (
                "Return the internal assignment to the coordinator in report.worker_output."
            )
        elif hosted and self.brief_delivery:
            if "finish.direction" not in controls:
                if "finish.report" not in controls:
                    parameters["properties"].pop("report")
                if self._can_link_findings():
                    opening_question(parameters)
                    description += (
                        " For other question actions, analysis links or cited findings, "
                        "open finish.direction with tools alongside your reads."
                    )
                elif parameters["properties"].pop("direction", None):
                    description += (
                        " To open or revise a question, link an analysis or keep cited findings, "
                        "open finish.direction with tools alongside your reads."
                    )
            if "finish.report" not in controls and "report" not in parameters["properties"]:
                description += " Open finish.report only for structured attachments."
            if "finish.activity" not in controls:
                description += " Open finish.activity to update an activity."
        add("finish", parameters, {"kind": "finish"}, description)
        if not self.requirements.background_delivery and getattr(self.ctx, "_discovery_batches", None):
            from grammosaic.assistant.variables.batch import screening_schema

            add(
                "publish_candidates",
                screening_schema(),
                {"kind": "screen"},
                "Publish screened source cards from an issued search batch. Adding materials "
                "to the bag is a separate action and leaves screening pending. Publication "
                "does not adopt variables or end the request.",
            )
        if not self._native_order:
            # Shared controls and current read tools precede turn-specific actions.
            # Stable sorting retains registry order inside each group.
            def initial_group(function):
                binding = dispatch[function["name"]]
                kind = binding["kind"]
                if kind in {"skill", "finish"}:
                    return 0
                if kind == "tools":
                    return 1
                if kind == "tool":
                    return 2 if supports_read(self.tools.tools[binding["name"]]) else 3
                return 4

            self._native_order = [
                function["name"] for function in sorted(functions, key=initial_group)
            ]
        # Discovery appends definitions instead of inserting them ahead of already
        # exposed functions. Removed permissions still remove the actual function.
        self._native_order.extend(name for name in dispatch if name not in self._native_order)
        order = {name: index for index, name in enumerate(self._native_order)}
        functions.sort(key=lambda function: order[function["name"]])
        return functions, None, dispatch

    def with_discovery(self, result):
        """Keep screened or still-pending cards alongside the final explanation."""
        published = [
            batch.get("published") or batch["pending"]
            for batch in getattr(self.ctx, "_discovery_batches", {}).values()
            if "published" in batch or "pending" in batch
        ]
        if not published:
            return result
        deliveries = [value["delivery"] for value in published]
        if result.get("delivery"):
            deliveries.append(result["delivery"])
        statuses = {delivery["status"] for delivery in deliveries}
        return {
            **result,
            "search_plan": {
                "branches": [
                    branch for value in published for branch in value["search_plan"]["branches"]
                ]
            },
            "candidate_groups": [
                group for value in published for group in value["candidate_groups"]
            ],
            "delivery": {
                "status": next(
                    status for status in ("blocked", "partial", "complete") if status in statuses
                ),
                "items": [item for delivery in deliveries for item in delivery["items"]],
            },
        }

    def evidence_index(self, *, adopted_sources=(), projection_cache=None, source_cache=None):
        index = []
        supplied_matching = set()
        for ref, result in self.ctx.results.items():
            tool = self.tools.tools.get(result["tool"])
            # Only a transparent read can acquire a different parent later.
            # Bound matching summaries also depend on earlier code receipts.
            if projection_cache is None or result["tool"] == "evidence.result":
                reading = evidence_reading(result, self.ctx.results, supplied_matching=supplied_matching)
            else:
                prior = frozenset(supplied_matching) if result["tool"] in {"code.read", "code.execute"} else None
                cached = projection_cache.get(ref)
                if cached is None or cached[0] is not result or cached[1] != prior:
                    reading = evidence_reading(result, self.ctx.results, supplied_matching=supplied_matching)
                    added = supplied_matching.difference(prior) if prior is not None else ()
                    projection_cache[ref] = result, prior, dict(reading), added
                else:
                    reading = dict(cached[2])
                    supplied_matching.update(cached[3])
            if result["tool"] == "literature.web":
                from grammosaic.assistant.tasks.web_sources import web_index

                index.append(web_index(result))
                continue
            body = (result.get("data") or {}).get("value")
            # Evidence fragments may be arrays, scalars or null, not just objects.
            fields = body if isinstance(body, dict) else {}
            index.append(
                {
                    "result_ref": ref,
                    "tool": result["tool"],
                    "status": result.get("status"),
                    **({"relation": fields["relation"]} if fields.get("relation") else {}),
                    **(
                        {"input": result.get("input", {})}
                        if (
                            result.get("status") != "ok" or tool is None
                            or tool_effect(tool, result.get("input") or {}) == "read"
                        )
                        else {"input_read": ref + "#/input"}
                    ),
                    **reading,
                }
            )
        if self.ctx.worker_scope is None:
            from grammosaic.assistant.tasks.writing_sources import (
                located_writing_source,
                mark_retained_sources,
                source_entries,
            )
            from grammosaic.errors import NotFoundError

            entries = source_entries(self.ctx.results, cache=source_cache)
            parents = {}
            literature = self.ctx.research.get("literature", [])
            if literature != self._writing_literature:
                self._writing_links.clear()
                self._writing_literature = literature

            def load_parent(root):
                if root not in parents:
                    parents[root] = self.tools.saved_result(self.ctx, root)
                return parents[root]

            for entry in index:
                exact_read = entries.pop(entry["result_ref"], None)
                if exact_read is not None:
                    entry.update(exact_read)
                # A later turn can inherit the selected receipt without its parent
                # envelope. Resolve only an actual source bound to a current record.
                # Keep the compact citation, not the chapter, across model decisions.
                ref = entry.get("original_ref") or entry["result_ref"]
                if ref in adopted_sources and not entry.get("available_for_writing"):
                    if ref not in self._writing_links:
                        try:
                            self._writing_links[ref] = located_writing_source(
                                ref, load_parent, literature=literature
                            )
                        except NotFoundError:
                            continue
                    entry.update(self._writing_links[ref])
            index.extend(entries.values())
            mark_retained_sources(index, literature)
        return index

    def bind_reply_links(self, result):
        from .reply_links import evidence_links, sample_links

        if "inline_links" in result:
            return result
        study, text = self.ctx.research_id, result.get("text")
        links = sample_links(self.tools.service, study, text, self.handles)
        links.update(evidence_links(
            study, text, self.handles, lambda root: self.tools.saved_result(self.ctx, root),
            issued=self.ctx.results, service=self.tools.service,
        ))
        if links:
            result["inline_links"] = links
        return result

    def call_arguments(self, step):
        args = step.arguments
        allowed = self.requirements.allowed_tools
        if allowed is not None and step.name not in allowed:
            raise ValueError("Tool outside host task scope: " + step.name)
        if step.name in self.tools.tools:
            try:
                args = (
                    self.tools.tools[step.name]
                    .input.model_validate(
                        self.trusted_arguments(step.name, step.arguments), strict=True
                    )
                    # The dispatcher validates again. Preserve omissions for partial edits
                    # and strict reads, including explicit nulls and empty collections.
                    # Self-resolving reads retain their existing canonical receipt inputs.
                    .model_dump(mode="json", exclude_unset=step.name not in SELF_RESOLVING_READS)
                )
            except ValidationError as exc:
                if all(error["type"] == "value_error" for error in exc.errors()):
                    # Give the model the condition it needs to resolve with evidence.
                    raise ValueError(
                        "Invalid action semantics: "
                        + "; ".join(error["msg"] for error in exc.errors(include_input=False))
                    ) from exc
                raise
        return args

    def call_receipt(self, step, args, result, *, draft_fallback=False):
        if not result.error:
            self._pending_actions.discard(step.name)
        if step.name == "workspace.delegation.start" and result.status == "ok":
            self.refresh_delegated_tools()
        if result.error and result.error.code == "stale_version" and step.name == "code.edit":
            # A concurrent edit has not invalidated the research task. Let the
            # assistant read the new head and decide whether its patch still fits.
            self.tools.check(self.ctx)
        elif result.error and result.error.code in {
            "cancelled",
            "stale_version",
            "internal_error",
            "action_outcome_unknown",
        }:
            raise ToolFailure(result.error.code, result.error.user_message)
        receipt = self.compact_tool_result(result.model_dump())
        if step.name == "workspace.report.generate":
            receipt = {key: value for key, value in receipt.items() if key != "input"}
            receipt = self.report_generation_feedback(receipt, args, draft_fallback)
        return receipt

    def apply(self, decision):
        step = decision.step
        if not isinstance(step, CallStep):
            self.tools.check(self.ctx)
        if isinstance(step, AnswerStep) and (
            getattr(self, "review_delivery_id", None) or getattr(self, "draft_delivery", None)
            or self.requirements.requested_output == "report" or self.inherited_code
        ):
            step = FinishStep(kind="finish", disposition="answer", text=step.text)
        if isinstance(step, AnswerStep):
            if self.current_delegation() is not None:
                self.emit("progress", {"text": step.text})
                raise ValueError(
                    "Stage explanation published. This ongoing research request needs an explicit "
                    "finish disposition: continue working, answer a completed local discussion, "
                    "wait for actual background work/expert input, state a concrete block, "
                    "or deliver."
                )
            result = self.validate_delivery(Report(text=step.text))
            if getattr(self, "interrupted_work", None):
                result["interrupted_work_disposition"] = "continue"
            result = self.with_questions({**result, "status": "answered", "disposition": "answer"})
            return self.bind_reply_links(result)
        if isinstance(step, CallStep):
            args = self.call_arguments(step)
            draft_fallback = (
                step.name == "workspace.report.generate"
                and args.get("complete") is True
                and args.get("report") is not None
                and args.get("report_id") is None
                and not args.get("text_edits") and not args.get("citation_edits")
            )
            if draft_fallback:
                # An inline document has no exact edition to publish. Save it privately
                # with the same evidence and continue through the usual review gate.
                args["complete"] = False
            result = self.tools.call(self.ctx, step.name, args)
            return self.call_receipt(step, args, result, draft_fallback=draft_fallback)
        if isinstance(step, ToolsStep):
            from grammosaic.assistant.tools.discovery import open_routes

            return open_routes(self, step.names)
        if isinstance(step, SkillStep):
            receipt = self.activate(step.name, step.part)
            receipt.pop("available_tools")
            if step.part == "entry":
                receipt["sections"] = [part for part in self.skills.parts(step.name) if part != "entry"]
            return receipt
        report = step.report or Report()
        if self.ctx.worker_scope is None or step.text is not None:
            report.text = step.text
        review_id = getattr(self, "review_delivery_id", None)
        if review_id and step.disposition in {"answer", "deliver"}:
            if not any(r.get("tool") == "research.review.resolve" and r.get("status") == "ok"
                       and r.get("input", {}).get("worker_id") == review_id
                       for r in self.ctx.results.values()):
                raise ValueError("Resolve this review against current scientific records before delivering its interpretation.")
            if not (report.text or "").strip():
                raise ValueError("Explain the current answer and what the review changed or confirmed.")
        if step.direction is not None:
            if not self._can_set_direction() or step.disposition not in {"answer", "deliver"}:
                raise ValueError("Use direction on the final research reply only.")
            if step.direction.judgments and self.requirements.allowed_tools is not None and (
                "workspace.judgment.save" not in set(self.requirements.allowed_tools)
                | set(self.requirements.discoverable_tools)
            ):
                raise ValueError("This task cannot change judgments.")
        if step.activity_update is not None:
            name = "workspace.activity.update"
            permitted = set(self.requirements.discoverable_tools) | set(
                self.requirements.allowed_tools or []
            )
            if self.ctx.worker_scope is not None or (
                self.requirements.allowed_tools is not None and name not in permitted
            ):
                raise ValueError("Activity organization is outside this task's scope")
            update = step.activity_update.model_dump(mode="json")
            if step.disposition in {"answer", "deliver"} and report.text and update["id"]:
                relations = update["relations"]
                if relations is not None and any(r["target_id"] == update["id"] for r in relations):
                    # A self-link cannot describe progression between activities. Preserve
                    # existing relations if it was the only proposed replacement.
                    update["relations"] = [
                        relation for relation in relations if relation["target_id"] != update["id"]
                    ] or None
            update_result = self.tools.call(self.ctx, name, self.trusted_arguments(name, update))
            if update_result.status != "ok" and not (
                step.disposition in {"answer", "deliver"}
                and report.text
                and update_result.error
                and update_result.error.code in {"invalid_input", "invalid_reference", "not_found"}
            ):
                return self.compact_tool_result(update_result.model_dump())
        figure = None
        if step.sample_coverage:
            if self.ctx.worker_scope is not None or step.disposition not in {"answer", "deliver"}:
                raise ValueError("Publish the coverage comparison in a researcher-facing delivery.")
            figure = coverage_figure(step.sample_coverage, lambda ref: self.tools.saved_result(self.ctx, ref), self.ctx.research_id)
        if step.delivery_change and (
            step.disposition not in {"answer", "deliver", "wait_background", "blocked"}
            or step.interrupted_work_disposition in {"stopped", "superseded"}
        ):
            raise ValueError("Keep delivery changes with the reply that addresses them.")
        result = self.finish_turn(
            report, step.disposition, step.next_steps, step.wait_groups,
            delivery_change=step.delivery_change,
        )
        if getattr(self, "interrupted_work", None):
            decision = step.interrupted_work_disposition
            if decision == "fulfilled" and (
                step.disposition not in {"answer", "deliver"} or not (report.text or "").strip()
                or (result.get("delivery") or {}).get("status") in {"partial", "blocked"}
            ):
                decision = "continue"
            result["interrupted_work_disposition"] = decision
            if self.interrupted_delegation() and (decision == "fulfilled" or step.delivery_change):
                self.check_mandate(
                    self.bind_reply_links(result), linked=True, final=decision == "fulfilled",
                )
        if figure:
            result["sample_coverage"] = figure.model_dump(mode="json")
        result = self.bind_reply_links(result)
        if step.stage_revision and self._stage_delivered and self.ctx.worker_scope is None:
            result["stage_revision"] = step.stage_revision.model_dump()
        if result.get("disposition") == "continue":
            # Later stages can reuse the same short handles for different originals.
            stage = {"disposition": "continue", "text": report.text or ""}
            if links := result.get("inline_links"):
                stage["reply_links"] = links
            if revision := result.get("stage_revision"):
                stage["stage_revision"] = revision
            self.emit("progress", stage)
            self._stage_delivered = True
        return result

    def report_generation_feedback(self, receipt, args, draft_fallback):
        from grammosaic.assistant.tasks.report_publication import REPORT_BODY_REQUIRED

        value = (receipt.get("data") or {}).get("value") or {}
        report_id = value.get("report_id") or args.get("report_id")
        error = receipt.get("error") or {}
        if value.get("awaiting_researcher"):
            return {
                **receipt,
                "next_action": (
                    "The suggested changes are visible beside the published edition. "
                    "Finish the scientific answer. Only the researcher can adopt this revision."
                ),
            }
        saved_draft = value.get("publication") == "draft"
        needs_body = (
            error.get("code") == "review_pending"
            and error.get("message") == REPORT_BODY_REQUIRED
        )
        if not saved_draft and not needs_body:
            return receipt
        body_read = {
            "tool": "workspace.report.read",
            "arguments": {"report_id": report_id, "reading": "body"},
        }
        if self._tool_profiles.get("workspace.report.generate") == "draft":
            self._tool_profiles["workspace.report.generate"] = "edition"
        if "workspace.report.read" in self.requirements.discoverable_tools:
            self.open_tools(["workspace.report.read"])
        publish = {
            "tool": "workspace.report.generate",
            "arguments": {
                "report_id": report_id,
                "complete": True,
                "closure_record_id": value.get("closure_record_id", args.get("closure_record_id")),
            },
        }
        if saved_draft and value.get("source_citation_issues"):
            return {
                **receipt, "body_read": body_read,
                "next_action": "Resolve the indicated claim paths before checking the edition for publication. "
                "Use this report_id and citation_edits to correct the indicated basis or "
                "references. Add text_edits if the claim also changes.",
            }
        if saved_draft:
            if value.get("authored_for_delegation_id"):
                mandate = self.current_delegation()
                if mandate and "report" not in mandate.get("requested_outputs", []):
                    return {
                        **receipt, "body_read": body_read,
                        "next_action": (
                            "Keep this as a draft. Deliver the agreed reply and products "
                            "via finish."
                        ),
                    }
                if (
                    not value.get("closure_record_id")
                    or value.get("closure_outcome") == "incomplete"
                ):
                    return {
                        **receipt, "body_read": body_read,
                        "next_action": (
                            "This is an interim draft. For final delivery, save an edition with "
                            "this report_id, complete=false and the current supported or "
                            "evidence-limited closure_record_id, then check that edition. "
                            "Keep unresolved work open if a conclusion is not yet warranted."
                        ),
                    }
            receipt = {**receipt, "publish_after_check": publish}
            if draft_fallback:
                receipt["publication_note"] = (
                    "Saved the inline document as a private draft. Check this exact edition "
                    "before asking to publish it."
                )
            if value.get("checked_caption_changes"):
                return {
                    **receipt,
                    "publication_note": (
                        "The prior body read covers unchanged content. Verify the returned "
                        "rendered caption change against the saved evidence before publishing."
                    ),
                }
        return {**receipt, "body_read": body_read}

    def compact_tool_result(self, result):
        if self.ctx.worker_scope and self.ctx.worker_scope.get("review"):
            return review_feedback(
                result, result_lookup=lambda root: self.tools.saved_result(self.ctx, root)
            )
        receipt = compact(
            result,
            candidate_read=True,
            code_writes=self.code_writes,
            result_lookup=lambda root: self.tools.saved_result(self.ctx, root),
        )
        if result.get("status") == "ok" and "evidence.page" in self.permitted_routes():
            from grammosaic.assistant.tools.handlers.pages import page_read

            if action := page_read(result):
                receipt = {**receipt, "page_read": action}
        if result.get("tool") == "literature.read" and result.get("status") == "ok":
            from grammosaic.research.bibliography import attribution

            value = result["data"]["value"]
            work = attribution(
                self.ctx.research.get("literature", []), result.get("object_ref") or result["result_ref"],
                source=value.get("source"), location=(value.get("reading") or {}).get("location")
            )
            if work:
                # Reusable receipts stay immutable. Resolve current attribution at delivery.
                receipt = {**receipt, "work": work}
        return receipt

    def permitted_routes(self):
        permitted = set(self.requirements.discoverable_tools)
        permitted.update(self.tools.tools if self.requirements.allowed_tools is None
                         else self.requirements.allowed_tools)
        if self.ctx.unknown_operations:
            permitted = {name for name in permitted if self.tools.tools[name].effect != "research_action"}
        return permitted

    def tool_availability(self):
        check = getattr(self.tools, "known_unavailable", None)
        return (check(self.ctx) or {}) if callable(check) else {}

    def open_tools(
        self, names, *, discovery=False, has_control=False, explicit=(),
        stage_only=False, groups=(),
    ):
        """Expose permitted schemas; model discovery can report partial success."""
        from grammosaic.assistant.tasks.autoresearch import RESEARCH_ONLY

        permitted = set(self.requirements.discoverable_tools)
        permitted.update(self.requirements.allowed_tools or [])
        if self.requirements.allowed_tools is None:
            permitted.update(self.tools.tools)
        # Accept registry and provider spellings even when reporting a rejected name.
        native_names = {name.replace(".", "__"): name for name in self.tools.tools}
        names = {native_names.get(name, name) for name in names}
        if discovery and self.ctx.unknown_operations:
            permitted = {
                name for name in permitted
                if self.tools.tools[name].effect != "research_action"
            }
        rejected = names - permitted
        requested = names & permitted
        names = set(requested)
        # A group can omit unrelated forms. Opening the exact function always
        # expands it; subsequent incidental offers must never shrink a contract.
        from grammosaic.assistant.tools.native_schema import group_projection

        named = {native_names.get(name, name) for name in explicit}
        current = self.requirements.allowed_tools
        # Limit the general group to known inputs only when no existing analysis
        # or script is in play. Missing inventories do not establish an empty study.
        inputs = set()
        if (
            "code.execute" in requested
            and not requested.intersection({"code.workspace", "code.edit"})
            and self.ctx.research.get("analyses") == []
            and "code" not in self.reference_kinds | self.discussion_objects
            and "code.workspace" not in (current or ())
        ):
            if self._defer_upload_execution:
                inputs.add("upload")
            if "data.source_schema" in requested and (
                self._defer_upload_execution or self.ctx.research.get("files") == []
            ):
                inputs.add("source_table")
        expanded = set()
        for name in requested:
            visible = current is None or name in current
            mode = None if name in named else group_projection(
                name, groups, inputs=inputs,
            )
            if name == "code.execute":
                previous = self._execution_profile
                if visible and previous is None:
                    mode = None
                elif mode and previous:
                    mode |= previous
                elif visible and not discovery:
                    mode = previous
                self._execution_profile = mode
            else:
                previous = self._tool_profiles.get(name)
                if visible and name == "workspace.read":
                    # An issued evidence address must remain callable after an overview.
                    # Never shrink a wider form when the next receipt offers less.
                    if not previous or not mode:
                        mode = None
                    elif "table" in (previous, mode):
                        mode = "table"
                elif visible:
                    mode = previous if not discovery or previous == mode else None
                if mode:
                    self._tool_profiles[name] = mode
                else:
                    self._tool_profiles.pop(name, None)
            if visible and previous != mode:
                expanded.add(name)
        if "code.execute" in names:
            if not self._execution_profile or "script" in self._execution_profile:
                names.update({"code.workspace"} & permitted)
            if not self._execution_profile or "source_table" in self._execution_profile:
                names.update({"data.source_schema"} & permitted)
        if "code.edit" in names:
            names.update({"code.workspace"} & permitted)
        if "code.workspace" in names and not self.workspace_read_only:
            names.update({"code.edit"} & permitted)
        receipt = {"requested_tools": requested, "expanded": expanded}
        if rejected:
            message = "Tool outside host task scope: " + ", ".join(sorted(rejected))
            if rejected & RESEARCH_ONLY and self.current_delegation() is None:
                message += (
                    ". These tools require an active research delegation for this task. "
                    "Reuse an existing mandate when applicable. Start one with "
                    "workspace.delegation.start only if the researcher explicitly delegated "
                    "autonomous research through delivery, quoting the actual authorization. "
                    "Otherwise complete the requested local work without opening a mandate. "
                    "For a standalone document use workspace.report.generate with "
                    "complete=false. Tool availability does not expand the user's request."
                )
            if not discovery or not (requested or has_control):
                raise ValueError(message)
            receipt.update(unavailable_tools=sorted(rejected), diagnostic=message)
        if self.requirements.allowed_tools is not None:
            before = set(self.requirements.allowed_tools)
            self._stage_tools.update(
                name for name in names - before
                if discovery or stage_only or supports_read(self.tools.tools[name])
            )
            self._pending_actions.update(
                name for name in named & requested & self._stage_tools
                if self.tools.tools[name].effect in {"workspace_write", "research_action"}
                and not (name == "code.workspace" and self.workspace_read_only)
            )
            self.requirements.allowed_tools = sorted(before | names)
        receipt["available_tools"] = self.requirements.allowed_tools
        return receipt if discovery else {"available_tools": receipt["available_tools"]}

    def offer_source_note(self, feedback):
        """Offer the local operation at the source, independently of adoption or sharing."""
        from itertools import islice

        from grammosaic.assistant.tools.capability_routes import SOURCE_NOTE
        from grammosaic.assistant.workflows.bulk_feedback import observation_targets

        name, ref = feedback.get("tool"), feedback.get("result_ref")
        if name not in {
            "data.connections",
            "exploration.sample",
            "evidence.page",
            "evidence.find_passages",
        }:
            return
        if self.ctx.worker_scope is not None or "knowledge.save" not in self.permitted_routes():
            return
        value = (feedback.get("data") or {}).get("value")
        if not ref or not isinstance(value, dict):
            return
        if name == "evidence.page" and value.get("delivery") == "requested":
            feedback["source_target"] = {"kind": "passage", "id": ref + "#/data/value/page_image"}
        elif name == "evidence.find_passages":
            # Each supplied excerpt already carries its exact original source_ref.
            if not any(p.get("text") and p.get("source_ref") for p in value.get("passages", [])):
                return
        else:
            targets = list(islice(observation_targets(name, value, ref), 9))
            if not targets:
                return
            # A large list stays in the original. Never imply that a prefix is complete.
            if len(targets) <= 8:
                feedback["observation_targets"] = targets
        self.open_tools(["knowledge.save"], groups=[SOURCE_NOTE], stage_only=True)

    def offer_opening_inputs(self, frame):
        """An ordinary whole-table question can start with a read or a joint read and run."""
        bindings = set()
        for receipt in frame.get("requested_reads", ()):
            bindings.update(receipt_inputs(receipt))
        for reading in frame.get("object_readings", ()):
            bindings.update(computation_inputs(reading))
        allowed = self.requirements.allowed_tools
        requests = (ref.get("request") or ref for ref in self.ctx.references)
        self._defer_upload_execution = (
            self.brief_delivery and bindings == {"upload"} and self.reference_kinds == {"upload"}
            and self.ctx.research.get("analyses") == []
            and allowed is not None and "code.execute" not in allowed
            and "code.execute" in self.permitted_routes()
            and not any(r.get("row_indices") or r.get("sheet") is not None for r in requests)
        )
        if not self._defer_upload_execution:
            self.offer_execution(*bindings)

    def offer_execution(self, *bindings):
        """Offer the next operation on a known input, without replacing a wider selection."""
        allowed = self.requirements.allowed_tools
        if not bindings or allowed is None or "code.execute" not in self.permitted_routes():
            return
        profile = frozenset(bindings)
        if "code.execute" in allowed:
            if self._execution_profile:
                self._execution_profile |= profile
            return
        self._execution_profile = profile
        self._stage_tools.add("code.execute")
        self.requirements.allowed_tools = sorted([*allowed, "code.execute"])

    def close_stage_contracts(self):
        """Only a specifically requested, still pending action crosses the stage boundary."""
        expired = self._stage_tools - self._pending_actions
        self._stage_tools.difference_update(expired)
        self._stage_objects.clear()
        self._opened_controls.clear()
        self._tool_profiles.clear()
        self._execution_profile = None
        self._defer_upload_execution = False
        if expired:
            self.requirements.allowed_tools = [
                name for name in self.requirements.allowed_tools if name not in expired
            ]
            expired_native = {name.replace(".", "__") for name in expired}
            self._native_order = [name for name in self._native_order if name not in expired_native]

    def discoverable_native_tool(self, native_name):
        permitted = set(self.requirements.discoverable_tools)
        permitted.update(self.requirements.allowed_tools or [])
        if self.requirements.allowed_tools is None:
            permitted.update(self.tools.tools)
        return next(
            (
                name
                for name, tool in self.tools.tools.items()
                if name.replace(".", "__") == native_name
                and name in permitted
                and not (self.ctx.unknown_operations and tool.effect == "research_action")
            ),
            None,
        )

    def activate(self, name, part="entry"):
        if part not in self.skills.parts(name):
            raise ValueError(f"Available sections for {name}: {', '.join(self.skills.parts(name))}")
        key = (name, part)
        if key in self.loaded_parts:
            return {
                "skill": name,
                "part": part,
                "already_loaded": True,
                "available_tools": self.requirements.allowed_tools,
            }
        entry = self.skills.load(name, part)
        self.loaded_parts.add(key)
        self.active_skills.append(entry)
        if self.on_skill_load:
            self.on_skill_load(entry)
        return {"skill": name, "part": part, "available_tools": self.requirements.allowed_tools}

    def independent_read_end(self, decisions, position, status, error_code, attempted_name):
        """Keep independent reads in a declared batch when one read is unavailable."""
        current = decisions[position][0]
        failed = current.step if isinstance(current, Decision) else None
        invalid_navigation = status == "invalid_parameters" and attempted_name in {"skill", "tools"}
        if not (invalid_navigation) and (
            not isinstance(failed, CallStep)
            or tool_effect(self.tools.tools[failed.name], failed.arguments) != "read"
        ):
            # A rejected operation cannot change a previously saved receipt. Only
            # that exact kind of independent read can pass a failed write.
            if isinstance(failed, CallStep) and (
                status == "invalid_parameters" or error_code in {"not_found", "invalid_input", "invalid_reference"}
            ):
                end = position + 1
                while end < len(decisions):
                    other = decisions[end][0]
                    if not isinstance(other, Decision) or not isinstance(other.step, CallStep):
                        break
                    read = other.step
                    ref = read.arguments.get("result_ref")
                    if read.name != "evidence.result" or not isinstance(ref, str):
                        break
                    root = self.handles.decode(ref).partition("#")[0]
                    if (self.ctx.results.get(root) or {}).get("status") != "ok":
                        break
                    end += 1
                return end
            return position + 1
        recoverable = status == "invalid_parameters" or error_code in {
            "not_found",
            "page_unavailable",
            "service_unavailable",
            "invalid_reference",
            "invalid_input",
        }
        if not recoverable:
            return position + 1
        for index in range(position + 1, len(decisions)):
            other = decisions[index][0]
            if not isinstance(other, Decision):
                return index
            step = other.step
            if isinstance(step, (ToolsStep, SkillStep)):
                continue
            if (
                not isinstance(step, CallStep)
                or tool_effect(self.tools.tools[step.name], step.arguments) != "read"
            ):
                return index
            # A different argument can locate another missing object. Resubmitting
            # to an unavailable capability needs a new decision, regardless of arguments.
            if step == failed or (error_code == "service_unavailable" and step.name == failed.name):
                return index
        return len(decisions)

    def observed(self):
        """Register read evidence without expanding the user's delivery requirements."""
        for evidence in self.ctx.results.values():
            self.handles.register(evidence)

    async def run(
        self, client, frame, *, history=(), saved=None, thinking="none", initial_actions=None,
        user_turn=False,
    ):
        async with self.open_conversation(
            client, self.ctx, frame=frame, history=history, skills=self.skills,
            thinking=thinking, saved=saved, check_active=lambda: self.tools.check(self.ctx),
        ) as conversation:
            conversation.opening = user_turn
            return await self._run_conversation(conversation, initial_actions)

    async def _run_conversation(self, conversation, initial_actions):

        from grammosaic.assistant.variables.batch import publish_screening, recall_candidates
        from grammosaic.platform.model_requests import ModelResponseError
        from grammosaic.research.background_work import ACTIVE, acknowledge, snapshot_for_task
        from grammosaic.research.task_admission import QuestionWaiting

        surface = conversation.surface
        frame = surface.frame
        show_intent = conversation.opening and self.ctx.worker_scope is None
        last_intent = None
        from grammosaic.assistant.tools.registry import capability_navigation
        from grammosaic.research.knowledge.store import available as has_readings

        offer_reader = (
            "knowledge.find" in self.permitted_routes()
            and self.ctx.worker_scope is None
            and getattr(getattr(self.tools, "service", None), "database", None) is not None
            and has_readings(self.tools.service, self.ctx.owner, self.ctx.research_id)
        )

        from grammosaic.assistant.tools.discovery import (
            DiscoveryProgress,
            discovery_instructions,
            optional_routes,
        )

        discovery = DiscoveryProgress()
        failures = set()
        failure_observations = {}
        handed_off = set()
        pending_saved = {}
        supplied_reads = {}
        supplied_content = {}
        failed_workspace_run = None
        last_failed_execution = None
        review_runtime = (
            getattr(self.tools, "runtime", None)
            if policy.MULTI_AGENT_ENABLED and self.ctx.worker_scope is None else None
        )
        review_baseline = None
        if review_runtime is not None:
            from grammosaic.assistant.tasks import reviewers

        from grammosaic.assistant.tasks.context import backend_research, model_research_state
        from grammosaic.assistant.tasks.discussion_scope import (
            DiscussionScope,
            inquiry_readers,
            prior_readers,
        )
        from grammosaic.assistant.tasks.followup import (
            applicable_requirements,
            ordinary_turn,
            scoped_state,
        )
        from grammosaic.research.measurement_interpretations import adopted_context

        self.brief_delivery = (
            ordinary_turn(frame)
            and not self.requirements.structured_delivery
            and self.ctx.worker_scope is None
        )
        state_fields = tuple((surface.frame.get("research_state") or {}).keys())
        receipt_projections = {} if conversation.hosted else None
        source_projections = {} if conversation.hosted else None
        capability_key = None
        previous_state = None
        previous_materials = None
        observed_through = len(self.ctx.trace)
        if conversation.hosted:
            if (
                "evidence.page" in self.permitted_routes()
                and (delivery := getattr(self.tools, "pages", None)) is not None
                and (
                    locations := delivery.locations(
                        allow_web="web.fetch" in self.permitted_routes()
                    )
                )
            ):
                surface.frame["authorized_page_readings"] = self.handles.encode(locations)
                self.open_tools({"evidence.page"})
                if any("read_text" in x for x in locations["locations"]):
                    self.open_tools({"research.files"} & self.permitted_routes())
            self.offer_opening_inputs(surface.frame)

        def refresh_research():
            current = self.tools.read_current(self.ctx)
            self.ctx.research = backend_research(current)

        interjected = False
        while True:
            if self.before_reading_step:
                interjected |= await self.before_reading_step(conversation)
            if interjected:
                discovery.reset()
                if conversation.hosted:
                    surface.resume_after_interjection()
            interjected = False
            refresh_research()
            background_notices = set()
            if review_runtime is not None:
                if review_baseline is None:
                    review_baseline = reviewers.snapshot(
                        review_runtime, self.ctx, self.ctx.research, include_evidence=False
                    )["nodes"]
                reviews = reviewers.status(reviewers.reviews(review_runtime, self.ctx))
                if any("read" in item for item in reviews) and (
                    "research.worker.read" in self.requirements.discoverable_tools
                ):
                    self.open_tools(["research.worker.read"])
                surface.frame["independent_reviews"] = self.handles.encode(
                    [
                        {
                            key: item[key]
                            for key in (
                                "id",
                                "status",
                                "disposition",
                                "current_basis",
                                "read",
                                "reason",
                            )
                            if key in item
                        }
                        for item in reviews
                    ]
                )
            if (
                self.ctx.worker_scope is not None
                and self.ctx.worker_scope.get("purpose") != "readability"
            ):
                from grammosaic.research.reading import current_requirements

                surface.frame["expert_guidance"] = self.handles.encode(
                    current_requirements(self.ctx.research.get("requirements", []))
                )
                from grammosaic.research.user_messages import research_user_inputs_since

                with self.tools.service.database.session() as session:
                    inputs = research_user_inputs_since(
                        session,
                        self.ctx.research_id,
                        self.ctx.worker_scope["user_input_cursor"],
                    )
                surface.frame["pending_expert_inputs"] = self.handles.encode(
                    {
                        "meaning": (
                            "Actual user input received after this child task started. "
                            "Assess relevance to your question; this is not adopted or executed "
                            "guidance and grants no additional write or computation authority. "
                            "Existing calculations and results retain their original inputs."
                        ),
                        "messages": inputs,
                    }
                )
            self.refresh_delegated_tools()
            current_delegation = self.current_delegation()
            if current_delegation and surface.frame.get("delegation") is None:
                # A mandate may be created during this turn. Keep its complete
                # current record on the same surface used by existing mandates.
                surface.frame["delegation"] = self.handles.encode(current_delegation)
            if current_delegation and "autoresearch" not in surface.frame:
                from grammosaic.assistant.tasks.autoresearch import frame as research_frame

                surface.frame["autoresearch"] = self.handles.encode(
                    research_frame(current_delegation)
                )
            focused = surface.frame.get("_user_followup") and ordinary_turn(surface.frame)
            if not focused and "research_state" in surface.frame:
                inputs = {key: self.ctx.research[key] for key in state_fields if key in self.ctx.research}
                # Include the research version for related scientific definitions.
                # Check actual projected inputs as background deliveries may change
                # independently of that version.
                basis = self.ctx.research.get("version"), inputs
                if not conversation.hosted or previous_state is None or previous_state[0] != basis:
                    previous_state = basis, model_research_state(
                        self.tools.service, self.ctx.owner, self.ctx.research_id, inputs,
                        include_report=False,  # refreshed in the owned memory snapshot
                    )
                current_state = previous_state[1]
                surface.frame = {
                    **surface.frame,
                    "research_state": self.handles.encode(
                        {key: current_state.get(key) for key in state_fields}
                    ),
                    "unknown_operations": sorted(self.ctx.unknown_operations),
                }
            if surface.frame.get("delegation") is not None:
                delegation_id = surface.frame["delegation"]["id"]
                surface.frame["delegation"] = self.handles.encode(
                    next(
                        (
                            item
                            for item in self.ctx.research.get("delegations", [])
                            if item["id"] == delegation_id
                        ),
                        None,
                    )
                )
            if "autoresearch" in surface.frame:
                from grammosaic.assistant.tasks.autoresearch import frame as research_frame

                delegation = next(
                    item
                    for item in self.ctx.research["delegations"]
                    if item["id"] == surface.frame["autoresearch"]["delegation_id"]
                )
                surface.frame["autoresearch"] = self.handles.encode(research_frame(delegation))
            if (
                self.ctx.worker_scope is None
                and surface.frame.get("memory_reader") == "research.memory"
            ):
                from grammosaic.assistant.tasks.memory import current_memory
                from grammosaic.research.activity_organization import context_summary

                activity_context = context_summary(
                    self.tools.service, self.ctx.owner, self.ctx.research_id, self.ctx.task_id,
                    turn_records_only=True,
                )
                # Keep research addresses in their original form until the
                # selected records and the object directory have been resolved.
                subjects = dict(surface.frame)
                for key in ("current_request", "previous_subject"):
                    if key in subjects:
                        subjects[key] = self.handles.decode_inputs(subjects[key])
                scope = DiscussionScope.resolve(
                    subjects, self.ctx.research, references=self.ctx.references,
                    operations=self.ctx.trace[observed_through:],
                )
                observed_through = len(self.ctx.trace)
                memory = current_memory(
                    self.tools.service, self.ctx.owner, self.ctx.research_id, self.ctx.task_id,
                    self.ctx.references, activity_context=activity_context, scope=scope,
                )
                surface.scope = scope.encoded(self.handles)
                requirements = memory.pop("requirements")
                if focused:
                    subset = scoped_state(
                        {**self.ctx.research, "requirements": requirements},
                        scope.identities, scope.targets,
                        previous_subject=subjects.get("previous_subject"),
                    )
                    if materials := subset.get("materials"):
                        if previous_materials != materials:
                            meanings = adopted_context(
                                self.tools.service, self.ctx.research_id, materials
                            )
                            previous_materials = materials
                        subset["measurement_readings"] = meanings
                        bag = set(self.ctx.research.get("bag") or [])
                        subset["materials"] = [
                            {
                                **{k: m[k] for k in ("id", "name", "measurement", "scope")},
                                "in_bag": m["id"] in bag,
                            }
                            for m in materials
                        ]
                    surface.frame["research_state"] = self.handles.encode(subset)
                    surface.frame["unknown_operations"] = sorted(self.ctx.unknown_operations)
                elif "research_state" in surface.frame:
                    surface.frame["research_state"]["requirements"] = self.handles.encode(
                        applicable_requirements(requirements, scope.identities, scope.targets)
                    )
                surface.frame["research_activities"] = self.handles.encode(activity_context)
                inquiry = memory.pop("inquiry", {})
                if inquiry:
                    surface.frame["inquiry"] = self.handles.encode(
                        inquiry_readers(inquiry, materials=self.ctx.research.get("materials", ()))
                    )
                else:
                    surface.frame.pop("inquiry", None)
                surface.frame["research_memory"] = self.handles.encode(memory)
                actions = getattr(self.tools.service, "actions", None)
                if self.ctx.task_id is not None and actions is not None:
                    from grammosaic.assistant.tasks.context import (
                        cited_operations,
                        read_assistant_operations,
                    )

                    current_actions = initial_actions
                    initial_actions = None
                    if current_actions is None:
                        current_actions = read_assistant_operations(self.tools, self.ctx)
                    operations = cited_operations(self.ctx, current_actions)
                    surface.frame["operations"] = self.handles.encode(operations)
                    background, background_notices = snapshot_for_task(
                        self.tools.service,
                        self.ctx.owner,
                        self.ctx.research_id,
                        self.ctx.task_id,
                        self.ctx.task_generation,
                    )
                    # A completed status is not the output of a calculation
                    # transferred while replying to an expert question.
                    self.inherited_code = {
                        item["id"] for item in background
                        if item.get("awaiting_delivery") and item["id"] not in self.read_code
                    }
                    self.pending_code_at_decision = self.inherited_code | {
                        item["id"] for item in background
                        if item["kind"] == "code" and item["status"] in ACTIVE
                    }
                    surface.frame["current_work"] = self.handles.encode(
                        {
                            "pending_questions": self.published_questions(),
                            "background_status": background,
                        }
                    )
            self.observed()
            operations = surface.frame.get("operations") or {}
            direct = set(direct_readers(self.permitted_routes(), operations, surface.frame.get("current_work")))
            if offer_reader:
                from grammosaic.assistant.tools.capability_routes import SOURCE_LOOKUP

                self.open_tools(["knowledge.find"], groups=[SOURCE_LOOKUP])
            if subject := surface.frame.get("inquiry"):
                if self._can_link_findings() and (
                    subject.get("focus") or subject.get("questions") or subject.get("findings")
                ):
                    self._opened_controls.add("finish.direction")
                direct.update(direct_readers(
                    self.permitted_routes(), subject, subject.get("questions")
                ))
                # Complete an already open computation contract once, before
                # inspecting its declared sources. A reader alone opens no executor.
                if (
                    conversation.hosted
                    and "artifact" in (self._execution_profile or ())
                    and "upload" not in self._execution_profile
                    and has_upload_source(subject, self.ctx.research.get("files") or ())
                ):
                    self.offer_execution("upload")
            if prior := surface.frame.get("previous_subject"):
                direct.update(direct_readers(self.permitted_routes(), prior_readers(prior)))
            # Native search runs inside a CLI step and produces no workbench
            # function receipt to trigger direct_readers.
            if conversation.hosted:
                if surface.has_sources:
                    direct.add("evidence.sources")
                if any(item["tool"] == "literature.web" for item in self.ctx.results.values()):
                    direct.update(("evidence.sources", "web.fetch", "web.import_data"))
            if direct:
                self.open_tools(direct & self.permitted_routes())
            native_tools, schema, dispatch = self.native_surface(hosted=conversation.hosted)
            permitted, unavailable = self.permitted_routes(), self.tool_availability()
            controls = optional_routes(self)
            if capability_key != (permitted, unavailable, controls, self._defer_upload_execution):
                discovery.reset()
                surface.frame["tool_discovery"] = discovery_instructions(
                    permitted, controls, upload=self._defer_upload_execution,
                )
                surface.frame["capabilities"] = capability_navigation(
                    self.tools.tools, permitted, native_tools, unavailable=unavailable,
                    controls=controls,
                )
                capability_key = permitted, unavailable, controls, self._defer_upload_execution
            surface.frame.pop("tools", None)
            adopted_sources = {
                self.handles.decode(source["reference"])
                for record in (surface.frame.get("research_memory") or {}).get("entries", [])
                if record.get("status") != "superseded"
                for source in record.get("source_readings", [])
                if source.get("reference")
            }
            directory = self.handles.encode(self.evidence_index(
                adopted_sources=adopted_sources, projection_cache=receipt_projections,
                source_cache=source_projections,
            ))
            if not conversation.hosted:
                directory = segment_evidence_index(directory, supplied_content)
            messages = surface.messages(
                research_instructions(worker=self.ctx.worker_scope is not None),
                self.active_skills, directory,
            )
            try:
                response, metrics = await conversation.respond(messages, native_tools, schema)
            except ModelResponseError as exc:
                # Losing the conversational transport does not withdraw a
                # computation the researcher already authorized. Only promise
                # work this decision actually saw pending, never rerun it.
                if (exc.code not in {
                        "provider_error", "provider_connection", "provider_timeout",
                        "conversation_not_found", "provider_stalled_output",
                    }
                        or not self.pending_code_at_decision or not self.save_reply
                        or conversation.replaying or self.ctx.worker_scope
                        or self.requirements.background_delivery):
                    raise
                self.tools.check(self.ctx)
                if not any(item["kind"] == "code" and item["id"] in self.pending_code_at_decision
                           for item in self.pending_background()):
                    raise
                try:
                    receipt = self.finish_turn(
                        Report(text=(
                            "助手持续返回空白，已停止这次回复。"
                            if exc.code == "provider_stalled_output" else "助手连接中断，"
                        ) + "已提交的计算仍由工作台跟进。结果就绪后会接着处理。"),
                        "wait_background", wait_groups="all",
                    )
                    self.save_reply(self.with_discovery(receipt), False)
                    return None
                except QuestionWaiting:
                    interjected = True
                    continue
            except QuestionWaiting:
                # The researcher wrote while we were preparing the request
                # or waiting for the study's model slot. Nothing was sent.
                if conversation.hosted:
                    surface.discard_unsent()
                if getattr(conversation, "native", None):
                    await conversation.native.interrupt()
                interjected = True
                continue
            self.tools.check(self.ctx)
            if metrics.get("codex_interrupted"):
                interjected = True
                continue
            if not conversation.replaying and current_delegation and background_notices:
                acknowledge(
                    self.tools.service,
                    self.ctx.owner,
                    self.ctx.research_id,
                    self.ctx.task_id,
                    self.ctx.task_generation,
                    current_delegation["id"],
                    background_notices,
                )
            raw = json.dumps(response, ensure_ascii=False)
            from grammosaic.assistant.tasks.web_sources import web_artifacts

            for web_result in web_artifacts(
                response,
                research_id=self.ctx.research_id,
            ):
                self.ctx.results[web_result["result_ref"]] = web_result
                self.handles.register(web_result)
            # Saved read recipes use registry names; the provider spells the same
            # binding with double underscores. Keep the raw response in the audit.
            # Replay recognized calls in provider syntax and validate them normally.
            output = []
            for item in response.get("output", []):
                name = item.get("name")
                if item.get("type") == "function_call" and isinstance(name, str) and "." in name and "__" not in name:
                    wire_name = name.replace(".", "__")
                    if wire_name in dispatch or self.discoverable_native_tool(wire_name) == name:
                        item = {**item, "name": wire_name}
                output.append(item)
            batch_start = len(surface.exchanges)
            batch_reads = {}
            links_to_earlier_batch = False
            surface.extend(output)
            calls = [item for item in output if item.get("type") == "function_call"]
            attempts = {}
            for call in calls:
                try:
                    arguments = json.loads(call.get("arguments", ""))
                except (ValueError, TypeError):
                    arguments = call.get("arguments")
                attempts[call.get("call_id")] = {"name": call.get("name"), "arguments": arguments}

            try:
                from grammosaic.research.web_citations import final_message_text

                text = final_message_text(output)
                if calls:
                    call_ids = [call.get("call_id") for call in calls]
                    if any(not isinstance(value, str) or not value for value in call_ids) or len(
                        set(call_ids)
                    ) != len(call_ids):
                        raise ValueError("Function calls require distinct nonempty call_id values")
                    decisions = []
                    for call in calls:
                        try:
                            arguments = json.loads(call["arguments"])
                            if call.get("name") in _WORKSPACE_FUNCTIONS and not isinstance(arguments, dict):
                                raise ValueError("Function arguments must be one JSON object.")
                            template = dispatch.get(call.get("name"))
                            if metrics.get("callback_id") and call.get("name") == "finish":
                                raise ValueError(
                                    "Send finish in the terminal reply to complete the task."
                                )
                            if template is None:
                                reader = self.discoverable_native_tool(call.get("name"))
                                if (
                                    reader is None
                                    or not isinstance(arguments, dict)
                                    or tool_effect(self.tools.tools[reader], arguments) != "read"
                                ):
                                    raise ValueError("Unknown native tool: " + str(call.get("name")))
                                template = {"kind": "tool", "name": reader}
                            data = (
                                {**template, "arguments": arguments}
                                if template["kind"] == "tool"
                                else {**arguments, **template}
                            )
                            decision = Decision.model_validate(
                                self.handles.decode_inputs({"step": data})
                            )
                            if (
                                len(calls) == 1
                                and isinstance(decision.step, FinishStep)
                                and self.ctx.worker_scope is None
                                and decision.step.disposition in {"answer", "deliver"}
                                and text.strip()
                            ):
                                # The structured delivery owns the reply. A provider can
                                # also emit a preamble alongside the terminal call.
                                if (
                                    decision.step.text is None
                                    or text != decision.step.text
                                    and decision.step.text.strip()
                                    == final_message_text(output, annotated=False).strip()
                                ):
                                    decision.step.text = text
                        except (ValidationError, ValueError, KeyError, TypeError) as exc:
                            decision = ValueError(str(exc)) if isinstance(exc, TypeError) else exc
                        decisions.append((decision, call["call_id"]))
                else:
                    attempts[None] = {"name": "answer", "arguments": {"text": text}}
                    if not text.strip() and any(
                        item.get("type") == "web_search_call" for item in output
                    ):
                        decision = ValueError(
                            "Native web response has no visible answer or local function call. "
                            "Use the returned web evidence to answer or invoke an available tool."
                        )
                    elif not text and all(
                        item.get("type") == "reasoning"
                        or (
                            item.get("type") == "message"
                            and all(
                                part.get("type") == "output_text"
                                and not part.get("text", "").strip()
                                for part in item.get("content", [])
                            )
                        )
                        for item in output
                    ):
                        raise ModelResponseError(
                            "Completed response contains no public answer or function call",
                            code="provider_empty_response",
                            metrics=metrics,
                        )
                    else:
                        decision = Decision(step=AnswerStep(kind="answer", text=text))
                    decisions = [(decision, None)]
            except (ValidationError, ValueError, KeyError, TypeError) as exc:
                raise ModelResponseError(
                    "Native response contract violated",
                    code="provider_schema_violation",
                    metrics=metrics,
                    invalid_output=raw,
                ) from exc
            stage_boundary = False
            code_work = False
            stop_at = len(decisions)
            if len(decisions) != 1 or not isinstance(
                getattr(decisions[0][0], "step", None), ToolsStep
            ):
                discovery.reset()
            blocking_call = None
            issued = {}
            intent = response.get("work_intent")
            for position, (decision, call_id) in enumerate(decisions):
                if not issued and self.before_reading_step and await self.before_reading_step(conversation):
                    interjected = True
                    # The follow-up may have changed the appropriate next decision.
                    # Keep prior operations and close only the unexecuted calls.
                    for _, pending_id in decisions[position:]:
                        surface.append_output(pending_id, {
                            "status": "not_executed",
                            "reason": "A researcher follow-up was answered before this decision.",
                        })
                    break
                if position >= stop_at:
                    surface.append_output(call_id, {
                        "status": "not_executed", "blocked_by_call_id": blocking_call,
                        "reason": "An earlier function call failed; reconsider its diagnostic.",
                    })
                    continue
                try:
                    if isinstance(decision, Exception):
                        raise decision
                    step = decision.step
                    if not isinstance(step, (AnswerStep, FinishStep)):
                        opening = conversation.opening
                        conversation.opening = False
                        if (show_intent and not conversation.replaying and isinstance(intent, str)
                                and intent.strip() and intent.strip() != last_intent):
                            last_intent = intent.strip()
                            self.emit("work_intent", {"text": last_intent, **(
                                {} if opening else {"scope": "step"}
                            )})
                        intent = None
                    # These readers resolve their own source from explicit arguments.
                    if not issued and (
                        not isinstance(step, CallStep) or step.name not in SELF_RESOLVING_READS
                    ):
                        refresh_research()
                    if isinstance(step, CallStep) and attempts[call_id]["name"] not in dispatch:
                        # The model used the exact registered reader before opening its schema.
                        # Resolve it inside the batch, subject to the normal permissions and binding.
                        self.open_tools([step.name])
                    if not issued and isinstance(step, CallStep):
                        issued = await independent_calls(
                            self, decisions, position, stop_at, refresh_research
                        )
                    if issued:
                        args, outcome = issued.pop(call_id)
                        result = self.call_receipt(step, args, outcome)
                    elif isinstance(step, CallStep) and step.name in {
                        "web.fetch", "web.import_data",
                    }:
                        result = await asyncio.to_thread(self.apply, decision)
                    elif isinstance(step, SearchStep):
                        if self.requirements.background_delivery:
                            raise ToolFailure(
                                "invalid_authorization",
                                "Background delivery cannot start a new discovery",
                            )
                        result = recall_candidates(
                            self.tools,
                            self.ctx,
                            step.question,
                            step.queries,
                            self.emit,
                            for_delivery=step.purpose == "candidate_list",
                        )
                    elif isinstance(step, ScreeningStep):
                        if self.requirements.background_delivery:
                            raise ToolFailure(
                                "invalid_authorization",
                                "Background delivery cannot publish new candidates",
                            )
                        result = publish_screening(
                            self.tools, self.ctx, step.model_dump(exclude={"kind"}), self.emit
                        )
                    else:
                        result = self.apply(decision)
                        if not conversation.hosted and isinstance(step, ToolsStep) and step.keep_readings is not None:
                            requested = self.handles.encode(step.keep_readings)
                            unavailable = surface.select_readings(requested)
                            result["kept_readings"] = [r for r in requested if r not in unavailable]
                            if unavailable:
                                result["not_in_segment"] = unavailable
                        if (
                            isinstance(step, ToolsStep) and len(decisions) == 1
                            and not conversation.replaying
                        ):
                            discovery.observe(
                                step.names, result, version=self.ctx.research.get("version"),
                                work=surface.frame.get("current_work"),
                            )
                except QuestionWaiting:
                    # The ordinary check and admission can straddle a queued
                    # question. Never start the rest of the old batch.
                    interjected = True
                    for _, pending_id in decisions[position:]:
                        surface.append_output(pending_id, {
                            "status": "not_executed", "reason": "Researcher follow-up pending.",
                        })
                    break
                except (ValidationError, ValueError, KeyError, ToolFailure) as exc:
                    if isinstance(exc, ToolFailure) and exc.code in {
                        "cancelled",
                        "stale_version",
                        "action_outcome_unknown",
                        "internal_error",
                    }:
                        raise
                    result = {
                        "status": "unknown_tool"
                        if str(exc).startswith("Unknown native tool:")
                        else "invalid_parameters",
                        "diagnostic": "; ".join(
                            f"{'.'.join(map(str, issue['loc']))}: {issue['msg']}"
                            for issue in exc.errors(include_url=False, include_input=False)
                        ) if isinstance(exc, ValidationError) else str(exc),
                        "instruction": (
                            "Correct the invocation using actual evidence, or explain the missing "
                            "information. Do not repeat or invent an operation."
                        ),
                    }
                    attempted_name = attempts[call_id]["name"]
                    if attempted_name in _WORKSPACE_FUNCTIONS and isinstance(exc, json.JSONDecodeError):
                        result["diagnostic"] = (
                            f"Invalid JSON arguments for {attempted_name}: {exc.msg} "
                            f"at line {exc.lineno}, column {exc.colno}. The tool did not run."
                        )
                        result["instruction"] = (
                            "Resubmit only this function with one JSON object. Use double-quoted field "
                            "names and strings, escape quotes, backslashes and newlines inside source "
                            "strings, and omit trailing commas and Markdown fences."
                        )
                    if result["status"] == "unknown_tool":
                        available = self.discoverable_native_tool(attempts[call_id]["name"])
                        if available:
                            result["diagnostic"] += (
                                ". First expose the contract with tools("
                                + json.dumps({"names": [available]}) + ")."
                            )
                    if isinstance(exc, ToolFailure):
                        result = {
                            "status": "error",
                            "error": {"code": exc.code, "message": exc.message},
                            "instruction": (
                                "Check the current object or run and use the diagnostic to "
                                "correct the request, wait for pending work, or explain the gap."
                                if exc.code == "conflict"
                                else "Use available evidence or report this source failure."
                            ),
                        }
                if result.get("status") in {
                    "error",
                    "invalid_parameters",
                    "unknown_tool",
                }:
                    code_work |= attempts[call_id]["name"] in _WORKSPACE_FUNCTIONS
                    from grammosaic.assistant.workflows.repair import failure_signature

                    signature = failure_signature(
                        attempts[call_id],
                        result,
                        self.ctx,
                        tools=self.requirements.allowed_tools,
                        skills=self.loaded_parts,
                        observation_fingerprints=failure_observations,
                    )
                    if signature in failures:
                        if failed_workspace_run and attempts[call_id]["name"] in _WORKSPACE_FUNCTIONS:
                            raise _code_repair_failure(failed_workspace_run)
                        raise RuntimeError(
                            "no_progress: unchanged invocation repeated the same failure "
                            "without new evidence"
                        )
                    failures.add(signature)
                    boundary = self.independent_read_end(
                        decisions, position, result["status"], (result.get("error") or {}).get("code"),
                        attempts[call_id]["name"],
                    )
                    # Completed siblings need their real receipts, even if one source failed.
                    boundary = max(boundary, position + 1 + len(issued))
                    if boundary < stop_at:
                        stop_at, blocking_call = boundary, call_id
                    if stop_at < len(decisions) and blocking_call == call_id:
                        result["batch"] = {
                            "failed_call": {"call_id": call_id, "name": attempts[call_id]["name"]},
                            "completed_before": [
                                {"call_id": cid, "name": attempts[cid]["name"]}
                                for _, cid in decisions[:position]
                            ],
                            "not_executed_after": [
                                {"call_id": cid, "name": attempts[cid]["name"]}
                                for _, cid in decisions[stop_at:]
                            ],
                        }
                    feedback = {
                        "status": result["status"], "submitted_function": attempts[call_id]["name"]
                    }
                    if code := (result.get("error") or {}).get("code"):
                        feedback["code"] = code
                    self.record_decision(metrics, call_id, feedback=feedback)
                    surface.append_output(call_id, self.handles.encode(result),
                                          submitted=attempts[call_id]["arguments"])
                    continue
                self.record_decision(
                    metrics, call_id,
                    decision={"step": step.model_dump(include={"kind", "name", "disposition"})},
                )
                self.observed()
                if isinstance(step, CallStep):
                    code_work |= step.name in {"code.execute", "code.edit"} or (
                        step.name == "code.workspace" and step.arguments.get("action") in {"create", "fork"}
                    )
                if isinstance(step, CallStep) and step.name == "code.artifact":
                    value = (result.get("data") or {}).get("value")
                    if isinstance(value, dict) and value.get("run_id"):
                        self.read_code.add(value["run_id"])
                if isinstance(step, CallStep) and step.name in {"code.execute", "code.read"}:
                    run = (result.get("data") or {}).get("value") or {}
                    if not isinstance(run, dict):
                        run = {}
                    if run.get("id") and run.get("status") in {"succeeded", "failed", "timed_out"}:
                        self.read_code.add(run["id"])
                    if (
                        run.get("run_id") and run.get("text_field") in {"stdout", "stderr"}
                        and run.get("run_status") in {"succeeded", "failed", "timed_out"}
                    ):
                        self.read_code.add(run["run_id"])
                    if step.name == "code.execute" and run.get("background") and run["status"] in ACTIVE:
                        self.started_code.add(run["id"])
                        self.pending_code_at_decision.add(run["id"])
                    if run.get("failure"):
                        failed_workspace_run = run
                        if step.name == "code.execute":
                            execution = (step.arguments, run["workspace_snapshot"], run["failure"]["message"])
                            if execution == last_failed_execution:
                                raise _code_repair_failure(run)
                            last_failed_execution = execution
                    elif failed_workspace_run and step.name == "code.execute" and (
                        (run.get("workspace_snapshot") or {}).get("entry")
                        == failed_workspace_run["failure"]["entry"]
                        and run.get("status") in {*ACTIVE, "succeeded"}
                    ):
                        failed_workspace_run = None
                        last_failed_execution = None
                if isinstance(step, CallStep) and step.name == "workspace.report.generate":
                    document = (result.get("data") or {}).get("value") or {}
                    if document.get("publication") == "draft" and (
                        not document.get("authored_for_delegation_id")
                        and not document.get("awaiting_researcher")
                    ):
                        self.draft_delivery = document["report_id"]
                if review_runtime is not None and isinstance(step, CallStep):
                    value = (result.get("data") or {}).get("value") or {}
                    if (
                        step.name == "workspace.report.generate"
                        and value.get("publication") == "draft"
                        and not value.get("awaiting_researcher")
                        and (
                            value.get("request_id") is not None
                            or value.get("authored_for_delegation_id")
                        )
                    ):
                        report_id = value["report_id"]
                        worker_ids = reviewers.request_report(review_runtime, self.ctx, report_id)
                        return self.with_discovery(reviewers.wait_for_report(report_id, worker_ids))
                    if step.name == "research.review.request" and (
                        report_id := step.arguments.get("report_id")
                    ):
                        from grammosaic.research.task_admission import ACTIVE_TASK_STATES

                        pending_ids = reviewers.report_review_ids(
                            [
                                item for item in value.get("reviews", [])
                                if (
                                    item["status"] in ACTIVE_TASK_STATES
                                    or item.get("started_report_review")
                                )
                            ],
                            report_id,
                        )
                        if pending_ids:
                            return self.with_discovery(
                                reviewers.wait_for_report(report_id, pending_ids)
                            )
                if (
                    review_runtime is not None
                    and result.get("disposition") in {"answer", "continue", "deliver"}
                    and result.get("status") != "needs_clarification"
                    and step.kind in {"answer", "finish"}
                ):
                    checkpoint = reviewers.snapshot(
                        review_runtime, self.ctx, include_evidence=False
                    )
                    reviewers.refresh(
                        review_runtime, self.ctx, saved=checkpoint, stage_baseline=review_baseline
                    )
                    review_baseline = checkpoint["nodes"]
                if step.kind == "answer" or (
                    step.kind == "finish" and result.get("disposition") != "continue"
                ):
                    reply = self.with_discovery(result)
                    direction = (
                        isinstance(step, FinishStep) and step.direction is not None
                        and result.get("disposition") in {"answer", "deliver"}
                    )
                    if direction:
                        seen = surface.direction_seen
                        self.ctx.reply_direction = (step.direction, seen)
                    if self.save_reply and not conversation.replaying:
                        try:
                            receipt = self.save_reply(reply, direction)
                            if not isinstance(receipt, DirectionReceipt):
                                return None  # Committed or superseded. Never submit it twice.
                            from grammosaic.assistant.workflows.direction_repair import repair_links

                            corrected = await repair_links(
                                self, conversation, call_id, directory, step.direction, receipt
                            )
                            self.ctx.reply_direction = (corrected, seen)
                            self.save_reply(reply, False)
                            return None
                        except QuestionWaiting:
                            self.ctx.reply_direction = None
                            interjected = True
                            break
                    return reply
                if step.kind == "finish" and result.get("disposition") == "continue":
                    stage_boundary = True

                # The same immutable receipt may be reached again after other work.
                # Link only to a body actually delivered in this reading segment.
                ref = result.get("result_ref")
                if (
                    ref
                    and result.get("status") in {"ok", "no_matches"}
                    and step.kind == "tool"
                    and tool_effect(self.tools.tools[step.name], step.arguments) == "read"
                ):
                    if not conversation.hosted and ref in supplied_reads and surface.readings.body_visible(supplied_reads[ref]):
                        surface.readings.touch(supplied_reads[ref])
                        links_to_earlier_batch |= ref not in batch_reads
                        surface.append_output(
                            call_id,
                            self.handles.encode(
                                {
                                    "status": result["status"],
                                    "tool": step.name,
                                    "result_ref": ref,
                                    "earlier_call_id": supplied_reads[ref],
                                    **({"original_read": {
                                        "tool": "evidence.result",
                                        "arguments": {"result_ref": reading_target(self.ctx.results[ref])},
                                    }} if result["status"] == "ok" else {}),
                                    "reading_note": "The earlier call supplied this reading.",
                                }
                            ),
                        )
                        continue
                    supplied_reads[ref] = batch_reads[ref] = call_id
                if (
                    ref
                    and not (self.ctx.worker_scope and self.ctx.worker_scope.get("review"))
                ):
                    result = {
                        **result,
                        "locations": self.handles.catalogue(self.ctx.results[result["result_ref"]]),
                    }
                feedback = self.handles.encode_receipt(result)
                if self.ctx.worker_scope is None and not conversation.hosted:
                    feedback = segment_feedback(
                        feedback,
                        context=surface._last_frame,
                        supplied={ref: body for ref, body in supplied_content.items()
                                  if not surface.readings.condensed(body["call_id"])},
                    )
                    # Retained feedback must not refer to a context or reading
                    # removed by the same batch's stage handoff.
                    links_to_earlier_batch |= bool(
                        feedback.get("supplied_context_fields")
                        or feedback.get("supplied_context_entries")
                    )
                    if (
                        feedback.get("status") == "ok"
                        and feedback.get("tool") == "exploration.read"
                    ):
                        retained_reads = {self.handles.encode(ref) for ref in batch_reads}
                        links_to_earlier_batch |= any(
                            column["meaning_from"]["result_ref"] not in retained_reads
                            for column in feedback["data"]["value"].get("variables", [])
                            if "meaning_from" in column
                        )
                # Successful host controls (including variable search) return
                # their navigation directly, without a ToolResult status field.
                if feedback.get("status", "ok") == "ok":
                    permitted = self.permitted_routes()
                    if isinstance(step, CallStep) and (
                        object_kind := {
                            "code.artifact": "code",
                            "measurement.read": "material",
                            "exploration.read": "exploration",
                            "literature.read": "literature",
                        }.get(step.name)
                    ):
                        self._stage_objects.add(object_kind)
                    if isinstance(step, CallStep) and step.name in {"code.execute", "code.read"} and feedback.get("chart_source"):
                        self._stage_objects.add("csv")
                        if "chart.save" not in permitted:
                            feedback.pop("chart_source")
                        elif conversation.hosted:
                            feedback["chart_source"]["open"] = "tools(names=['chart.save'])"
                        else:
                            self.open_tools(["chart.save"], stage_only=True)
                    if (isinstance(step, CallStep) and step.name == "variables.read"
                            and step.arguments.get("for_table")
                            and "code.execute" in permitted):
                        if conversation.hosted:
                            self.offer_execution("source_table")
                        else:
                            self.open_tools(["code.execute"], stage_only=True)
                    if (conversation.hosted and isinstance(step, CallStep)
                            and (step.name == "code.edit" or (
                                step.name == "code.workspace"
                                and step.arguments.get("action") in {"read", "create", "fork"}
                            ))):
                        self.offer_execution("script")
                    if conversation.hosted and isinstance(step, CallStep):
                        self.offer_execution(*receipt_inputs(
                            feedback, defer_upload=self._defer_upload_execution,
                        ))
                        self.offer_source_note(feedback)
                    reader_groups = []
                    readers = direct_readers(permitted, feedback, selected=reader_groups)
                    if "exploration.sample" in readers:
                        self._stage_objects.add("common_sample")
                    if readers:
                        self.open_tools(readers, groups=reader_groups)
                surface.append_output(
                    call_id, feedback,
                    submitted=attempts[call_id]["arguments"] if step.kind == "tool" else None,
                    is_read=(
                        step.kind == "tool"
                        and tool_effect(self.tools.tools[step.name], step.arguments) == "read"
                    ),
                    navigation=isinstance(step, ToolsStep),
                )
                if (
                    not conversation.hosted and self.ctx.worker_scope is None
                    and feedback.get("status") == "ok"
                    and feedback.get("tool") in {"measurement.read", "exploration.read"}
                ):
                    supplied_content[feedback["result_ref"]] = {
                        "call_id": call_id,
                        "result": feedback,
                    }
                if (
                    step.kind == "tool"
                    and step.name
                    in {
                        "research.record.save",
                        "workspace.report.generate",
                        "workspace.report.progress",
                    }
                    and result.get("status") == "ok"
                ):
                    value = result["data"]["value"]
                    identity = value.get("id") or value.get("report_id")
                    key = (step.name, identity)
                    if identity is not None and key not in handed_off:
                        receipt = {
                            "tool": step.name,
                            "result_ref": result["result_ref"],
                            "saved": saved_work_identity(value),
                        }
                        if step.name == "research.record.save":
                            receipt["read"] = result["record_read"]
                            receipt["activity_source"] = result["activity_source"]
                            if "activity_relation_basis" in result:
                                receipt["activity_relation_basis"] = result[
                                    "activity_relation_basis"
                                ]
                        else:
                            receipt["read"] = {
                                "tool": "workspace.report.read",
                                "arguments": {"report_id": identity, "reading": "body"},
                            }
                        pending_saved[key] = receipt
                if (
                    step.kind == "tool"
                    and step.name == "research.record.save"
                    and any(
                        not isinstance(later, Exception) and isinstance(later.step, FinishStep)
                        for later, _ in decisions[position + 1 :]
                    )
                ):
                    # A prewritten delivery can follow routine persistence. New
                    # scientific consequences need an actual reading first; a
                    # normal supersedes receipt alone is not such a consequence.
                    saved_feedback = result["data"].get("feedback") or {}
                    requires_reading = (
                        saved_feedback.get("review_reasons")
                        or saved_feedback.get("unresolved_challenges")
                        or (
                            saved_feedback.get("effective") is False
                            and step.arguments.get("action", "create") != "retire"
                        )
                        or any(
                            item.get("status") != "active"
                            for item in saved_feedback.get("dependencies", [])
                        )
                        or any(
                            item.get("status") != "superseded" and item.get("review_reasons")
                            for item in saved_feedback.get("affected_records", [])
                        )
                    )
                    if requires_reading:
                        for _, skipped_id in decisions[position + 1 :]:
                            surface.append_output(
                                skipped_id,
                                {
                                    "status": "not_executed",
                                    "reason": "The judgment was saved, but its receipt identifies "
                                    "scientific issues to assess before the prepared delivery. "
                                    "Read the preceding feedback and continue from the saved "
                                    "record; do not repeat the successful save.",
                                },
                            )
                        break
            else:
                if self.ctx.worker_scope is None and decisions:
                    def is_read(decision):
                        if not isinstance(decision, Decision):
                            return False
                        step = decision.step
                        return isinstance(step, (ToolsStep, SkillStep)) or (
                            isinstance(step, CallStep)
                            and step.name in self.tools.tools
                            and tool_effect(self.tools.tools[step.name], step.arguments) == "read"
                        )

                    reads = [is_read(decision) for decision, _ in decisions]
                    surface.close_read_batch(
                        batch_start,
                        code_work=code_work,
                        read_only=all(reads),
                        code_compatible=all(
                            read or attempts[call_id]["name"] in _WORKSPACE_FUNCTIONS
                            for read, (_, call_id) in zip(reads, decisions, strict=True)
                        ),
                    )
                # Saving a judgment or report updates shared state within this stage.
                # Only a successful stage delivery triggers a research handoff.
                if (
                    stage_boundary
                    and self.ctx.worker_scope is None
                    and self.ctx.task_id is not None
                    and self.ctx.task_generation is not None
                    and surface.frame.get("memory_reader") == "research.memory"
                    and not links_to_earlier_batch
                    and not self.ctx.unknown_operations
                    and not any(
                        "pending" in batch and "published" not in batch
                        for batch in getattr(self.ctx, "_discovery_batches", {}).values()
                    )
                ):
                    self.tools.check(self.ctx)
                    surface.handoff(
                        batch_start,
                        self.handles.encode(list(pending_saved.values())),
                        self.ctx.task_id,
                        self.ctx.task_generation,
                    )
                    handed_off.update(pending_saved)
                    pending_saved.clear()
                    supplied_reads = batch_reads
                    retained = {self.handles.encode(ref) for ref in batch_reads}
                    supplied_content = {
                        ref: content for ref, content in supplied_content.items() if ref in retained
                    }
                if stage_boundary:
                    self.close_stage_contracts()
                    self.brief_delivery = (
                        ordinary_turn(surface.frame) and not self.current_delegation()
                        and not self.requirements.structured_delivery and self.ctx.worker_scope is None
                    )
