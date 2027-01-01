"""Research questions, their uses of work and the meanings of measurements."""

from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import func, select, text, true, tuple_
from sqlalchemy.orm import aliased

from grammosaic.data.measurements.models import ContentReference
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.comparison_links import (
    ComparisonRun,
    ResearchComparison,
    bind_comparison,
    comparison_runs,
)
from grammosaic.research.exploration_choices import PriorDelivery, SelectionSnapshot, snapshot
from grammosaic.research.inquiry_graph import GraphFinding, graph_findings
from grammosaic.research.naming import display_title
from grammosaic.research.objects import ChoiceOrigin, CodeSelection, MarkIds, Operation, RowIndices
from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
from grammosaic.research.question_evidence import QuestionEvidence, validate_evidence_uses
from grammosaic.research.question_materials import QuestionMaterial, check_links
from grammosaic.research.report_editions import ReportEditionRef
from grammosaic.research.report_evidence import evidence_updates, report_origin, visible_report
from grammosaic.storage import workspace as s

Statement = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class AnalysisFile(Model):
    run_id: str
    artifact_name: str


class AnalysisReading(CodeSelection):
    """A particular table, chart, or selection within the analysis."""

    artifact_name: str = Field(min_length=1)
    row_indices: RowIndices | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None
    )
    selection_ids: MarkIds | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None
    )

    @model_validator(mode="after")
    def original_rows(self):
        if self.row_indices and not self.artifact_name.lower().endswith(".csv"):
            raise ValueError("Table indices address original CSV records.")
        return self


class AnalysisUse(Model):
    analysis_id: str
    purpose: Statement
    role: Literal["support", "check", "limit", "reference", "challenge", "subject"] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "Role in this question only. Use subject for a result to explain, "
            "reference for a comparison starting point. Omit if undetermined."
        ),
    )
    table: AnalysisReading | None = Field(
        default=None,
        description=(
            "Original table or chart for this purpose. Preserve the original zero-based CSV "
            "record indices or mark IDs and member reference set, if applicable."
        ),
    )

    def anchor(self):
        return self.analysis_id, self.table.key() if self.table else None

    def key(self):
        return *self.anchor(), self.role


class QuestionReading(Model):
    """An assistant can reopen an issued use without transcribing its entire population."""

    kind: Literal["question_use"]
    question_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    use_index: int = Field(ge=0)

    def target(self, service, owner, research_id):
        row = s.InquiryRevisionRow
        with service.database.session() as session:
            service.require_owner(session, owner, research_id)
            reading = session.scalar(
                select(row.payload["content"]["uses"][self.use_index]["table"]).where(
                    row.research_id == research_id,
                    row.subject_id == self.question_id,
                    row.version == self.version,
                    row.payload["content"]["kind"].as_string() == "question",
                )
            )
        if not reading:
            raise NotFoundError("这个问题版本没有指定的图表用途。请回到问题核对所引证据。")
        return AnalysisReading.model_validate(reading).target()


class ResearchQuestion(Model):
    kind: Literal["question"]
    text: Statement
    related_ids: list[str] = Field(default_factory=list)
    concept_ids: list[str] = Field(default_factory=list)
    uses: list[AnalysisUse] = Field(default_factory=list)
    evidence_uses: list[QuestionEvidence] | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="Direct evidence outside an analysis. Omit to retain; [] to unlink all.",
    )
    material_uses: list[QuestionMaterial] | None = Field(
        default=None, exclude_if=lambda uses: uses is None,
        description="One adopted version per material in this question. Pass [] to unlink all.",
    )

    @model_validator(mode="after")
    def distinct_links(self):
        for ids in (self.related_ids, self.concept_ids, [use.key() for use in self.uses]):
            if len(set(ids)) != len(ids):
                raise ValueError("Duplicate link in question")
        links = self.material_uses or []
        versions = {(use.adoption.id, use.adoption.digest) for use in links}
        adopted = [use.adoption.id for use in links if use.role == "adopted"]
        if len(versions) != len(links) or len(set(adopted)) != len(adopted):
            raise ValueError("同一个问题中，每份材料只能采用一个版本。其他版本可列为备选。")
        return self


class MeasurementUse(Model):
    measurement: ContentReference
    rationale: Statement
    scope: Statement
    limitation: Statement | None = None


