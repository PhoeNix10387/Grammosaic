"""Compare addressed edits with the delivered text and let its owner decide on a suggestion."""

from difflib import SequenceMatcher
from typing import Literal

from pydantic import Field
from sqlalchemy import select, text

from grammosaic.app.report_edits import editable_report, wording
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.platform.time import utc_now
from grammosaic.research.objects import RecordTarget, VisualizationReference
from grammosaic.research.report_content import ReportDraft, ReportVisualizationFigure
from grammosaic.research.report_editions import (
    ReportEdition,
    end_suggestions,
    pending_for,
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
    target: RecordTarget | VisualizationReference | None = None
    url: str | None = None
    label: str
    change: Literal["added", "removed", "retained"] = "retained"


class PassageChange(Model):
    path: str
    field: Literal["title", "caption"] | None = Field(default=None, exclude_if=lambda v: v is None)
    before: str
    after: str
    citations_changed: bool
    moved: bool = False
    disposition: Literal["added", "removed", "retained"] = "retained"
    links: list[RevisionLink]
    manual_fields: list[str] = Field(default_factory=list)
    reason: str | None = Field(default=None, exclude_if=lambda v: v is None)


class RevisionComparison(Model):
    base_id: str
    report_id: str
    decision_required: bool
    reason: str | None
    changes: list[PassageChange]
    partial: bool = False


class RevisionDecision(Model):
    report_id: str
    decision: Literal["accept", "decline"]
    paths: list[str] | None = Field(default=None, min_length=1)


def _parts(narrative, citations=()):
    doc = ReportDraft.from_saved(narrative, citations=citations)
    parts = {}
    for item in wording(doc):
        parts.setdefault(item.path, {})[item.field] = item.value
    for path, part in doc.located_parts():
        parts[path].update(
            part.model_dump(mode="json", exclude={"citation_issues", "citation_status"})
        )
    for block in doc.blocks:
        if block.kind == "heading":
            parts[block.id]["level"] = block.level
        elif block.kind == "paragraph":
            for claim in block.claims:
                parts[claim.id]["paragraph"] = block.id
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
    fields = ("title", "language", "text", "translation", "locator", "transcription_note",
              "qualification", "caption")
    words = [part[k] for k in fields if part.get(k)]
    if glosses := part.get("glosses"):
        words.append("  ".join(f"{g['form']} / {g['gloss']}" for g in glosses))
    if columns := part.get("columns"):
        words.extend(" | ".join(row) for row in (columns, *part["rows"]))
    fallback = "探索视图" if part.get("kind") == "visualization" else part.get("name", "")
    return "\n".join(words) or fallback


def _field(part):
    if "level" in part:
        return "title"
    if "caption" in part and "text" not in part:
        return "caption"
    return None


def _citations(part):
    return {
        k: v for k, v in part.items()
        if k not in {
            "id", "kind", "title", "text", "qualification", "caption", "paragraph", "level",
            "language", "glosses", "translation", "transcription_note", "rows", "columns",
        }
    }


def _moved(before, after):
    # Compare surviving identities only. Inserting a heading must not mark every
    # paragraph after it as moved. Regrouping a claim is a change of paragraph.
    old_order = [key for key in before if key in after]
    new_order = [key for key in after if key in before]
    matcher = SequenceMatcher(a=old_order, b=new_order, autojunk=False)
    unchanged = {
        key for a, _, size in matcher.get_matching_blocks() for key in old_order[a:a + size]
    }
    return [
        key for key in new_order
        if key not in unchanged or before[key].get("paragraph") != after[key].get("paragraph")
        or before[key].get("level") != after[key].get("level")
    ]


def _can_split(edition, before, after):
    structural = ("paragraph", "kind", "level", "visualization_id", "reading", "object_keys",
                  "run_id", "name")
    return (
        len(edition.changed_paths) > 1
        and not edition.removed_paths and not edition.moved_paths
        and list(before) == list(after)
        and all(before[p].get(k) == after[p].get(k) for p in before for k in structural)
    )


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
    if not original:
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
    removed = [path for path in before if path not in after]
    moved = _moved(before, after)
    report.edition.removed_paths = removed
    report.edition.moved_paths = moved
    report.edition.changed_paths = [
        path for path in after if before.get(path) != after[path] or path in moved
    ] + removed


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
        direct = [t for t in part_targets(parts.get(path, {}), refs) if t.kind != "record"]
        causes = [
            [cause.id, cause.kind]
            for change, areas in scopes
            if (cause := correction_cause(change, areas, direct))
        ]
        if causes:
            found[path] = causes
    return found


def _reasons(offer):
    return offer.get("reasons") or dict.fromkeys(offer["paths"], offer["reason"])


def _offer(paths, reasons, corrections, state="pending"):
    ordered = {path: reasons[path] for path in paths}
    explanations = list(dict.fromkeys(ordered.values()))
    return {
        "state": state, "paths": paths,
        "reason": "\n".join(explanations),
        **({"reasons": ordered} if len(explanations) > 1 else {}),
        "corrections": {p: v for p, v in corrections.items() if p in paths},
    }


def prepare_suggestion(session, report, revision_of, reason, task_id):
    from grammosaic.app.report_selection import selection
    from grammosaic.app.reports import _check_report_sources

    rid = report.research_id
    _maintained(session, rid, report.edition)
    if revision_of != report.edition.previous_id:
        raise ConflictError("请依据已交付的新版本准备修订建议。")
    if not reason.strip() or not report.edition.changed_paths:
        raise InvalidInputError("请指出哪些证据改变了原判断，并给出相应的局部修改。")
    _check_report_sources(report.materials)
    paths = report.edition.changed_paths
    reasons = dict.fromkeys(paths, reason.strip())
    corrections = _corrections(session, report)
    parts = _parts(report.materials.narrative, report.materials.judgment_citations)
    # A transport retry cannot undo even a partial refusal. Read the addressed
    # passages only, without deserializing figures from declined proposals.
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
            saved["proposal"]["state"].as_string().in_(["declined", "split"]),
        )
    )
    for _, proposal, narrative, prior_citations in existing:
        if proposal.get("decision") == "accept":
            continue
        rejected = set(proposal.get("handled", proposal["paths"])).intersection(paths)
        previous = _parts(narrative, DeliveredCitations(session, rid).read(prior_citations, None))
        if any(previous.get(path) == parts[path] for path in rejected):
            raise ConflictError("研究者已拒绝这组改动。原稿保留，请勿重复提交。")
    pending = session.scalar(select(ReportRow).where(pending_for(rid, revision_of)))
    if pending is not None:
        if pending.payload["source_task_id"] != task_id:
            raise ConflictError("另一轮的建议仍待研究者决定，请保留它，先在讨论里说明新意见。")
        prior, prior_draft = editable_report(pending.payload)
        saved = pending.payload["proposal"]
        old_parts = _parts(prior_draft, prior.materials.judgment_citations)
        prior_reasons = _reasons(saved)
        if all(
            parts[path] == old_parts.get(path) and reasons[path] == prior_reasons.get(path)
            and corrections.get(path) == saved["corrections"].get(path) for path in paths
        ):
            return prior
        # A single response may submit the scientific change and the copy edit
        # separately. A later call replaces just the passages it addresses.
        if set(saved["paths"]).difference(paths):
            combined = selection(prior, report, paths)
            report.materials, report.html = combined.materials, combined.html
            report.title, report.created_at = combined.title, combined.created_at
            report.edition.manual_fields = combined.edition.manual_fields
            record_changes(session, report)
            _check_report_sources(report.materials)
            reasons = {**prior_reasons, **reasons}
            corrections.update({p: v for p, v in saved["corrections"].items() if p not in paths})
        end_suggestions(session, rid, revision_of)
    return _offer(report.edition.changed_paths, reasons, corrections)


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
        if part.get("kind") == "visualization":
            figure = ReportVisualizationFigure.model_validate({
                k: v for k, v in part.items() if k in ReportVisualizationFigure.model_fields
            })
            target = figure.original()
            yield RevisionLink(label="打开原探索视图", target=target)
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
        manual = session.scalar(
            select(ReportRow.payload["edition"]["manual_fields"]).where(
                ReportRow.id == base_id, ReportRow.research_id == rid,
            )
        ) or {}
        parts = _parts(saved[3], DeliveredCitations(session, rid).read(saved[4], saved[5]))
        previous, current = (
            _revision_links(link_materials(session, rid, identity, for_comparison=True))
            for identity in (base_id, report_id)
        )
    return RevisionComparison(
        base_id=base_id,
        report_id=report_id,
        reason=None if proposal.get("reasons") else proposal.get("reason"),
        decision_required=pending,
        partial=pending and _can_split(edition, original, parts),
        changes=[
            PassageChange(
                path=path,
                field=_field(after or before),
                reason=proposal.get("reasons", {}).get(path),
                before=_prose(before),
                after=_prose(after),
                disposition="removed" if not after else "added" if not before else "retained",
                moved=path in edition.moved_paths,
                citations_changed=_citations(before) != _citations(after),
                links=_compare_links(previous(before, after), current(after, before)),
                manual_fields=[
                    key for key in manual.get(path, ()) if before.get(key) != after.get(key)
                ],
            )
            for path in edition.changed_paths
            for before, after in [(original.get(path, {}), parts.get(path, {}))]
        ],
    )


