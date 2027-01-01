"""An attachment pins a directory. Editing never rewrites it or its material originals."""

import hashlib
import io
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.errors import NotFoundError
from grammosaic.research import projects
from grammosaic.research.discussion_contracts import ProjectReference
from grammosaic.storage.workspace import ProjectRevisionRow, ResearchRecord
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def intake(client, *entries):
    rid = create(client)["id"]
    response = send(client, rid, packed(*entries))
    assert response.status_code == 200, response.text
    value = response.json()["project"]
    return rid, f"/api/researches/{rid}/projects/{value['id']}", value


def change(client, url, project, action, **fields):
    body = op(base_revision=project["revision"], action=action, **fields)
    return client.post(url, json=body)


def test_archive_retains_unregistered_members_and_verified_source(clients, tmp_path):
    a, b, config = clients
    rid = create(a)["id"]
    base = f"/api/researches/{rid}"
    script = 'print("漢字")\n'
    src = packed(
        ("甲/main.R", script.encode()),
        ("乙/main.R", b"q()"),
        ("renv.lock", b"{}"),
        ("empty/", b""),
        ("empty/.keep", b""),
        ("folder/", b""),
        ("opaque.exe", b"\xfe\0bin"),
        ("nested.zip", packed(("inner.csv", b"1"))),
    )
    identity = uuid4().hex
    value = send(a, rid, src, identity).json()
    project = value["project"]
    pid, first = project["id"], project["revision"]
    assert value["files"] == [] and len(value["skipped"]) == project["file_count"] == 6
    assert a.get(base).json()["projects"] == [project]
    assert a.get("/api/researches").json()[0]["file_names"] == ["研究.ZIP"]
    assert project["sha256"] == hashlib.sha256(src).hexdigest()
    assert send(a, rid, src, identity).json() == value
    assert (
        a.get(base + "/files/archive/skipped", params={"archive_id": identity}).json()
        == (value["skipped"])
    )
    raw = f"{base}/files/{pid}"
    assert a.get(raw + "/download").content == src
    assert a.get(raw + "/content").status_code == 404
    url = f"{base}/projects/{pid}"
    assert b.get(raw + "/download").status_code == b.get(url).status_code == 404
    data = a.get(url).json()
    paths = {item["path"]: item for item in data["members"]}
    assert len(paths) == 10 and len(data["versions"]) == 1
    assert "inner.csv" not in str(data) and "blob_id" not in str(data)
    assert paths["empty/.keep"]["size"] == 0
    assert paths["folder"]["kind"] == "directory"

    def read(path, **kw):
        return a.get(url + "/content", params={"revision": first, "path": path, **kw}).json()

    part = read("甲/main.R", offset=7, limit=2)
    assert part["text"] == "漢字" and part["next_offset"] == 9
    assert read("乙/main.R")["text"] == "q()"
    assert read("opaque.exe")["text"] is None
    assert read("empty/.keep")["text"] == ""
    assert change(a, url, project, "edit", path="opaque.exe", text="x").status_code == 400
    for path in ("folder", "main.R", "../甲/main.R", "nested.zip/inner.csv"):
        assert a.get(url + "/download", params=dict(revision=first, path=path)).status_code in (
            400,
            404,
        )
    root = config.runtime_root / "uploads" / rid
    original = root / pid / "original"
    assert not original.stat().st_mode & 0o222
    original.unlink()
    original.write_bytes(src[:-1] + b"\x88")
    assert a.get(raw + "/download").status_code == 409
    # Damage to the ZIP does not silently replace its bytes with a reconstruction.
    assert read("甲/main.R")["text"] == script
    with a.app.state.database.session() as db:
        blob = db.get(ProjectRevisionRow, first).payload["members"]["乙/main.R"]["blob_id"]
    path = root / blob / "original"
    path.unlink()
    other = tmp_path / "not-an-upload"
    other.write_bytes(b"q()")
    path.symlink_to(other)
    params = dict(revision=first, path="乙/main.R")
    assert a.get(url + "/content", params=params).status_code == 409
    path.unlink()
    os.link(other, path)
    assert a.get(url + "/download", params=params).status_code == 409
    path.unlink()
    path.write_bytes(b"Q()")
    assert a.get(url + "/download", params=params).status_code == 409