class ResearchConcept(Model):
    kind: Literal["concept"]
    name: Statement
    definition: Statement
    readings: list[MeasurementUse] = Field(default_factory=list)

    @model_validator(mode="after")
    def distinct_measurements(self):
        if len({(r.measurement.id, r.measurement.digest) for r in self.readings}) != len(
            self.readings
        ):
            raise ValueError("Duplicate measurement version in concept")
        return self


InquiryContent = Annotated[ResearchQuestion | ResearchConcept | ResearchComparison, Field(discriminator="kind")]


class SaveInquiry(Operation):
    subject_id: str | None = None
    expected_version: int = Field(default=0, ge=0)
    content: InquiryContent
    clarification: Statement | None = Field(
        default=None,
        description="Reason only when correcting the intended question, not for wording or layout.",
    )


class InquiryItem(Model):
    compared_question_version: int | None = Field(default=None, exclude_if=lambda v: v is None)
    selection_snapshot: SelectionSnapshot | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    prior_delivery: PriorDelivery | None = Field(default=None, exclude_if=lambda v: v is None)
    clarification: str | None = Field(default=None, exclude_if=lambda value: value is None)
    id: str
    version: int
    content: InquiryContent
    origin: ChoiceOrigin
    updated_at: str


class InitialInterest(Model):
    text: str
    message_event_id: int | None = None


class InquiryFigure(AnalysisFile):
    title: str


class InquiryAnalysis(Model):
    id: str
    title: str
    tables: list[AnalysisFile]
    figures: list[InquiryFigure] = Field(default_factory=list, exclude_if=lambda v: not v)


class InquiryMeasurement(Model):
    measurement: ContentReference
    name: str


class PublishedUse(Model):
    record_id: str
    question_id: str | None = None
    use: Literal["current", "historical"]


class InquiryReport(Model):
    id: str
    title: str
    edition: ReportEditionRef | None = Field(default=None, exclude_if=lambda v: v is None)
    task_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    judgments: list[PublishedUse] = Field(default_factory=list, exclude_if=lambda v: not v)
    passages_to_review: int = 0
    unresolved_passages: int = Field(default_factory=int, exclude_if=lambda n: not n)
    revised_passages: int = Field(default_factory=int, exclude_if=lambda n: not n)


def delivered_links(session, research_id, *, work=None):
    """Each edition has one address. Only sealed links establish a use of a finding."""
    from grammosaic.research.report_judgments import DeliveredCitations
    row, task = s.ReportRow, s.TaskRow
    query = (
        select(
            row.id, row.payload["title"].as_string(), task.id, row.payload["edition"],
            row.payload["materials"]["judgment_citations"],
        )
        .select_from(row)
        .outerjoin(task, report_origin())
        .where(row.research_id == research_id, visible_report())
    )
    edition = row.payload["edition"]
    if work:
        query = query.where(edition["work_id"].as_string() == work.work_id).order_by(
            edition["number"].as_integer().desc()
        )
    query = query.order_by(
        func.coalesce(
            edition["delivered_at"].as_string(), row.payload["created_at"].as_string()
        ).desc(),
        row.id.desc(),
    )
    reader = DeliveredCitations(session, research_id)
    for identity, title, task_id, version, raw in session.execute(query):
        yield identity, title, task_id, ReportEditionRef.project(version), reader.read(raw, task_id)


def published_reports(session, research_id, entries):
    from grammosaic.research.report_judgments import affected_passages, judgment_updates
    direct = evidence_updates(session, research_id)
    for identity, title, task_id, edition, citations in delivered_links(session, research_id):
        uses = dict.fromkeys((c.record_id, c.question_id, c.use) for c in citations)
        passages = affected_passages(
            judgment_updates(citations, entries) if citations else {}, direct.get(identity)
        )
        states = [p.status for p in passages.values()]
        yield InquiryReport(
            id=identity, title=title, task_id=task_id, edition=edition,
            passages_to_review=states.count("review"),
            unresolved_passages=states.count("unresolved"),
            revised_passages=states.count("revised") + states.count("retired"),
            judgments=[
                PublishedUse(record_id=rid, question_id=qid, use=use)
                for rid, qid, use in uses
            ],
        )


class InquiryOverview(Model):
    title: str | None = Field(default=None, exclude_if=lambda value: value is None)
    interest: InitialInterest | None
    items: list[InquiryItem]
    comparison_runs: list[ComparisonRun] = Field(default_factory=list, exclude_if=lambda v: not v)
    analyses: list[InquiryAnalysis]
    reports: list[InquiryReport] = Field(default_factory=list, exclude_if=lambda v: not v)
    findings: list[GraphFinding] = Field(default_factory=list, exclude_if=lambda v: not v)
    measurements: list[InquiryMeasurement]
    judgment_questions: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    pending_questions: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)


