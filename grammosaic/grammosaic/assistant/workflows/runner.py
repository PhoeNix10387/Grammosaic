"""One research decision loop with domain delivery checks and host-bound tools."""

import json
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from grammosaic import assistant
from grammosaic.app.research.contracts import Model
from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.dispatcher import ToolFailure
from grammosaic.assistant.tools.native_bindings import NativeBindings
from grammosaic.assistant.variables.batch import Screening, SearchQuery
from grammosaic.assistant.workflows.capabilities import SkillID
from grammosaic.assistant.workflows.delivery import (
    DeliveryText,
    NextStepDraft,
    Report,
    ResearchDelivery,
    TaskRequirements,
    delivery_text,
)
from grammosaic.assistant.workflows.research_guidance import research_instructions
from grammosaic.assistant.workflows.tool_feedback import (
    compact,
    evidence_reading,
    review_feedback,
    segment_evidence_index,
    segment_feedback,
)
from grammosaic.assistant.workflows.sample_coverage import CoverageChoice, coverage_figure
from grammosaic.research.activity_organization import ActivityUpdate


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
    names: list[str] = Field(min_length=1)


class SkillStep(Model):
    kind: Literal["skill"]
    name: SkillID
    part: str = "entry"


class FinishStep(Model):
    kind: Literal["finish"]
    disposition: Literal[
        "continue", "answer", "wait_background", "wait_researcher", "blocked", "deliver"
    ]
    text: DeliveryText = None
    report: Report | None = None
    sample_coverage: CoverageChoice | None = Field(default=None, description="For a request to show joint language–society coverage, publish the selected exploration reads as one workbench comparison. The host draws the figure. Use null for unrelated work.")
    explained_pending_fit: bool = False
    activity_update: ActivityUpdate | None = Field(
        default=None,
        description="At delivery compare the question just answered with the current activity. If the evidence narrowed the question, motivated a different comparison or revised an interpretation, create or update the specific activity and link its actual basis. Reuse an activity for unchanged work. Uses the same fields as "
        "workspace.activity.update. Saves with the delivery without an extra model round trip. "
        "Null leaves organization unchanged; scientific records and authorization are preserved.",
    )
    next_steps: list[NextStepDraft] = Field(
        default_factory=list,
        description=(
            "Optional suggestions for a distinct next research decision. Use a brief title, "
            "a reason, and one send-ready request in the researcher's voice. Preserve their "
            "conditions and settled choices, and leave implementation and unsettled choices open. "
            "Use a researcher question for a judgment the researcher needs to supply. "
            "Use [] if no useful follow-up applies, work continues under its existing mandate, "
            "or this turn is yielding for background work or "
            "researcher input. These suggestions do not execute or authorize work."
        ),
    )


