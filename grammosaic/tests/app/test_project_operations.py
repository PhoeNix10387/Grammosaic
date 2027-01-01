"""Assistant directory operations use exact versions and cannot change the original."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.errors import (
    ConflictError,
    InvalidAuthorizationError,
    InvalidInputError,
    NotFoundError,
    StaleVersionError,
)
from grammosaic.research import project_operations as ops
from grammosaic.research import projects
from grammosaic.research.turn_changes import restore_changes
from grammosaic.storage.workspace import ResearchRecord, TaskRow
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create

CONTEXT = {"task_id": "project-task", "generation": 1}


@pytest.fixture
def project(clients):
    client, _, _ = clients
    service = client.app.state.research
    rid = create(client)["id"]
    data = packed(
        ("甲/main.R", "aaa\n路径\n路径 甲".encode()),
        ("甲乙/main.R", "路径 乙".encode()),
        ("文档.pdf", b"%PDF-1.0 hidden %%EOF"),
        ("empty.R", b""),
        ("data.csv", b"n\n1"),
    )
    result = send(client, rid, data).raise_for_status().json()["project"]
    with service.database.session() as session:
        owner = session.get(ResearchRecord, rid).owner_id
        session.add(
            TaskRow(
                id=CONTEXT["task_id"],
                research_id=rid,
                kind="assistant",
                status="running",
                generation=1,
                version=1,
                payload={},
            )
        )
        session.commit()
    return (service, owner, rid), {"project_id": result["id"], "revision": result["revision"]}


def write(scope, address, operation_id=None, **kw):
    return ops.edit(
        *scope,
        ops.ProjectWrite(**address, **kw, operation_id=operation_id or uuid4().hex),
        task_context=CONTEXT,
    )


def test_exact_search_pagination_and_authority(project, clients):
    scope, addr = project
    _, other, _ = clients
    search = ops.ProjectInspect(**addr, action="search", query="路径", path="甲", limit=1)
    first = ops.inspect(*scope, search)
    assert first["next_offset"] == 1
    second = ops.inspect(*scope, search.model_copy(update={"offset": 1}))
    assert second["next_offset"] is None
    for i, page in enumerate([first, second]):
        (row,) = page["results"]
        assert row["line"] == i + 2 and row["match_offset"] == 4 + 3 * i
        assert row["path"] == "甲/main.R"
        content = projects.content(
            *scope,
            **addr,
            path=row["path"],
            offset=row["offset"],
            limit=row["end"] - row["offset"],
            assistant=True,
        )
        assert row["text"] == content.text and row["sha256"] == content.member.sha256
    names = ops.ProjectInspect(**addr, action="search", scope="path", query="main.R")
    assert {v["path"] for v in ops.inspect(*scope, names)["results"]} == {
        "甲/main.R",
        "甲乙/main.R",
    }
    assert not ops.inspect(*scope, ops.ProjectInspect(**addr, action="search", query="hidden"))[
        "results"
    ]
    assert (
        ops.inspect(*scope, ops.ProjectInspect(**addr, action="search", query="empty.R"))[
            "results"
        ][0]["kind"]
        == "path"
    )
    foreign = scope[0], other.get("/api/auth/me").json()["id"], scope[2]
    with pytest.raises(NotFoundError):
        ops.inspect(*foreign, search)
    with pytest.raises(NotFoundError):
        write(foreign, addr, action="create", path="x", new_text="")
    with pytest.raises(NotFoundError):
        ops.inspect(*scope, ops.ProjectInspect(**addr, action="diff", base_revision="unknown"))


def test_edit_diff_and_restore_keep_archive_materials_and_old_counts(project, clients):
    scope, addr = project
    client, _, _ = clients
    url = f"/api/researches/{scope[2]}"
    archive = url + "/files/" + addr["project_id"] + "/download"
    raw = client.get(archive).content
    original = client.get(url).json()
    replace = dict(action="replace", path="data.csv", old_text="1", new_text="一")
    result = write(scope, addr, **replace)
    updated = {**addr, "revision": result["revision"]}
    diff = ops.inspect(
        *scope, ops.ProjectInspect(**updated, action="diff", base_revision=addr["revision"])
    )
    (row,) = diff["results"]
    assert row["before"]["text"] == "n\n1" and row["after"]["text"] == "n\n一"
    assert row["after"]["change_offset"] == 2 and row["after"]["change_end"] == 3
    assert projects.content(*scope, **updated, path="data.csv").member.file_id is None
    assert projects.content(*scope, **addr, path="data.csv").text == "n\n1"
    created = write(scope, updated, action="create", path="新/深/空.R", new_text="")
    latest = {**addr, "revision": created["revision"]}
    assert projects.summary(*scope, **latest).file_count == 6
    assert projects.summary(*scope, **updated).file_count == 5
    renamed = write(scope, latest, action="rename", path="新/深", new_path="另/目录")
    now = {**addr, "revision": renamed["revision"]}
    assert projects.content(*scope, **now, path="另/目录/空.R").text == ""
    removed = ops.inspect(
        *scope,
        ops.ProjectInspect(
            **now, action="diff", base_revision=created["revision"], path="新/深/空.R"
        ),
    )
    (row,) = removed["results"]
    assert row["change"] == "removed" and row["before"]["text"] == "" and row["after"] is None
    current = client.get(url).json()
    for key in ("files", "materials", "analyses", "judgments"):
        assert current.get(key) == original.get(key)
    restored = projects.change(
        *scope,
        addr["project_id"],
        projects.ProjectChange(
            operation_id=uuid4().hex,
            action="restore",
            base_revision=renamed["revision"],
            restore_revision=addr["revision"],
        ),
    )
    assert restored["file_count"] == 5
    assert client.get(archive).content == raw


def test_no_ambiguous_or_unsafe_edit(project):
    scope, addr = project
    for kw in (
        dict(action="replace", path="甲/main.R", old_text="aa", new_text="x"),
        dict(action="replace", path="甲/main.R", old_text="absent", new_text="x"),
        dict(action="replace", path="文档.pdf", old_text="hidden", new_text="ok"),
        dict(action="rename", path="文档.pdf", new_path="fake.txt"),
        dict(action="rename", path="甲", new_path="甲/内"),
        dict(action="rename", path="甲/main.R", new_path="甲乙/main.R"),
        dict(action="create", path="../x", new_text=""),
        dict(action="create", path="data.csv", new_text="overwritten"),
        dict(action="create", path="data.csv/x", new_text=""),
        dict(action="create", path="x", new_text="汉" * 400000),
        dict(action="create", path="x", new_text="a\0b"),
    ):
        with pytest.raises(InvalidInputError):
            write(scope, addr, **kw)
    with pytest.raises(ValidationError):
        write(scope, addr, action="replace", path="empty.R", old_text="", new_text="x")
    with pytest.raises(ValidationError):
        write(scope, addr, action="create", path="x" * 1025, new_text="")
    assert len(projects.tree(*scope, **addr).versions) == 1


def restrict(service, mode, forbid):
    with service.database.session() as session:
        task = session.get(TaskRow, CONTEXT["task_id"])
        task.payload = {
            "operation_scope": {"mode": mode, "forbid": forbid, "products": [], "target": "x"}
        }
        session.commit()


def test_recheck_authority_at_commit_and_cleanup_staged_bytes(project, clients, monkeypatch):
    scope, addr = project
    uploads = clients[2].runtime_root / "uploads" / scope[2]
    originals = set(uploads.iterdir())
    prepare = ops.ProjectWrite.prepare

    def revoke(*args):
        result = prepare(*args)
        restrict(scope[0], "research", ["edit"])
        return result

    kw = dict(action="create", path="x", new_text="x")
    restrict(scope[0], "read", [])
    with pytest.raises(InvalidAuthorizationError):
        write(scope, addr, **kw)
    restrict(scope[0], "research", ["compute"])
    with monkeypatch.context() as patch:
        patch.setattr(ops.ProjectWrite, "prepare", revoke)
        with pytest.raises(InvalidAuthorizationError):
            write(scope, addr, **kw)
    assert set(uploads.iterdir()) == originals
    restrict(scope[0], "research", ["compute"])
    assert write(scope, addr, **kw)["generation"] == 2


@pytest.mark.parametrize("replay", [True, False])
def test_two_writers_and_retry(project, clients, monkeypatch, replay):
    scope, addr = project
    uploads = clients[2].runtime_root / "uploads" / scope[2]
    originals = set(uploads.iterdir())
    prepare = ops.ProjectWrite.prepare
    barrier = Barrier(2, timeout=15)

    def staged(*args):
        result = prepare(*args)
        barrier.wait()
        return result

    def execute(token):
        try:
            return write(scope, addr, operation_id=token, action="create", path="new", new_text="")
        except StaleVersionError:
            return None

    with monkeypatch.context() as patch:
        patch.setattr(ops.ProjectWrite, "prepare", staged)
        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.map(execute, ["operation-a", "operation-a" if replay else "operation-b"])
    assert (a == b and a is not None) if replay else (a is None) != (b is None)
    assert len(set(uploads.iterdir()) - originals) == 1
    assert len(projects.tree(*scope, **addr).versions) == 2
    with pytest.raises(ConflictError):
        write(
            scope,
            addr,
            operation_id="operation-a" if a else "operation-b",
            action="create",
            path="other",
            new_text="",
        )


def test_withdrawal_keeps_pinned_version_and_next_write_uses_fresh_generation(project):
    scope, addr = project
    changed = write(scope, addr, action="create", path="new", new_text="abc")
    with scope[0].database.session() as session:
        record = session.get(ResearchRecord, scope[2])
        restore_changes(session, record, {CONTEXT["task_id"]: 1})
        session.commit()
    assert projects.tree(*scope, addr["project_id"]).project.revision == addr["revision"]
    assert projects.content(*scope, addr["project_id"], changed["revision"], "new").text == "abc"
    assert write(scope, addr, action="create", path="other", new_text="")["generation"] == 3


def test_long_change_has_bounded_ranges_and_does_not_return_other_pages(project):
    scope, addr = project
    path = "code/内容.R"
    data = "首" * 4000 + "命中" + "尾" * 4000 + "未展示"
    made = write(scope, addr, action="create", path=path, new_text=data)
    assert "未展示" not in str(made)
    current = {**addr, "revision": made["revision"]}
    args = ops.ProjectInspect(**current, action="diff", base_revision=addr["revision"], limit=1)
    first = ops.inspect(*scope, args)
    assert first["next_offset"] == 1 and first["results"][0]["path"] == "code"
    assert "首" not in str(first)
    second = ops.inspect(*scope, args.model_copy(update={"offset": 1}))
    assert second["next_offset"] is None and "未展示" not in str(second)
    after = second["results"][0]["after"]
    assert after["truncated"] and after["change_end"] == len(data)
    assert after["text"] == data[: after["end"]]
    (hit,) = ops.inspect(*scope, ops.ProjectInspect(**current, action="search", query="命中"))[
        "results"
    ]
    assert hit["match_offset"] == 4000
    assert hit["text"] == data[hit["offset"] : hit["end"]] and "未展示" not in hit["text"]
    changed = write(scope, current, action="replace", path=path, old_text="命中", new_text="替换")
    latest = {**addr, "revision": changed["revision"]}
    diff = ops.inspect(
        *scope, ops.ProjectInspect(**latest, action="diff", base_revision=made["revision"])
    )
    before = diff["results"][0]["before"]
    assert before["change_offset"] == 4000 and before["change_end"] == 4002
    assert before["text"] == data[before["offset"] : before["end"]]
