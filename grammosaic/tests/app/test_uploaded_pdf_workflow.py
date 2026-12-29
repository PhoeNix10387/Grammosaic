"""End-to-end checks for private literature PDF preparation."""

import time
from uuid import uuid4

import pymupdf
from fastapi.testclient import TestClient

from grammosaic.app.http import create_app
from grammosaic.research.upload_jobs import UploadPreparation
from tests.fixtures.workspace import ORIGIN, create, op
from tests.fixtures.workspace import clients as clients


def _upload(client, research_id, data, operation_id):
    response = client.post(
        f"/api/researches/{research_id}/files",
        params={"filename": "source.pdf", "purpose": "literature", "operation_id": operation_id},
        content=data,
    )
    assert response.status_code == 200, response.text
    item = response.json()
    return f"/api/researches/{research_id}/files/{item['id']}", item


def _wait_for(description, get_value, done, timeout=15):
    deadline = time.monotonic() + timeout
    while True:
        value = get_value()
        if done(value):
            return value
        assert time.monotonic() < deadline, f"{description} did not finish: {value}"
        time.sleep(0.05)


def _pdf():
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((40, 40), "References: Takashima (1990).")
        pdf.new_page()
        pdf.new_page().insert_text((40, 40), "Takashima argues that the examples are grammatical.")
        pdf.set_toc([[1, "References", 1], [1, "Argument", 3]])
        return pdf.tobytes()


def test_upload_automatically_prepares_private_pdf_for_reading(clients):
    a, b, config = clients
    rid, other_rid = create(a)["id"], create(a)["id"]
    data = _pdf()
    operation = uuid4().hex
    root, item = _upload(a, rid, data, operation)
    directory = config.runtime_root / "uploads" / rid / item["id"]

    # Wait for the upload-triggered jobs without accessing the prepared route.
    _wait_for(
        "automatic preparation",
        lambda: directory,
        lambda path: all((path / f"{kind}.json").is_file() for kind in ("text", "metadata")),
    )
    status = a.get(root + "/prepared").json()
    assert (status["status"], status["metadata"]["status"]) == ("ready", "local")
    assert (status["page_count"], status["missing_pages"]) == (3, [2])
    contents = a.get(root + "/prepared", params={"view": "contents"}).json()
    assert [(row["title"], row["page"]) for row in contents["bookmarks"]] == [
        ("References", 1),
        ("Argument", 3),
    ]
    search = dict(view="search", query="Takashima", limit=1)
    first = a.get(root + "/prepared", params=search).json()
    next_page = a.get(root + "/prepared", params={**search, "offset": 1}).json()
    assert first["total"] == next_page["total"] == 2
    assert first["items"][0]["text"].startswith("References")
    match = next_page["items"][0]
    assert match["page"] == 3 and match["page_label"] is None
    assert "argues" in match["text"]

    params = {"view": "passage", "passage_id": match["passage_id"]}
    passage = a.get(root + "/prepared", params=params).json()
    assert passage["passage"] == match
    assert passage["source"]["url"] == root + "/original#page=3"
    assert passage["source"]["sha256"] == item["sha256"]
    assert passage["source"]["page_start"] == passage["source"]["page_end"] == 3

    original = a.get(root + "/original")
    assert original.content == data
    assert original.headers["content-type"] == "application/pdf"
    assert original.headers["content-disposition"].startswith("inline;")
    assert "no-store" in original.headers["cache-control"]
    for suffix in ("/original", "/prepared"):
        assert b.get(root + suffix).status_code == 404
        assert a.get(root.replace(rid, other_rid) + suffix).status_code == 404
    assert _upload(a, rid, data, operation) == (root, item)
    assert a.get(f"/api/researches/{rid}/files").json() == [item]


def test_restart_recovers_committed_upload_before_first_read(clients, monkeypatch):
    a, _, config = clients
    rid = create(a)["id"]
    data = _pdf()
    operation_id = uuid4().hex
    # Simulate an interruption after commit but before submitting either job.
    with monkeypatch.context() as patch:
        patch.setattr(UploadPreparation, "schedule", lambda self, directory: None)
        root, item = _upload(a, rid, data, operation_id)
    directory = config.runtime_root / "uploads" / rid / item["id"]
    assert (directory / "prepare").exists() and not (directory / "text.json").exists()

    with TestClient(create_app(config), headers=ORIGIN) as restarted:
        restarted.cookies.update(a.cookies)
        _wait_for(
            "restart recovery",
            lambda: directory,
            lambda path: all((path / f"{kind}.json").is_file() for kind in ("text", "metadata")),
        )
        assert restarted.get(root + "/prepared").json()["status"] == "ready"
        assert _upload(restarted, rid, data, operation_id) == (root, item)


def test_no_text_pdf_retains_original_and_reports_missing_coverage(clients):
    client, _, config = clients
    research_id = create(client)["id"]
    with pymupdf.open() as pdf:
        pdf.new_page().draw_rect((0, 0, 100, 100))
        data = pdf.tobytes()
    root, item = _upload(client, research_id, data, uuid4().hex)
    directory = config.runtime_root / "uploads" / research_id / item["id"]
    _wait_for("text preparation", lambda: directory / "text.json", lambda path: path.is_file())
    status = client.get(root + "/prepared").json()
    assert status["status"] == "no_text"
    assert status["missing_pages"] == [1]
    result = client.get(root + "/prepared", params={"view": "search", "query": "text"}).json()
    assert result["total"] == 0 and result["items"] == []
    assert client.get(root + "/original").content == data


def test_registry_requires_permission_both_at_upload_and_at_worker_start(clients, monkeypatch):
    from grammosaic.storage.workspace import ResearchRecord

    client, _, config = clients
    service = client.app.state.assistant.store.service
    worker = service.upload_preparation
    monkeypatch.setattr(worker, "schedule", lambda directory: None)
    for enabled in (False, True):
        study = client.post(
            "/api/researches", json=op(template="blank", web_search_enabled=enabled)
        ).json()
        rid = study["id"]
        _, item = _upload(client, rid, _pdf(), uuid4().hex)
        directory = config.runtime_root / "uploads" / rid / item["id"]
        assert worker.registry_allowed(directory) is enabled
        with service.database.session() as session:
            row = session.get(ResearchRecord, rid)
            row.payload = {**row.payload, "web_search_enabled": not enabled}
            session.commit()
        assert not worker.registry_allowed(directory)
