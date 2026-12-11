"""Library and saved web materials use the same owned research shelf and discussion."""

import json
import sqlite3

import pytest
from research_literature.reading.identity import sha256
from research_literature.search.knowledge_base import catalog_content_sha256

from grammosaic.errors import ConflictError
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


@pytest.fixture
def materials(clients, tmp_path):
    a, b, config = clients
    service = a.app.state.relationships.research
    service.config = config.model_copy(update={"literature_root": tmp_path / "sources"})
    root = service.config.literature_root
    root.mkdir(parents=True)
    with sqlite3.connect(root / "catalog.sqlite") as db:
        db.executescript("""
            CREATE TABLE works(work_id TEXT PRIMARY KEY,payload TEXT);
            CREATE TABLE work_selections(work_id TEXT,selected_document_id TEXT);
            CREATE TABLE documents(document_id TEXT,work_id TEXT,sha256 TEXT,title TEXT,
                authors TEXT,year INTEGER,doi TEXT,source_path TEXT,venue TEXT);
            CREATE TABLE work_classifications(work_id TEXT,record TEXT);
        """)
        for identity in ("available", "metadata"):
            db.execute(
                "INSERT INTO works VALUES (?,?)",
                (
                    identity,
                    json.dumps(
                        {
                            "title": identity,
                            "authors": [{"family": "Researcher", "given": "A"}],
                            "year": 2025,
                            "doi": "10.test/" + identity,
                        }
                    ),
                ),
            )
        db.execute("INSERT INTO work_selections VALUES ('available','document')")
        db.execute(
            "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?)",
            (
                "document",
                "available",
                "a" * 64,
                "Authoritative document title",
                json.dumps([{"family": "Researcher", "given": "A"}]),
                2025,
                "10.test/available",
                "document.pdf",
                "Journal of Synthetic Research",
            ),
        )
    parts = {}
    (root / "document.pdf").write_bytes(b"synthetic PDF")
    (root / "document.sqlite").write_bytes(b"synthetic available shard")
    documents = [{"document_id": "document", "file_sha256": "a" * 64}]
    values = {
        "parsed": {
            "status": "complete",
            "documents": [
                {
                    **documents[0],
                    "preferred": "raw",
                    "versions": {"raw": "raw"},
                    "files": {"raw/document.json": {"sha256": "b" * 64}},
                }
            ],
        },
        "chunks": {
            "status": "complete_not_selected",
            "documents": [
                {
                    **documents[0],
                    "preferred": "raw",
                    "parse_sha256": "b" * 64,
                    "relative_path": "document.sqlite",
                }
            ],
        },
        "embeddings": {
            "status": "complete_not_selected",
            "profile": "synthetic",
            "documents": [{**documents[0], "row_count": 1}],
        },
    }
    for name in ("parsed", "chunks", "embeddings", "search"):
        value = values.get(name) or {
            "status": "complete_not_selected",
            "profile": "synthetic",
            "documents": 1,
            "rows": 1,
            "chunk_manifest_sha256": parts["chunks"]["sha256"],
            "embedding_manifest_sha256": parts["embeddings"]["sha256"],
        }
        path = root / (name + ".json")
        path.write_text(json.dumps(value))
        parts[name] = {"manifest": path.name, "sha256": sha256(path)}
    release = root / "release.json"
    release.write_text(
        json.dumps(
            {
                "schema": "literature-knowledge-base-v1",
                "status": "locked",
                **parts,
                "catalog_content_sha256": catalog_content_sha256(root / "catalog.sqlite"),
            }
        )
    )
    version = sha256(release)
    (root / "current.json").write_text(json.dumps({"release": release.name, "sha256": version}))
    research = create(a)
    return a, b, service, research, "/api/researches/" + research["id"], version


def test_material_save_deduplicates_removes_and_checks_owner(materials):
    a, b, service, research, route, version = materials
    body = {"work_id": "available", "release": version}
    saved = a.post(route + "/literature", json=body)
    assert saved.status_code == 200, saved.text
    item = saved.json()["literature"][0]
    assert item["title"] == "Authoritative document title"
    assert item["document_id"] == "document"
    assert item["file_sha256"] == "a" * 64
    assert item["readable"] is True
    assert item["authors"] == [{"family": "Researcher", "given": "A"}]
    assert len(a.post(route + "/literature", json=body).json()["literature"]) == 1
    assert a.get(route).json()["literature"] == [item]
    assert b.post(route + "/literature", json=body).status_code == 404
    assert b.delete(route + "/literature/available").status_code == 404
    assert a.post(route + "/literature", json={**body, "title": "forged"}).status_code == 422
    assert a.post(route + "/literature", json={**body, "release": "old"}).status_code == 409
    assert a.post(route + "/literature", json={**body, "work_id": "absent"}).status_code == 404
    assert a.delete(route + "/literature/available").json()["literature"] == []
    assert a.post(route + "/literature", json=body).status_code == 200