def test_edit_rename_restore_and_freeze_are_version_specific(clients):
    a, _, _ = clients
    rid, url, first = intake(a, ("a/main.R", b"1"), ("b/main.R", b"2"), ("a/data.csv", b"x\n1"))
    base = f"/api/researches/{rid}"
    api = a.app.state.research
    raw = base + "/files/" + first["id"] + "/download"
    archive = a.get(raw).content
    (file,) = a.get(base).json()["files"]
    ref = ProjectReference(project_id=first["id"], revision=first["revision"])
    for bad in ("b", "b/main.R", "a/inner", "missing/new", "/abs", "../test"):
        assert change(a, url, first, "rename", path="a", new_path=bad).status_code == 400
    second = change(a, url, first, "rename", path="a", new_path="新版").json()
    assert second["generation"] == 2
    params = dict(revision=second["revision"], path="新版/data.csv")
    assert a.get(url + "/content", params=params).json()["member"]["file_id"] == file["id"]
    edit = op(action="edit", base_revision=second["revision"], path="新版/data.csv", text="x\n3")
    third = a.post(url, json=edit).json()
    assert third["generation"] == 3
    assert change(a, url, second, "restore", restore_revision=first["revision"]).status_code == 409
    content = a.get(url + "/content", params={**params, "revision": third["revision"]}).json()
    assert content["text"] == "x\n3" and content["member"]["file_id"] is None
    assert a.get(base + "/files/" + file["id"] + "/download").content == b"x\n1"
    fourth = change(a, url, third, "restore", restore_revision=first["revision"]).json()
    assert fourth["generation"] == 4 and fourth["revision"] != first["revision"]
    assert a.post(url, json=edit).json() == third
    assert a.post(url, json={**edit, "text": "other"}).status_code == 409
    tree = a.get(url).json()
    assert tree["project"] == fourth
    assert tree["members"] == a.get(url, params={"revision": first["revision"]}).json()["members"]
    assert [v["action"] for v in tree["versions"]] == ["restore", "edit", "rename", "import"]
    assert archive == a.get(raw).content
    with api.database.session() as session:
        owner = session.get(ResearchRecord, rid).owner_id
    assert freeze_reference(api, owner, rid, ref)["value"] == first
    with pytest.raises(NotFoundError):
        freeze_reference(api, owner, rid, ref.model_copy(update={"revision": "unknown"}))


@pytest.mark.parametrize("retry", [True, False])
def test_two_actual_writers_commit_only_one_revision_and_one_blob(clients, monkeypatch, retry):
    a, _, config = clients
    rid, url, first = intake(a, ("src/a.py", b"1"))
    service = a.app.state.research
    owner = a.get("/api/auth/me").json()["id"]
    barrier = Barrier(2, timeout=15)
    original = projects._prepare_change

    def ready(*args):
        result = original(*args)
        barrier.wait()
        return result

    monkeypatch.setattr(projects, "_prepare_change", ready)
    initial = op(base_revision=first["revision"], action="edit", path="src/a.py", text="2")
    other = initial if retry else {**initial, **op(text="different")}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda body: a.post(url, json=body), [initial, other]))
    assert sorted(r.status_code for r in responses) == ([200, 200] if retry else [200, 409])
    tree = a.get(url).json()
    assert tree["project"]["generation"] == len(tree["versions"]) == 2
    assert all(r.json() == tree["project"] for r in responses if r.is_success)
    current = projects.content(
        service, owner, rid, first["id"], tree["project"]["revision"], "src/a.py"
    )
    assert current.text in {"2", "different"}
    assert len(list((config.runtime_root / "uploads" / rid).iterdir())) == 3


