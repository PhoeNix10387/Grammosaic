"""Scientific acceptance and explicit turn outcomes over existing research artifacts."""

from typing import Annotated, Literal

from pydantic import AfterValidator, Field, TypeAdapter, ValidationError

from grammosaic.app.evidence.references import resolve
from grammosaic.app.research.contracts import Model
from grammosaic.app.research.discussion_contracts import ResearchObjectReference
from grammosaic.assistant.relationship_versions import contrast_names as original_contrast_names
from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.handlers.analysis import FrozenInput
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.comparison_delivery import (
    cited_comparison_refs,
    comparison_items,
)
from grammosaic.assistant.workflows.contracts import NextStepRecommendation, NextStepText
from grammosaic.assistant.workflows.frozen_reviews import support_item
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
    analysis_gaps: list[c.FactExplanation] = Field(default_factory=list)
    result_interpretations: list[c.ResultInterpretation] = Field(default_factory=list)
    plan_reviews: list[c.PlanReview] = Field(default_factory=list)
    proposals: list[str] = Field(default_factory=list)
    measurements: list[c.MeasurementAssessment] = Field(default_factory=list)
    literature: list[c.LiteratureSynthesis] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    fit_executed: Literal[False] = False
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
            "handle selects its exact versioned measurement. A whole analysis.result handle selects that saved fit. Use [] when no such "
            "reference applies. Do not construct new IDs, selectors or evidence paths."
        ),
    )


class RequiredInput(FrozenInput):
    """Host-only delivery binding; the model requests an input by its job handle."""

    input_id: str


