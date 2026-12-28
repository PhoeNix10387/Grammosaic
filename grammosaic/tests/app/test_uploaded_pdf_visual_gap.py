"""An embedded text layer may omit a visible table on a partly readable page."""

import json
import sqlite3
from contextlib import chdir, closing
from types import SimpleNamespace
from uuid import uuid4

import pymupdf
import pytest

from grammosaic.assistant.tools.handlers.files import ResearchFilesRead, research_files
from grammosaic.research import upload_jobs, upload_text
from grammosaic.research.evidence_readings import upload_reading
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


def _pdf():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 60), "Example with a table")
        for x in range(40, 481, 55):
            page.draw_line((x, 160), (x, 490), width=2)
        for y in range(160, 491, 30):
            page.draw_line((40, y), (480, y), width=2)
        page.insert_text((40, 640), "Example continued")
        pdf.new_page().draw_rect((40, 160, 450, 490), fill=(0, 0, 0))
        pdf.new_page().insert_text((40, 60), "Example in plain text")
        return pdf.tobytes()


def test_only_affected_upload_pages_carry_the_visual_warning(clients, monkeypatch):
    client, other, config = clients
    service = client.app.state.research
    monkeypatch.setattr(service, "upload_preparation", None)
    rid = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    base = f"/api/researches/{rid}/files"
    data = _pdf()

    def no_render(*args, **kwargs):
        pytest.fail("Registration and indexed reads should not render PDF pages")

    with monkeypatch.context() as patch:
        patch.setattr(pymupdf.Page, "get_pixmap", no_render)
        item = client.post(
            base,
            params={"filename": "paper.pdf", "purpose": "literature", "operation_id": uuid4().hex},
            content=data,
        ).json()
    url = f"{base}/{item['id']}"
    assert other.get(url + "/content").status_code == 404
    preview = client.get(url + "/content").json()
    assert preview["visual_gap"] is True
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        assert preview["text"] == pdf[0].get_text()
    for page in (2, 3):
        assert "visual_gap" not in client.get(url + f"/content?page={page}").json()

    with chdir(config.runtime_root / "uploads" / rid / item["id"]):
        upload_jobs.prepare("text")

    def read(view, **kwargs):
        args = ResearchFilesRead(file_id=item["id"], view=view, **kwargs)
        ctx = SimpleNamespace(owner=owner, research_id=rid)
        return research_files(SimpleNamespace(service=service), ctx, args)["value"]

    assert read("preview")["visual_gap"] is True
    # Prepared reads use the index even when the original cannot be rendered again.
    monkeypatch.setattr(pymupdf.Page, "get_pixmap", no_render)
    status = read("status")
    assert status["visual_gap_pages"] == [1]
    assert status["missing_page_count"] == 1
    contents = read("contents", limit=1)
    assert contents["pages"] == [{"page": 1, "label": None, "passage_count": 2, "visual_gap": True}]
    empty = read("search", query="not in the text layer")
    assert empty["total"] == 0 and empty["missing_page_count"] == 1
    assert empty["visual_gap_page_count"] == 1 and "visual_gap_pages" not in empty
    search = read("search", query="Example")
    first, second, plain = search["items"]
    assert first["visual_gap"] is True and second["visual_gap"] is True
    assert "visual_gap" not in plain
    passage = read("passage", passage_id=second["passage_id"])
    assert passage["visual_gap"] is True and passage["passage"] == second
    assert passage["source"]["sha256"] == item["sha256"]
    for value in (contents, search, passage):
        assert "visual_gap_pages" not in value
    for value, pointer in ((preview, ""), (passage, ""), (search, "/data/value/items/1/text")):
        reading = upload_reading(value, pointer)["reading"]
        assert reading["visual_gap"] is True and "visual_gap" not in reading["location"]
    assert "visual_gap" not in upload_reading(search, "/data/value/items/2")["reading"]
    assert upload_reading(empty, "/data/value/items/0") is None


def test_page_layout_is_optional_and_does_not_change_passage_anchors(tmp_path):
    (tmp_path / "original").write_bytes(_pdf())
    index = tmp_path / "passages.sqlite3"
    with chdir(tmp_path):
        upload_jobs.prepare("text")
        receipt = json.loads((tmp_path / "text.json").read_bytes())
        assert receipt.pop("visual_gap_pages") == [1]
        with closing(sqlite3.connect(index)) as db, db:
            db.execute("ALTER TABLE page DROP COLUMN visual_gap")
        upload_jobs.save(tmp_path, "text", receipt)
        status = upload_jobs.load(tmp_path, "text")
        assert status["status"] == "ready" and "visual_gap_pages" not in status
        before = upload_text.passage(index, "p1-b2")
        assert before == upload_text.search(index, "continued")[0]
        assert "visual_gap" not in before
        upload_jobs.prepare("text")
        assert upload_text.passage(index, "p1-b2") == {**before, "visual_gap": True}
        assert upload_text.checked_state(index)["anchors_sha256"] == receipt["anchors_sha256"]
