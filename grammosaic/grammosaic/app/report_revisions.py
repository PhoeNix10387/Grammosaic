"""Compare addressed edits with the delivered text and let its owner decide on a suggestion."""

from typing import Literal

from sqlalchemy import select, text

from grammosaic.app.report_edits import wording
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.platform.time import utc_now
from grammosaic.research.objects import RecordTarget
from grammosaic.research.report_content import ReportDraft
from grammosaic.research.report_contracts import ProgressReport
from grammosaic.research.report_editions import (
    ReportEdition,
    end_suggestions,
    preference,
    require_current,
)
from grammosaic.research.report_evidence import (
    link_materials,
    part_targets,
    report_link_labels,
    report_origin,
    visible_report,
)
from grammosaic.research.report_judgments import DeliveredCitations, check_current
from grammosaic.research.source_locations import web_source
from grammosaic.storage.workspace import ReportRow, TaskRow


class RevisionLink(Model):
    target: RecordTarget | None = None
    url: str | None = None
    label: str
    change: Literal["added", "removed", "retained"] = "retained"


class PassageChange(Model):
    path: str
    before: str
    after: str
    citations_changed: bool
    links: list[RevisionLink]


class RevisionComparison(Model):
    base_id: str
    report_id: str
    decision_required: bool
    reason: str | None
    changes: list[PassageChange]


class RevisionDecision(Model):
    report_id: str
    decision: Literal["accept", "decline"]


def _parts(narrative, citations=()):
    doc = ReportDraft.model_validate(narrative)
    parts = {}
    for item in wording(doc):
        parts.setdefault(item.path, {})[item.field] = item.value
    for path, part in doc.located_parts():
        parts[path].update(
            part.model_dump(mode="json", exclude={"citation_issues", "citation_status"})
        )
    # A question can narrow its use of the very same finding. Compare its saved
    # application, not the latest state of that finding or an unrelated change ID.
    for cite in citations:
        parts[cite.claim_path].setdefault("applications", {})[cite.record_id] = (
            cite.question_id,
            cite.use,
            cite.scope_limit,
        )
    return parts


def _prose(part):
    return "\n".join(part[k] for k in ("title", "text", "qualification", "caption") if part.get(k))


def _citations(part):
    return {k: v for k, v in part.items() if k not in {"title", "text", "qualification", "caption"}}


def _base(session, rid, identity):
    materials = ReportRow.payload["materials"]
    original = session.execute(
        select(materials["narrative"], materials["judgment_citations"], TaskRow.id)
        .outerjoin(TaskRow, report_origin())
        .where(
            ReportRow.id == identity,
            ReportRow.research_id == rid,
            visible_report(),
        )
    ).one_or_none()
    if not original or not original[0]:
        raise NotFoundError("找不到这次修订所依据的报告。")
    return _parts(original[0], DeliveredCitations(session, rid).read(original[1], original[2]))


def record_changes(session, report):
    before = _base(session, report.research_id, report.edition.previous_id)
    after = _parts(report.materials.narrative, report.materials.judgment_citations)
    manual = {}
    for path, fields in report.edition.manual_fields.items():
        unchanged = [
            name
            for name in fields
            if path in before and path in after and before[path].get(name) == after[path].get(name)
        ]
        if unchanged:
            manual[path] = unchanged
    report.edition.manual_fields = manual
    if after.keys() == before.keys():
        report.edition.changed_paths = [path for path in after if before[path] != after[path]]


def _maintained(session, rid, edition):
    choice = preference(session, rid)
    if not choice or not choice.maintain or choice.work_id != edition.work_id:
        raise ConflictError("这份报告未启用持续维护。原报告不变。")
    require_current(session, rid, edition)


def _corrections(session, report):
    """Recheck the exact passages offered to the reader, not the whole study."""
    from grammosaic.research.judgment_evolution import correction_cause, correction_scopes

    scopes = correction_scopes(session, report.research_id)
    if not scopes:
        return {}
    refs = {e.reference: e.workbench_objects for e in report.materials.evidence}
    parts = _parts(report.materials.narrative)
    found = {}
    for path in report.edition.changed_paths:
        direct = [t for t in part_targets(parts[path], refs) if t.kind != "record"]
        causes = [
            [cause.id, cause.kind]
            for change, areas in scopes
            if (cause := correction_cause(change, areas, direct))
        ]
        if causes:
            found[path] = causes
    return found


