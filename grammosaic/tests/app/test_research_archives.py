"""One research revision per bounded ZIP import, individual provenance and readers."""

import hashlib
import stat
import zipfile
from uuid import uuid4

import pymupdf
import pytest

from grammosaic.research import archives, operation_receipts
from grammosaic.storage.workspace import ReceiptRecord, ResearchRecord
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create
from tests.fixtures.workspace import op as operation


def test_originals_bound_to_archive_and_path_once(clients):
    a, b, config = clients
    study = a.post(
        "/api/researches", json=operation(template="blank", web_search_enabled=False)
    ).json()
    rid = study["id"]
    base = f"/api/researches/{rid}"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Source")
        paper = pdf.tobytes()
    batch = packed(
        ("甲/", b""),
        ("甲/data.csv", b"id,v\n01,1\n"),
        ("乙/data.csv", b"id,v\n02,2\n"),
        ("文献/原文.pdf", paper),
        ("无内容.txt", b""),
        ("__MACOSX/._data.csv", b"meta"),
        ("inside.zip", packed(("also.csv", b"1"))),
        ("skip.psd", b"not included"),
    )
    op = uuid4().hex
    response = send(a, rid, batch, op)
    assert response.status_code == 200, response.text
    body = response.json()
    one, two, pdf = body["files"]
    assert [s["path"] for s in body["skipped"]] == [
        "无内容.txt",
        "__MACOSX/._data.csv",
        "inside.zip",
        "skip.psd",
    ]
    assert {f["archive"]["sha256"] for f in body["files"]} == {hashlib.sha256(batch).hexdigest()}
    assert one["archive"]["id"] == two["archive"]["id"] == pdf["archive"]["id"]
    assert one["archive"]["skipped_count"] == 4
    assert "skipped" not in one["archive"]
    query = {"archive_id": one["archive"]["id"]}
    skipped = f"{base}/files/archive/skipped"
    assert a.get(skipped, params=query).json() == body["skipped"]
    assert b.get(skipped, params=query).status_code == 404
    other = create(a)["id"]
    assert a.get(f"/api/researches/{other}/files/archive/skipped", params=query).status_code == 404
    assert one["filename"] == two["filename"] == "data.csv"
    assert one["id"] != two["id"] and one["sha256"] != two["sha256"]
    assert one["purpose"] == two["purpose"] == "data"
    assert pdf["purpose"] == "literature"
    root = config.runtime_root / "uploads" / rid
    stored = {d.name for d in root.iterdir()}
    assert {f["id"] for f in body["files"]} | {body["project"]["id"]} <= stored
    assert len(stored) == body["project"]["file_count"] + 1 == 8
    assert (root / pdf["id"] / "prepare").read_text() == "local"
    for member, expected in [(one, "甲"), (two, "乙")]:
        preview = a.get(f"{base}/files/{member['id']}/content").json()
        assert preview["source"]["archive"]["path"] == expected + "/data.csv"
        assert preview["rows"][0][1] == ("1" if member is one else "2")
    url = f"{base}/files/{pdf['id']}"
    assert a.get(url + "/download").content == paper
    assert a.get(url + "/prepared").json()["source"]["archive"] == pdf["archive"]
    assert b.get(url + "/download").status_code == 404
    assert send(b, rid, batch).status_code == 404
    assert send(a, rid, batch, op).json() == body
    assert send(a, rid, batch, op, "data").status_code == 409
    assert send(a, rid, packed(("new.txt", b"different")), op).status_code == 409
    saved = a.get(base).json()
    assert saved["files"] == body["files"]
    assert saved["version"] == study["version"] + 1


def test_same_zip_name_keeps_two_independent_import_receipts(clients):
    a, _, _ = clients
    rid = create(a)["id"]
    batches = [
        send(a, rid, packed(("data.csv", b"id,v\n1,2"), (name, b"x"))).json()
        for name in ("ignored.psd", "other.eps")
    ]
    ids = [batch["files"][0]["archive"]["id"] for batch in batches]
    assert len(set(ids)) == 2
    for identity, batch in zip(ids, batches, strict=True):
        response = a.get(
            f"/api/researches/{rid}/files/archive/skipped", params={"archive_id": identity}
        )
        assert response.json() == batch["skipped"]