def _selection(proposal, command):
    if not proposal:
        raise NotFoundError("找不到这项修订建议。")
    offer = proposal["paths"]
    if command.paths is None:
        return offer
    chosen = set(command.paths)
    if not chosen or len(chosen) != len(command.paths) or not chosen.issubset(offer):
        raise InvalidInputError("请选择这项建议中要处理的段落，每处只能选一次。")
    return [p for p in offer if p in chosen]


def _split(service, owner, rid, base_id, command):
    """Read immutable versions once. Typeset both outcomes before taking the write lock."""
    from grammosaic.app.report_selection import selection

    with service.database.session() as session:
        service.require_owner(session, owner, rid)
        row, proposal = _revision(session, rid, base_id, command.report_id)
        chosen = _selection(proposal, command)
        if proposal["state"] != "pending" or chosen == proposal["paths"]:
            return None
        candidate, proposed = editable_report(row.payload)
        _maintained(session, rid, candidate.edition)
        stored, origin = session.execute(
            select(ReportRow.payload, TaskRow.id).select_from(ReportRow)
            .outerjoin(TaskRow, report_origin())
            .where(ReportRow.id == base_id, ReportRow.research_id == rid, visible_report())
        ).one()
        base, original = editable_report(stored)
        base.materials.judgment_citations = DeliveredCitations(session, rid).read(
            base.materials.judgment_citations, origin,
        )
    if not _can_split(candidate.edition, _parts(original), _parts(proposed)):
        raise ConflictError("这项改动会调整段落结构，请整组核对。")
    remaining = [p for p in proposal["paths"] if p not in chosen]
    current = selection(base, candidate, chosen) if command.decision == "accept" else base
    pending = selection(current, candidate, remaining)
    return current, pending


