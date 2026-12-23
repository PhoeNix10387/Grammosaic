"""Account isolation and version-specific consent, including a stale database restore."""

import sqlite3

from grammosaic.app.research.user_messages import record_user_message
from grammosaic.app.storage import ResearchRecord, TaskRow
from grammosaic.assistant.tasks.turn_changes import restore_changes
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.research import privacy
from scripts.ops.restore_workspace import restore_runtime, snapshot_runtime
from tests.fixtures.knowledge import entry, note, ok, receipt, save, study, upload  # noqa: F401
from tests.fixtures.workspace import create, op


def test_authorized_independent_copy_and_optimistic_revisions(study):  # noqa: F811
    from grammosaic.research.knowledge.store import available

    f = study
    a = f.a
    origin = note(f)
    second = create(a)["id"]
    base = "/api/researches/" + second + "/knowledge"
    other = "/api/researches/" + create(f.b)["id"] + "/knowledge"
    assert not available(f.service, f.owner, second)

    def retain(base, identity, prev=None):
        return ok(
            a.post(
                base + "/retain", json=op(entries=[dict(id=identity, include="note", revises=prev)])
            )
        )[0]

    personal = retain(f.base, origin["id"])
    assert available(f.service, f.owner, second)
    command = op(id=personal["id"])
    assert f.b.post(other + "/copy", json=command).status_code == 404
    copy = ok(a.post(base + "/copy", json=command))
    assert ok(a.post(base + "/copy", json=command)) == copy
    assert copy["series"] != origin["series"]
    edited = ok(
        a.post(base + "/edit", json=op(id=copy["id"], title="新版", statement="这次保留疑点"))
    )
    assert edited["revision"] == 2
    assert (
        a.post(
            base + "/edit", json=op(id=copy["id"], title="迟到的修订", statement="未参与")
        ).status_code
        == 409
    )

    def read(x):
        return ok(a.get(base + "/editions/" + x["id"]))

    assert (
        read(edited)["retained_from"] == personal["id"] and read(copy)["statement"] == "entry-note"
    )
    new = retain(base, edited["id"], personal["id"])
    assert new["revision"] == 2
    assert (
        a.post(
            base + "/retain",
            json=op(entries=[dict(id=edited["id"], include="note", revises=personal["id"])]),
        ).status_code
        == 409
    )
    ok(a.post(base + "/withdraw", json=op(id=new["id"])))
    third = retain(base, edited["id"], personal["id"])
    assert third["revision"] == 3
    ok(a.post(base + "/withdraw", json=op(id=personal["id"])))
    assert a.post(base + "/copy", json=op(id=personal["id"])).status_code == 404
    assert read(copy)["statement"] == "entry-note"
    assert read(third)["statement"] == "这次保留疑点"


def test_personal_projection_deletion_and_restore(study, tmp_path):  # noqa: F811
    f = study
    a, b = f.a, f.b
    item = note(f)
    second = "/api/researches/" + create(a)["id"] + "/knowledge"
    other = "/api/researches/" + create(b)["id"] + "/knowledge"
    assert ok(a.post(second + "/find", json={}))["total"] == 0
    command = op(
        entries=[dict(id=item["id"], include=k) for k in ("locations", "note", "excerpts")]
    )
    assert a.post(second + "/retain", json=command).status_code == 404
    saved = ok(a.post(f.base + "/retain", json=command))
    assert ok(a.post(f.base + "/retain", json=command)) == saved
    loc, annotation, excerpt = saved
    assert ok(b.post(other + "/find", json={}))["total"] == 0
    assert ok(a.post(second + "/find", json={"query": "Maybrat"}))["total"] == 2
    assert ok(a.post(second + "/find", json={"collection": "study"}))["total"] == 0
    assert ok(a.post(second + "/find", json={"collection": "personal"}))["total"] == 3
    assert b.get(other + "/editions/" + excerpt["id"]).status_code == 404
    assert b.post(other + "/withdraw", json=op(id=excerpt["id"])).status_code == 404
    assert (
        a.post(
            second + "/retain", json=op(entries=[dict(id=excerpt["id"], include="excerpts")])
        ).status_code
        == 404
    )
    version = ok(a.get(f.root))["version"]
    ok(a.request("DELETE", f.root, json=op(expected_version=version)))
    for s in saved:
        result = ok(a.get(second + "/editions/" + s["id"]))
        assert not any(
            x in str(result) for x in ("unselected-cell", "also-private", item["id"], f.id)
        )
        (link,) = result["sources"]
        assert "target" not in link
        assert ("entry-note" in str(result)) == (s != loc)
        assert ("scope-note" in str(result)) == (s != loc)
        assert (link.get("excerpt") == "kin") == (s == excerpt)
    assert not (f.config.runtime_root / "uploads" / f.id).exists()
    backup = tmp_path.with_name(tmp_path.name + "-snapshot")
    recovered = tmp_path.with_name(tmp_path.name + "-restored")
    snapshot_runtime(f.config.runtime_root, backup, foundation="knowledge")
    command = op(id=excerpt["id"])
    ok(a.post(second + "/withdraw", json=command))
    ok(a.post(second + "/withdraw", json=command))
    assert a.get(second + "/editions/" + excerpt["id"]).status_code == 404
    assert a.get(second + "/editions/" + annotation["id"]).status_code == 200
    assert (
        "knowledge:" + excerpt["id"]
        in privacy.read_decisions(privacy.journal_path(f.config.runtime_root))[1]
    )
    restore_runtime(backup, recovered, current=f.config.runtime_root)
    with sqlite3.connect(recovered / "state/accounts.sqlite3") as db:
        assert {i for (i,) in db.execute("select id from personal_knowledge")} == {
            loc["id"],
            annotation["id"],
        }


def test_researcher_instruction_and_replacement(study):  # noqa: F811
    f = study
    item = note(f)
    task_id = receipt(f, status="running")
    with f.service.database.session() as s:
        task = s.get(TaskRow, task_id)
        record_user_message(
            s,
            s.get(ResearchRecord, f.id),
            task,
            operation_id="user-ask-1",
            text="请把这条笔记留下来以后用。",
        )
        s.commit()
    host = ResearchTools(f.service, f.config)
    ctx = host.begin(f.owner, f.id)
    ctx.task_id = task_id
    ctx.task_generation = 1

    def retain(instruction):
        return host.call(
            ctx,
            "knowledge.retain",
            op(entries=[{"id": item["id"], "include": "note"}], instruction=instruction),
        )

    assert retain("一并保留所有原件").status != "ok"
    call = retain("把这条笔记留下来以后用")
    assert call.status == "ok", call.error
    edition = call.data["value"]["items"][0]["id"]
    independent = ok(
        f.a.post(f.base + "/retain", json=op(entries=[{"id": item["id"], "include": "locations"}]))
    )[0]["id"]
    with f.service.database.session() as s:
        restore_changes(s, s.get(ResearchRecord, f.id), {task_id: 1})
        s.commit()
    assert f.a.get(f.base + "/editions/" + edition).status_code == 404
    assert f.a.get(f.base + "/editions/" + independent).status_code == 200
    ctx.task_generation = 2
    assert retain("把这条笔记留下来以后用").status != "ok"
