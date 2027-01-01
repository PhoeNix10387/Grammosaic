"""隔离副本应保留研究依据，接续比较须有新任务、发送记录和对应回执。"""

import json
import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest

from scripts.experiments.co_researcher.comparison import differences, opening
from scripts.experiments.co_researcher.endpoint import (
    DATABASE,
    HOMES,
    _freeze,
    _restore,
    digest,
    verified_manifest,
)
from scripts.ops.workspace_maintenance import read_database

LOG = HOMES / "study/sessions/log.jsonl"
SOURCE = "code-runs/study/table.csv"
STUDY = {
    "id": "study",
    "web_search_enabled": False,
    "delegations": [],
    "requirements": [{"id": "r1", "text": "按来源条目计"}],
}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) + "\n")


@pytest.fixture
def original(tmp_path):
    runtime = tmp_path / "original"
    domain = str(uuid4())
    write(runtime / "privacy/deletions.json", {"installation": domain, "deleted": {}})
    write(runtime / LOG, {"type": "session_meta", "payload": {"id": "prior"}})
    write(runtime / SOURCE, "original")
    write(runtime / "uploads/study/doc/original", "study file")
    write(runtime / "login.json", "temporary login")
    (runtime / LOG).with_name("cache").write_text("local")
    (runtime / HOMES / "study/auth.json").symlink_to(runtime / "login.json")
    (runtime / DATABASE).parent.mkdir()
    with closing(sqlite3.connect(runtime / DATABASE)) as db:
        db.executescript("""
            CREATE TABLE privacy_domain(id);
            CREATE TABLE users(password_hash,password_salt);
            CREATE TABLE sessions(token);
            CREATE TABLE workspace_researches(id,version,payload);
            CREATE TABLE workspace_tasks(id,research_id,generation,status,payload);
            CREATE TABLE workspace_code_runs(payload);
            CREATE TABLE workspace_task_threads(
                task_id,generation,thread_id,prompt_state,tool_catalog,consumed,lending,
                borrowed_from);
            CREATE TABLE workspace_task_events(id,task_id,generation,payload);
            INSERT INTO users VALUES('hash','salt');
            INSERT INTO sessions VALUES('login');
            INSERT INTO workspace_tasks VALUES('old','study',1,'succeeded','{}');
            INSERT INTO workspace_task_threads VALUES('old',1,'prior','state','tools',0,0,null);
        """)
        db.execute("INSERT INTO privacy_domain VALUES(?)", (domain,))
        file = {"id": "doc", "sha256": digest(runtime / "uploads/study/doc/original")}
        db.execute(
            "INSERT INTO workspace_researches VALUES('study',3,?)",
            (json.dumps(dict(STUDY, files=[file])),),
        )
        db.commit()
    return runtime


def test_only_the_necessary_study_files_are_reopened(original, tmp_path):
    checkpoint = tmp_path / "seed"
    identity = _freeze(original, checkpoint)
    copies = [tmp_path / "a", tmp_path / "b"]
    for copy in copies:
        (copy / "cli-state/test").mkdir(parents=True)
        assert _restore(checkpoint, copy) == identity
        with read_database(copy / DATABASE) as db:
            assert db.execute("SELECT * FROM users").fetchall() == [("", "")]
            assert not db.execute("SELECT * FROM sessions").fetchall()
        assert not (copy / HOMES / "study/auth.json").exists()
        assert not (copy / LOG).with_name("cache").exists()
        assert not (copy / "login.json").exists()
        assert (copy / "uploads/study/doc/original").is_file()
    (copies[0] / SOURCE).write_text("changed")
    assert digest(copies[1] / SOURCE) == digest(original / SOURCE)
    assert verified_manifest(checkpoint)["identity"] == identity
    with read_database(original / DATABASE) as db:
        assert db.execute("SELECT * FROM users").fetchall() == [("hash", "salt")]
        assert db.execute("SELECT * FROM sessions").fetchall() == [("login",)]
    with pytest.raises(ValueError, match="空白"):
        _restore(checkpoint, copies[0])
    (checkpoint / "files" / SOURCE).write_text("changed")
    with pytest.raises(ValueError, match="清单"):
        _restore(checkpoint, tmp_path)


def test_freeze_rejects_pending_work_and_ambiguous_history(original, tmp_path):
    dest = tmp_path / "seed"
    with closing(sqlite3.connect(original / DATABASE)) as db:
        db.execute("""INSERT INTO workspace_code_runs VALUES('{"status":"running"}')""")
        db.commit()
        with pytest.raises(SystemExit, match="active code"):
            _freeze(original, dest)
        db.execute("DELETE FROM workspace_code_runs")
        db.execute("UPDATE workspace_task_threads SET consumed=1")
        db.commit()
        with pytest.raises(ValueError, match="唯一"):
            _freeze(original, dest)
    assert not dest.exists()


def test_no_link_to_original_or_login_is_copied(original, tmp_path):
    (original / SOURCE).with_name("link").symlink_to(original / "login.json")
    with pytest.raises(ValueError, match="独立文件"):
        _freeze(original, tmp_path / "seed")
    assert not (tmp_path / "seed").exists()


