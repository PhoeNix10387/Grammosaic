"""Persisted unsupported contents cannot disable the research chooser."""

from copy import deepcopy

from grammosaic.app.storage import InquiryRevisionRow, ReportRow, ResearchRecord
from grammosaic.research import workspace
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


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
                "files": [{"filename": f"{label}.csv", "preview": "不返回预览",
                           "archive": {"filename": f"{label}.zip", "path": f"研究/{label}.csv"}}],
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
    def fail(*args, **kwargs):
        raise AssertionError("Listing must not hydrate a study")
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
