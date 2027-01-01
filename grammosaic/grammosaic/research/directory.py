"""Only validate changed study snapshots. Never retain their bodies or task histories."""

import hashlib
import json
from collections import OrderedDict
from threading import Lock
from types import SimpleNamespace
from typing import NamedTuple

from sqlalchemy import LargeBinary, case, func, select

from grammosaic.errors import ResearchReadInterrupted, UnreadableResearchError
from grammosaic.research.inquiry import visible_revision
from grammosaic.research.report_evidence import visible_report
from grammosaic.storage.workspace import InquiryRevisionRow, ReportRow, ResearchRecord


class _Entry(NamedTuple):
    title: str
    available: bool | None
    reason: str | None = None
    question: str = ""
    names: tuple[str, ...] = ()


def _read(row):
    from grammosaic.research.workspace import open_record

    title = "未命名研究"
    try:
        payload = json.loads(row.payload)
        if isinstance(payload, dict) and isinstance(payload.get("title"), str):
            title = payload["title"]
        value = open_record(SimpleNamespace(
            id=row.id, version=row.version, view_version=row.view_version,
            updated_at=row.updated_at, payload=payload, view=json.loads(row.view),
        ))
    except (UnreadableResearchError, json.JSONDecodeError, UnicodeDecodeError):
        return _Entry(title, False, UnreadableResearchError.user_message)
    except (OSError, ResearchReadInterrupted):
        return _Entry(title, None, "暂时未能确认，点击研究重试。")

    names = []
    for file in value["files"]:
        archive = file.get("archive") or {}
        labels = (file["filename"], archive.get("filename"), archive.get("path"))
        names.extend(name for name in labels if name)
    names.extend(project["filename"] for project in value.get("projects", []))
    return _Entry(value["title"], True, None, value["question"], tuple(names))


class ResearchDirectory:
    """A service-local cache of the last confirmed label projection per study."""

    def __init__(self):
        self._lock = Lock()
        self._entries = OrderedDict()
        self._readers = {}

    def discard(self, owner, identity):
        with self._lock:
            self._entries.pop((owner, identity), None)
            for reader, removed in self._readers.values():
                if reader == owner:
                    removed.add(identity)

    def _entry(self, owner, row):
        key = (owner, row.id)
        # A file restore or repair may change the saved bytes without advancing
        # either counter. Hash the bytes SQLite already returned, never the ORM tree.
        stamp = (
            row.version, row.view_version, row.updated_at,
            hashlib.sha256(row.payload).digest(), hashlib.sha256(row.view).digest(),
        )
        with self._lock:
            cached = self._entries.get(key)
            if cached and cached[0] == stamp:
                self._entries.move_to_end(key)
                return cached[1]
        entry = _read(row)
        if entry.available is not None:
            with self._lock:
                self._entries[key] = stamp, entry
                self._entries.move_to_end(key)
                if len(self._entries) > 512:
                    self._entries.popitem(last=False)
        return entry

    def list(self, session, owner):
        # A SQLite read snapshot may predate a concurrent deletion. Track removals
        # only while this snapshot is open, without blocking the deleting writer.
        removed = set()
        with self._lock:
            self._readers[session] = owner, removed
        try:
            summaries = self._summaries(session, owner)
        finally:
            with self._lock:
                del self._readers[session]
                for identity in removed:
                    self._entries.pop((owner, identity), None)
        for identity in removed:
            summaries.pop(identity, None)
        return list(summaries.values())

    def _summaries(self, session, owner):
        r = ResearchRecord
        rows = select(
            r.id, r.version, r.view_version, r.updated_at,
            r.payload.cast(LargeBinary).label("payload"),
            r.view.cast(LargeBinary).label("view"),
        ).where(r.owner_id == owner).order_by(r.updated_at.desc(), r.id)
        summaries = {}
        for row in session.execute(rows):
            entry = self._entry(owner, row)
            summaries[row.id] = {
                "id": row.id,
                "title": entry.title,
                "version": row.version,
                "updated_at": row.updated_at,
                "available": entry.available,
                "unavailable_reason": entry.reason,
                "questions": [entry.question] if entry.question else [],
                "file_names": list(entry.names),
                "report_titles": [],
            }
        if summaries:
            _search_labels(session, owner, summaries)
        return summaries


def _readable_label(payload, path, visible):
    # SQLite returns arrays and objects as strings, too. CASE ensures that
    # damaged JSON is skipped before evaluating either JSON expression.
    return case((func.json_valid(payload), visible & (func.json_type(payload, path) == "text")))


def _search_labels(session, owner, summaries):
    # Edits to a question or a report need not advance the study version.
    r, q, p = ResearchRecord, InquiryRevisionRow, ReportRow
    owned = r.owner_id == owner
    head = (
        select(q.research_id, q.subject_id, func.max(q.version).label("version"))
        .join(r, r.id == q.research_id)
        .where(owned, case((func.json_valid(q.payload), visible_revision())))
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
        .where(_readable_label(
            q.payload, "$.content.text", q.payload["content"]["kind"].as_string() == "question"
        ))
    )
    reports = (
        select(p.research_id, p.payload["title"].as_string())
        .join(r, r.id == p.research_id)
        .where(owned, _readable_label(p.payload, "$.title", visible_report()))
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