@pytest.mark.parametrize("late", [False, True])
def test_material_only_receipt_cannot_claim_a_project_or_register_again(clients, monkeypatch, late):
    client, _, config = clients
    rid = create(client)["id"]
    base = f"/api/researches/{rid}"
    data = packed(("data.csv", b"id,x\n1,2"))
    op = uuid4().hex
    original = send(client, rid, data, op).raise_for_status().json()
    owner = client.get("/api/auth/me").json()["id"]
    with client.app.state.database.session() as session:
        study = session.get(ResearchRecord, rid)
        study.payload = {**study.payload, "projects": []}
        receipt = session.get(ReceiptRecord, (owner, op))
        receipt.result = {
            "research_id": rid,
            "archive": {"files": original["files"], "skipped": original["skipped"]},
        }
        session.commit()
    # A second upload of the same bytes has no bearing on the earlier operation.
    send(client, rid, data).raise_for_status()
    before = client.get(base).json()
    root = config.runtime_root / "uploads" / rid
    stored = set(root.iterdir())
    if late:
        read = operation_receipts.read_receipt
        checks = 0

        def miss_once(*args):
            nonlocal checks
            checks += 1
            return None if checks == 1 else read(*args)

        monkeypatch.setattr(operation_receipts, "read_receipt", miss_once)
    response = send(client, rid, data, op)
    assert response.status_code == 409
    assert "材料已登记" in response.json()["detail"]
    assert client.get(base).json() == before
    assert set(root.iterdir()) == stored


def test_replayed_project_must_match_the_original_upload_not_the_current_revision(clients):
    client, _, config = clients
    rid = create(client)["id"]
    base = f"/api/researches/{rid}"
    data = packed(("main.R", b"1"))
    op = uuid4().hex
    first = send(client, rid, data, op).raise_for_status().json()
    project = first["project"]
    edit = operation(base_revision=project["revision"], action="edit", path="main.R", text="2")
    head = client.post(base + "/projects/" + project["id"], json=edit).raise_for_status().json()
    assert send(client, rid, data, op).json() == first
    owner = client.get("/api/auth/me").json()["id"]
    with client.app.state.database.session() as session:
        receipt = session.get(ReceiptRecord, (owner, op))
        original = receipt.result
        receipt.result = {**original, "archive": {**first, "project": head}}
        session.commit()
        assert send(client, rid, data, op).status_code == 409
        receipt.result = original
        session.commit()
    path = config.runtime_root / "uploads" / rid / project["id"] / "original"
    path.unlink()
    path.write_bytes(data[:-1] + b"!")
    assert send(client, rid, data, op).status_code == 409
    assert client.get(base).json()["projects"] == [head]


def test_zip_integrity_and_limits_leave_no_partial_registration(clients, monkeypatch):
    client, _, config = clients
    study = create(client)
    rid = study["id"]
    root = config.runtime_root / "uploads" / rid
    first = ("first.csv", b"ok")
    link = zipfile.ZipInfo("shortcut.txt")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    late = packed(first, ("last.txt", b"second entry"))
    for data in [
        b"not zip",
        packed(),
        packed(first, (link, b"first.csv")),
        packed(first, ("./first.csv", b"duplicate")),
        packed(first, ("../escape.csv", b"escape")),
        packed(first, ("/root/file.csv", b"absolute")),
        packed(first, ("C:/file.txt", b"absolute")),
        packed(first, ("a\\b.txt", b"hidden path")),
        late.replace(b"second entry", b"wrong digest"),
    ]:
        assert send(client, rid, data).status_code == 400
        assert not root.exists() or not list(root.iterdir())
    with monkeypatch.context() as patch:
        patch.setattr(archives, "MAX_FILES", 1)
        assert send(client, rid, late).status_code == 400
    with monkeypatch.context() as patch:
        patch.setattr(archives, "MAX_EXPANDED", 12)
        assert send(client, rid, late).status_code == 400
    assert client.get(f"/api/researches/{rid}").json()["version"] == study["version"]


def test_import_storage_failure_rolls_back_originals_and_retry_works(clients, monkeypatch):
    from pathlib import Path

    client, _, config = clients
    rid = create(client)["id"]
    batch = packed(("01.txt", b"1"), ("02.txt", b"2"))
    method = Path.write_bytes

    def interrupt(path, data):
        if path.name == "original" and data == b"2":
            raise OSError("interrupted write")
        return method(path, data)

    op = uuid4().hex
    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_bytes", interrupt)
        with pytest.raises(OSError, match="interrupted write"):
            send(client, rid, batch, op)
    assert client.get(f"/api/researches/{rid}/files").json() == []
    assert not list((config.runtime_root / "uploads" / rid).iterdir())
    assert len(send(client, rid, batch, op).json()["files"]) == 2