def test_transfer_requires_a_single_owned_revision_and_never_confers_archive_access(clients):
    a, b, config = clients
    rid, url, first = intake(a, ("a/main.R", b"one"), ("b/main.R", b"neighbour"))
    edited = change(a, url, first, "edit", path="a/main.R", text="two").json()
    target = create(a)["id"]
    other = create(b)["id"]
    to = f"/api/researches/{target}"
    dest = to + "/projects"
    body = op(
        source_research_id=rid, project_id=first["id"], revision=first["revision"], path="a/main.R"
    )
    assert b.post(f"/api/researches/{other}/projects", json=body).status_code == 404
    assert b.post(dest, json=body).status_code == 404
    assert a.post(dest, json={**body, "path": "a"}).status_code == 400
    assert a.post(dest, json={**body, "revision": "head"}).status_code == 404
    assert a.post(dest, json={**body, "source_research_id": target}).status_code == 404
    copied = a.post(dest, json=body).json()
    assert a.post(dest, json=body).json() == copied
    assert a.post(dest, json={**body, "revision": edited["revision"]}).status_code == 409
    assert copied["filename"] == "main.R" and copied["file_count"] == 1
    assert copied["archive_id"] is copied["sha256"] is copied["size"] is None
    assert a.get(to).json()["files"] == []
    project = dest + "/" + copied["id"]
    tree = a.get(project).json()
    assert [i["path"] for i in tree["members"]] == ["main.R"]
    assert rid not in str(tree) and first["id"] not in str(tree) and "neighbour" not in str(tree)
    assert a.get(project, params={"revision": first["revision"]}).status_code == 404
    assert a.get(dest + "/" + first["id"]).status_code == 404
    for identity in (first["id"], copied["id"]):
        assert a.get(f"{to}/files/{identity}/download").status_code == 404
    assert (
        change(a, project, copied, "restore", restore_revision=first["revision"]).status_code == 404
    )
    params = dict(revision=copied["revision"], path="b/main.R")
    assert a.get(project + "/download", params=params).status_code == 404
    assert a.get(project + "/download", params={**params, "path": "main.R"}).content == b"one"
    assert len(list((config.runtime_root / "uploads" / target).iterdir())) == 1
    with a.app.state.database.session() as session:
        assert session.get(ProjectRevisionRow, copied["revision"]).payload["source"] == {
            "research_id": rid,
            "project_id": first["id"],
            "revision": first["revision"],
            "path": "a/main.R",
            "sha256": hashlib.sha256(b"one").hexdigest(),
        }


def test_one_text_source_across_analyses_no_siblings_and_no_image_shortcut(clients, tmp_path):
    from grammosaic.errors import InvalidInputError
    from grammosaic.research import code
    from grammosaic.research.code_inputs import ProjectFileInput, project_mount, resolve_files

    a, _, _ = clients
    service = a.app.state.research
    owner = a.get("/api/auth/me").json()["id"]
    rid, url, first = intake(
        a,
        ("a/main.R", b"stop('never run this')"),
        ("b/main.R", b"private"),
        ("doc.pdf", b"%PDF-1.7\nraw content\n%%EOF"),
        ("nested", packed(("inner", b"1"))),
    )
    scope = service, owner, rid
    pid, revision = first["id"], first["revision"]
    for index, name in enumerate(["doc.pdf", "nested"]):
        assert projects.content(*scope, pid, revision, name, assistant=True).text is None
        req = ProjectFileInput(**project_mount(pid, revision, name))
        with pytest.raises(InvalidInputError):
            resolve_files(*scope, [req], tmp_path / str(index))
    binding = project_mount(pid, revision, "a/main.R")
    assert binding["name"] != project_mount(pid, revision, "b/main.R")["name"]
    assert change(a, url, first, "edit", path="a/main.R", text="new").status_code == 200
    runner = """from pathlib import Path
fs=list(Path('/work/files').iterdir())
assert len(fs)==1 and fs[0].read_text()=="stop('never run this')"
print(fs[0].read_text())"""
    first_run = code.execute(
        *scope, code.CodeCommand(**op(title="A", language="python", code=runner, files=[binding]))
    )
    assert first_run.status == "succeeded", (first_run.error, first_run.stderr)
    (mounted,) = first_run.resolved_files
    saved = code.read_bound_input(service, first_run, mounted.name)
    assert saved["project_file"]["revision"] == revision
    assert saved["project_file"]["path"] == "a/main.R"
    second_run = code.execute(
        *scope,
        code.CodeCommand(
            **op(title="B", language="python", code=runner, files=[saved["mount_again"]])
        ),
    )
    assert second_run.status == "succeeded", (second_run.error, second_run.stderr)
    assert second_run.analysis_id and second_run.analysis_id != first_run.analysis_id
    assert second_run.resolved_files[0].provenance == mounted.provenance
    with pytest.raises(NotFoundError):
        resolve_files(
            service, owner, create(a)["id"], [ProjectFileInput(**binding)], tmp_path / "other"
        )


