"""Compare an edition with the owned study. A link is not a verdict on relevance."""

from collections import defaultdict
from itertools import zip_longest

from sqlalchemy import and_, func, select

from grammosaic.errors import InvalidInputError
from grammosaic.research import inquiry, mandates, study_audit
from grammosaic.research.code_basis import array_fields
from grammosaic.research.delivery import separate_reply_files
from grammosaic.research.history_reading import visible_generation
from grammosaic.research.knowledge.access import assistant_history
from grammosaic.research.report_content import located_blocks, located_parts
from grammosaic.research.report_evidence import cited_passages, report_origin, visible_report
from grammosaic.research.task_history import history_read_link
from grammosaic.research.user_messages import bound_user_message, research_user_events
from grammosaic.storage.workspace import EventRow, ReportRow, StudyKnowledgeRow, TaskRow


def _excerpt(text, length=180):
    if not text:
        return None
    return text if len(text) <= length else text[:length] + "…"


def _read(tool, **args):
    return {"tool": tool, "arguments": args}


class _Uses:
    """Match the actual version's addresses. Never infer use from prose or adjacency."""

    def __init__(self, session, study, report):
        self.by_record = defaultdict(list)
        self.at = defaultdict(set)
        if report is None:
            return
        for cite in report.judgment_citations:
            self.by_record[cite.record_id].append(
                cite.model_dump(mode="json", exclude_none=True, exclude={"record_id"})
            )
        for _, _, _, path, targets in cited_passages(session, study.id, report.id):
            for target in targets:
                self.at[target.kind, target.id].add(path)
        # A passage preserves the exact reading. The upload is its container, not
        # a replacement for that address. Count only references the author placed.
        if report.narrative:
            items = session.scalar(select(array_fields(
                ReportRow, "materials.evidence",
                {"ref": "reference", "access": "access", "file": "value.source.upload_id"},
            )).where(ReportRow.research_id == study.id, ReportRow.id == report.id))
            files = {
                v["ref"]: v["file"] for v in items if v["access"] == "owner_upload" and v["file"]
            }
            for path, part in located_parts(report.narrative):
                for key in ("source_refs", "evidence_refs", "result_refs"):
                    for ref in part.get(key, ()):
                        if ref in files:
                            self.at["upload", files[ref]].add(path)

    def finding(self, entry):
        item = study_audit.record_entry(entry)
        # Two applications of one finding need separate checks.
        cited = self.by_record.get(entry.id, [])
        for use in item["question_uses"]:
            use["cited_as_current"] = [
                c["claim_path"] for c in cited
                if c.get("question_id") == use["question_id"] and c["use"] == "current"
            ]
        return {
            **item, "uses_in_text": cited,
            "observation": _excerpt(entry.summary or entry.content or entry.text),
            "qualification": _excerpt(entry.qualification),
            "limits": [_excerpt(t) for t in entry.limitations],
            "review": [_excerpt(t) for t in entry.review_summary],
            "challenges": entry.challenges_record_ids,
            "related": entry.related_record_ids,
        }


def _comparisons(session, study, comparisons, uses):
    links = study_audit.comparison_run_links(session, study.id, comparisons)
    for item in comparisons:
        c = item.content
        index = links[item.id, item.version]
        entry = {
            "kind": c.kind, "title": _excerpt(c.name), "version": item.version,
            "question_id": c.question_id, "question_version": item.compared_question_version,
            "target": _excerpt(c.target), "finding": c.record_id, "reason": _excerpt(c.reason),
            "cases": [
                {"label": _excerpt(case.label), "limitation": _excerpt(case.limitation),
                 "different_target": _excerpt(case.different_target),
                 "sources": len(case.sources)}
                for case in c.cases
            ],
            "run_status": index["run_status"], "failed_cases": index.get("failed_cases"),
            "same_run_paths": sorted({
                p for run in index["run_status"] for p in uses.at["code", run]
            }),
            "read": study_audit.revision_read(item),
        }
        if c.selection:
            entry["selection"] = {
                "focus": _excerpt(c.selection.focus),
                "unselected": _excerpt(c.selection.unselected),
                "tables": [
                    facts.model_dump(exclude={"examples", "sha256"}, exclude_none=True)
                    for facts in item.selection_snapshot.tables
                ] if item.selection_snapshot else None,
            }
        yield entry


def _questions(items):
    for item in items:
        c = item.content
        if c.kind != "question":
            continue
        yield {
            "kind": "question", "id": item.id, "version": item.version, "title": _excerpt(c.text),
            "related": c.related_ids, "clarification": _excerpt(item.clarification),
            "analysis_roles": [
                {"id": u.analysis_id, "role": u.role, "purpose": _excerpt(u.purpose)}
                for u in c.uses
            ],
            "evidence_roles": [
                {"role": u.role, "purpose": _excerpt(u.purpose)} for u in c.evidence_uses or ()
            ],
            "read": study_audit.revision_read(item),
        }