def test_same_name_with_different_contents_is_not_a_valid_source(original, tmp_path):
    write(original / "uploads/study/doc/original", "other data")
    with pytest.raises(ValueError, match="原件"):
        _freeze(original, tmp_path / "seed")
    assert not (tmp_path / "seed").exists()


def run_copy(checkpoint, case, *, web=False, corrections=None, source="source_id", receipt=None):
    work = case / "work"
    runtime = work / "runtime"
    runtime.mkdir(parents=True)
    _restore(checkpoint, runtime)
    task = case.name
    turn = "turn-" + task
    (case / "workdir").write_text(str(work))
    (case / "endpoint.sha256").write_text(digest(checkpoint / "manifest.json"))
    write(case / "tools.json", {"read": True})
    write(case / "installation.json", {"tool_contract": digest(case / "tools.json")})
    write(case / "configuration.json", {"web": web})
    # 只有当前任务的随机编号可以忽略，另一个字段指向的来源必须逐字保留。
    change = {"path": ["current_request", "original_message", "task_id"], "value": task}
    content = {"research_state_changes": [change], "source": source}
    prompt = "Grammosaic request:\n" + json.dumps(
        {"input": [{"role": "developer", "content": content}]}
    )
    rows = [
        {"accepted": "thread/resume", "thread": "prior", "model": "m", "effort": "high"},
        {"sent": {"threadId": "prior", "input": [{"type": "text", "text": prompt}]}},
        {"accepted": "turn/start", "thread": "prior", "turn": turn},
    ]
    (case / "cli.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    with (runtime / LOG).open("a") as stream:
        for role, text in [("developer", str(runtime) + "/private"), ("user", prompt)]:
            item = {"role": role, "content": [{"text": text}]}
            stream.write(json.dumps({"type": "response_item", "payload": item}) + "\n")
    study = dict(STUDY, web_search_enabled=web)
    if corrections is not None:
        study["requirements"] = corrections
    payload = {
        "input": study,
        "parent_id": "old",
        "resources": {"literature": "a"},
        "session_context": ["earlier"],
        "request": {"operation_id": task, "question": "哪些不同"},
    }
    metrics = {"codex_thread_id": "prior", "codex_turn_id": receipt or turn, "codex_resumed": True}
    event = {"kind": "model_completed", "data": {"metrics": metrics}}
    with closing(sqlite3.connect(runtime / DATABASE)) as db:
        db.execute("UPDATE workspace_task_threads SET task_id=?", (task,))
        db.execute(
            "INSERT INTO workspace_tasks VALUES(?,'study',1,'succeeded',?)",
            (task, json.dumps(payload)),
        )
        db.execute("INSERT INTO workspace_task_events VALUES(1,?,1,?)", (task, json.dumps(event)))
        db.commit()
    _freeze(runtime, case / "endpoint")
    return opening(checkpoint, case)


def test_comparison_requires_new_receipts_and_preserves_real_differences(original, tmp_path):
    checkpoint = tmp_path / "seed"
    _freeze(original, checkpoint)
    a = run_copy(checkpoint, tmp_path / "a")
    b = run_copy(checkpoint, tmp_path / "b")
    assert differences(a, b) == []
    with pytest.raises(ValueError, match="重复"):
        differences(a, b | {"turn": a["turn"]})
    with pytest.raises(ValueError, match="重复"):
        differences(a, b | {"task": a["task"]})
    changed = run_copy(checkpoint, tmp_path / "grant", web=True)
    assert differences(a, changed) == ["configuration", "scope", "study"]
    other = run_copy(checkpoint, tmp_path / "other", source="new_id")
    assert differences(a, other) == ["submission"]
    with pytest.raises(ValueError, match="纠正"):
        run_copy(checkpoint, tmp_path / "omitted", corrections=[])
    with pytest.raises(ValueError, match="回执"):
        run_copy(checkpoint, tmp_path / "late", receipt="another")
    write(tmp_path / "b/tools.json", {"extra": True})
    with pytest.raises(ValueError, match="工具定义"):
        opening(checkpoint, tmp_path / "b")
    write(tmp_path / "b/installation.json", {"tool_contract": digest(tmp_path / "b/tools.json")})
    assert differences(a, opening(checkpoint, tmp_path / "b")) == ["installation"]


@pytest.mark.parametrize("resolved", [False, True])
def test_freeze_follows_the_same_thread_transfer_as_a_real_interruption(
    original, tmp_path, resolved,
):
    with closing(sqlite3.connect(original / DATABASE)) as db:
        db.execute("INSERT INTO workspace_tasks VALUES('side','study',1,'succeeded','{}')")
        db.execute(
            "INSERT INTO workspace_task_threads VALUES('side',1,'prior','other','tools',0,0,?)",
            (json.dumps({"task_id": "old", "generation": 1}),),
        )
        if resolved:
            db.execute("UPDATE workspace_tasks SET payload=? WHERE id='old'", (json.dumps({
                "work_resolution": {
                    "disposition": "fulfilled", "generation": 1,
                    "by": {"task_id": "side", "generation": 1},
                },
            }),))
        db.commit()
    result = _freeze(original, tmp_path / "seed")
    assert result["parent"] == ("side" if resolved else "old")