def initial_interest(session, research_id):
    from grammosaic.research.user_messages import USER_INPUT_SOURCES, request_event_id

    # A retry may have no new input, and a later supplement has its own
    # input. Read only messages bound to a live turn or one of its attempts.
    event, task, attempt = s.EventRow, s.TaskRow, s.AttemptRow
    bound_attempt = (
        select(attempt.task_id)
        .where(
            attempt.task_id == task.id,
            attempt.generation == event.generation,
            attempt.payload["user_message_event_id"].as_integer() == event.id,
        )
        .exists()
    )
    source = event.payload["data"]["source"].as_string()
    first = session.execute(
        select(event.id, event.payload["data"]["text"].as_string(), source)
        .select_from(task)
        .join(event, event.task_id == task.id)
        .where(
            task.research_id == research_id,
            func.coalesce(task.payload["withdrawn"].as_boolean(), False).is_(False),
            (event.id == request_event_id()) | bound_attempt,
            event.payload["kind"].as_string() == "message",
            event.payload["data"]["role"].as_string() == "user",
            source.in_(USER_INPUT_SOURCES),
        )
        .order_by(event.id)
        .limit(1)
    ).first()
    if first and first[2] == "initial_question":
        return InitialInterest(text=first[1], message_event_id=first[0])
    # Research can also start without an assistant turn.
    revision = s.RevisionRecord
    question = session.scalar(
        select(revision.payload["research"]["question"].as_string())
        .where(revision.research_id == research_id)
        .order_by(revision.version)
        .limit(1)
    )
    if question and question.strip():
        return InitialInterest(text=question)
    # A blank desk can receive its first question after files have been uploaded.
    return InitialInterest(text=first[1], message_event_id=first[0]) if first else None


def visible_revision():
    """A withdrawn version keeps only its address so old readers cannot identify a later edit."""
    return s.InquiryRevisionRow.payload["content"]["kind"].as_string().is_not(None)


def _item(row):
    return InquiryItem(id=row.subject_id, version=row.version, **row.payload)


def current_items(session, research_id):
    """Keep the latest explanation when a question is relabeled or an analysis is linked.

    Only this reading inherits context. Versions and change detection use the original
    event, so the same correction cannot open another review.
    """
    row = s.InquiryRevisionRow
    correction = aliased(row)
    latest = (
        select(
            row.subject_id,
            func.max(row.version).label("version"),
            func.max(row.version)
            .filter(row.payload["clarification"].as_string().is_not(None))
            .label("corrected"),
            func.min(row.payload["updated_at"].as_string()).label("created"),
        )
        .where(row.research_id == research_id, visible_revision())
        .group_by(row.subject_id)
        .subquery()
    )
    items = []
    for value, explanation in session.execute(
        select(row, correction.payload["clarification"].as_string())
        .join(latest, (row.subject_id == latest.c.subject_id) & (row.version == latest.c.version))
        .outerjoin(
            correction,
            (correction.research_id == research_id)
            & (correction.subject_id == row.subject_id)
            & (correction.version == latest.c.corrected),
        )
        .where(row.research_id == research_id)
        .order_by(latest.c.created, row.subject_id)
    ):
        item = _item(value)
        item.clarification = explanation
        items.append(item)
    return items


def versions(service, owner, research_id, subject_id):
    row = s.InquiryRevisionRow
    with service.database.session() as session:
        service.owned(session, owner, research_id)
        result = [
            _item(value)
            for value in session.scalars(
                select(row)
                .where(
                    row.research_id == research_id, row.subject_id == subject_id, visible_revision()
                )
                .order_by(row.version.desc())
            )
        ]
        if not result:
            raise NotFoundError("当前研究中找不到该问题、概念或比较。")
        return result


