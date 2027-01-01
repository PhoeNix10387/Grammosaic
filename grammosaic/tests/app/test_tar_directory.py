"""Local TAR project imports share the pinned project and material boundaries with ZIP."""

import gzip
import hashlib
import io
import tarfile

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research import archives, code, tar_archive
from tests.fixtures.calculation_runs import command
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def packed(*entries, fmt=tarfile.PAX_FORMAT, headers=None):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=fmt, pax_headers=headers) as archive:
        for name, data in entries:
            item = name if isinstance(name, tarfile.TarInfo) else tarfile.TarInfo(name)
            if data is None:
                item.type = tarfile.DIRTYPE
                data = b""
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
    return stream.getvalue()


@pytest.mark.parametrize("suffix,media", [
    (".tar.gz", "application/gzip"), (".TGZ", "application/gzip"), (".tar", "application/x-tar"),
])
def test_original_project_and_pinned_use(clients, suffix, media):
    client, other, _ = clients
    study = create(client)
    rid = study["id"]
    base = f"/api/researches/{rid}"
    script = b"from pathlib import Path\nprint(Path('../data/x.csv').read_text().strip())\n"
    data = b"value\n42\n"
    raw = packed(
        ("./", None), ("./项目/src/main.py", script), ("项目/data/x.csv", data),
        ("项目/data", None), ("项目/empty", None), ("项目/.keep", b""),
        ("项目/nested.tgz", gzip.compress(packed(("inner.csv", data)))),
        headers={"comment": "synthetic source"},
    )
    body = raw if suffix == ".tar" else gzip.compress(raw)
    params = op(filename="合成例子" + suffix, purpose="auto")
    response = client.post(base + "/files/archive", params=params, content=body)
    assert response.status_code == 200, response.text
    value = response.json()
    assert client.post(base + "/files/archive", params=params, content=body).json() == value
    assert client.get(base).json()["version"] == study["version"] + 1
    project = value["project"]
    assert project["filename"] == params["filename"] and project["size"] == len(body)
    assert project["sha256"] == hashlib.sha256(body).hexdigest()
    original = base + "/files/" + project["id"] + "/download"
    response = client.get(original)
    assert response.content == body and response.headers["content-type"] == media
    assert other.get(original).status_code == 404
    (table,) = value["files"]
    assert table["archive"]["path"] == "项目/data/x.csv"
    assert table["archive"]["sha256"] == project["sha256"]
    assert table["sha256"] == hashlib.sha256(data).hexdigest()
    assert client.get(base + "/files/" + table["id"] + "/content").json()["rows"] == [["42"]]
    assert {"path": "项目/nested.tgz", "reason": "不展开嵌套压缩包"} in value["skipped"]
    url = base + "/projects/" + project["id"]
    members = {item["path"]: item for item in client.get(url).json()["members"]}
    assert members["项目/empty"]["kind"] == "directory"
    assert members["项目/.keep"]["size"] == 0
    pin = dict(project_id=project["id"], revision=project["revision"])
    path = "项目/src/main.py"
    query = dict(revision=project["revision"], path=path)
    assert client.get(url + "/content", params=query).json()["text"] == script.decode()
    dest = f"/api/researches/{create(client)['id']}/projects"
    copy = client.post(dest, json=op(source_research_id=rid, path=path, **pin)).json()
    assert copy["file_count"] == 1 and copy["sha256"] is None
    assert client.get(dest + "/" + copy["id"] + "/download", params=dict(
        revision=copy["revision"], path="main.py",
    )).content == script
    if suffix == ".tar.gz":
        scope = client.app.state.research, client.get("/api/auth/me").json()["id"], rid
        run = code.execute(*scope, command(
            pin, ["python", "main.py"], cwd="项目/src", paths=[path, "项目/data"],
        ))
        assert run.status == "succeeded", (run.error, run.stderr)
        assert run.stdout.strip() == "value\n42"