def prepare_suggestion(session, report, revision_of, reason, task_id):
    from grammosaic.app.reports import _check_report_sources

    rid = report.research_id
    _maintained(session, rid, report.edition)
    if revision_of != report.edition.previous_id:
        raise ConflictError("请依据已交付的新版本准备修订建议。")
    if not reason.strip() or not report.edition.changed_paths:
        raise InvalidInputError("请指出哪些证据改变了原判断，并给出相应的局部修改。")
    _check_report_sources(report.materials)
    # A transport retry or continuation cannot undo a reader's refusal.
    # Compare only the addressed document, never deserialize the attachments and
    # rendered HTML of declined drafts merely to check for a retry.
    saved = ReportRow.payload
    existing = session.execute(
        select(
            ReportRow.id,
            saved["proposal"],
            saved["materials"]["narrative"],
            saved["materials"]["judgment_citations"],
        ).where(
            ReportRow.research_id == rid,
            ReportRow.payload["revision_of"].as_string() == revision_of,
            ReportRow.payload["source_task_id"].as_string() == task_id,
            ReportRow.payload["proposal"]["state"].as_string().in_(["declined", "pending"]),
        )
    )
    citations = [c.model_dump(mode="json") for c in report.materials.judgment_citations]
    for row_id, proposal, narrative, prior_citations in existing:
        if narrative != report.materials.narrative or (prior_citations or []) != citations:
            continue
        if proposal["state"] == "declined":
            raise ConflictError("研究者已拒绝这组改动。原稿保留，请勿重复提交。")
        if proposal["reason"] == reason.strip() and proposal["corrections"] == _corrections(
            session, report
        ):
            return ProgressReport.model_validate(session.get(ReportRow, row_id).payload)
    end_suggestions(session, rid, revision_of)
    return {
        "state": "pending",
        "reason": reason.strip(),
        "paths": report.edition.changed_paths,
        "corrections": _corrections(session, report),
    }


def _revision(session, rid, base_id, report_id):
    row = session.get(ReportRow, report_id)
    if (
        row is None
        or row.research_id != rid
        or (row.payload.get("edition") or {}).get("previous_id") != base_id
    ):
        raise NotFoundError("找不到这两个版本之间的修订关系。")
    return row, row.payload.get("proposal") or {}


# Show only roles that changed. A stable bibliography or a repeated finding
# does not make a changed evidential use equivalent to the earlier one.
_ROLES = {
    "basis": {
        "source": "原文记载",
        "program_fact": "数据或计算结果",
        "inference": "研究推断",
        "researcher_decision": "研究者判断",
        "unknown": "依据未定",
    },
    "source_use": {
        "lead": "检索线索",
        "bibliography": "书目定位",
        "method": "方法出处",
        "passage": "原文内容",
        "author_view": "原作者的解释",
        "empirical": "原研究的结果",
    },
    "scope_basis": {"current": "按当前采用范围", "frozen": "仅限所引版本"},
    "judgment_kind": {
        "hypothesis": "待检验的假设",
        "observation": "观察",
        "interpretation": "解释",
    },
}


def _revision_links(materials):
    """Resolve each side against its own frozen sources, never a live catalogue."""
    label = report_link_labels(materials)
    evidence = {e["reference"]: e for e in materials["evidence"]}
    refs = {
        key: [RecordTarget.model_validate(t) for t in e["workbench_objects"]]
        for key, e in evidence.items()
    }
    questions = {
        (row["id"], use["question_id"]): use["question"]
        for row in materials["records"]
        for use in row["question_uses"] or ()
    }

    def links(part, other):
        for key, labels in _ROLES.items():
            if part.get(key) != other.get(key) and (role := labels.get(part.get(key))):
                yield RevisionLink(label=role)
        for url in part.get("method_references", ()):
            item = evidence.get(url)
            if item and item["tool"] == "method.reference":
                yield RevisionLink(
                    label=item["citation"] or url,
                    url=url if web_source(url, None) else None,
                )
        for identity, (qid, use, limit) in part.get("applications", {}).items():
            target = RecordTarget(kind="record", id=identity)
            question = questions.get((identity, qid))
            pieces = [label(target), "回顾先前判断" if use == "historical" else "用作本段依据"]
            if question:
                pieces.append(f"用于「{question}」")
            if limit:
                pieces.append(f"适用范围　{limit}")
            yield RevisionLink(label="　".join(pieces), target=target)
        for target in part_targets(part, refs):
            if (
                target.kind == "record"
                and not target.pointer
                and target.id in part.get("applications", {})
            ):
                continue
            yield RevisionLink(label=label(target), target=target)

    return links