def test_project_only_package_count_limits_are_separate_from_remote_data():
    from grammosaic.errors import InvalidInputError
    from grammosaic.research import archives

    data = packed(*[(f"{i}.txt", b"1") for i in range(201)])
    assert len(list(archives.project_members(io.BytesIO(data), {".txt"}, 100, []))) == 201
    with pytest.raises(InvalidInputError):
        list(archives.members(io.BytesIO(data), {".txt"}, 100, []))
    with pytest.raises(InvalidInputError):
        list(
            archives.project_members(
                io.BytesIO(packed(*[(f"{i}.R", b"1") for i in range(513)])), {}, 100, []
            )
        )


def test_unreadable_preview_is_not_a_missing_member_or_a_claim_about_an_old_zip(clients):
    a, _, _ = clients
    opaque = b"[" * 20_000 + b"0" + b"]" * 20_000
    rid, url, first = intake(a, ("lang.json", opaque), ("data.csv", b"id,x\n1,23"))
    base = f"/api/researches/{rid}"
    items = {item["filename"]: item for item in a.get(base + "/files").json()}
    assert not items["lang.json"]["readable"] and items["data.csv"]["readable"]
    assert (
        a.get(url + "/download", params=dict(revision=first["revision"], path="lang.json")).content
        == opaque
    )
    # A past registration may preserve member checksums while lacking all ZIP bytes.
    old = create(a)["id"]
    with a.app.state.database.session() as session:
        record = session.get(ResearchRecord, old)
        record.payload = {**record.payload, "files": [items["data.csv"]]}
        session.commit()
    other = f"/api/researches/{old}"
    assert not a.get(other).json().get("projects")
    assert a.get(other + "/projects/" + first["id"]).status_code == 404
    for identity in [first["id"], first["archive_id"], first["sha256"]]:
        assert a.get(other + "/files/" + identity + "/download").status_code == 404


def test_replaying_an_operation_that_commits_during_preparation_is_idempotent(
    clients,
    monkeypatch,
):
    a, _, config = clients
    rid, url, first = intake(a, ("main.R", b"1"))
    body = op(base_revision=first["revision"], action="edit", path="main.R", text="2")
    prepare = projects._prepare_change
    committed = []

    def after_other_tab(*args):
        monkeypatch.setattr(projects, "_prepare_change", prepare)
        committed.append(a.post(url, json=body).raise_for_status().json())
        return prepare(*args)

    monkeypatch.setattr(projects, "_prepare_change", after_other_tab)
    assert a.post(url, json=body).json() == committed[0]
    assert len(a.get(url).json()["versions"]) == 2
    assert len(list((config.runtime_root / "uploads" / rid).iterdir())) == 3
