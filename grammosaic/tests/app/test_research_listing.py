"""Persisted unsupported contents cannot disable the research chooser."""

from copy import deepcopy

import pytest
from sqlalchemy import text

from grammosaic.research import workspace
from grammosaic.storage.workspace import InquiryRevisionRow, ReportRow, ResearchRecord
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_list_is_summary_and_preserves_unsupported_record(clients):
    a, b, _ = clients
    old, current = create(a), create(a)
    db = a.app.state.database
    with db.session() as session:
        row = session.get(ResearchRecord, old["id"])
        payload = deepcopy(row.payload)
        payload.pop("materials")
        payload["bag"] = [{"id": "grambank:Y", "sha256": "original"}]
        row.payload = payload
        session.commit()
    response = a.get("/api/researches")
    assert response.status_code == 200, response.text
    entries = {r["id"]: r for r in response.json()}
    assert not entries[old["id"]]["available"]
    assert entries[old["id"]]["unavailable_reason"]
    assert entries[current["id"]]["available"]
    assert "bag" not in entries[current["id"]]
    assert a.get("/api/researches/" + old["id"]).status_code == 409
    assert a.get("/api/researches/" + current["id"]).status_code == 200
    assert b.get("/api/researches").json() == []
    assert b.get("/api/researches/" + old["id"]).status_code == 404
    with db.session() as session:
        assert session.get(ResearchRecord, old["id"]).payload == payload
    assert create(a)["id"]


def test_picker_projects_only_owned_current_questions_files_and_delivered_titles(
    clients, monkeypatch
):
    a, b, _ = clients
    research, private = create(a), create(b)
    with a.app.state.database.session() as session:
        for example, label in ((research, "语序"), (private, "称谓")):
            rid = example["id"]
            row = session.get(ResearchRecord, rid)
            row.payload = {
                **row.payload, "question": label,
                "files": [{
                    "id": "item", "filename": f"{label}.csv", "purpose": "data",
                    "media_type": "text/csv", "created_at": row.updated_at, "size": 42,
                    "sha256": "a" * 64, "readable": False, "read_error": "不返回预览",
                    "archive": {"id": "zip", "sha256": "b" * 64,
                                "filename": f"{label}.zip", "path": f"研究/{label}.csv"},
                }],
            }
            for version, text in enumerate(("旧题", f"{label}按地区比较"), 1):
                session.add(InquiryRevisionRow(
                    id=f"{rid}-{version}", research_id=rid, subject_id="same", version=version,
                    payload={"content": {"kind": "question", "text": text}},
                ))
            for status, title in (("draft", "内部草稿"), ("published", f"{label}的分布")):
                session.add(ReportRow(
                    id=f"{rid}-{status}", research_id=rid,
                    payload={"publication": status, "title": title, "html": "不返回全文"},
                ))
        session.commit()
    # Prime this version, then verify that neither account needs a second hydration.
    assert a.get("/api/researches").json()[0]["available"]
    assert b.get("/api/researches").json()[0]["available"]
    def fail(*args, **kwargs):
        raise AssertionError("Unchanged studies must not be validated again")
    monkeypatch.setattr(workspace, "output", fail)
    response = a.get("/api/researches")
    assert response.status_code == 200, response.text
    entry, = response.json()
    assert entry["id"] == research["id"]
    assert entry["questions"] == ["语序", "语序按地区比较"]
    assert entry["file_names"] == ["语序.csv", "语序.zip", "研究/语序.csv"]
    assert entry["report_titles"] == ["语序的分布"]
    for hidden in ("旧题", "内部草稿", "不返回", "称谓"):
        assert hidden not in response.text
    assert b.get("/api/researches").json()[0]["questions"] == ["称谓", "称谓按地区比较"]


def _listed(client):
    result = client.get("/api/researches")
    assert result.status_code == 200, result.text
    return {r["id"]: r for r in result.json()}