def _visible_history(study_id, task):
    boundary = (task.payload.get("session_context") or {}).get("through_event") if task else None
    visible = [*visible_generation(EventRow.generation), assistant_history(study_id)]
    if boundary is not None:
        visible.append(EventRow.id <= boundary)
    return visible


def earlier_reply_files(session, study_id, task, report):
    """Find the original handoff across manual edits, never from neighbouring work."""
    if not report.edition or report.research_id != study_id:
        return {}
    if task and task.research_id != study_id:
        return {}
    edition = ReportRow.payload["edition"]
    source = report.id if report.publication == "published" else report.edition.previous_id
    number = report.edition.number - int(report.publication != "published")
    while source and number > 0:
        row = session.execute(select(
            edition["editor"].as_string(), edition["previous_id"].as_string(),
            ReportRow.payload["proposal"]["state"].as_string(),
        ).where(
            ReportRow.id == source, ReportRow.research_id == study_id, visible_report(),
            edition["work_id"].as_string() == report.edition.work_id,
            edition["number"].as_integer() == number,
        )).one_or_none()
        if not row:
            return {}
        # Accepting local edits creates an edition, without a new file handoff.
        if row[0] == "assistant" and row[2] != "accepted":
            break
        source, number = row[1], number - 1
    else:
        return {}
    data = EventRow.payload["data"]
    reply = session.execute(select(
        EventRow.id, EventRow.task_id, data["text"].as_string(), data["inline_links"],
        array_fields(ReportRow, "materials.code_artifacts", {"run": "run_id", "name": "name"}),
    ).select_from(ReportRow).join(TaskRow, report_origin()).join(EventRow, and_(
        EventRow.task_id == TaskRow.id, EventRow.generation == TaskRow.generation,
    )).where(
        ReportRow.id == source, ReportRow.research_id == study_id, visible_report(),
        TaskRow.status == "succeeded", EventRow.payload["kind"].as_string() == "result",
        *_visible_history(study_id, task),
    ).order_by(EventRow.id.desc()).limit(1)).one_or_none()
    if not reply:
        return {}
    event_id, author, text, links, embedded = reply
    files = separate_reply_files(
        session, study_id, source, {"text": text, "inline_links": links},
        {(v["run"], v["name"]) for v in embedded},
    )
    if not files:
        return {}
    return {"earlier_reply_files": {
        "report_id": source, "edition_number": number,
        "reply_read": history_read_link(event_id, author),
        "files": [{"read": _read("code.artifact", run_id=run, name=name)}
                  for run, name in files[:8]],
        "total": len(files),
        "note": (
            "Separate links in the same reply. Check which belong to the requested work. "
            "For print, link the revised edition and direct the reader to 下载报告 → 阅读副本 "
            "(static HTML with A4 print layout). Old files stay unchanged."
        ),
    }}


def _discussions(session, study, task, report):
    """Only public user words, with addresses for the original discussion and answer."""
    visible = _visible_history(study.id, task)
    replies = (
        select(EventRow.task_id, EventRow.generation, func.max(EventRow.id).label("latest"))
        .join(TaskRow, TaskRow.id == EventRow.task_id)
        .where(TaskRow.research_id == study.id, EventRow.payload["kind"].as_string() == "result",
               *visible)
        .group_by(EventRow.task_id, EventRow.generation)
        .subquery()
    )
    events = research_user_events(study.id).with_only_columns(
        EventRow.id, EventRow.task_id, EventRow.payload["data"]["text"].as_string(),
        replies.c.latest,
    ).outerjoin_from(EventRow, replies, and_(
        replies.c.task_id == EventRow.task_id, replies.c.generation == EventRow.generation,
    )).where(*visible)
    for event, source, text, latest in session.execute(events.order_by(EventRow.id.desc())):
        row = {
            "kind": "discussion", "request": _excerpt(text), "historical_context_only": True,
            "read": history_read_link(event, source),
        }
        if report and event == report.request_id:
            row["requested_this_edition"] = True
        if latest and latest > event:
            row["reply_read"] = history_read_link(latest, source)
        yield row