def test_metadata_only_material_and_reference_freeze(materials):
    a, b, service, research, route, version = materials
    reference = {"kind": "literature", "work_id": "metadata", "release": version}
    snapshot = a.post(route + "/references/read", json=reference)
    assert snapshot.status_code == 200, snapshot.text
    value = snapshot.json()["value"]
    assert value["readable"] is False
    assert value["document_id"] is None
    assert value["file_sha256"] is None
    assert a.get(route).json()["literature"] == []
    assert b.post(route + "/references/read", json=reference).status_code == 404
    body = {k: v for k, v in reference.items() if k != "kind"}
    assert a.post(route + "/literature", json=body).json()["literature"] == [value]
    assert a.delete(route + "/literature/metadata").status_code == 200
    assert snapshot.json()["value"] == value
    assert a.post(route + "/references/read", json=reference).json()["value"] == value


def test_stopped_task_cannot_change_materials(materials):
    a, b, service, research, route, version = materials
    with service.database.session() as session:
        from grammosaic.app.storage import ResearchRecord

        owner = session.get(ResearchRecord, research["id"]).owner_id
    context = {"task_id": "missing-stopped-task", "generation": 1}
    with pytest.raises(ConflictError):
        service.add_literature(
            owner, research["id"], {"work_id": "metadata", "release": version}, task_context=context
        )
    with pytest.raises(ConflictError):
        service.remove_literature(owner, research["id"], "metadata", task_context=context)
    assert a.get(route).json()["literature"] == []


def test_message_attachment_retains_original_metadata_after_material_removed(materials):
    from uuid import uuid4

    from grammosaic.app.storage import ResearchRecord
    from grammosaic.assistant.tasks.store import StartTask

    a, b, service, research, route, version = materials
    store = a.app.state.assistant.store
    store.config = service.config
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
    task = store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=research["version"],
            question="Discuss this publication",
            references=[
                {
                    "kind": "literature",
                    "work_id": "available",
                    "release": version,
                }
            ],
        ),
    )
    expected = task["references"][0]
    assert expected["value"]["title"] == "Authoritative document title"
    assert service.remove_literature(owner, research["id"], "available")["literature"] == []
    # Reading an already sent message uses its frozen value, even if the catalogue goes away.
    (service.config.literature_root / "current.json").unlink()
    assert store.get(owner, research["id"], task["id"])["references"] == [expected]


@pytest.mark.parametrize(("returned_text", "scope"), [(None, "citation_only"), ("Page excerpt.", "page_read")])
def test_web_source_http_shelf_and_message_share_saved_reading(materials, returned_text, scope):
    from uuid import uuid4

    from grammosaic.app.storage import ResearchRecord
    from grammosaic.assistant.tasks.store import StartTask
    from grammosaic.assistant.tasks.web_sources import web_artifacts

    a, b, service, research, route, _ = materials
    store = a.app.state.assistant.store
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
    task = store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=research["version"],
            question="Read the source.",
        ),
    )
    response = {
        "id": "web-http",
        "output": [
            {
                "type": "web_search_call",
                "id": "web-http-page",
                "status": "completed",
                "action": {"type": "open_page", "url": "https://wals.info/"},
                "page": {"title": "WALS Online", **({"text": returned_text} if returned_text else {})},
                "signature": "private-page-signature",
            }
        ],
    }
    assert store.write(task["id"], task["generation"], "model_completed", {"response": response})
    ref = web_artifacts(response, research_id=research["id"])[0]["result_ref"]
    body = {"source_ref": ref}
    saved = a.post(route + "/literature", json=body)
    assert saved.status_code == 200, saved.text
    item = saved.json()["literature"][0]
    assert item["release"] is None and item["origin"] == "web"
    assert item["url"] == "https://wals.info/" and item["reading_scope"] == scope
    reference = {"kind": "literature", **body}
    snapshot = a.post(route + "/references/read", json=reference)
    assert snapshot.status_code == 200, snapshot.text
    assert snapshot.json()["value"] == item
    assert "private-page-signature" not in snapshot.text
    assert b.post(route + "/literature", json=body).status_code == 404
    assert a.post(route + "/literature", json={**body, "work_id": "available"}).status_code == 422
    assert a.post(route + "/literature", json={"source_ref": ref + "#/missing"}).status_code == 409
    assert store.write(task["id"], task["generation"], "result", {}, status="succeeded")
    next_task = store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=service.get(owner, research["id"])["version"],
            question="Discuss this source.",
            references=[reference],
        ),
    )
    assert next_task["references"][0]["value"] == item
    assert a.delete(route + "/literature/" + item["work_id"]).status_code == 200
    assert store.get(owner, research["id"], next_task["id"])["references"][0]["value"] == item
