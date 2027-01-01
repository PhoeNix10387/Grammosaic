"""The subject of a discussion is a versioned question, independent of the selected tab."""

from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from pydantic import Field
from sqlalchemy import select

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import inquiry
from grammosaic.research.claims import reply_findings
from grammosaic.research.judgment_decisions import append_decision
from grammosaic.research.judgment_state import (
    QuestionApplication,
    QuestionAssessment,
    ResearcherInstruction,
)
from grammosaic.storage import workspace as db


class QuestionLink(Model):
    id: str
    version: int
    text: str  # Caption at delivery. Read current meaning by id, never by matching this string.


class FindingUse(Model):
    action: Literal["apply", "retain", "narrow", "revise", "coexist", "withdraw", "challenge"]
    finding: str | None = Field(
        default=None,
        description=(
            "Apply needs a finding. Revise and coexist need a distinct finding. Use an existing "
            "ID or claim:1 for the first report.claims item. Otherwise null. "
            "Narrow keeps the original finding under the conditions stated in reason."
        ),
    )
    previous: str | None = Field(
        default=None,
        description=(
            "Finding ID under review in the existing question (the parent when branching). "
            "Use null for apply."
        ),
    )
    reason: inquiry.Statement
    instruction: ResearcherInstruction | None = None
    addressed: list[str] = Field(
        default_factory=list, description="Only review causes actually resolved."
    )


class DiscussionUpdate(Model):
    action: Literal["open", "branch", "clarify", "focus"]
    question_id: str | None = Field(
        default=None,
        description=(
            "Existing question or branch parent. "
            "Null uses the discussion focus. Open starts independently."
        ),
    )
    text: inquiry.Statement | None = Field(
        default=None,
        description=(
            "The research question for open/branch/clarify "
            "in the reader's language. Null for focus."
        ),
    )
    clarification: inquiry.Statement | None = Field(
        default=None,
        description=(
            "For an explicit correction of intent: "
            "explain what changed and what earlier work can still show."
        ),
    )
    analysis: inquiry.AnalysisUse | list[inquiry.AnalysisUse] | None = Field(
        default=None,
        description=(
            "Link the existing analysis, its purpose here and the exact table rows or chart. "
            "Use a list for distinct readings, including several uses of the same analysis. "
            "Other links are preserved."
        ),
    )
    judgments: list[FindingUse] = Field(
        default_factory=list,
        description=(
            "Apply each central finding to this question using a saved ID or claim:N in this "
            "reply. Reassess existing uses in question_id only. Linking is not endorsement."
        ),
    )

    def analysis_uses(self):
        if isinstance(self.analysis, list):
            return self.analysis
        return [self.analysis] if self.analysis else []


@dataclass
class DirectionReceipt:
    """Outcome of applying individual links in the answer's transaction."""

    notices: list[str] = field(default_factory=list)
    question_changed: bool = False
    accepted: list[int] = field(default_factory=list)
    analysis_errors: dict[int, str] = field(default_factory=dict)
    finding_errors: dict[int, str] = field(default_factory=dict)
    unchanged: dict[int, str] = field(default_factory=dict)
    claims: dict[str, str] = field(default_factory=dict)

    @property
    def changed(self):
        return self.question_changed or bool(self.accepted)

    @property
    def repairable(self):
        return bool(self.analysis_errors or self.finding_errors)

    def amend(self, update: DiscussionUpdate, index: int, finding: str):
        """A repaired link cannot take the place of a later accepted use."""
        if index not in self.finding_errors:
            return
        use = update.judgments[index - 1]
        for accepted in self.accepted:
            other = update.judgments[accepted - 1]
            if use.previous and use.previous == other.previous:
                return
            if update.action == "branch" and use.action != "apply":
                continue  # New uses belong to the branch, reassessments to the parent.
            if other.action == "apply" and (
                self.claims.get(finding, finding) == self.claims.get(other.finding, other.finding)
            ):
                return
        use.finding = finding


def question_at_send(session, research_id, selected, parent):
    """A selected question is captured on send. Following a reply carries its subject."""
    question_id = selected
    if not question_id and parent:
        link = (parent.payload.get("result") or {}).get("direction") or {}
        question_id = link.get("id") or parent.payload.get("inquiry_id")
    if question_id:
        row = db.InquiryRevisionRow
        if not session.scalar(
            select(row.id)
            .where(
                row.research_id == research_id,
                row.subject_id == question_id,
                row.payload["content"]["kind"].as_string() == "question",
            )
            .limit(1)
        ):
            raise InvalidInputError("这项研究中没有所选问题。")
    return question_id


