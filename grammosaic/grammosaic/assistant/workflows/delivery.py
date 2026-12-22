"""Scientific acceptance and explicit turn outcomes over existing research artifacts."""

from typing import Annotated, Literal

from pydantic import AfterValidator, Field, TypeAdapter, ValidationError

from grammosaic.app.research.contracts import Model
from grammosaic.app.research.discussion_contracts import ResearchObjectReference
from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.contracts import NextStepRecommendation, NextStepText
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.claims import ReplyClaim


class ReviewConcern(Model):
    question: str = Field(min_length=1)
    basis: str = Field(min_length=1, description="Actual evidence or a concrete unavailable source")
    possible_answer_change: str = Field(min_length=1)
    minimal_remedy: str = Field(min_length=1)


class WorkerOutput(Model):
    summary: str = Field(min_length=1)
    actual_read_scope: list[str]
    findings: list[str]
    contrary_evidence: list[str]
    limitations: list[str]
    evidence_refs: list[str]
    requests: list[str]
    review_concerns: list[ReviewConcern] = Field(
        default_factory=list,
        description="Consequential independent review concerns after considering the author's "
        "reasoning; empty when no consequential issue remains. Not a required quota.",
    )


def delivery_text(value: str | None) -> str | None:
    return value if value and value.strip() not in {"", "null"} else None


DeliveryText = Annotated[str | None, AfterValidator(delivery_text)]


class Report(Model):
    text: DeliveryText = None
    claims: list[ReplyClaim] = Field(
        default_factory=list,
        description="Scientific findings worth keeping. Put work progress in the reply text.",
    )
    proposals: list[str] = Field(default_factory=list)
    measurements: list[c.MeasurementAssessment] = Field(default_factory=list)
    literature: list[c.LiteratureSynthesis] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    worker_output: WorkerOutput | None = Field(
        default=None, description="Candidate findings for a bounded Worker task only"
    )


_next_step_reference = TypeAdapter(ResearchObjectReference)


class NextStepDraft(NextStepText):
    references: list[str] = Field(
        default_factory=list,
        description=(
            "Use attachment:1, attachment:2, etc. for exact current attachments in order, "
            "or an issued evidence result_ref with a JSON pointer to an exact research "
            "object reference, for example E1#/data/value/reference. A variables.read definition "
            "handle selects its measurement. Whole code.artifact and code.read handles "
            "select the saved file and run respectively. Use [] when no such "
            "reference applies. Do not construct new IDs, selectors or evidence paths."
        ),
    )


class TaskRequirements(Model):
    requested_output: Literal["report"] | None = None
    background_delivery: bool = False
    variable_read_ids: list[str] = Field(default_factory=list)
    discoverable_tools: list[str] = Field(default_factory=list)
    proposals: bool = False

    measurements: list[str] = Field(default_factory=list)
    literature: bool = False
    allowed_tools: list[str] | None = None


    @property
    def structured_delivery(self) -> bool:
        """Host-assigned scientific deliverables need their full contract from the first call."""
        return any(
            (
                self.background_delivery,
                self.variable_read_ids,
                self.proposals,
                self.measurements,
                self.literature,
            )
        )