class TaskRequirements(Model):
    requested_output: Literal["report"] | None = None
    background_delivery: bool = False
    variable_read_ids: list[str] = Field(default_factory=list)
    discoverable_tools: list[str] = Field(default_factory=list)
    controlled_analysis_facts: bool = False
    """Host-owned acceptance criteria, never weakened by a model decision."""

    comparison_group: dict | None = None
    result_ids: list[str] = Field(default_factory=list)
    plan_ids: list[str] = Field(default_factory=list)
    input_bindings: list[RequiredInput] = Field(default_factory=list)
    proposals: bool = False

    measurements: list[str] = Field(default_factory=list)
    literature: bool = False
    allowed_tools: list[str] | None = None


    @property
    def structured_delivery(self) -> bool:
        """Host-assigned scientific deliverables need their full contract from the first call."""
        return any((
            self.background_delivery, self.comparison_group, self.variable_read_ids,
            self.controlled_analysis_facts, self.result_ids, self.plan_ids, self.input_bindings,
            self.proposals, self.measurements, self.literature,
        ))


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
        # Only the execution service can attest that a fit occurred.
        schema["properties"].pop("fit_executed")
        # The native reply already has a text channel; the host copies it into Report.
        schema["properties"].pop("text")
        definitions = schema.setdefault("$defs", {})
        for name in ("Claim", "ReplyClaim"):
            claim_schema = definitions[name]
            for field in ("citation_status", "citation_issues"):
                claim_schema["properties"].pop(field, None)
                if field in claim_schema.get("required", []):
                    claim_schema["required"].remove(field)
        interpretation = definitions["ResultInterpretation"]
        interpretation["properties"]["fact_refs"]["minItems"] = 1
        interpretation["required"] = list(dict.fromkeys([*interpretation["required"], "fact_refs"]))
        return schema

    def complete(self, report):
        required = self.requirements
        missing = []
        read_items = []
        from grammosaic.assistant.workflows.contracts import DeliveryItem

        saved_results = set()
        for reference, observed in self.ctx.results.items():
            if (
                observed.get("status") != "ok"
                or observed.get("tool") != "workspace.report.generate"
            ):
                continue
            value = observed["data"]["value"]
            if value.get("publication") != "published" or reference in self.ctx.loaded_evidence_refs:
                continue
            identities = set(value.get("fulfilled_result_ids", []))
            saved_results.update(identities)
            read_items.append(
                DeliveryItem(
                    id="report:" + value["report_id"],
                    description="Published research report",
                    state="fulfilled",
                    evidence_refs=[reference],
                )
            )

        recorded, recorded_items = self.saved_record_deliveries(required.result_ids)
        saved_results.update(recorded)
        read_items.extend(recorded_items)
        claims = [
            *report.claims,
            *(claim for item in report.result_interpretations for claim in item.claims),
            *(claim for item in report.plan_reviews for claim in item.claims),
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
        for field, ref_key, tool, required_ids in (
            ("result_interpretations", "result_ref", "analysis.result", required.result_ids),
            ("plan_reviews", "plan_ref", "analysis.plan", required.plan_ids),
        ):
            seen = []
            for index, item in enumerate(getattr(report, field)):
                ref = getattr(item, ref_key)
                try:
                    self.tools.references(self.ctx, [ref])
                except ToolFailure as error:
                    if error.code != "invalid_reference":
                        raise
                    raise ToolFailure(
                        error.code,
                        f"finish.report.{field}[{index}].{ref_key}={ref!r} "
                        f"must identify a successful {tool} read. "
                        "Use claims for findings based on saved tables or code; "
                        "omit this analysis entry if that analysis was not executed.",
                    ) from error
                evidence = self.ctx.results[ref]
                if evidence["tool"] != tool:
                    raise ValueError(
                        f"Wrong analysis evidence kind in finish.report.{field}[{index}]."
                        f"{ref_key}: {ref!r} was issued by {evidence['tool']}, expected {tool}. "
                        "Use claims for findings based on saved tables or code."
                    )
                data = evidence["data"]["value"]
                identity = (
                    evidence["input"]["result_id"]
                    if tool == "analysis.result"
                    else data["plan"]["id"]
                )
                if (required_ids and identity not in required_ids) or identity in seen:
                    raise ValueError("Analysis artifact outside explicit task focus or duplicated")
                seen.append(identity)
                if tool == "analysis.result":
                    from grammosaic.assistant.workflows.result_reading import fact_ids

                    if not item.fact_refs:
                        raise ValueError("Result interpretation must bind issued analysis facts")
                    facts = fact_ids(data, ref)
                    if set(item.fact_refs) - facts:
                        raise ValueError("Unknown analysis fact reference")
                    for explanation in [*item.caveats, *report.analysis_gaps]:
                        if not set(explanation.fact_refs) <= facts:
                            raise ValueError("Unknown or foreign analysis fact reference")
                    for claim in item.claims:
                        if claim.basis != "program_fact" and (
                            not set(claim.analysis_fact_refs) <= facts
                        ):
                            raise ValueError(
                                "Every interpretation claim must bind issued analysis facts"
                            )
                if tool == "analysis.result":
                    names = set(original_contrast_names(data))
                    if set(item.contrast_names) - names:
                        raise ValueError("Invented numerical contrast")
                for claim in item.claims:
                    if tool == "analysis.plan":
                        for fact_ref in claim.analysis_fact_refs:
                            try:
                                resolve(self.ctx.results, fact_ref)
                            except (KeyError, IndexError, TypeError, ValueError) as exc:
                                raise ValueError("Invalid located review fact reference") from exc
                    self.claim(claim)
            covered = saved_results if tool == "analysis.result" else set()
            if tool == "analysis.result" and required.comparison_group:
                read_items.extend(
                    comparison_items(
                        required.comparison_group,
                        cited_comparison_refs(report.model_dump()),
                        {
                            ref: value
                            for ref, value in self.ctx.results.items()
                            if ref not in self.ctx.loaded_evidence_refs
                        },
                    )
                )
            elif set(required_ids) - set(seen) - covered:
                missing.append(field)

        input_items = read_items
        from grammosaic.assistant.workflows.contracts import DeliveryItem

        for raw in required.input_bindings:
            binding = RequiredInput.model_validate(raw, strict=True)
            matched = []
            for ref, evidence in self.ctx.results.items():
                if evidence.get("status") != "ok" or evidence.get("tool") != "analysis.input":
                    continue
                value = evidence["data"]["value"]
                if (
                    value["job"]["id"] == binding.input_job_id
                    and value["value"]["input_id"] == binding.input_id
                ):
                    matched.append(ref)
            cited = set()
            for review in report.plan_reviews:
                for claim in review.claims:
                    for reference in [*claim.evidence_refs, *claim.analysis_fact_refs]:
                        try:
                            resolve(self.ctx.results, reference)
                        except (KeyError, IndexError, TypeError, ValueError):
                            continue
                        cited.add(reference.partition("#")[0])
            fulfilled = bool(set(matched) & cited)
            if not fulfilled:
                missing.append("ready input read and cited review: " + binding.input_job_id)
            input_items.append(
                DeliveryItem(
                    id=f"input:{binding.input_job_id}:{binding.input_id}",
                    description="Frozen ready input read and bound to its plan review",
                    state="fulfilled" if fulfilled else "missing",
                    evidence_refs=matched,
                )
            )
        for review in report.plan_reviews:
            evidence = self.ctx.results[review.plan_ref]
            value = evidence["data"]["value"]
            if value.get("version") == "relationship-plan-evidence-v1":
                input_items.append(support_item(value["plan"], self.ctx.results))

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
                report.result_interpretations,
                report.plan_reviews,
                self.published_questions(),
                saved_results.intersection(required.result_ids),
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
                "workspace.plan.save",
            }:
                raise ValueError("Proposal reference does not name a committed proposal")
        actual = {m.measurement.id for m in report.measurements}
        missing.extend(f"measurement:{m}" for m in required.measurements if m not in actual)
        if required.literature and not report.literature:
            missing.append("literature synthesis")
        from grammosaic.assistant.workflows.contracts import Delivery, DeliveryItem

        items = []
        items.extend(input_items)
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

    def saved_record_deliveries(self, required_ids):
        """Only current shared findings, bound to the actual read result, satisfy delivery."""
        from grammosaic.assistant.workflows.contracts import DeliveryItem
        from grammosaic.research.memory_contracts import record_reading
        from grammosaic.research.records import read

        covered, items = set(), []
        if not required_ids:
            return covered, items
        record_receipts = {}
        for ref, observed in self.ctx.results.items():
            if observed.get("status") != "ok" or observed.get("tool") not in {
                "research.record.save",
                "research.record.read",
            }:
                continue
            identity = observed["data"]["value"]["id"]
            record_receipts.setdefault(identity, []).append(ref)
        for identity, record_refs in record_receipts.items():
            try:
                entry = read(self.tools.service, self.ctx.owner, self.ctx.research_id, identity)
            except NotFoundError:
                continue
            if record_reading(entry) != "current" or entry.superseded_by:
                continue
            targets = {target.id for target in entry.targets if target.kind == "result"}
            result_refs = []
            for result_ref, evidence in self.ctx.results.items():
                if evidence.get("status") != "ok" or evidence.get("tool") != "analysis.result":
                    continue
                binding = evidence.get("data", {}).get("binding") or {}
                result_id = evidence.get("input", {}).get("result_id")
                if result_id not in required_ids or binding.get("analysis_result") != result_id:
                    continue
                if not targets.intersection({result_id, binding.get("analysis_content_result_id")}):
                    continue
                fields = (
                    "analysis_contract",
                    "analysis_plan",
                    "analysis_revision",
                    "analysis_input_job",
                    "analysis_input_id",
                    "analysis_result",
                    "analysis_content_result_id",
                )
                if not any(
                    all(getattr(original, key) == binding.get(key) for key in fields)
                    for original in entry.bindings
                ):
                    continue
                covered.add(result_id)
                result_refs.append(result_ref)
            if result_refs:
                items.append(
                    DeliveryItem(
                        id="record:" + entry.id,
                        description="Shared finding explains the original read result",
                        state="fulfilled",
                        evidence_refs=[*record_refs, *result_refs],
                    )
                )
        return covered, items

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
        if (
            not separator
            and observed.get("tool") == "analysis.result"
            and observed.get("status") == "ok"
        ):
            binding = observed["data"].get("binding") or {}
            if all(
                binding.get(k)
                for k in ("analysis_result", "analysis_input_id", "analysis_content_result_id")
            ):
                return {
                    "kind": "result",
                    "result_handle": binding["analysis_result"],
                    "input_id": binding["analysis_input_id"],
                    "content_result_id": binding["analysis_content_result_id"],
                }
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

    def finish_turn(self, report, disposition, next_steps=()):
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