class SearchStep(Model):
    kind: Literal["search"]
    question: str = Field(
        min_length=1,
        description=(
            "Resolved current question including the user's clarification; no new constructs"
        ),
    )
    queries: list[SearchQuery] = Field(
        min_length=1,
        description="Search Grambank, WALS and D-PLACE with one query group per complete "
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
        description=(
            "Explicit workspace plan ID named by this request; "
            "null only when this message attaches exactly one plan"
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
    def __init__(self, tools, invocation, requirements=None, *, skills=None):
        self.tools, self.ctx = tools, invocation
        self.skills = skills if skills is not None else SkillRegistry()
        self.records = []
        self.loaded_parts = set()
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
        self.start_request = None
        self.known_measurements = set()
        self.emit = lambda kind, data: True
        self.on_skill_load = None
        self.delivery = None
        self.active_skills = []
        self._native_order = []
        self.saved_source_entries = {}
        from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles

        self.handles = EvidenceHandles()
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
            self.requirements.discoverable_tools = sorted(
                set(self.requirements.discoverable_tools) | (RESEARCH_ONLY & set(self.tools.tools))
            )

    def native_surface(self):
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
        if permitted:
            parameters = control_parameters(ToolsStep)
            parameters["properties"]["names"]["description"] = (
                "Exact registered names from the current tool catalogue. "
                "The host checks the current task scope; exposing schemas "
                "does not authorize actions."
            )
            add("tools", parameters, {"kind": "tools"})
        for skill in self.skills.catalogue():
            parts = self.skills.parts(skill["id"])
            if parts:
                parameters = {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "part": {
                            "type": "string",
                            "enum": parts,
                            "description": "; ".join(
                                f"{part}: {skill['part_summaries'][part]}" for part in parts
                            ),
                        },
                    },
                    "required": ["part"],
                }
                add("skill__" + skill["id"].replace("-", "_"), parameters, {"kind": "skill", "name": skill["id"]})
        if not self.requirements.background_delivery:
            add(
                "search_variables",
                control_parameters(SearchStep),
                {"kind": "search"},
                "Which measurements capture the concept of interest? Search their definitions. For observations of a named language or society, use data.connections. If the researcher requests candidate "
                "recommendations, check the definitions and use publish_candidates for the "
                "relevant batch before ending the discussion.",
            )
            if self.start_request is not None and not self.ctx.unknown_operations:
                add("start", control_parameters(StartStep), {"kind": "start"})
        parameters = control_parameters(FinishStep)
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
            "continue delivers a completed piece of work and proceeds within the same request; "
            "use it when actual work remains in this turn. If a bounded request is complete "
            "and you are offering an editable next request, use answer or deliver now. "
            "answer ends only the current "
            "local discussion, not the ongoing research mandate; wait_background/wait_researcher "
            "require actual pending work/blocking questions; blocked states a concrete obstacle; "
            "deliver submits the original requested work. Put the researcher-facing reply in "
            "text. Answer the researcher’s request here; when the requested deliverable is a saved "
            "artifact, briefly identify its outcome and use report=null."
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
            "Finish the requested segment with the reply in finish.text. After a correction, report only quantities supported by the adopted output or its executed settings. When the answer turns on a "
            "pattern the reader would otherwise have to reconstruct by comparing rows, surface its saved "
            "workbench figure or create one from the evidence (chart.save for an existing CSV). "
            "Use a table when the reader needs to compare distinct items. Give a single requested count directly. "
            "Use the requested level of detail. A reply based on "
            "existing judgments or an activity-organization update does not require a new "
            "research record. Keep organization explanations in the reply and activity "
            "updates. When a consequential scientific judgment warrants an authorized save "
            "and the reply is settled, research.record.save may precede finish in the same "
            "response. A failed save or scientific issue returns feedback before delivery. Use a "
            "separate response when you need a returned ID, new evidence, a pending result "
            "or the saved report's content to decide or check the reply. Saving alone does "
            "not end a stage; finish(continue) still delivers a completed stage.",
        )
        if not self.requirements.background_delivery:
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
                    return 2 if self.tools.tools[binding["name"]].effect == "read" else 3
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

    def evidence_index(self):
        index = []
        supplied_matching = set()
        for ref, result in self.ctx.results.items():
            tool = self.tools.tools.get(result["tool"])
            reading = evidence_reading(result, self.ctx.results, supplied_matching=supplied_matching)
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
                        if result.get("status") != "ok" or tool is None or tool.effect == "read"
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
            from grammosaic.assistant.tasks.writing_sources import source_entries

            retained = {
                (item["work_id"], item.get("document_id"))
                for item in self.ctx.research.get("literature", [])
            }
            entries = {**self.saved_source_entries, **source_entries(self.ctx.results)}
            for entry in index:
                exact_read = entries.pop(entry["result_ref"], None)
                if exact_read is not None:
                    entry.update(exact_read)
            index.extend(entries.values())
            for entry in index:
                if not entry.get("available_for_writing") or "source" not in entry:
                    continue
                source = entry["source"]
                identity = (source.get("work_id"), source.get("document_id"))
                if identity[0]:
                    entry["retained_in_workspace"] = identity in retained
        return index

    def apply(self, decision, *, mixed_state_read=False):
        self.tools.check(self.ctx)
        step = decision.step
        if isinstance(step, AnswerStep) and (
            getattr(self, "review_delivery_id", None) or getattr(self, "draft_delivery", None)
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
                        # Shared business validators (e.g. exact target for an adopt option)
                        # are repairable before dispatch. Shape/type/schema failures remain
                        # fatal native violations; no JSON mode or inferred target fallback.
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
                and args.get("text_edits") is None
            )
            if draft_fallback:
                # An inline document has no exact edition to publish. Save it privately
                # with the same evidence and continue through the usual review gate.
                args["complete"] = False
            result = self.tools.call(
                self.ctx,
                step.name,
                args,
                **({"track_action": False} if mixed_state_read else {}),
            )
            if step.name == "workspace.delegation.start" and result.status == "ok":
                self.refresh_delegated_tools()
            if result.error and result.error.code in {
                "cancelled",
                "stale_version",
                "internal_error",
                "action_outcome_unknown",
            }:
                raise ToolFailure(result.error.code, result.error.user_message)
            if result.error and result.error.code == "no_progress":
                tool = self.tools.tools[step.name]
                previous = next(
                    (
                        value
                        for value in reversed(list(self.ctx.results.values()))
                        if value.get("tool") == step.name
                        and value.get("status") in {"ok", "no_matches"}
                        and tool.input.model_validate(value["input"], strict=True).model_dump()
                        == args
                    ),
                    None,
                )
                return {
                    **result.model_dump(),
                    "repeated_invocation": {
                        "tool": step.name,
                        "arguments": args,
                        "scope": tool.description,
                    },
                    "previous_observation": self.compact_tool_result(previous)
                    if previous
                    else None,
                    "instruction": "This exact invocation returned no new information. Its prior "
                    "observation covers only the shown source and scope, not other needed reads. "
                    "Use the actual observation, read other needed sources, "
                    "or explain the missing information.",
                }
            receipt = self.compact_tool_result(result.model_dump())
            if step.name == "workspace.report.generate":
                receipt = {key: value for key, value in receipt.items() if key != "input"}
                receipt = self.report_generation_feedback(receipt, args, draft_fallback)
            if receipt.get("figure_from_table") and "chart.save" in self.requirements.discoverable_tools:
                self.open_tools(["chart.save"])
            return receipt
        if isinstance(step, ToolsStep):
            before = set(self.requirements.allowed_tools or ())
            tools = self.open_tools(step.names)["available_tools"]
            return {"opened_tools": sorted(set(tools or ()) - before)}
        if isinstance(step, SkillStep):
            receipt = self.activate(step.name, step.part)
            receipt.pop("available_tools")
            return receipt
        report = step.report or Report()
        if step.text is not None:
            report.text = step.text
        review_id = getattr(self, "review_delivery_id", None)
        if review_id and step.disposition in {"answer", "deliver"}:
            if not any(r.get("tool") == "research.review.resolve" and r.get("status") == "ok"
                       and r.get("input", {}).get("worker_id") == review_id
                       for r in self.ctx.results.values()):
                raise ValueError("Resolve this review against current scientific records before delivering its interpretation.")
            if not (report.text or "").strip():
                raise ValueError("Explain the current answer and what the review changed or confirmed.")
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
        if figure:
            result["sample_coverage"] = figure.model_dump(mode="json")
        if (
            step.explained_pending_fit
            and (result.get("delivery") or {}).get("status") == "complete"
        ):
            self.ctx.explained_fit = pending
        return result

    def report_generation_feedback(self, receipt, args, draft_fallback):
        from grammosaic.assistant.tasks.reviewers import REPORT_BODY_REQUIRED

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
            return review_feedback(result)
        return compact(
            result,
            candidate_read=True,
            result_lookup=lambda root: self.tools.saved_result(self.ctx, root),
        )

    def open_tools(self, names):
        """Expose registered schemas within the host's permitted scope, independent of skills."""
        from grammosaic.assistant.tasks.autoresearch import RESEARCH_ONLY
        from grammosaic.assistant.tools.native_bindings import CODE_READERS

        permitted = set(self.requirements.discoverable_tools)
        permitted.update(self.requirements.allowed_tools or [])
        if self.requirements.allowed_tools is None:
            permitted.update(self.tools.tools)
        names = set(names)
        if "code.execute" in names:
            names.update((CODE_READERS | {"chart.save"}) & permitted)
        rejected = names - permitted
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
            raise ValueError(message)
        if self.requirements.allowed_tools is not None:
            self.requirements.allowed_tools = sorted(
                set(self.requirements.allowed_tools) | set(names)
            )
        return {"available_tools": self.requirements.allowed_tools}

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

    def observed(self):
        """Register read evidence without expanding the user's delivery requirements."""
        for evidence in self.ctx.results.values():
            self.handles.register(evidence)

    async def run(self, client, frame, *, history=(), saved=None, thinking="none"):
        from uuid import uuid4

        from grammosaic.assistant.tasks.actions import (
            check_start_binding,
            recognized_start_context,
        )
        from grammosaic.assistant.tasks.session import SessionPrompt
        from grammosaic.assistant.tools.handlers.actions import ActionHandoff
        from grammosaic.assistant.variables.batch import publish_screening, recall_candidates
        from grammosaic.platform.deepseek import DeepSeekResponseError
        from grammosaic.research.background_work import acknowledge, snapshot_for_task

        surface = SessionPrompt(
            frame,
            list(history),
            self.skills,
        )
        from grammosaic.assistant.tools.registry import tool_catalogue

        surface.frame["tools"] = tool_catalogue(
            self.tools.tools,
            set(self.requirements.discoverable_tools) | set(self.requirements.allowed_tools or []),
        )
        surface.frame["tool_discovery"] = (
            "Use exposed native functions directly. Batch any needed inactive tool names in "
            "tools(names=[exact registered names]). Use guidance already in active_skills. "
            "Load additional parts only for decisions that need their guidance. "
            "Discovery and skill loading leave the original request scope in force."
        )
        replay = iter(saved) if saved is not None else None
        failures = set()
        handed_off = set()
        pending_saved = {}
        supplied_reads = {}
        supplied_content = {}
        review_runtime = (
            getattr(self.tools, "runtime", None)
            if assistant.MULTI_AGENT_ENABLED and self.ctx.worker_scope is None else None
        )
        review_baseline = None
        if review_runtime is not None:
            from grammosaic.assistant.tasks import reviewers

        from grammosaic.assistant.tasks.context import backend_research, model_research_state

        def refresh_research():
            current = self.tools.check(self.ctx)
            if current is None:
                current = self.tools.service.get(self.ctx.owner, self.ctx.research_id)
            scope = self.tools.branch_scope(self.ctx) if self.ctx.task_id else None
            if scope:
                current = scope.project(current)
            self.ctx.research = backend_research(current)
            return scope

        while True:
            if self.before_reading_step is not None:
                await self.before_reading_step()
            branch = refresh_research()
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
                        current_task_id=self.ctx.task_id,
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
            surface.frame["tools"] = tool_catalogue(
                self.tools.tools,
                set(self.requirements.discoverable_tools)
                | set(self.requirements.allowed_tools or []),
            )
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
            if "research_state" in surface.frame:
                current_state = model_research_state(
                    self.tools.service,
                    self.ctx.owner,
                    self.ctx.research_id,
                    {
                        key: self.ctx.research[key]
                        for key in surface.frame["research_state"]
                        if key in self.ctx.research
                    },
                )
                surface.frame = {
                    **surface.frame,
                    "research_state": self.handles.encode(
                        {key: current_state.get(key) for key in surface.frame["research_state"]}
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
                    self.tools.service, self.ctx.owner, self.ctx.research_id, self.ctx.task_id
                )
                memory = current_memory(
                    self.tools.service,
                    self.ctx.owner,
                    self.ctx.research_id,
                    self.ctx.task_id,
                    self.ctx.references,
                    activity_context=activity_context,
                )
                surface.frame["research_activities"] = self.handles.encode(activity_context)
                surface.frame["research_memory"] = self.handles.encode(memory)
                actions = getattr(self.tools.service, "actions", None)
                if self.ctx.task_id is not None and actions is not None:
                    from grammosaic.app.research.action_contracts import ActionContext
                    from grammosaic.assistant.tasks.context import operation_context

                    current_actions = actions.state(
                        self.ctx.owner,
                        self.ctx.research_id,
                        ActionContext(
                            task_id=self.ctx.task_id, generation=self.ctx.task_generation
                        ),
                    )
                    surface.frame["operations"] = self.handles.encode(
                        operation_context(
                            current_actions, self.ctx.task_id, self.ctx.results.values()
                        )
                    )
                    background, background_notices = snapshot_for_task(
                        self.tools.service,
                        self.ctx.owner,
                        self.ctx.research_id,
                        self.ctx.task_id,
                        self.ctx.task_generation,
                    )
                    surface.frame["current_work"] = self.handles.encode(
                        {
                            "pending_questions": self.published_questions(),
                            "background_status": background,
                        }
                    )
            self.observed()
            if branch:
                surface.frame = branch.project(surface.frame)
                # The screen may still display an old fork. Only sent attachments grant access.
                request = surface.frame.get("current_request")
                if isinstance(request, dict):
                    request.pop("screen_focus_at_send", None)
            native_tools, schema, dispatch = self.native_surface()
            surface.frame["tools"] = tool_catalogue(
                self.tools.tools,
                set(self.requirements.discoverable_tools)
                | set(self.requirements.allowed_tools or []),
                native_tools,
            )
            messages = surface.messages(
                research_instructions(worker=self.ctx.worker_scope is not None),
                self.active_skills,
                segment_evidence_index(
                    self.handles.encode(self.evidence_index()), supplied_content
                ),
            )
            if replay is not None:
                response, metrics = next(replay), {"mode": "saved_response"}
            else:
                response, metrics = await client.respond(
                    owner_id=self.ctx.owner,
                    input=messages,
                    tools=native_tools,
                    schema=schema,
                    name="research_step",
                    thinking=thinking,
                    # Reasoning and the final tool/report share the output allowance.
                    max_output_tokens=32768 if thinking == "high" else 8192,
                )
            self.tools.check(self.ctx)
            if replay is None and current_delegation and background_notices:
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
            output = response.get("output", [])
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
                            if call.get("name") not in dispatch:
                                diagnostic = "Unknown native tool: " + str(call.get("name"))
                                available = self.discoverable_native_tool(call.get("name"))
                                if available is not None:
                                    diagnostic += (
                                        ". This registered tool is not active. First call tools("
                                        + json.dumps({"names": [available]})
                                        + ") to expose its schema, then use the registered tool. "
                                        "Discovery does not execute or authorize the operation."
                                    )
                                raise ValueError(diagnostic)
                            template = dispatch[call["name"]]
                            arguments = json.loads(call["arguments"])
                            data = (
                                {**template, "arguments": arguments}
                                if template["kind"] == "tool"
                                else {**arguments, **template}
                            )
                            decision = Decision.model_validate(self.handles.decode({"step": data}))
                            step = decision.step
                            # A lone terminal call can carry bookkeeping alongside the public answer.
                            if (
                                isinstance(step, FinishStep)
                                and step.disposition in {"answer", "deliver"}
                                and self.ctx.worker_scope is None
                                and len(calls) == 1
                                and delivery_text(text) is not None
                            ):
                                step.text = text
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
                        raise DeepSeekResponseError(
                            "Completed response contains no public answer or function call",
                            code="provider_empty_response",
                            metrics=metrics,
                        )
                    else:
                        decision = Decision(step=AnswerStep(kind="answer", text=text))
                    decisions = [(decision, None)]
            except (ValidationError, ValueError, KeyError, TypeError) as exc:
                raise DeepSeekResponseError(
                    "Native response contract violated",
                    code="provider_schema_violation",
                    metrics=metrics,
                    invalid_output=raw,
                ) from exc
            stage_boundary = False
            for position, (decision, call_id) in enumerate(decisions):
                refresh_research()
                try:
                    if isinstance(decision, Exception):
                        raise decision
                    step = decision.step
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

                        self.ctx.start_context = recognized_start_context(
                            self.start_request,
                            step.target,
                            self.ctx.research.get("plans", []),
                            saved_plan_results(self.ctx, self.tools.service),
                        )
                        if self.ctx.start_context is None:
                            return self.with_discovery(
                                {
                                    "status": "needs_clarification",
                                    "question": "这次要运行哪份已保存设计？",
                                    "reason": "当前请求没有唯一完整的运行目标。",
                                }
                            )
                        self.ctx.user_run_request = "start"
                        check_start_binding(self.ctx, self.ctx.start_context, self.tools.service)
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
                        # A fresh general-state check can link back to an unchanged
                        # receipt without preventing a later scoped evidence read.
                        mixed_state_read = (
                            isinstance(step, CallStep)
                            and step.name == "research.actions"
                            and step.arguments.get("operation_id") is None
                            and any(
                                isinstance(later, Decision)
                                and isinstance(later.step, CallStep)
                                and later.step.name in self.tools.tools
                                and later.step.name != "research.actions"
                                and self.tools.tools[later.step.name].effect == "read"
                                for later, _ in decisions[position + 1 :]
                            )
                        )
                        result = (
                            self.apply(decision, mixed_state_read=True)
                            if mixed_state_read
                            else self.apply(decision)
                        )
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
                        "diagnostic": str(exc),
                        "instruction": (
                            "Correct the invocation using actual evidence, or explain the missing "
                            "information. Do not repeat or invent an operation."
                        ),
                    }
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
                previous = result.get("previous_observation")
                previous_ref = previous.get("result_ref") if previous else None
                if (
                    previous_ref
                    and previous_ref not in supplied_reads
                    and previous.get("status") == "ok"
                    and self.tools.tools[step.name].effect == "read"
                ):
                    # Dispatch verified this exact read is unchanged, but this
                    # segment has not seen it. The prior receipt is the observation.
                    result = previous
                if result.get("status") in {
                    "error",
                    "invalid_parameters",
                    "unknown_tool",
                }:
                    from grammosaic.assistant.workflows.repair import failure_signature

                    signature = failure_signature(
                        attempts[call_id],
                        result,
                        self.ctx,
                        tools=self.requirements.allowed_tools,
                        skills=self.loaded_parts,
                    )
                    if signature in failures:
                        raise RuntimeError(
                            "no_progress: unchanged invocation repeated the same failure "
                            "without new evidence"
                        )
                    failures.add(signature)
                    if len(decisions) > 1:
                        result["batch"] = {
                            "failed_call": {"call_id": call_id, "name": attempts[call_id]["name"]},
                            "completed_before": [
                                {"call_id": cid, "name": attempts[cid]["name"]}
                                for _, cid in decisions[:position]
                            ],
                            "not_executed_after": [
                                {"call_id": cid, "name": attempts[cid]["name"]}
                                for _, cid in decisions[position + 1 :]
                            ],
                        }
                    self.records.append({"metrics": metrics, "feedback": result})
                    if previous_ref in supplied_reads:
                        result = {
                            **result,
                            "previous_observation": {
                                "result_ref": previous_ref,
                                "earlier_call_id": supplied_reads[previous_ref],
                            },
                        }
                    surface.append_output(call_id, self.handles.encode(result))
                    for _, skipped_id in decisions[position + 1 :]:
                        surface.append_output(
                            skipped_id,
                            {
                                "status": "not_executed",
                                "blocked_by_call_id": call_id,
                                "reason": "An earlier function call failed; "
                                "reconsider its diagnostic.",
                            },
                        )
                    break
                self.records.append({"metrics": metrics, "decision": decision.model_dump()})
                self.observed()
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
                    return self.with_discovery(result)
                if step.kind == "finish" and result.get("disposition") == "continue":
                    stage_boundary = True

                # The same immutable receipt may be reached again after other work.
                # Link only to a body actually delivered in this reading segment.
                ref = result.get("result_ref")
                if (
                    ref
                    and result.get("status") == "ok"
                    and step.kind == "tool"
                    and self.tools.tools[step.name].effect == "read"
                ):
                    if ref in supplied_reads:
                        links_to_earlier_batch |= ref not in batch_reads
                        surface.append_output(
                            call_id,
                            self.handles.encode(
                                {
                                    "status": "ok",
                                    "tool": step.name,
                                    "result_ref": ref,
                                    "earlier_call_id": supplied_reads[ref],
                                    "reading_note": "This exact reading is already present "
                                    "in the earlier tool response in this context.",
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
                if self.ctx.worker_scope is None:
                    feedback = segment_feedback(
                        feedback,
                        context=surface._last_frame,
                        supplied=supplied_content,
                        call_id=call_id if step.kind == "tool" else None,
                        arguments=(
                            self.handles.encode(step.arguments)
                            if step.kind == "tool" and self.tools.tools[step.name].effect != "read"
                            else None
                        ),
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
                surface.append_output(call_id, feedback)
                if (
                    self.ctx.worker_scope is None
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
                # Saving a judgment or report updates shared state within this stage.
                # Only a successful stage delivery closes its reading segment.
                # Keep the full chain for repair or if the retained batch refers to it.
                if (
                    stage_boundary
                    and self.ctx.worker_scope is None
                    and self.ctx.task_id is not None
                    and self.ctx.task_generation is not None
                    and surface.frame.get("memory_reader") == "research.memory"
                    and not links_to_earlier_batch
                    and not self.ctx.unknown_operations
                    and not any(
                        "published" not in batch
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