def _selected_offer(proposal, paths, state):
    return _offer(paths, _reasons(proposal), proposal["corrections"], state)


def _selected_row(report, source, proposal):
    return ReportRow(
        id=report.id, research_id=report.research_id, payload={
            **report.model_dump(
                mode="json", exclude={"final_for_delegation_id", "evidence_updates"}
            ),
            "revision_of": report.edition.previous_id, "proposal": proposal,
            "source_task_id": source["source_task_id"],
            "source_task_generation": source["source_task_generation"],
        }
    )


def decide_revision(service, owner, rid, base_id, command):
    """A reader's acceptance only publishes one edition. No adoption or mandate closure."""
    from grammosaic.app.reports import _check_report_artifacts, _check_report_sources
    from grammosaic.research.records import read_records
    from grammosaic.research.report_evidence import check_sample_scope

    split = _split(service, owner, rid, base_id, command) if command.paths else None
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        study = service.owned(session, owner, rid)
        row, proposal = _revision(session, rid, base_id, command.report_id)
        chosen = _selection(proposal, command)
        accept = command.decision == "accept"
        state = "accepted" if accept else "declined"
        result = row.id if accept else base_id
        if proposal["state"] == state and chosen == proposal["paths"]:
            return result
        if proposal["state"] == "split" and proposal["handled"] == chosen and (
            proposal["decision"] == command.decision
        ):
            return proposal["result"]
        if proposal["state"] != "pending":
            raise ConflictError("修订建议已经变动，请查看当前版本。")
        _maintained(session, rid, ReportEdition.model_validate(row.payload["edition"]))
        draft = None
        if split:
            report, pending = split
            result = report.id
            row.payload = {**row.payload, "proposal": {
                **proposal, "state": "split", "decision": command.decision,
                "handled": chosen, "result": result,
            }}
            session.add(_selected_row(
                pending, row.payload,
                _selected_offer(proposal, pending.edition.changed_paths, "pending"),
            ))
        else:
            if accept:
                report, draft = editable_report(row.payload)
            row.payload = {**row.payload, "proposal": {**proposal, "state": state}}
        if accept:
            accepted = _selected_offer(proposal, chosen, state)
            if _corrections(session, report) != accepted["corrections"]:
                raise ConflictError("拟改段落所依据的资料有新的更正。请先核对，再准备新版。")
            # A reconnect can advance the generation without replacing the turn.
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
            # Approving prose cannot also assign it to a question. Check exactly
            # the citations the reader saw, even if the proposing task is live.
            citations = report.materials.judgment_citations
            if citations:
                try:
                    check_current(citations, read_records(session, study))
                except InvalidInputError as exc:
                    raise ConflictError("修订依据的研究判断已变化，请复核后再改稿。") from exc
            check_sample_scope(session, rid, report.materials, accepting=True)
            _check_report_sources(report.materials, draft)
            _check_report_artifacts(service, owner, rid, report.materials, session)
            report.publication = "published"
            report.edition.delivered_at = utc_now().isoformat()
            if split:
                session.add(_selected_row(report, row.payload, accepted))
            else:
                row.payload = {
                    **row.payload, "publication": "published",
                    "edition": report.edition.model_dump(mode="json"),
                }
        session.commit()
        return result