def question_basis(question, decisions):
    """Read links and effective choices for one question, independent of other uses."""
    from grammosaic.research.judgment_evolution import latest_adoption
    from grammosaic.research.knowledge.adoption import latest as latest_choices
    from grammosaic.research.pairing_authority import question_pairings

    local = [e for e in decisions if getattr(e.decision, "question_id", None) == question.id]
    content = question.content
    value = {
        key: [use.model_dump(mode="json", exclude_none=True) for use in uses]
        for key, uses in (
            ("analyses", content.uses),
            ("evidence_uses", content.evidence_uses),
            ("material_uses", content.material_uses),
        )
        if uses
    }
    if choice := latest_adoption(local):
        value["adopted"] = {
            **choice.decision.model_dump(
                mode="json", include={"analysis_id", "basis", "condition"}, exclude_none=True
            ),
            "reason": choice.reason,
            "by": "user" if choice.by_researcher else choice.origin.actor,
            "decision_id": choice.id,
        }
    if choices := latest_choices(local):
        # A release supersedes an earlier edition for just this purpose. Keep
        # the decision address, leaving the actual file bindings to the reader.
        value["knowledge_choices"] = {
            "read": {"tool": "knowledge.choices", "arguments": {"question_id": question.id}},
            "uses": [
                {
                    "purpose": event.decision.purpose,
                    "decision_id": event.id,
                    "edition_id": event.decision.edition_id,
                    "status": "adopted" if event.decision.edition_id else "released",
                }
                for event in choices.values()
            ],
        }
    if pairings := question_pairings(local, question.id):
        value["pairings"] = pairings
    return value


def question_comparisons(session, research_id, items, question_id):
    """Locate the comparison as recorded. Execution status alone says nothing about its result."""
    from grammosaic.research.study_audit import comparison_run_links, revision_read

    comparisons = [
        item for item in items
        if item.content.kind == "comparison" and item.content.question_id == question_id
    ]
    links = comparison_run_links(session, research_id, comparisons)
    result = []
    for item in comparisons:
        content = item.content
        brief = {
            "id": item.id,
            "version": item.version,
            "name": content.name,
            "question_version": item.compared_question_version,
            "read": revision_read(item),
        }
        if content.record_id:
            brief["record_id"] = content.record_id
        runs = links[item.id, item.version]
        if runs["run_status"]:
            brief.update(runs)
        limitations = [
            {"label": case.label, "limitation": case.limitation}
            for case in content.cases if case.limitation
        ]
        if limitations:
            brief["limitations"] = limitations
        if choice := content.selection:
            brief["selection"] = choice.focus
            if choice.prediction:
                brief["prediction"] = choice.prediction.model_dump(exclude_none=True)
            if choice.unselected:
                brief["unselected"] = choice.unselected
            if item.selection_snapshot and choice.screens:
                brief["screens"] = [
                    {"unit": screen.unit, **facts.model_dump(include={"rows", "not_estimated"})}
                    for screen, facts in zip(
                        choice.screens, item.selection_snapshot.tables, strict=True
                    )
                ]
        result.append(brief)
    return result