def _briefs(study, task, report, permitted):
    """Distinguish the commission for this edition from the current operating scope."""
    ids = {
        "active": task.payload.get("delegation_id") if task else None,
        "edition": report.authored_for_delegation_id if report else None,
    }
    for item in study.payload.get("delegations", ()):
        roles = [role for role, identity in ids.items() if identity == item["id"]]
        if not roles:
            continue
        source = item.get("message_event_id")
        if source and source not in permitted:
            continue
        row = {
            "for": roles, "request": _excerpt(item["request"], 400),
            "requested_outputs": item["requested_outputs"], "status": item["status"],
        }
        if source:
            row["read"] = permitted[source]
        change = item.get("change_source")
        if change and change["message_event_id"] in permitted:
            row["change"] = _excerpt(change["excerpt"])
            row["change_read"] = permitted[change["message_event_id"]]
        yield row


def _notes(session, study, uses):
    """Never load private holdings, full quotations, attachments, scripts or table rows."""
    row = StudyKnowledgeRow
    uploads = defaultdict(set)
    for f in study.payload.get("files", ()):
        if f.get("sha256"):
            uploads[f["sha256"]].update(uses.at["upload", f["id"]])
    statement = select(
        row.id, row.series, row.revision, row.kind, row.title,
        row.payload["scope"].as_string(), row.payload["unresolved"].as_string(),
        row.payload["relations"].as_json(),
        array_fields(row, "sources", {
            "kind": "target.kind", "id": "target.id", "file": "address.sha256",
        }),
    ).where(row.research_id == study.id).order_by(row.revision.desc(), row.id)
    seen = set()
    for key, series, revision, kind, title, scope, unresolved, relations, refs in session.execute(
        statement
    ):
        if series in seen:
            continue
        seen.add(series)
        paths = []
        for ref in refs:
            cited = uses.at[ref["kind"], ref["id"]]
            paths.append(cited | uploads.get(ref["file"], set()))
        disagreements = []
        for relation in relations or ():
            if relation["relation"] not in {"conflict", "unresolved"}:
                continue
            shared = set().union(*(
                paths[i] for i in (relation["left"], relation["right"]) if 0 <= i < len(paths)
            ))
            disagreements.append({
                "relation": relation["relation"], "basis": _excerpt(relation["basis"]),
                "shared_source_paths": sorted(shared)[:6], "total_shared": len(shared),
            })
        yield {
            "kind": "study_note", "note_type": kind, "revision": revision,
            "title": _excerpt(title), "scope": _excerpt(scope),
            "unresolved": _excerpt(unresolved), "disagreements": disagreements,
            "read": _read("knowledge.read", id=key),
        }


def _conflicts(notes, *, shared_only):
    candidates = [
        {"title": note["title"], "read": note["read"], **item}
        for note in notes for item in note["disagreements"]
        if not shared_only or item["total_shared"]
    ]
    if not candidates:
        return {}
    return {
        "recorded_disagreements": sorted(
            candidates, key=lambda c: not c["total_shared"]
        )[:3],
        "disagreement_count": len(candidates),
        "disagreement_note": (
            "Study notes report a disagreement or unresolved reading. These are leads. Check "
            "whether the observations belong to the claim's population and whether they change "
            "the wording. A shared document alone does not establish a contradiction."
        ),
    }


def draft_checks(session, study, report):
    """Show explicitly recorded issues on sources used in this draft, without a new call."""
    if not session.scalar(select(StudyKnowledgeRow.id).where(
        StudyKnowledgeRow.research_id == study.id,
        func.json_array_length(StudyKnowledgeRow.payload, "$.relations") > 0,
    ).limit(1)):
        return {}
    return _conflicts(_notes(session, study, _Uses(session, study, report)), shared_only=True)


def _inventory(session, study, task, report):
    uses = _Uses(session, study, report)
    objects = inquiry.current_items(session, study.id)
    comparisons = [i for i in objects if i.content.kind == "comparison"]
    return {
        "questions": list(_questions(objects)),
        "notes": list(_notes(session, study, uses)),
        "records": [uses.finding(e) for e in study_audit.study_records(session, study)],
        "comparisons": list(_comparisons(session, study, comparisons, uses)),
        "discussions": list(_discussions(session, study, task, report)),
        "runs": [
            {**run, "kind": "run", "same_run_paths": sorted(uses.at["code", run["id"]])}
            for run in study_audit.run_directory(session, study)
        ],
        "files": [
            {
                "kind": "file", "filename": f["filename"], "purpose": f["purpose"],
                "same_file_paths": sorted(uses.at["upload", f["id"]]),
                "read": _read("research.files", file_id=f["id"]),
            }
            for f in study.payload.get("files", ())
        ],
    }


