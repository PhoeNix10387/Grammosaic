"""One research decision loop with domain delivery checks and host-bound tools."""

import json
from typing import Annotated, Literal

from pydantic import Field, ValidationError
from research_data.source_catalog import MEASUREMENT_SOURCES

from grammosaic import assistant
from grammosaic.app.evidence.references import reading_target
from grammosaic.app.research.contracts import Model
from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tasks.interjections import InterruptionDisposition
from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.dispatcher import SELF_RESOLVING_READS, ToolFailure
from grammosaic.assistant.tools.native_bindings import NativeBindings, direct_readers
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
from grammosaic.research.activity_organization import ActivityUpdate
from grammosaic.research.discussion import DirectionReceipt, DiscussionUpdate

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
    part: str = Field(default="entry", description="Section within the named guide; entry lists the sections.")


class FinishStep(Model):
    kind: Literal["finish"]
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
    text: DeliveryText = Field(default=None, description="Chat reply, shown verbatim. Answer a question here. When handing over a published report, give its main answer and point to the report for the supporting detail.")
    report: Report | None = None
    sample_coverage: CoverageChoice | None = Field(default=None, description="For a request to show joint language–society coverage, publish the selected exploration reads as one workbench comparison. The host draws the figure. Use null for unrelated work.")
    explained_pending_fit: bool = False
    direction: DiscussionUpdate | None = Field(
        default=None, description=(
            "When a durable question takes shape, open it. Branch for a separately answerable "
            "direction actually pursued. Clarify the same question when the researcher corrects "
            "its meaning, including during a pause. Focus to switch or link actual analyses "
            "and judgments. Null for ordinary replies and mere suggestions."
        ),
    )
    activity_update: ActivityUpdate | None = Field(
        default=None,
        description="Record a changed question, comparison or interpretation on its activity and link its basis. "
        "Uses workspace.activity.update fields and saves with delivery. Null keeps the current organization.",
    )
    next_steps: list[NextStepDraft] = Field(
        default_factory=list,
        description=(
            "Offer editable paths when useful. Name the actual subject and comparison so a reader seeing "
            "the option alone knows where it leads. Include alternatives for genuinely different decisions. "
            "If only the researcher can supply missing material or a judgment, ask in the reply. "
            "Use [] if no useful follow-up applies, work continues under its existing mandate, "
            "or this turn is yielding for background work or "
            "researcher input. These suggestions do not execute or authorize work."
        ),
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


class StartStep(Model):
    kind: Literal["start"]
    target: str | None = Field(
        default=None, description=(
            "Input job ID attached to this request, or workspace plan ID named by it; "
            "null for a sole attached target or when the researcher refers to an unidentified plan"
        )
    )
    excerpt: str = Field(
        min_length=1,
        description=(
            "Exact current user clause requesting execution now, preserving "
            "negation/conditions; never select this step for questions, hypotheses, "
            "negations or host continuations"
        ),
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
        | StartStep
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
        self.records = []
        self.loaded_parts = set()
        self._stage_tools = set()
        self._pending_actions = set()
        self.reference_kinds = {ref["kind"] for ref in invocation.references if ref.get("kind")}
        self._stage_objects = set()
        self.discussion_objects = set()
        self._opened_controls = set()
        self._activity_delivery = False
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
        self.save_direction = None
        self.start_request = None
        self.pending_code_at_decision = set()
        self.emit = lambda kind, data: True
        self.on_skill_load = None
        self.delivery = None
        self.active_skills = []
        self._native_order = []
        self.comparison_memory_scope = None
        self.brief_delivery = False
        from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles

        self.handles = EvidenceHandles()
        if thread_addresses:
            self.handles.restore_addresses(thread_addresses)
        for value in invocation.results.values():
            self.handles.register(value)

    def current_delegation(self):
        if getattr(self.ctx, "worker_scope", None) is not None:
            return None
        return next(
            (
                item
                for item in self.ctx.research.get("delegations", [])
                if item.get("task_id") == self.ctx.task_id
                and item.get("deliverable") == "research"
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
            self.brief_delivery = False
            self.requirements.discoverable_tools = sorted(
                set(self.requirements.discoverable_tools) | (RESEARCH_ONLY & set(self.tools.tools))
            )

    def optional_controls(self):
        if self.requirements.background_delivery:
            return set()
        focused = bool(self.reference_kinds) and self.requirements.allowed_tools is not None
        visible = set(self._opened_controls)
        if not focused or "variables.keyword" in self.requirements.allowed_tools:
            visible.add("search_variables")
        if self.start_request is None or self.ctx.unknown_operations:
            visible.discard("start")
        elif not focused or self.reference_kinds & {"input", "plan"}:
            visible.add("start")
        return visible

    def _can_set_direction(self):
        allowed = self.requirements.allowed_tools
        return self.ctx.worker_scope is None and not self.requirements.background_delivery and (
            allowed is None or "workspace.inquiry.save" in allowed
            or "workspace.inquiry.save" in self.requirements.discoverable_tools
        )

    def native_surface(self, *, hosted=False):
        """Registered tool contracts become native functions without a decision union."""
        from grammosaic.assistant.tools.native_schema import control_parameters, function_parameters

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
                    "strict": True,
                    "parameters": function_parameters(parameters),
                }
            )

        for name, tool in self.tools.tools.items():
            if self.ctx.unknown_operations and tool.effect == "research_action":
                continue
            if (
                self.requirements.allowed_tools is not None
                and name not in self.requirements.allowed_tools
            ):
                continue
            parameters = self.tool_schema(name)
            add(
                name.replace(".", "__"),
                parameters,
                {"kind": "tool", "name": name},
                tool.description,
            )
        permitted = set(self.requirements.discoverable_tools) | set(
            self.requirements.allowed_tools or []
        )
        if self.requirements.allowed_tools is None:
            permitted.update(self.tools.tools)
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
        add(
            "skill", control_parameters(SkillStep), {"kind": "skill"},
            "Read guidance for a research decision. Use part=entry for the guide and its "
            "section index, or request a known section directly. Can accompany other calls.",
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
        if "start" in controls:
            has_target = self.ctx.research.get("plans") or any(
                ref.kind in {"input", "plan"} for ref in self.start_request.references
            )
            start_parameters = control_parameters(StartStep)
            if has_target:
                description = (
                    "Execute the specific saved fit requested by the researcher. "
                    "The named binary workflow accepts a frozen input or saved relationship plan. "
                    "Other outcomes use analysis/methods and open code."
                )
            else:
                start_parameters["properties"].pop("target")
                description = (
                    "For an explicit request to run the current plan with no saved target, "
                    "ask which analysis the researcher means. No fit will start."
                )
            add("start", start_parameters, {"kind": "start"}, description)
        parameters = control_parameters(FinishStep)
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
        if not getattr(self.ctx, "pending_fit", None):
            parameters["properties"].pop("explained_pending_fit")
            parameters["required"] = [
                k for k in parameters["required"] if k != "explained_pending_fit"
            ]
        report = self.report_schema()
        definitions = report.pop("$defs", {})
        parameters.setdefault("$defs", {}).update(definitions)
        parameters["properties"]["report"] = {"anyOf": [report, {"type": "null"}]}
        if self.brief_delivery:
            if not self._activity_delivery:
                parameters["properties"].pop("activity_update")
            # A local answer can cite evidence directly. Keep specialized structured
            # attachments discoverable without making every reader carry their forms.
            report["properties"] = {
                key: report["properties"][key] for key in ("claims", "gaps")
            }
            parameters["properties"]["report"]["description"] = (
                "Optional cited claims and gaps for this reply. To attach structured assessments, "
                "syntheses, plan reviews or model interpretations, open tools(names=['finish.report']). "
                "A saved document uses workspace.report.generate."
            )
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
            "continue delivers a completed stage with work still authorized in this request. "
            "answer completes the local discussion; deliver submits the requested work. "
            "An editable next suggestion alone calls for answer or deliver. wait_background and "
            "wait_researcher require pending work or a blocking question. blocked identifies an obstacle."
        )
        if self.ctx.worker_scope is not None:
            parameters["properties"]["disposition"]["description"] = (
                "Use answer for a completed internal assignment or blocked for a concrete obstacle. "
                "Return the actual reading and findings in report.worker_output."
            )
        add(
            "finish",
            parameters,
            {"kind": "finish"},
            "Return the internal assignment to the coordinator in report.worker_output."
            if self.ctx.worker_scope is not None else
            "Write the researcher-facing answer once, in finish.text. Chat and discussion history show this field. "
            "For a requested shareable report, publish the document through workspace.report.generate, "
            "then use finish.text for a brief handoff and report=null. "
            "An explanation of saved evidence is complete in finish.text. When a consequential "
            "judgment has changed, its authorized save and finish can share a response if the "
            "answer is settled. Await a receipt when delivery depends on the saved outcome.",
        )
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
            if overview := reading.get("current_overview"):
                query = overview["arguments"]["query"]
                selected = {*query["variables"], *(query.get("sample_variables") or [])}
                materials = {item["id"] for item in self.ctx.research.get("materials", [])} | {
                    item["id"]
                    for item in (self.ctx.research.get("trial") or {}).get("variables", [])
                }
                if not selected <= materials or (
                    self.requirements.allowed_tools is not None
                    and overview["tool"] not in self.requirements.allowed_tools
                    and overview["tool"] not in self.requirements.discoverable_tools
                ):
                    reading.pop("current_overview")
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
                    **(
                        {"available_member_names": names}
                        if (
                            names := [
                                str(item["society"].get("Name") or item["id"])
                                for item in fields.get("items", [])
                                if isinstance(item, dict) and "society" in item
                            ]
                        )
                        else {}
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

    def apply(self, decision):
        step = decision.step
        if not isinstance(step, CallStep):
            self.tools.check(self.ctx)
        if isinstance(step, AnswerStep) and (
            getattr(self, "review_delivery_id", None) or getattr(self, "draft_delivery", None)
            or self.requirements.requested_output == "report"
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
            return self.with_questions({**result, "status": "answered", "disposition": "answer"})
        if isinstance(step, CallStep):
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
                        .model_dump()
                    )
                except ValidationError as exc:
                    if all(error["type"] == "value_error" for error in exc.errors()):
                        # Give the model the condition it needs to resolve with evidence.
                        raise ValueError(
                            "Invalid action semantics: "
                            + "; ".join(error["msg"] for error in exc.errors(include_input=False))
                        ) from exc
                    raise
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
            if not result.error:
                self._pending_actions.discard(step.name)
            if step.name == "workspace.delegation.start" and result.status == "ok":
                self.refresh_delegated_tools()
            if result.error and result.error.code in {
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
        if isinstance(step, ToolsStep):
            before = set(self.tools.tools if self.requirements.allowed_tools is None
                         else self.requirements.allowed_tools)
            from grammosaic.assistant.tools.capability_routes import route_requests
            from grammosaic.assistant.tools.registry import capability_navigation

            controls = set(step.names) & {"finish.report", "finish.activity"} if self.ctx.worker_scope is None else set()
            permitted = self.permitted_routes()
            objects = self.reference_kinds | self.discussion_objects | self._stage_objects
            unavailable = self.tool_availability()
            optional = set()
            if not self.requirements.background_delivery:
                optional.add("search_variables")
                if self.start_request is not None and not self.ctx.unknown_operations:
                    optional.add("start")
            selected_controls = optional.intersection(step.names)
            requested = [n for n in step.names if n not in controls | selected_controls]
            names, selection = route_requests(requested, permitted, objects, unavailable)
            if "start" in optional and "workspace.plan.start" in names:
                selected_controls.add("start")
            visible_controls = self.optional_controls()
            opened = self.open_tools(names, discovery=True, explicit=step.names,
                                     has_control=bool(controls or selected_controls or selection))
            receipt = {"opened_tools": sorted(set(opened["available_tools"] or ()) - before)}
            if selected_controls:
                receipt["opened_tools"].extend(sorted(selected_controls - visible_controls))
                self._opened_controls.update(selected_controls)
            if unavailable:
                matched, _ = route_requests(requested, permitted, objects)
                skipped = {name: unavailable[name] for name in matched if name in unavailable and name not in names}
                if skipped:
                    receipt["currently_unavailable"] = skipped
            if selection:
                exposed = self.requirements.allowed_tools
                receipt["catalogue"] = capability_navigation(
                    self.tools.tools, permitted, selection=selection,
                    opened=permitted if exposed is None else set(exposed), objects=objects,
                    unavailable=unavailable,
                )
                if listed_outages := receipt["catalogue"].pop("currently_unavailable", None):
                    receipt.setdefault("currently_unavailable", {}).update(listed_outages)
            available = (opened["requested_tools"] & before) | (selected_controls & visible_controls)
            if opened.get("unavailable_tools"):
                receipt.update(
                    unavailable_tools=opened["unavailable_tools"], diagnostic=opened["diagnostic"]
                )
            if "finish.activity" in controls:
                if self._activity_delivery or not self.brief_delivery:
                    available.add("finish.activity")
                else:
                    receipt["opened_tools"].append("finish.activity")
                self._activity_delivery = True
            if "finish.report" in controls:
                if self.brief_delivery:
                    receipt["opened_tools"].append("finish.report")
                else:
                    available.add("finish.report")
                self.brief_delivery = False
            if available:
                receipt["already_available"] = sorted(available)
            return receipt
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
        pending = getattr(self.ctx, "pending_fit", None)
        if step.explained_pending_fit:
            if not (
                pending
                and step.disposition in {"deliver", "answer"}
                and (report.text or "").strip()
                and any(
                    item.get("tool") == "analysis.result"
                    and item.get("status") == "ok"
                    and item["data"].get("findings")
                    and item["data"]["binding"]["analysis_result"] == pending["result_handle"]
                    and item["data"]["binding"]["analysis_input_id"] == pending["input_id"]
                    and item["data"]["binding"]["analysis_content_result_id"]
                    == pending["content_result_id"]
                    for item in self.ctx.results.values()
                )
            ):
                raise ValueError(
                    "Deliver the saved fit findings in this reply or leave explained_pending_fit false."
                )
        figure = None
        if step.sample_coverage:
            if self.ctx.worker_scope is not None or step.disposition not in {"answer", "deliver"}:
                raise ValueError("Publish the coverage comparison in a researcher-facing delivery.")
            figure = coverage_figure(step.sample_coverage, lambda ref: self.tools.saved_result(self.ctx, ref), self.ctx.research_id)
        result = self.finish_turn(report, step.disposition, step.next_steps)
        if getattr(self, "interrupted_work", None):
            decision = step.interrupted_work_disposition
            if decision == "fulfilled" and (
                step.disposition not in {"answer", "deliver"} or not (report.text or "").strip()
                or (result.get("delivery") or {}).get("status") in {"partial", "blocked"}
            ):
                decision = "continue"
            result["interrupted_work_disposition"] = decision
        if figure:
            result["sample_coverage"] = figure.model_dump(mode="json")
        if (
            step.explained_pending_fit
            and (result.get("delivery") or {}).get("status") == "complete"
        ):
            self.ctx.explained_fit = pending
        return result

    def report_generation_feedback(self, receipt, args, draft_fallback):
        from grammosaic.app.report_publication import REPORT_BODY_REQUIRED

        value = (receipt.get("data") or {}).get("value") or {}
        report_id = value.get("report_id") or args.get("report_id")
        error = receipt.get("error") or {}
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
        if "workspace.report.read" in self.requirements.discoverable_tools:
            self.open_tools(["workspace.report.read"])
        publish = {
            "tool": "workspace.report.generate",
            "arguments": {
                "report_id": report_id,
                "complete": True,
                "closure_record_id": args.get("closure_record_id"),
            },
        }
        if saved_draft and value.get("source_citation_issues"):
            return {
                **receipt, "body_read": body_read,
                "next_action": "Resolve the indicated claim paths before checking the edition for publication. "
                "Use this report_id and citation_edits with the exact source readings; add text_edits if the claim also changes.",
            }
        if saved_draft:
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
        if self.requirements.comparison_group:
            from grammosaic.assistant.workflows.comparison_delivery import synthesis_receipt

            receipt = synthesis_receipt(result, self.requirements.comparison_group)
            if receipt is not None:
                return receipt
        receipt = compact(
            result,
            candidate_read=True,
            result_lookup=lambda root: self.tools.saved_result(self.ctx, root),
        )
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

    def open_tools(self, names, *, discovery=False, has_control=False, explicit=(), stage_only=False):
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
        if "code.execute" in names:
            names.update({"code.workspace", "data.source_schema"} & permitted)
        if "code.edit" in names:
            names.update({"code.workspace"} & permitted)
        if (
            "code.workspace" in names
            and not self.requirements.background_delivery
            and self.ctx.worker_scope is None
        ):
            names.update({"code.edit"} & permitted)
        receipt = {"requested_tools": requested}
        if rejected:
            message = "Tool outside host task scope: " + ", ".join(sorted(rejected))
            if rejected & RESEARCH_ONLY and self.current_delegation() is None:
                message += (
                    ". These tools require an active research delegation for this task. "
                    "Reuse an existing mandate when applicable. Start one with "
                    "workspace.delegation.start only if the researcher explicitly delegated "
                    "autonomous research through delivery, quoting the actual authorization. "
                    "Otherwise complete the requested local work without opening a mandate. "
                    "A requested saved-plan execution can use start for its bounded result "
                    "delivery; a standalone document uses workspace.report.generate with "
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
            named = {native_names.get(name, name) for name in explicit}
            self._pending_actions.update(
                name for name in named & requested & self._stage_tools
                if self.tools.tools[name].effect in {"workspace_write", "research_action"}
                and not (
                    name == "code.workspace"
                    and (self.requirements.background_delivery or self.ctx.worker_scope is not None)
                )
            )
            self.requirements.allowed_tools = sorted(before | names)
        receipt["available_tools"] = self.requirements.allowed_tools
        return receipt if discovery else {"available_tools": receipt["available_tools"]}

    def close_stage_contracts(self):
        """Only a specifically requested, still pending action crosses the stage boundary."""
        expired = self._stage_tools - self._pending_actions
        self._stage_tools.difference_update(expired)
        self._stage_objects.clear()
        self._opened_controls.clear()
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

    def ask_for_fit_target(self, *, has_choices):
        from uuid import uuid4

        if not any(item["blocking"] for item in self.published_questions()):
            question = self.tools.call(self.ctx, "research.ask", {
                "operation_id": str(uuid4()),
                "question": (
                    "请指明要拟合的已保存方案，或附上要使用的冻结输入。"
                    if has_choices else
                    "当前研究还没有可运行的方案。你希望通过这项分析了解什么？"
                ),
                "affected_work": ["正式拟合"],
                "gaps": ["当前请求没有指定可绑定的拟合目标。"],
            })
            if question.status != "ok":
                raise ToolFailure(question.error.code, question.error.message)
        return self.with_discovery(self.with_questions({"disposition": "wait_researcher"}))

    def independent_read_end(self, decisions, position, status, error_code, attempted_name):
        """Keep independent reads in a declared batch when one read is unavailable."""
        current = decisions[position][0]
        failed = current.step if isinstance(current, Decision) else None
        invalid_navigation = status == "invalid_parameters" and attempted_name in {"skill", "tools"}
        unbound_start = isinstance(failed, StartStep) and error_code == "unbound_fit_target"
        if not (unbound_start or invalid_navigation) and (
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
        # No fit was launched on a binding miss. Independent reads remain valid,
        # just as they do after a rejected read. Writes need a new decision.
        recoverable = unbound_start or status == "invalid_parameters" or error_code in {
            "not_found", "page_unavailable", "service_unavailable", "invalid_reference", "invalid_input",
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
        from uuid import uuid4

        from grammosaic.assistant.tasks.actions import (
            check_start_binding,
            recognized_start_context,
        )
        from grammosaic.assistant.tools.handlers.actions import ActionHandoff
        from grammosaic.assistant.variables.batch import publish_screening, recall_candidates
        from grammosaic.platform.model_requests import ModelResponseError
        from grammosaic.research.background_work import ACTIVE, acknowledge, snapshot_for_task

        surface = conversation.surface
        frame = surface.frame
        from grammosaic.assistant.tools.registry import capability_navigation

        surface.frame["tool_discovery"] = (
            "Use exposed functions directly. capabilities.domains[].groups lists the executable group names. "
            "Select all groups needed for this question in one tools(names=[...]) call; exact functions also work. "
            "If no label fits, discover:<purpose> resolves a match or offers choices. "
            "discover:functions supplies the full contract index on demand. "
            "On an object, use its linked sources or the study run index for a different saved run. "
            "Open search_variables for a new measurement search or start for an explicitly requested fit. "
            "Use skill(name,part) alongside discovery when useful. Inquiry tracks research questions "
            "and their uses of findings. Activities organize work sessions. "
            "Tools and suggested next steps do not grant permission to act."
        )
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
            if assistant.MULTI_AGENT_ENABLED and self.ctx.worker_scope is None else None
        )
        review_baseline = None
        if review_runtime is not None:
            from grammosaic.assistant.tasks import reviewers

        from grammosaic.assistant.tasks.context import backend_research, model_research_state
        from grammosaic.assistant.tasks.followup import ordinary_turn, object_ids

        self.brief_delivery = (
            ordinary_turn(frame)
            and not self.requirements.structured_delivery
            and self.ctx.worker_scope is None
        )
        state_fields = tuple((surface.frame.get("research_state") or {}).keys())
        start_plans = tuple(self.ctx.research.get("plans", []))
        receipt_projections = {} if conversation.hosted else None
        source_projections = {} if conversation.hosted else None
        capability_key = None
        previous_state = None
        previous_materials = None

        def refresh_research():
            current = self.tools.read_current(self.ctx)
            self.ctx.research = backend_research(current)

        received_response = False
        interjected = False
        while True:
            if received_response and self.before_reading_step:
                interjected |= await self.before_reading_step(conversation)
            if interjected and conversation.hosted:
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
                from grammosaic.app.research.user_messages import research_user_inputs_since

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
                    research_frame(current_delegation, self.ctx.research)
                )
            if self.comparison_memory_scope is not None:
                from grammosaic.assistant.workflows.comparison_delivery import synthesis_memory
                from grammosaic.research.reading import current_requirements

                targets, task_ids = self.comparison_memory_scope
                surface.frame["research_state"] = self.handles.encode({
                    "question": self.ctx.research.get("question"),
                    "requirements": current_requirements(self.ctx.research.get("requirements", [])),
                })
                memory = synthesis_memory(
                    self.tools.service, self.ctx.owner, self.ctx.research_id, targets, task_ids
                )
                self.handles.register_history(memory)
                surface.frame["research_memory"] = self.handles.encode({"entries": memory})
            elif surface.frame.get("_user_followup") and ordinary_turn(surface.frame):
                from grammosaic.assistant.tasks.followup import scoped_state
                from grammosaic.research.measurement_interpretations import adopted_context
                from grammosaic.research.reading import current_requirements

                subset = scoped_state(self.ctx.research, object_ids(surface.frame))
                subset["requirements"] = current_requirements(
                    self.ctx.research.get("requirements", [])
                )
                if materials := subset.get("materials"):
                    if previous_materials != materials:
                        meanings = adopted_context(self.tools.service, self.ctx.research_id, materials)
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
                inputs = {key: self.ctx.research[key] for key in state_fields if key in self.ctx.research}
                # Include the research version for related scientific definitions.
                # Check actual projected inputs as background deliveries may change
                # independently of that version.
                basis = self.ctx.research.get("version"), inputs
                if not conversation.hosted or previous_state is None or previous_state[0] != basis:
                    previous_state = basis, model_research_state(
                        self.tools.service, self.ctx.owner, self.ctx.research_id, inputs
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
                surface.frame["autoresearch"] = self.handles.encode(
                    research_frame(
                        delegation,
                        self.ctx.research,
                        service=self.tools.service,
                        owner=self.ctx.owner,
                        research_id=self.ctx.research_id,
                    )
                )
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
                memory = current_memory(
                    self.tools.service,
                    self.ctx.owner,
                    self.ctx.research_id,
                    self.ctx.task_id,
                    self.ctx.references,
                    activity_context=activity_context,
                    **(
                        {
                            "viewing": surface.frame["current_request"].get("screen_focus_at_send"),
                            "focus_ids": object_ids(surface.frame, include_frozen=True),
                            "object_readings": surface.frame.get("object_readings", []),
                        }
                        if surface.frame.get("_user_followup") and ordinary_turn(surface.frame)
                        else {}
                    ),
                )
                surface.frame["research_activities"] = self.handles.encode(activity_context)
                inquiry = memory.pop("inquiry", {})
                if inquiry:
                    surface.frame["inquiry"] = self.handles.encode(inquiry)
                else:
                    surface.frame.pop("inquiry", None)
                self.direction_seen = {
                    "focus": inquiry.get("focus"),
                    "versions": {q["id"]: q["version"] for q in inquiry.get("questions", [])},
                    "decisions": {inquiry.get("focus"): {
                        u["id"]: u["decision_id"] for u in inquiry.get("findings", [])
                    }},
                }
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
                    if any(
                        source is not None and "evidence_ref" not in source
                        for source in (item["started_from"] for item in operations["submitted_operations"])
                    ):
                        observed = self.tools.call(self.ctx, "research.actions", {})
                        if observed.status == "ok":
                            operations = cited_operations(self.ctx, current_actions)
                    surface.frame["operations"] = self.handles.encode(operations)
                    background, background_notices = snapshot_for_task(
                        self.tools.service,
                        self.ctx.owner,
                        self.ctx.research_id,
                        self.ctx.task_id,
                        self.ctx.task_generation,
                    )
                    self.pending_code_at_decision = {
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
            # Native search runs inside a CLI step and produces no workbench
            # function receipt to trigger direct_readers.
            if conversation.hosted:
                if surface.has_sources:
                    direct.add("evidence.sources")
                if any(item["tool"] == "literature.web" for item in self.ctx.results.values()):
                    direct.update(("evidence.sources", "web.fetch"))
            if operations.get("preparations") or any(
                entry.get("job") or entry.get("preparation") for entry in operations.get("submitted_operations", [])
            ):
                direct.add("analysis.job")
            if direct:
                self.open_tools(direct & self.permitted_routes())
            native_tools, schema, dispatch = self.native_surface(hosted=conversation.hosted)
            permitted, unavailable = self.permitted_routes(), self.tool_availability()
            if capability_key != (permitted, unavailable):
                surface.frame["capabilities"] = capability_navigation(
                    self.tools.tools, permitted, native_tools, unavailable=unavailable,
                )
                capability_key = permitted, unavailable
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
            response, metrics = await conversation.respond(messages, native_tools, schema)
            received_response = True
            self.tools.check(self.ctx)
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
                evidence=self.ctx.research.get("evidence"),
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
                from grammosaic.assistant.workflows.web_citations import final_message_text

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
                            decision = Decision.model_validate(self.handles.decode({"step": data}))
                            if (
                                len(calls) == 1
                                and isinstance(decision.step, FinishStep)
                                and self.ctx.worker_scope is None
                                and decision.step.disposition in {"answer", "deliver"}
                                and text.strip()
                            ):
                                # The structured delivery owns the reply. A provider can
                                # also emit a preamble alongside the terminal call.
                                if decision.step.text is None:
                                    decision.step.text = text
                                elif text != decision.step.text and decision.step.text.strip() == final_message_text(
                                    output, annotated=False
                                ).strip():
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
            blocking_call = None
            for position, (decision, call_id) in enumerate(decisions):
                if self.before_reading_step and await self.before_reading_step(conversation):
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
                    if conversation.opening and not isinstance(step, (AnswerStep, FinishStep)):
                        conversation.opening = False
                        intent = response.get("work_intent")
                        if isinstance(intent, str) and intent.strip() and not conversation.replaying:
                            self.emit("work_intent", {"text": intent.strip()})
                    # These readers resolve their own source from explicit arguments.
                    if not isinstance(step, CallStep) or step.name not in SELF_RESOLVING_READS:
                        refresh_research()
                    if isinstance(step, CallStep) and attempts[call_id]["name"] not in dispatch:
                        # The model used the exact registered reader before opening its schema.
                        # Resolve it inside the batch, subject to the normal permissions and binding.
                        self.open_tools([step.name])
                    if isinstance(step, StartStep):
                        if self.ctx.unknown_operations:
                            raise ToolFailure(
                                "action_outcome_unknown",
                                "Read the original operation receipt before any new start",
                            )
                        if (
                            self.start_request is None
                            or step.excerpt not in self.start_request.text
                        ):
                            raise ValueError(
                                "Start requires an exact clause of the current real user request"
                            )
                        from grammosaic.assistant.tasks.actions import saved_plan_results

                        saved_designs = saved_plan_results(self.ctx, self.tools.service)
                        self.ctx.start_context = recognized_start_context(
                            self.start_request,
                            step.target,
                            start_plans,
                            saved_designs,
                        )
                        if self.ctx.start_context is None:
                            plans = {p["id"]: p.get("title") for p in (*start_plans, *saved_designs)}
                            inputs = []
                            for ref in self.start_request.references:
                                if ref.kind == "plan":
                                    plans[ref.value.id] = ref.value.title
                                elif ref.kind == "input":
                                    inputs.append(ref.request.input_job_id)
                            if not plans and not inputs and len(decisions) == 1:
                                return self.ask_for_fit_target(has_choices=False)
                            raise ToolFailure(
                                "unbound_fit_target",
                                "No formal model fit was started. This call did not identify "
                                "a bound target. Available plan IDs and titles: "
                                f"{json.dumps(plans, ensure_ascii=False)}; attached input job IDs: "
                                f"{json.dumps(inputs)}"
                            )
                        self.ctx.user_run_request = "start"
                        check_start_binding(
                            self.ctx, self.ctx.start_context, self.tools.service, plans=start_plans
                        )
                        result = self.tools.call(
                            self.ctx, "analysis.start", {"operation_id": str(uuid4())}
                        )
                        if result.status == "error":
                            detail = result.error.message
                            if result.data:
                                detail += "\n" + json.dumps(result.data, ensure_ascii=False)
                            raise ToolFailure(result.error.code, detail)
                        raise RuntimeError("Start did not hand off to its actual continuation")
                    if isinstance(step, CallStep) and step.name == "analysis.stop_job":
                        if self.start_request is None:
                            raise ValueError("A host continuation cannot request stopping")
                        self.ctx.user_run_request = "stop"
                    if isinstance(step, SearchStep):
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
                except ActionHandoff:
                    raise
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
                                "Check the current object or job state and use the diagnostic to "
                                "correct the request, wait for pending work, or explain the gap."
                                if exc.code == "conflict"
                                else "Use available evidence or report this source failure."
                            ),
                        }
                        if exc.code == "unbound_fit_target":
                            result["instruction"] = (
                                "Continue the user's request with reading or analysis tools when no "
                                "fit is needed. For a requested fit, use the target identified by "
                                "the user. If no target exists, ask what analysis or research question they meant."
                            )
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
                        if (result.get("error") or {}).get("code") == "unbound_fit_target":
                            return self.ask_for_fit_target(has_choices=bool(plans or inputs))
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
                    self.records.append({"metrics": metrics, "feedback": result})
                    surface.append_output(call_id, self.handles.encode(result),
                                          submitted=attempts[call_id]["arguments"])
                    continue
                self.records.append({"metrics": metrics, "decision": decision.model_dump()})
                self.observed()
                if isinstance(step, CallStep):
                    code_work |= step.name in {"code.execute", "code.edit"} or (
                        step.name == "code.workspace" and step.arguments.get("action") in {"create", "fork"}
                    )
                if isinstance(step, CallStep) and step.name in {"code.execute", "code.read"}:
                    run = (result.get("data") or {}).get("value") or {}
                    if step.name == "code.execute" and run.get("background") and run["status"] in ACTIVE:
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
                    ):
                        self.draft_delivery = document["report_id"]
                if review_runtime is not None and isinstance(step, CallStep):
                    value = (result.get("data") or {}).get("value") or {}
                    if (
                        step.name == "workspace.report.generate"
                        and value.get("publication") == "draft"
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
                        from grammosaic.assistant.tasks.store import ACTIVE

                        pending_ids = reviewers.report_review_ids(
                            [
                                item for item in value.get("reviews", [])
                                if item["status"] in ACTIVE or item.get("started_report_review")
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
                    if (
                        isinstance(step, FinishStep) and step.direction is not None
                        and result.get("disposition") in {"answer", "deliver"}
                    ):
                        seen = getattr(self, "direction_seen", {})
                        self.ctx.reply_direction = (step.direction, seen)
                        if self.save_direction and not conversation.replaying:
                            receipt = self.save_direction(reply)
                            if not isinstance(receipt, DirectionReceipt):
                                return None  # Committed or superseded. Never submit it twice.
                            from grammosaic.assistant.workflows.direction_repair import repair_links

                            corrected = await repair_links(
                                self, conversation, call_id, directory, step.direction, receipt
                            )
                            self.ctx.reply_direction = (corrected, seen)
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
                # Result overviews already issue meaningful fact and contrast aliases.
                if (
                    ref
                    and result.get("tool") not in {"analysis.result", "analysis.predictive"}
                    and not (self.ctx.worker_scope and self.ctx.worker_scope.get("review"))
                ):
                    result = {
                        **result,
                        "locations": self.handles.catalogue(self.ctx.results[result["result_ref"]]),
                    }
                feedback = self.handles.encode(result)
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
                    if isinstance(step, CallStep) and (object_kind := {
                        "analysis.result": "result", "measurement.read": "material",
                        "exploration.read": "exploration", "literature.read": "literature",
                    }.get(step.name)):
                        self._stage_objects.add(object_kind)
                    if isinstance(step, CallStep) and step.name in {"code.execute", "code.read"} and feedback.get("chart_source"):
                        self._stage_objects.add("csv")
                        if "chart.save" in permitted:
                            self.open_tools(["chart.save"], stage_only=True)
                        else:
                            feedback.pop("chart_source")
                    if (isinstance(step, CallStep) and step.name == "variables.read"
                            and (step.arguments.get("for_table") or step.arguments.get("lookup_objects"))
                            and "code.execute" in permitted):
                        self.open_tools(["code.execute"], stage_only=True)
                    readers = direct_readers(permitted, feedback)
                    if "exploration.sample" in readers:
                        self._stage_objects.add("common_sample")
                    if readers:
                        self.open_tools(readers)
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
                            for read, (_, call_id) in zip(reads, decisions)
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
                    self._activity_delivery = False
                    self.brief_delivery = (
                        ordinary_turn(surface.frame) and not self.current_delegation()
                        and not self.requirements.structured_delivery and self.ctx.worker_scope is None
                    )