def discussion_frame(session, research, task_id, entries, *, decisions=None):
    """Compact, refreshable orientation. No duplicate evidence or graph reconstructed from prose."""
    items = inquiry.current_items(session, research.id)
    questions = {i.id: i for i in items if i.content.kind == "question"}
    task = db.TaskRow
    focus = (
        session.scalar(
            select(task.payload["inquiry_id"].as_string()).where(
                task.id == task_id, task.research_id == research.id
            )
        )
        if task_id
        else None
    )
    if not focus and len(questions) == 1:
        focus = next(iter(questions))
    initial = inquiry.initial_interest(session, research.id)
    reports = list(inquiry.published_reports(session, research.id, entries))
    if not questions and not reports and not initial:
        return {}
    # A different branch can contain an observation worth checking. Advertise
    # the local uses, never import its claims or their decision IDs into focus.
    other_uses = {}
    comparison_counts = Counter(
        item.content.question_id for item in items if item.content.kind == "comparison"
    )
    for entry in entries:
        for use in entry.question_uses:
            if use.question_id != focus and use.status != "history":
                counts = other_uses.setdefault(use.question_id, {})
                counts[use.status] = counts.get(use.status, 0) + 1
    value = {
        "original_interest": initial.text if initial else None,
        "focus": focus,
        "questions": [
            {
                "id": i.id,
                "version": i.version,
                "text": i.content.text,
                **({"finding_counts": other_uses[i.id]} if i.id in other_uses else {}),
                **{
                    name: count for name, count in (
                        ("analysis_links", len(i.content.uses)),
                        ("evidence_links", len(i.content.evidence_uses or [])),
                        ("material_links", len(i.content.material_uses or [])),
                        ("comparison_count", comparison_counts[i.id]),
                    ) if i.id != focus and count
                },
                **({"clarification": i.clarification} if i.clarification else {}),
                **({"related": i.content.related_ids} if i.content.related_ids else {}),
            }
            for i in questions.values()
        ],
    }
    if reports:
        value["reports"] = [
            r.model_dump(include={
                "id", "title", "passages_to_review", "unresolved_passages", "revised_passages"
            })
            for r in reports
            if r.passages_to_review
            or r.unresolved_passages
            or r.revised_passages
            or not focus
            or not r.judgments
            or any(j.question_id == focus for j in r.judgments)
        ]
    current = questions.get(focus)
    if current:
        if comparisons := question_comparisons(session, research.id, items, focus):
            value["comparisons"] = comparisons
        if current.content.concept_ids:
            value["concepts"] = [
                {"name": i.content.name, "definition": i.content.definition}
                for i in items
                if i.id in current.content.concept_ids
            ]
        if decisions is None:
            from grammosaic.research.judgment_evolution import changes

            decisions = changes(session, research.id, question_id=focus)
        value.update(question_basis(current, decisions))
        findings = [
            {
                "id": e.id,
                "decision_id": u.decision_id,
                "by": "user" if u.researcher_confirmed else "assistant",
                **({"proposed_by": e.origin.actor} if e.origin else {}),
                "scope": u.scope_basis,
                **({"scope_limit": u.scope_limit} if u.scope_limit else {}),
                "status": u.status,
                **({"argument_roles": u.argument_roles} if u.evidence_roles else {}),
                "summary": e.summary,
                **({"basis": e.basis} if e.basis else {}),
                **({"comparisons": len(e.key_comparisons)} if e.key_comparisons else {}),
                **({"qualification": e.qualification} if e.qualification else {}),
                **(
                    {"review": [{"id": c.id, "reason": c.reason} for c in u.causes]}
                    if u.causes
                    else {}
                ),
            }
            for e in entries
            for u in e.question_uses
            if u.question_id == focus and u.status != "history"
        ]
        if findings:
            value["findings"] = findings
    return value


def _apply_use(session, study, origin, qid, use, seen, clarified_here, claims):
    finding = use.finding
    if finding and finding.startswith("claim:"):
        if finding not in claims:
            raise InvalidInputError("答复中没有引用的判断。")
        finding = claims[finding]
    if use.action == "apply":
        if not finding or use.previous or use.addressed:
            raise InvalidInputError("请选择要用于本问题的判断。")
        decision = QuestionApplication(kind="apply", question_id=qid, record_id=finding)
    else:
        if not use.previous or use.previous not in seen:
            raise ConflictError("本次未核对该判断在这个问题下的最新状态，已保留原有记录。")
        decision = QuestionAssessment(
            kind=use.action,
            question_id=qid,
            previous_id=seen[use.previous],
            record_id=use.previous,
            resulting_record_id=finding,
            addressed=use.addressed,
        )
    append_decision(
        session, study, decision, use.reason, origin,
        clarified_here=clarified_here, instruction=use.instruction,
    )