@pytest.mark.parametrize("column, broken", [
    ("payload", {"former_field": True}),
    ("payload", {"delegations": [{}]}),
    ("payload", {"files": [{"filename": "only a name"}]}),
    ("view", {"unknown_window": "obsolete"}),
    ("payload", "malformed"),
    ("view", "malformed"),
])
def test_picker_and_open_agree_even_after_same_version_restore(clients, column, broken):
    a, b, _ = clients
    first, second = create(a)["id"], create(a)["id"]
    db = a.app.state.database
    url = f"/api/researches/{first}"
    assert _listed(a)[first]["available"] is True
    with db.session() as session:
        row = session.get(ResearchRecord, first)
        original = getattr(row, column)
        if broken == "malformed":
            session.execute(text(f"UPDATE workspace_researches SET {column}='{{' WHERE id=:id"),
                            {"id": first})
        else:
            setattr(row, column, {**original, **broken})
        session.commit()
    for _ in range(2):
        entries = _listed(a)
        assert entries[first]["available"] is False
        assert not entries[first]["questions"] and not entries[first]["file_names"]
        assert entries[second]["available"] is True
        rejected = a.get(url)
        assert rejected.status_code == 409
        assert rejected.json()["code"] == "research_unreadable"
        assert rejected.json()["detail"] == entries[first]["unavailable_reason"]
    assert b.get(url).status_code == 404
    assert _listed(b) == {}
    with db.session() as session:
        session.execute(ResearchRecord.__table__.update().where(ResearchRecord.id == first)
                        .values(**{column: original}))
        session.commit()
    assert _listed(a)[first]["available"] is True
    assert a.get(url).status_code == 200


def test_deletion_requires_owner_and_current_version_but_not_a_readable_body(clients):
    a, b, _ = clients
    entry = create(a)
    other = create(b)["id"]
    url = "/api/researches/" + entry["id"]
    with a.app.state.database.session() as session:
        session.execute(text("UPDATE workspace_researches SET payload='{' WHERE id=:id"),
                        {"id": entry["id"]})
        session.commit()
    assert not _listed(a)[entry["id"]]["available"]
    body = op(expected_version=entry["version"])
    assert b.request("DELETE", url, json=body).status_code == 404
    wrong_version = op(expected_version=entry["version"] + 1)
    assert a.request("DELETE", url, json=wrong_version).status_code == 409
    assert a.request("DELETE", url, json=body).status_code == 200
    assert _listed(a) == {}
    assert _listed(b)[other]["available"]


def test_check_is_by_study_content_and_view_not_by_list_or_task(clients, monkeypatch):
    a, _, _ = clients
    first, second = create(a)["id"], create(a)["id"]
    called = []
    read = workspace.open_record

    def observe(row):
        called.append(row.id)
        return read(row)

    monkeypatch.setattr(workspace, "open_record", observe)
    _listed(a)
    assert sorted(called) == sorted([first, second])
    called.clear()
    for version in ("view_version", "version"):
        with a.app.state.database.session() as session:
            row = session.get(ResearchRecord, first)
            setattr(row, version, getattr(row, version) + 1)
            session.commit()
        _listed(a)
        _listed(a)
        assert called == [first]
        called.clear()
    with a.app.state.database.session() as session:
        session.add(ReportRow(
            id="late", research_id=second, payload={"publication": "published", "title": "报告"}
        ))
        session.commit()
    assert _listed(a)[second]["report_titles"] == ["报告"]
    assert not called


def test_damaged_search_label_cannot_hide_a_readable_study(clients):
    a, _, _ = clients
    first, second = create(a)["id"], create(a)["id"]
    with a.app.state.database.session() as session:
        session.add(ReportRow(
            id="intact", research_id=first, payload={"publication": "published", "title": "类型"}
        ))
        session.add(ReportRow(
            id="damaged", research_id=second,
            payload={"publication": "published", "title": {"wrong": "not a label"}},
        ))
        session.add(InquiryRevisionRow(
            id="question", research_id=first, subject_id="subject", version=1, payload={}
        ))
        session.flush()
        session.execute(text(
            "UPDATE workspace_inquiry_revisions SET payload='{' WHERE id='question'"
        ))
        session.commit()
    entries = _listed(a)
    assert entries[first]["report_titles"] == ["类型"]
    assert entries[second]["report_titles"] == []
    for identity in (first, second):
        assert entries[identity]["available"] is True
        assert a.get("/api/researches/" + identity).status_code == 200


def test_interrupted_read_is_retryable_and_never_cached_as_unreadable(clients, monkeypatch):
    a, _, _ = clients
    first, second = create(a)["id"], create(a)["id"]
    read = workspace.open_record

    def interrupted(row):
        if row.id == first:
            raise OSError("synthetic failure")
        return read(row)

    with monkeypatch.context() as patch:
        patch.setattr(workspace, "open_record", interrupted)
        entries = _listed(a)
        assert entries[first]["available"] is None
        assert "重试" in entries[first]["unavailable_reason"]
        assert entries[second]["available"] is True
        response = a.get("/api/researches/" + first)
        assert response.status_code == 503 and "synthetic" not in response.text
    assert _listed(a)[first]["available"] is True
    assert a.get("/api/researches/" + first).status_code == 200
