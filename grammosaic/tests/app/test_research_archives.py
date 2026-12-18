"""One research revision per bounded ZIP import, individual provenance and readers."""

import hashlib
import stat
import zipfile
from uuid import uuid4

import pymupdf
import pytest

from grammosaic.research import archives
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
        ("skip.png", b"not included"),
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
        "skip.png",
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
    assert {d.name for d in root.iterdir()} == {f["id"] for f in body["files"]}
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
        for name in ("ignored.jpeg", "other.png")
    ]
    ids = [batch["files"][0]["archive"]["id"] for batch in batches]
    assert len(set(ids)) == 2
    for identity, batch in zip(ids, batches, strict=True):
        response = a.get(
            f"/api/researches/{rid}/files/archive/skipped", params={"archive_id": identity}
        )
        assert response.json() == batch["skipped"]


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
        packed(("empty.txt", b""), ("a.exe", b"1")),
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