def measurement_options(session, record):
    """Use exact definitions on the shelf or frozen with samples. Never read member pages."""
    options = {}
    # Resolve only the versions in use. A second material may use another revision
    # of the same definition, and earlier adoptions are not current choices.
    selected = {
        (item["id"], ref["digest"]): item
        for item in record.payload.get("materials", [])
        if (ref := item.get("adoption")) and ref["id"] == item["id"]
    }
    if selected:
        row = s.MeasurementAdoptionContentRow
        definitions = {
            (item_id, digest): (identity, version)
            for item_id, digest, identity, version in session.execute(
                select(
                    row.material_id,
                    row.digest,
                    func.json_extract(row.payload, "$.measurement.id"),
                    func.json_extract(row.payload, "$.measurement.digest"),
                ).where(
                    row.research_id == record.id,
                    tuple_(row.material_id, row.digest).in_(list(selected)),
                )
            )
        }
        for ref, item in selected.items():
            if (key := definitions.get(ref)) and key[0] == item["measurement"]["id"]:
                options[key] = item.get("name") or key[0]
    sample = s.CommonSampleRow
    column = func.json_each(sample.basis, "$.columns").table_valued("value")
    for identity, digest, label in session.execute(
        select(
            *(
                func.json_extract(column.c.value, path)
                for path in ("$.definition.id", "$.definition.digest", "$.name")
            )
        )
        .select_from(sample)
        .join(column, true())
        .where(sample.research_id == record.id)
        .distinct()
    ):
        if identity and digest:
            options.setdefault((identity, digest), label or identity)
    return [
        InquiryMeasurement(measurement=ContentReference(id=identity, digest=digest), name=label)
        for (identity, digest), label in options.items()
    ]


def overview(session, record, files=None, *, entries=None):
    if files is None:
        from grammosaic.research.delivery import _code_directory, _code_product_label

        files = {
            (run, view["name"]): (label, view["category"])
            for run, _, _, views, _, _ in _code_directory(
                session, record.id, require_task=False, include_readable_files=True
            )
            for view in views or []
            if (label := _code_product_label(view))
        }
    by_run = {}
    figures = {}
    for (run_id, name), (title, category) in files.items():
        if category == "figure":
            figures.setdefault(run_id, []).append(
                InquiryFigure(run_id=run_id, artifact_name=name, title=title)
            )
        if category == "table":
            by_run.setdefault(run_id, []).append(AnalysisFile(run_id=run_id, artifact_name=name))
    changes = s.JudgmentChangeRow
    question_id = changes.payload["decision"]["question_id"].as_string()
    linked = list(
        session.scalars(
            select(question_id)
            .distinct()
            .where(changes.research_id == record.id, question_id.is_not(None))
            .order_by(question_id)
        )
    )
    if entries is None:
        from grammosaic.research.records import read_records

        entries = read_records(session, record, include_citations=True)
    items = current_items(session, record.id)
    return InquiryOverview(
        title=display_title(record.payload),
        findings=list(graph_findings(
            record.payload.get("analyses", []), entries,
            grouped=any(i.content.kind == "question" for i in items),
        )),
        judgment_questions=linked,
        pending_questions=sorted(
            {
                use.question_id
                for entry in entries or ()
                for use in entry.question_uses
                if use.status == "pending"
            }
        ),
        interest=initial_interest(session, record.id),
        items=items,
        comparison_runs=comparison_runs(session, record, items),
        reports=list(published_reports(session, record.id, entries)),
        analyses=[
            InquiryAnalysis(
                id=a["id"],
                title=a["title"],
                figures=[f for run in a["code_run_ids"] for f in figures.get(run, [])],
                tables=[t for run in a["code_run_ids"] for t in by_run.get(run, [])],
            )
            for a in record.payload.get("analyses", [])
        ],
        measurements=measurement_options(session, record),
    )


def _check_links(session, record, subject_id, content, prior, *, service):
    if isinstance(content, ResearchConcept):
        previous = (
            {(r.measurement.id, r.measurement.digest) for r in prior.readings} if prior else set()
        )
        added = {(r.measurement.id, r.measurement.digest) for r in content.readings} - previous
        if added and not added <= {
            (r.measurement.id, r.measurement.digest) for r in measurement_options(session, record)
        }:
            raise InvalidInputError("请使用这项研究中已保存的测量版本。")
        return

    check_links(
        session, record, content.material_uses or [], prior.material_uses or [] if prior else []
    )
    validate_evidence_uses(
        service, record, content.evidence_uses, prior.evidence_uses if prior else None
    )
    links = {
        key: "question"
        for key in set(content.related_ids) - set(prior.related_ids if prior else [])
    }
    links.update(
        {
            key: "concept"
            for key in set(content.concept_ids) - set(prior.concept_ids if prior else [])
        }
    )
    if subject_id in content.related_ids or set(content.concept_ids).intersection(
        content.related_ids
    ):
        raise InvalidInputError("请选择另一项研究问题作为关联。")
    if links:
        row = s.InquiryRevisionRow
        found = dict(
            session.execute(
                select(row.subject_id, row.payload["content"]["kind"].as_string())
                .where(row.research_id == record.id, row.subject_id.in_(links), visible_revision())
                .distinct()
            ).all()
        )
        if found != links:
            raise InvalidInputError("问题或概念不属于当前研究，或关联的类型不符。")

    check_analysis_links(session, record, content.uses, prior.uses if prior else (), service)