def _positions(report):
    """Give a bounded way to walk the author's order without fetching all tables."""
    pending = {x.claim_path for x in report.judgment_updates.values()}
    pending.update(report.evidence_updates)
    for _, block in located_blocks(report.narrative):
        for part in block["claims"] if block["kind"] == "paragraph" else [block]:
            path = part["id"]
            yield {
                "kind": part.get("kind", "statement"), "claim_path": path,
                "excerpt": _excerpt(part.get("title") or part.get("text") or part.get("caption")),
                "review": path in pending,
                "read": _read("workspace.report.read", report_id=report.id, reading="trace",
                              claim_path=path),
            }


def _outline(report):
    if not report.narrative:
        return {}
    blocks = list(located_blocks(report.narrative))
    sentences = [
        sent["id"] for _, block in blocks for sent in block.get("claims", ())
    ]
    headings = [(k, v["title"]) for k, v in blocks if v["kind"] == "heading"]
    illustrations = [k for k, b in blocks if b["kind"] in {"visualization", "artifact"}]
    review = sorted(
        {x.claim_path for x in report.judgment_updates.values()} | set(report.evidence_updates)
    )
    return {
        "title": _excerpt(report.title),
        "headings": {k: _excerpt(title) for k, title in headings[:6]},
        "first_and_last": list(dict.fromkeys(sentences[:1] + sentences[-1:])),
        "illustrations": illustrations[:6],
        "review_paths": review[:6],
        "totals": {"headings": len(headings), "illustrations": len(illustrations),
                   "review_paths": len(review)},
        "positions_read": _read("workspace.report.read", report_id=report.id, reading="audit",
                                section="outline"),
        "revision_read": _read("workspace.report.read", report_id=report.id, reading="revision"),
    }


def audit(session, study, task, report, *, offset, limit, section=None):
    """Before or after drafting, search in both directions without a mandatory checklist."""
    if task is not None and task.research_id != study.id:
        raise InvalidInputError("本次写作与所查研究不一致。")
    if section == "outline":
        if not report or not report.narrative:
            raise InvalidInputError("请指定有作者稿的报告版本。")
        pieces = list(_positions(report))
        page = {"report_id": report.id, "items": pieces[offset:offset + limit],
                "offset": offset, "total": len(pieces)}
        if offset + limit < len(pieces):
            page["next_read"] = _read(
                "workspace.report.read", reading="audit", report_id=report.id,
                section="outline", limit=limit, offset=offset + limit,
            )
        return page
    sources = _inventory(session, study, task, report)
    # Interleave small directories so a long list of runs cannot bury a single side branch.
    rows = sources[section] if section else [
        row for group in zip_longest(*sources.values()) for row in group if row
    ]
    interest = inquiry.initial_interest(session, study.id)
    output = {
        "initial_interest": _excerpt(interest.text, 400) if interest else None,
        "current_scope": mandates.operating_scope(session, task) if task else None,
        "totals": {kind: len(source) for kind, source in sources.items()},
        "items": [
            {k: v for k, v in row.items() if v is not None and v != []}
            for row in rows[offset:offset + limit]
        ],
        "offset": offset, "total": len(rows),
        "revision_directory_read": _read("workspace.read", part="audit", audit_kind="revisions"),
        "reading_note": (
            "Study index only. This page covers current question and comparison definitions, "
            "latest study notes, saved findings including history, eligible user discussions, "
            "runs and uploads. "
            "Use the supplied readers for original wording, unselected results and limitations. "
            "Empty uses in the edition do not establish omission. Shared files and runs need "
            "not mean the same observation, population or conclusion. History grants no rights."
        ),
    }
    if report:
        output.update(report_id=report.id, outline=_outline(report))
        if not offset and section is None:
            output.update(earlier_reply_files(session, study.id, task, report))
    else:
        output["before_drafting"] = True
    if sources["notes"] and not offset and section in (None, "records"):
        output.update(_conflicts(sources["notes"], shared_only=False))
        output["notes_read"] = _read(
            "workspace.report.read", reading="audit", section="notes",
            **({"report_id": report.id} if report else {}),
        )
    permitted = {
        row["read"]["arguments"]["after"] + 1: row["read"] for row in sources["discussions"]
    }
    if task and (message := bound_user_message(session, task)):
        request = history_read_link(message.event_id, message.task_id)
        request["arguments"]["include_later"] = True
        permitted[message.event_id] = request
        output["current_request"] = {"request": _excerpt(message.text, 400), "read": request}
    if report and report.request_id in permitted:
        output["edition_request_read"] = permitted[report.request_id]
    if briefs := list(_briefs(study, task, report, permitted)):
        output["commissions"] = briefs
    if offset + limit < len(rows):
        output["next_read"] = _read(
            "workspace.report.read", reading="audit", limit=limit, offset=offset + limit,
            **({"section": section} if section else {}),
            **({"report_id": report.id} if report else {}),
        )
    return output