def members(data, limit=4096):
    return archives.project_members(io.BytesIO(data), {".csv"}, limit, [], filename="a.tgz")


def test_reject_huge_declared_lengths_before_reading_payloads():
    for kind, reason in (
        (tarfile.XHDTYPE, "扩展头"), (tarfile.GNUTYPE_LONGNAME, "扩展头"),
        (tarfile.REGTYPE, "单个文件"),
    ):
        header = tarfile.TarInfo("member")
        header.type = kind
        header.size = 1 << 32
        with pytest.raises(InvalidInputError, match=reason):
            next(members(gzip.compress(header.tobuf())))


def test_reject_late_invalid_entry_or_trailer_before_writing(clients, monkeypatch):
    from grammosaic.research import files

    client, _, config = clients
    study = create(client)
    rid = study["id"]
    root = config.runtime_root / "uploads" / rid
    first = ("first.csv", b"ok")
    data = packed(first)
    compressed = gzip.compress(data)
    monkeypatch.setattr(files, "store_original", lambda *args: pytest.fail("premature write"))
    for body in [
        b"not gzip", data, gzip.compress(b"not tar"), gzip.compress(packed()),
        compressed[:-4], compressed[:-8] + bytes(8), gzip.compress(data[:1536]),
        gzip.compress(data + data), gzip.compress(data + bytes(2 << 20)),
        gzip.compress(packed(first, ("../bad", b"x"))),
    ]:
        response = client.post(
            f"/api/researches/{rid}/files/archive", params=op(filename="a.tgz"), content=body,
        )
        assert response.status_code == 400
        assert not root.exists() or not list(root.iterdir())
    assert client.get(f"/api/researches/{rid}").json()["version"] == study["version"]


def test_namespace_types_sizes_and_extended_headers(monkeypatch):
    first = ("dir/x.csv", b"ok")
    for name in ("./dir/x.csv", "dir", "/abs", "D:/path", "a//b", "../escape", "a\\b"):
        with pytest.raises(InvalidInputError):
            next(members(gzip.compress(packed(first, (name, b"")))))
    for kind in (
        tarfile.LNKTYPE, tarfile.SYMTYPE, tarfile.BLKTYPE, tarfile.CHRTYPE, tarfile.FIFOTYPE,
        tarfile.GNUTYPE_SPARSE, tarfile.CONTTYPE, b"Y", tarfile.DIRTYPE,
    ):
        info = tarfile.TarInfo("bad")
        info.type = kind
        info.linkname = first[0]
        with pytest.raises(InvalidInputError):
            next(members(gzip.compress(packed(first, (info, b"x")))))
    long = "dir/" + "ü" * 110
    for fmt in (tarfile.GNU_FORMAT, tarfile.PAX_FORMAT):
        data = gzip.compress(packed(first, (long, b"x"), fmt=fmt))
        assert list(members(data))[-1].path == long
    for headers in (
        {"path": "../x"}, {"GNU.sparse.size": "1"}, {"x": "-" * 65536}, {"size": "invalid"},
    ):
        bad = tarfile.TarInfo("bad")
        bad.pax_headers = headers
        with pytest.raises(InvalidInputError):
            next(members(gzip.compress(packed(first, (bad, b"x")))))
    with pytest.raises(InvalidInputError, match="全局扩展头"):
        next(members(gzip.compress(packed(first, headers={"path": "overridden"}))))
    with pytest.raises(InvalidInputError, match="单个文件"):
        next(members(data, limit=1))
    for key, limit in [("MAX_ENTRIES", 2), ("MAX_FILES", 1), ("MAX_EXPANDED", 2)]:
        with monkeypatch.context() as patch:
            patch.setattr(archives, key, limit)
            with pytest.raises(InvalidInputError):
                next(members(data))
    monkeypatch.setattr(tar_archive, "_MAX_HEADERS", 512)
    with pytest.raises(InvalidInputError, match="元数据"):
        next(members(data))
