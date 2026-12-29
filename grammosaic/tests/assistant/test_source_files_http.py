"""Native originals share owned source routes and retain the PDF alias."""

import hashlib
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from grammosaic.app import assistant_http as http


@pytest.fixture
def source_client(tmp_path, monkeypatch):
    (tmp_path / "current.json").write_text(json.dumps({"sha256": "release"}))
    state = {}

    class Library:
        def __init__(self, root):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def accepts_reading(self, release, document_id):
            return release == "release"

        def document_source(self, document_id):
            return dict(state)

        def contents(self, *args, **kwargs):
            return {"source": dict(state), "units": []}

    monkeypatch.setattr(http, "LiteratureKnowledgeBase", Library)
    app = FastAPI()
    runtime = SimpleNamespace(
        store=SimpleNamespace(service=SimpleNamespace(get=lambda *args: None))
    )
    http.install_routes(
        app, runtime, lambda: SimpleNamespace(id="owner"), SimpleNamespace(literature_root=tmp_path)
    )
    with TestClient(app) as client:
        yield client, state, tmp_path


def test_native_html_file_is_checked_sandboxed_and_paths_are_private(source_client):
    client, state, root = source_client
    path = root / "book.html"
    content = b'<html><h1 id="chapter-1">Chapter one</h1></html>'
    path.write_bytes(content)
    state.update(
        source_path=str(path), source_format="html", file_sha256=hashlib.sha256(content).hexdigest()
    )
    url = "/api/researches/owned/sources/book"
    response = client.get(url + "/file?release=release")
    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-type"].startswith("text/html")
    assert "sandbox" in response.headers["content-security-policy"]
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "source_path" not in client.get(url + "?release=release").json()["source"]
    assert client.get(url + "/pdf?release=release").status_code == 404
    path.write_text("changed")
    assert client.get(url + "/file?release=release").status_code == 409
    assert client.get(url + "/file?release=old").status_code == 409


def test_pdf_alias_and_generic_file_keep_original_pdf_behavior(source_client):
    client, state, root = source_client
    path = root / "paper.pdf"
    content = b"%PDF-1.4\noriginal"
    path.write_bytes(content)
    state.update(pdf_path=str(path), file_sha256=hashlib.sha256(content).hexdigest())
    url = "/api/researches/owned/sources/paper"
    for route in ("file", "pdf"):
        response = client.get(url + f"/{route}?release=release")
        assert response.status_code == 200
        assert response.content == content
        assert response.headers["content-type"] == "application/pdf"
    assert "pdf_path" not in client.get(url + "?release=release").json()["source"]


def test_directory_view_passes_source_offsets_and_hides_internal_paths(source_client, monkeypatch):
    client, state, root = source_client
    state.update(title="Book", source_path=str(root / "book.pdf"))

    def contents(self, document_id, **arguments):
        assert document_id == "book"
        assert arguments == {"view": "overview", "offset": 30, "limit": 30, "chapter_id": None}
        return {
            "source": dict(state),
            "view": "overview",
            "structure": "source_headings",
            "total": 31,
            "offset": 30,
            "entries": [{"unit_id": "unit:methods", "title": "Methods", "offset": 120}],
            "next_offset": None,
        }

    monkeypatch.setattr(http.LiteratureKnowledgeBase, "contents", contents)
    response = client.get(
        "/api/researches/owned/sources/book?release=release&view=overview&offset=30"
    )
    assert response.status_code == 200
    assert response.json()["content"]["entries"][0]["offset"] == 120
    assert "source_path" not in response.json()["source"]
    assert (
        client.get("/api/researches/owned/sources/book?release=release&view=invalid").status_code
        == 422
    )


def test_replacement_is_resolved_independently_of_query_and_page(source_client, monkeypatch):
    client, _, _ = source_client
    active = {"work_id": "edition", "status": "active", "classification": {}, "metadata": {"title": "New"}}
    earlier = {
        "work_id": "old", "status": "suppressed", "classification": {}, "metadata": {"title": "Old"},
        "canonical_work_id": "edition",
    }

    def catalogue_page(self, **kwargs):
        assert kwargs == dict(query="Old", priority=None, offset=0, limit=1, prefer_p1=True)
        return {"items": [earlier], "offset": 0, "total": 1}

    monkeypatch.setattr(
        http.LiteratureKnowledgeBase, "catalogue_page", catalogue_page, raising=False
    )

    def catalogue(self, **kwargs):
        assert kwargs == {"work_ids": ["edition"]}
        return [active]

    monkeypatch.setattr(http.LiteratureKnowledgeBase, "catalogue", catalogue, raising=False)
    response = client.get(
        "/api/researches/owned/literature/catalogue?release=release&query=Old&limit=1"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1 and body["items"] == [{**earlier, "canonical_work": active}]
    assert "canonical_work" not in earlier


def test_range_reuses_validation_and_rejects_replaced_original(source_client, monkeypatch):
    from research_literature.reading import identity

    client, state, root = source_client
    path = root / "paper.pdf"
    content = b"%PDF-original"
    path.write_bytes(content)
    state.update(pdf_path=str(path), file_sha256=hashlib.sha256(content).hexdigest())
    calls = []
    validate = http.validate_file

    def counted(path, expected):
        def digest(path):
            calls.append(path)
            return identity.sha256(path)
        return validate(path, expected, digest)

    monkeypatch.setattr(http, "validate_file", counted)
    url = "/api/researches/owned/sources/book/file?release=release"
    for i in (0, 3):
        r = client.get(url, headers={"Range": f"bytes={i}-{i+2}"})
        assert r.status_code == 206 and r.content == content[i:i+3]
    if http.Path("/proc/self/fd").is_dir():
        assert len(calls) == 1
    path.write_bytes(b"%PDF-modified")
    assert client.get(url, headers={"Range": "bytes=0-2"}).status_code == 409