def deliver(
    session, service, task, update: DiscussionUpdate | None, seen, receipt: DirectionReceipt
):
    """Only called after checking the live generation, in the transaction saving its answer."""
    study = session.get(db.ResearchRecord, task.research_id)
    chosen = task.payload.get("inquiry_id")
    if update:
        chosen = update.question_id or seen.get("focus")
    if not chosen and not update:
        return None
    origin = service.choice_origin(session, task)
    current = {
        i.id: i for i in inquiry.current_items(session, study.id) if i.content.kind == "question"
    }
    old = current.get(chosen)
    if not update:
        return QuestionLink(id=old.id, version=old.version, text=old.content.text) if old else None
    if update.action == "open":
        old = None
    elif old is None:
        raise ConflictError("需要确认这次讨论对应的研究问题。")
    if old and seen.get("versions", {}).get(old.id) != old.version:
        raise ConflictError("研究者已修改这个问题，答复中的变更未覆盖新版本。")
    new = update.action in {"open", "branch"}
    if update.action != "focus" and not update.text:
        raise InvalidInputError("问题的表述缺失。")
    if update.action == "clarify" and (not update.clarification or not origin.message_event_id):
        raise InvalidInputError("澄清研究意图需要研究者的原话和改变的理由。")
    if new:
        content = inquiry.ResearchQuestion(
            kind="question", text=update.text, related_ids=[old.id] if old else []
        )
    else:
        content = old.content.model_copy(deep=True)
        if update.action == "clarify":
            content.text = update.text
    # A bad pointer to a table must not discard the researcher's change of intent.
    original = {use.key(): use for use in content.uses}
    proposed = update.analysis_uses()
    # A new location or reference population adds a use. Only an exact link
    # replaces its own explanation. Never duplicate a previous question's uses.
    content.uses = list((original | {use.key(): use for use in proposed}).values())

    def save(question):
        if not new and question == old.content and update.action != "clarify":
            return QuestionLink(id=old.id, version=old.version, text=old.content.text)
        saved = inquiry.append_revision(
            session,
            study,
            inquiry.SaveInquiry(
                operation_id=f"reply:{task.id}:{task.generation}",
                subject_id=None if new else old.id,
                expected_version=0 if new else old.version,
                content=question,
                clarification=update.clarification if update.action == "clarify" else None,
            ),
            origin,
            service=service,
        )
        session.flush()
        return QuestionLink(id=saved["id"], version=saved["version"], text=question.text)

    try:
        link = save(content)
    except (InvalidInputError, NotFoundError):
        if not proposed:
            raise
        # Keep the fast batched read above. Only isolate individual addresses
        # on failure, so one bad pointer cannot erase a separate valid use.
        accepted = dict(original)
        for index, use in enumerate(proposed, 1):
            try:
                inquiry.check_analysis_links(session, study, [use], original.values(), service)
                accepted[use.key()] = use
            except (InvalidInputError, NotFoundError) as error:
                receipt.analysis_errors[index] = str(error)
                receipt.notices.append(f"未关联第 {index} 项分析用途。" + str(error))
        if not receipt.analysis_errors:
            raise
        content.uses = list(accepted.values())
        link = save(content)
    receipt.question_changed = new or link.version != old.version
    if update.judgments:
        from grammosaic.research.records import touch

        # append_decision checks each link against the state after preceding successful
        # changes, before inserting it. Storage failures still abort the entire answer.
        receipt.claims = {
            f"claim:{i + 1}": f"task:{task.id}:claim:{i}"
            for i, _ in reply_findings(task.payload.get("result") or {})
        }
        clarified_here = f"{link.id}@{link.version}" if update.action == "clarify" else None
        for index, use in enumerate(update.judgments, start=1):
            qid = old.id if update.action == "branch" and use.action != "apply" else link.id
            try:
                _apply_use(
                    session, study, origin, qid, use,
                    seen.get("decisions", {}).get(qid, {}), clarified_here, receipt.claims,
                )
                receipt.accepted.append(index)
            except (ConflictError, InvalidInputError, NotFoundError) as error:
                scope = "原问题" if qid != link.id else (
                    "新分支" if update.action == "branch" else "本次答复"
                )
                receipt.notices.append(f"未更新{scope}中的第 {index} 项判断。" + str(error))
                if not isinstance(error, ConflictError) and (
                    use.action in {"revise", "coexist"}
                    or (use.action == "apply" and not use.previous and not use.addressed)
                ):
                    receipt.finding_errors[index] = str(error)
                else:
                    receipt.unchanged[index] = str(error)
        if receipt.accepted:
            touch(session, study)
    return link