def check_analysis_links(session, record, uses, prior, service):
    from grammosaic.research import analyses
    from grammosaic.research.code_views import verify_selections
    from grammosaic.research.delivery import _code_directory, _code_product_label

    # A label or a change of purpose doesn't change the location. Never check one
    # of several uses by means of another reference to the same analysis.
    previous = {use.anchor() for use in prior}
    needed = set()
    targets = []
    for use in uses:
        anchor = use.anchor()
        if anchor in previous:
            continue
        previous.add(anchor)
        analysis = analyses.get(record, use.analysis_id)
        if use.table:
            if use.table.run_id not in analysis["code_run_ids"]:
                raise InvalidInputError("所选图表不属于这项分析。")
            needed.add((use.table.run_id, use.table.artifact_name))
            targets.append(use.table.target())
    if needed:
        for run_id, _, _, views, _, _ in _code_directory(
            session,
            record.id,
            require_task=False,
            include_readable_files=True,
            run_ids={run for run, _ in needed},
        ):
            for view in views or []:
                if view["category"] in {"table", "figure"} and _code_product_label(view):
                    needed.discard((run_id, view["name"]))
        if needed:
            raise InvalidInputError("这次运行没有可查看的对应图表。")
        try:
            verify_selections(service, record, targets)
        except ConflictError as error:
            # A rejected address must not discard a clarification in the same reply.
            raise InvalidInputError(str(error)) from error


def append_revision(session, record, command: SaveInquiry, origin: ChoiceOrigin, *, service):
    """Append in the caller's owned write transaction, including a reply's atomic delivery."""
    from grammosaic.platform.time import utc_now_iso

    content = command.content
    key = command.subject_id
    row = s.InquiryRevisionRow
    prior = None
    latest = 0
    if key is not None:
        subject = (row.research_id == record.id, row.subject_id == key)
        latest = session.scalar(select(func.max(row.version)).where(*subject)) or 0
        last = session.scalar(
            select(row).where(*subject, visible_revision()).order_by(row.version.desc()).limit(1)
        )
        if last is None:
            raise NotFoundError("当前研究中找不到该问题、概念或比较。")
        prior = _item(last)
        if prior.content.kind != content.kind:
            raise InvalidInputError("不能更改已保存内容的类型。")
    else:
        key = f"{content.kind}:{uuid4().hex}"
    if command.expected_version != (prior.version if prior else 0):
        raise ConflictError("这项内容已有新版本，请查看最新内容后再修改。")
    compared_version = selection = None
    if isinstance(content, ResearchComparison):
        compared_version = bind_comparison(session, record, content, prior, service=service)
        if content.selection:
            selection = snapshot(session, service, record, content.selection)
    else:
        if prior and isinstance(content, ResearchQuestion):
            content = content.model_copy(update={
                field: getattr(prior.content, field)
                for field in ("material_uses", "evidence_uses")
                if getattr(content, field) is None
            })
        _check_links(
            session, record, key, content, prior.content if prior else None, service=service
        )
    item = InquiryItem(
        compared_question_version=compared_version,
        selection_snapshot=selection,
        id=key,
        version=latest + 1,
        content=content,
        clarification=command.clarification,
        origin=origin,
        updated_at=utc_now_iso(),
    )
    result = item.model_dump(mode="json")
    session.add(
        row(
            id=uuid4().hex,
            research_id=record.id,
            subject_id=key,
            version=item.version,
            payload=item.model_dump(mode="json", exclude={"id", "version"}),
        )
    )
    record.updated_at = item.updated_at
    return result


def save(service, owner, research_id, command, *, task_context=None):
    """Append one subject revision. No writes to the analysis, table, or study goal."""
    digest = request_digest("save_inquiry", research_id, command.subject_id, command.model_dump())
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        task = service.check_task(session, research_id, task_context)
        receipt = read_receipt(session, owner, command.operation_id, digest)
        if receipt is not None:
            return receipt
        result = append_revision(
            session, record, command, service.choice_origin(session, task), service=service
        )
        session.add(
            s.ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=scoped_result(research_id, result),
            )
        )
        session.commit()
        return result
