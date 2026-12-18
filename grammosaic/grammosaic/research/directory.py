"""Research picker projection. Do not read report bodies, research views or task histories."""

from sqlalchemy import func, select

from grammosaic.app.reports import visible_report
from grammosaic.app.storage import InquiryRevisionRow, ReportRow, ResearchRecord
from grammosaic.research.inquiry import visible_revision


def owned_summaries(session, owner):
    r, q, p = ResearchRecord, InquiryRevisionRow, ReportRow
    fields = r.payload
    owned = r.owner_id == owner
    summaries = {}
    # Structural eligibility is cheap. Parsing every analysis and view belongs to opening it.
    for identity, version, updated, title, question, supported in session.execute(
        select(
            r.id,
            r.version,
            r.updated_at,
            fields["title"].as_string(),
            fields["question"].as_string(),
            (func.json_type(fields, "$.materials") == "array")
            & (func.json_type(fields, "$.bag") == "array")
            & (func.json_type(fields, "$.question") == "text")
            & (func.json_type(fields, "$.title") == "text"),
        )
        .where(owned)
        .order_by(r.updated_at.desc(), r.id)
    ):
        summaries[identity] = {
            "id": identity,
            "title": title if isinstance(title, str) else "未命名研究",
            "version": version,
            "updated_at": updated,
            "available": bool(supported),
            "unavailable_reason": None if supported else "当前无法打开这项研究，原资料仍保留。",
            "questions": [question] if supported and question else [],
            "file_names": [],
            "report_titles": [],
        }
    if not summaries:
        return []

    files = func.json_each(fields, "$.files").table_valued("value", "type", joins_implicitly=True)
    for identity, filename, archive, path in session.execute(
        select(
            r.id,
            func.json_extract(files.c.value, "$.filename"),
            func.json_extract(files.c.value, "$.archive.filename"),
            func.json_extract(files.c.value, "$.archive.path"),
        ).where(owned, files.c.type == "object")
    ):
        if identity in summaries and summaries[identity]["available"]:
            summaries[identity]["file_names"].extend(
                name for name in (filename, archive, path) if isinstance(name, str) and name
            )
    head = (
        select(q.research_id, q.subject_id, func.max(q.version).label("version"))
        .join(r, r.id == q.research_id)
        .where(owned, visible_revision())
        .group_by(q.research_id, q.subject_id)
        .subquery()
    )
    questions = (
        select(q.research_id, q.payload["content"]["text"].as_string())
        .join(
            head,
            (q.research_id == head.c.research_id)
            & (q.subject_id == head.c.subject_id)
            & (q.version == head.c.version),
        )
        .where(q.payload["content"]["kind"].as_string() == "question")
    )
    reports = (
        select(p.research_id, p.payload["title"].as_string())
        .join(r, r.id == p.research_id)
        .where(owned, visible_report())
        .order_by(p.payload["created_at"].as_string().desc())
    )
    for key, statement in (("questions", questions), ("report_titles", reports)):
        for identity, label in session.execute(statement):
            if (
                identity in summaries
                and summaries[identity]["available"]
                and isinstance(label, str)
                and label
            ):
                summaries[identity][key].append(label)
    for item in summaries.values():
        for key in ("questions", "file_names", "report_titles"):
            item[key] = list(dict.fromkeys(item[key]))
    return list(summaries.values())