def _compare_links(previous, current):
    old = {link.model_dump_json(): link for link in previous}
    new = {link.model_dump_json(): link for link in current}
    return [
        *(item.model_copy(update={"change": "removed"}) for k, item in old.items() if k not in new),
        *(item.model_copy(update={"change": "added"}) for k, item in new.items() if k not in old),
        *(item for k, item in new.items() if k in old),
    ]


def read_revision(service, owner, rid, base_id, report_id):
    payload = ReportRow.payload
    materials = payload["materials"]
    with service.database.session() as session:
        service.require_owner(session, owner, rid)
        saved = session.execute(
            select(
                payload["edition"],
                payload["proposal"],
                payload["publication"].as_string(),
                materials["narrative"],
                materials["judgment_citations"],
                TaskRow.id,
            )
            .outerjoin(TaskRow, report_origin())
            .where(
                ReportRow.id == report_id,
                ReportRow.research_id == rid,
                payload["edition"]["previous_id"].as_string() == base_id,
            )
        ).one_or_none()
        if saved is None:
            raise NotFoundError("找不到这两个版本之间的修订关系。")
        edition = ReportEdition.model_validate(saved[0])
        proposal = saved[1] or {}
        pending = proposal.get("state") == "pending"
        if not pending and saved[2] != "published":
            raise NotFoundError("这项修订当前不可供阅读。")
        if pending:
            _maintained(session, rid, edition)
        original = _base(session, rid, base_id)
        parts = _parts(saved[3], DeliveredCitations(session, rid).read(saved[4], saved[5]))
        previous, current = (
            _revision_links(link_materials(session, rid, identity, for_comparison=True))
            for identity in (base_id, report_id)
        )
    return RevisionComparison(
        base_id=base_id,
        report_id=report_id,
        reason=proposal.get("reason"),
        decision_required=pending,
        changes=[
            PassageChange(
                path=path,
                before=_prose(original[path]),
                after=_prose(parts[path]),
                citations_changed=_citations(original[path]) != _citations(parts[path]),
                links=_compare_links(
                    previous(original[path], parts[path]), current(parts[path], original[path])
                ),
            )
            for path in edition.changed_paths
        ],
    )


def decide_revision(service, owner, rid, base_id, command):
    """A reader's acceptance only publishes one edition. No adoption or mandate closure."""
    from grammosaic.app.reports import _check_report_artifacts, _check_report_sources
    from grammosaic.research.records import read_records
    from grammosaic.research.report_evidence import check_sample_scope

    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        study = service.owned(session, owner, rid)
        row, proposal = _revision(session, rid, base_id, command.report_id)
        if not proposal:
            raise NotFoundError("找不到这项修订建议。")
        accept = command.decision == "accept"
        state = "accepted" if accept else "declined"
        result = row.id if accept else base_id
        if proposal["state"] == state:
            return result
        if proposal["state"] != "pending":
            raise ConflictError("修订建议已经变动，请查看当前版本。")
        report = ProgressReport.model_validate(row.payload)
        _maintained(session, rid, report.edition)
        updated = {**row.payload, "proposal": {**proposal, "state": state}}
        if accept:
            if _corrections(session, report) != proposal["corrections"]:
                raise ConflictError("拟改段落所依据的资料有新的更正。请先核对，再准备新版。")
            # A reconnect can advance the task generation without replacing
            # the turn. Decisions from the resumed generation cannot complete
            # an ambiguous citation in the previous one.
            task = session.get(TaskRow, row.payload["source_task_id"])
            generation = row.payload["source_task_generation"]
            if (
                not task
                or task.research_id != rid
                or task.payload.get("withdrawn")
                or generation > task.generation
                or generation >= task.payload.get("withdrawn_from_generation", generation + 1)
            ):
                raise ConflictError("准备修订的任务已被替换，请核对当前意见。")
            origin = task.id if generation == task.generation else None
            citations = DeliveredCitations(session, rid).read(
                report.materials.judgment_citations,
                origin,
            )
            if citations:
                try:
                    check_current(citations, read_records(session, study))
                except InvalidInputError as exc:
                    raise ConflictError("修订依据的研究判断已变化，请复核后再改稿。") from exc
            check_sample_scope(session, rid, report.materials, accepting=True)
            _check_report_sources(report.materials)
            _check_report_artifacts(service, owner, rid, report.materials, session)
            updated.update(
                publication="published",
                edition={**row.payload["edition"], "delivered_at": utc_now().isoformat()},
            )
        row.payload = updated
        session.commit()
        return result