class ResearchDelivery:
    """Scientific rules stay together, independent of native response orchestration."""

    def published_questions(self):
        actions = getattr(self.tools.service, "actions", None)
        if actions is None:
            return []
        return [
            item.model_dump(mode="json")
            for item in actions.pending_questions(
                self.ctx.owner, self.ctx.research_id, task_id=self.ctx.task_id
            )
        ]

    def report_schema(self):
        from grammosaic.assistant.tools.native_schema import model_parameters

        schema = model_parameters(Report)
        # The native reply already has a text channel; the host copies it into Report.
        schema["properties"].pop("text")
        definitions = schema.setdefault("$defs", {})
        for name in ("Claim", "ReplyClaim"):
            if name not in definitions:
                continue
            claim_schema = definitions[name]
            for field in ("citation_status", "citation_issues"):
                claim_schema["properties"].pop(field, None)
                if field in claim_schema.get("required", []):
                    claim_schema["required"].remove(field)
        return schema

    def complete(self, report):
        required = self.requirements
        missing = []
        read_items = []
        from grammosaic.assistant.workflows.contracts import DeliveryItem

        for reference, observed in self.ctx.results.items():
            if (
                observed.get("status") != "ok"
                or observed.get("tool") != "workspace.report.generate"
            ):
                continue
            value = observed["data"]["value"]
            if value.get("publication") != "published" or reference in self.ctx.loaded_evidence_refs:
                continue
            read_items.append(
                DeliveryItem(
                    id="report:" + value["report_id"],
                    description="Published research report",
                    state="fulfilled",
                    evidence_refs=[reference],
                )
            )

        claims = [
            *report.claims,
            *(
                claim
                for assessment in report.measurements
                for claim in assessment.definition_differences
            ),
        ]
        cited = {ref.partition("#")[0] for claim in claims for ref in claim.evidence_refs}
        for identity in required.variable_read_ids:
            cited.update(
                ref.partition("#")[0]
                for question in self.published_questions()
                for item in [question, *question["options"]]
                for ref in item["evidence_refs"]
            )
            refs = []
            for ref, evidence in self.ctx.results.items():
                if evidence.get("status") != "ok":
                    continue
                if evidence["tool"] == "variables.read":
                    cards = evidence["data"]["items"]
                else:
                    continue
                if any(card["measurement"]["id"] == identity for card in cards):
                    refs.append(ref)
            fulfilled = bool(set(refs) & cited)
            if not fulfilled:
                missing.append("variable read and citation: " + identity)
            read_items.append(
                DeliveryItem(
                    id="variable-read:" + identity,
                    description="Requested full definition read and cited",
                    state="fulfilled" if fulfilled else "missing",
                    evidence_refs=refs,
                )
            )
        identities = [m.measurement.id for m in report.measurements]
        if len(identities) != len(set(identities)):
            raise ValueError("Duplicate measurement assessment identity")
        if not any(
            (
                report.text,
                report.claims,
                report.measurements,
                report.literature,
                report.proposals,
                self.published_questions(),
                any(item.id.startswith("report:") for item in read_items),
            )
        ):
            missing.append(
                "at least one substantive research artifact; gaps alone are not completion"
            )
        if required.proposals and not report.proposals:
            missing.append("requested proposal")
        for ref in report.proposals:
            if ref not in self.ctx.results or ref in self.ctx.loaded_evidence_refs:
                raise ToolFailure(
                    "invalid_reference", "Select an issued valid proposal receipt for this task"
                )
            self.tools.references(self.ctx, [ref])
            if self.ctx.results[ref]["tool"] not in {
                "workspace.proposal.create",
            }:
                raise ValueError("Proposal reference does not name a committed proposal")
        actual = {m.measurement.id for m in report.measurements}
        missing.extend(f"measurement:{m}" for m in required.measurements if m not in actual)
        if required.literature and not report.literature:
            missing.append("literature synthesis")
        from grammosaic.assistant.workflows.contracts import Delivery, DeliveryItem

        items = read_items
        items.extend(
            DeliveryItem(id=f"artifact:{i}", description=m, state="missing")
            for i, m in enumerate(missing)
        )
        self.delivery = Delivery(
            status="partial" if any(i.state != "fulfilled" for i in items) else "complete",
            items=items,
        )

    def validate_delivery(self, report):
        if self.ctx.worker_scope is not None:
            if report.worker_output is None:
                raise ValueError("Bounded worker delivery requires worker_output")
            for reference in report.worker_output.evidence_refs:
                self.tools.references(self.ctx, [reference])
            from grammosaic.assistant.workflows.contracts import Delivery

            self.delivery = Delivery(status="complete", items=[])
            return {
                **report.model_dump(),
                "text": report.worker_output.summary,
                "delivery": self.delivery.model_dump(),
            }
        for claim in report.claims:
            self.claim(claim)
        # Located claims need actual issued evidence, not invented tool IDs or fake computations.
        if report.measurements:
            service = self.tools.service
            with service.database.session() as session:
                research = service.owned(session, self.ctx.owner, self.ctx.research_id)
                for index, item in enumerate(report.measurements):
                    for field, identities in (
                        ("measurement", [item.measurement.model_dump()]),
                        ("proposed_measurements", [
                            value.model_dump() for value in item.proposed_measurements
                        ]),
                    ):
                        try:
                            service.validate_measurements(research, identities)
                        except ConflictError as error:
                            raise ToolFailure(
                                "invalid_reference",
                                f"finish.report.measurements[{index}].{field} has an invalid, "
                                f"changed or duplicate measurement identity: {identities!r}. "
                                "Use exact saved identities from workspace.read or "
                                "measurement.read. Previously saved materials remain available; "
                                "reuse them instead of rerunning or saving them again.",
                            ) from error
        for item in report.measurements:
            for claim in item.definition_differences:
                self.claim(claim)
        for item in report.literature:
            executed = {
                x["arguments"].get("query")
                for x in self.ctx.trace
                if x["result"]["tool"].startswith("literature.")
            } | {
                value.get("input", {}).get("query")
                for value in self.ctx.results.values()
                if value.get("tool", "").startswith("literature.")
                and value.get("status") in {"ok", "no_matches"}
            }
            for result in self.ctx.results.values():
                if result.get("tool") == "literature.web" and result.get("status") == "ok":
                    action = result.get("input", {}).get("action", {})
                    if action.get("type") == "search":
                        executed.update(action.get("queries") or [])
            if set(item.search_queries) - executed:
                raise ValueError("Synthesis claims searches that were not executed")
            for claim in [*item.claims, *item.disagreements]:
                self.claim(claim)
        self.complete(report)

        def unresolved(value):
            if isinstance(value, dict):
                return value.get("citation_status") == "unresolved" or any(
                    unresolved(v) for v in value.values()
                )
            return isinstance(value, list) and any(unresolved(v) for v in value)

        if unresolved(report.model_dump()):
            from grammosaic.assistant.workflows.contracts import DeliveryItem

            self.delivery.status = "partial"
            self.delivery.items.append(
                DeliveryItem(
                    id="interpretation:references",
                    description="Unresolved explanation citations; completed reads are retained",
                    state="missing",
                )
            )
        return {**report.model_dump(), "delivery": self.delivery.model_dump()}

    def pending_background(self):
        from grammosaic.research.background_work import pending_for_task

        if self.ctx.task_id is None or self.ctx.task_generation is None:
            return []
        return pending_for_task(
            self.tools.service,
            self.ctx.owner,
            self.ctx.research_id,
            self.ctx.task_id,
            self.ctx.task_generation,
            unseen_code_ids=self.pending_code_at_decision,
        )

    def next_step_recommendation(self, draft):
        references = []
        for locator in draft.references:
            try:
                reference = self.next_step_reference(locator)
                references.append(_next_step_reference.validate_python(reference))
            except (NotFoundError, ValidationError):
                continue
            except ToolFailure as error:
                if error.code not in {"invalid_reference", "not_found"}:
                    raise
                continue
        return NextStepRecommendation(
            **draft.model_dump(exclude={"references"}), references=references
        ).model_dump(mode="json")

    def next_step_reference(self, locator):
        if locator.startswith("attachment:"):
            return next(
                (
                    attachment["request"]
                    for number, attachment in enumerate(self.ctx.references, 1)
                    if locator == f"attachment:{number}"
                ),
                None,
            )
        root, separator, pointer = locator.partition("#")
        observed = self.ctx.results.get(root, {})
        if not separator and observed.get("status") == "ok":
            value = (observed.get("data") or {}).get("value") or {}
            if (
                observed.get("tool") == "code.artifact"
                and value.get("run_id")
                and value.get("name")
            ):
                return {"kind": "code", "run_id": value["run_id"], "artifact_name": value["name"]}
            if observed.get("tool") == "code.read" and value.get("id"):
                return {"kind": "code", "run_id": value["id"]}
        reference = self.tools.result(self.ctx, c.ResultInput(result_ref=locator))["value"]
        # A host-issued definition handle selects its exact immutable measurement.
        if (
            observed.get("tool") == "variables.read"
            and pointer.startswith("/data/items/")
            and pointer.removeprefix("/data/items/").isdigit()
            and isinstance(reference, dict)
            and "measurement" in reference
        ):
            return {"kind": "variable", "measurement": reference["measurement"]}
        return reference

    def finish_turn(self, report, disposition, next_steps=(), wait_groups=None):
        from grammosaic.assistant.workflows.contracts import DeliveryItem

        def pending_item(item):
            return DeliveryItem(
                id="pending:" + item["id"],
                description="Original background work awaits delivery",
                state="blocked",
                expected_ids=[item["id"]],
            )

        if self.ctx.worker_scope is not None:
            if disposition == "wait_background":
                pending = self.pending_background()
                if not pending:
                    raise ValueError(
                        "No worker calculation is currently pending. Recheck current work, "
                        "read any completed products and continue the assigned work."
                    )
                return {
                    **report.model_dump(),
                    "disposition": disposition,
                    "status": "in_progress",
                    "delivery": {
                        "status": "partial",
                        "items": [pending_item(item).model_dump() for item in pending],
                    },
                }
            if disposition not in {"answer", "deliver", "blocked"}:
                raise ValueError("Worker returns its bounded findings or an actual block")
            result = self.validate_delivery(report)
            if disposition == "blocked":
                result["delivery"]["status"] = "blocked"
            return {**result, "disposition": disposition, "status": "answered"}

        if getattr(self, "draft_delivery", None) and disposition in {"answer", "deliver"}:
            from grammosaic.app.storage import ReportRow

            with self.tools.service.database.session() as session:
                saved = session.get(ReportRow, self.draft_delivery)
                if saved is not None and saved.payload.get("publication") == "draft":
                    raise ValueError(
                        "Publish the reviewed draft before finishing the original report delivery. "
                        "Use a blocked disposition if a consequential obstacle remains."
                    )

        if disposition == "deliver" and self.current_delegation() is not None:
            raise ValueError(
                "The original research mandate still requires its saved final report. "
                "Save that actual delivery before finish(deliver), or choose answer for a "
                "completed local discussion, continue, an actual wait, or a concrete block."
            )
        if disposition in {"continue", "blocked"} and not (report.text or report.gaps):
            raise ValueError("State the actual stage progress or concrete blocking information")
        if disposition == "wait_researcher" and not any(
            item["blocking"] for item in self.published_questions()
        ):
            raise ValueError("No actual pending blocking question belongs to this discussion")
        if disposition == "deliver" and any(
            item["blocking"] for item in self.published_questions()
        ):
            raise ValueError(
                "A blocking expert question remains pending; choose the actual local answer, "
                "waiting or blocked disposition"
            )
        pending = self.pending_background() if disposition in {"wait_background", "deliver"} else []
        if disposition == "wait_background" and not pending:
            raise ValueError(
                "No background work is currently pending. Recheck current work, "
                "read any completed products and continue the request."
            )
        result = self.validate_delivery(report)
        if (self.requirements.requested_output == "report" and disposition in {"answer", "deliver"}
                and not any(item.id.startswith("report:") for item in self.delivery.items)):
            raise ValueError(
                "The Generate Report action requested a published workbench document. "
                "Save the draft with workspace.report.generate, read it and publish it. "
                "Use blocked if an obstacle prevents publication."
            )
        if (
            disposition == "continue"
            and next_steps
            and report.text
            and self.ctx.task_id is not None
            and self.ctx.task_generation is not None
            and self.delivery.status == "complete"
            and self.current_delegation() is None
            and self.requirements.requested_output != "report"
            and not getattr(self, "draft_delivery", None)
            and not getattr(self, "review_delivery_id", None)
            and not any(item["blocking"] for item in self.published_questions())
            and not self.pending_background()
        ):
            # An editable next request marks an already delivered bounded turn.
            disposition = "answer"
        if disposition == "continue":
            self.emit(
                "progress", {"text": report.text or "阶段研究记录已保存", "disposition": "continue"}
            )
            return {**result, "disposition": "continue", "status": "in_progress"}
        if disposition == "blocked":
            self.delivery.status = "blocked"
        if pending:
            self.delivery.status = "partial"
            self.delivery.items.extend(pending_item(item) for item in pending)
            if disposition == "wait_background" and wait_groups:
                from grammosaic.research.background_work import group_calculations

                self.delivery.wait_groups = group_calculations(wait_groups, pending)
        result = {**result, "disposition": disposition, "delivery": self.delivery.model_dump()}
        if (
            next_steps
            and disposition in {"answer", "deliver", "blocked"}
            and self.current_delegation() is None
        ):
            result["next_steps"] = [self.next_step_recommendation(draft) for draft in next_steps]
        return self.with_questions(result)

    def with_questions(self, result):
        if result.get("disposition") != "wait_researcher":
            return result
        questions = [item for item in self.published_questions() if item["blocking"]]
        if not questions:
            return result
        return {
            **result,
            "status": "needs_clarification",
            "question": questions[-1]["question"],
            "disposition": "wait_researcher",
        }

    def claim(self, claim):
        self.tools.validate_claim(self.ctx, claim)
