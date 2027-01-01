"""在独立的开发任务内冻结一次已停止的试验，用 experiment check 重新接续。"""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from grammosaic.assistant.tasks.surrogate_threads import received_loan
from grammosaic.research.archives import public_original
from grammosaic.research.privacy import journal_path, read_decisions
from scripts.dev.experiment import APP
from scripts.ops.workspace_maintenance import (
    backup_sqlite,
    maintenance,
    read_database,
    require_idle,
)

DATABASE = Path("state/accounts.sqlite3")
HOMES = Path("cli-state/test/researches")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _regular(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"必须是独立文件 {path}")
    return path


def _inventory(root):
    if root.resolve() != root or not root.is_dir():
        raise ValueError("目录须独立且存在")
    files = {}
    for entry in root.rglob("*"):
        if entry.is_symlink() or not entry.is_dir():
            files[entry.relative_to(root).as_posix()] = digest(_regular(entry))
    return files


def _identity(db, files=None):
    studies = db.execute("SELECT id, version, payload FROM workspace_researches").fetchall()
    if len(studies) != 1 or db.execute("SELECT count(*) FROM users").fetchone()[0] != 1:
        raise ValueError("只接受单用户单研究的隔离实验")
    rid, version, raw = studies[0]
    study = json.loads(raw)
    cursors = []
    for task, thread, prompt, tools, generation, raw_loan, resolution in db.execute(
        """
        SELECT t.id, c.thread_id, c.prompt_state, c.tool_catalog, t.generation,
               c.borrowed_from, json_extract(owner.payload, '$.work_resolution')
        FROM workspace_tasks t JOIN workspace_task_threads c
          ON c.task_id=t.id AND c.generation=t.generation
        LEFT JOIN workspace_tasks owner
          ON owner.id=json_extract(c.borrowed_from, '$.task_id') AND owner.research_id=t.research_id
          AND NOT coalesce(json_extract(owner.payload, '$.withdrawn'), 0)
          AND json_extract(owner.payload, '$.withdrawn_from_generation') IS NULL
        WHERE NOT c.consumed AND NOT c.lending AND c.thread_id IS NOT NULL
        AND t.status IN ('succeeded','waiting_for_input') AND t.research_id=?
        AND NOT coalesce(json_extract(t.payload, '$.withdrawn'), 0)
        AND json_extract(t.payload, '$.withdrawn_from_generation') IS NULL
        AND json_extract(t.payload, '$.work_resolution.generation') IS NOT t.generation
        """,
        (rid,),
    ):
        loan = json.loads(raw_loan) if raw_loan else None
        if loan and not received_loan(loan, json.loads(resolution or "null"), task, generation):
            continue
        cursors.append((task, thread, prompt, tools))
    if len(cursors) != 1:
        raise ValueError("需要唯一的可接续终点")
    task, thread, prompt, tools = cursors[0]
    if not thread or not prompt or not tools:
        raise ValueError("缺少可接续的线程、上下文或工具定义")
    if not rid or Path(rid).name != rid or rid in (".", ".."):
        raise ValueError("无效研究标识")
    if files is not None:
        for entry in study.get("files", []):
            for original in (entry, public_original(entry)):
                if (
                    original
                    and files.get(f"uploads/{rid}/{original['id']}/original") != original["sha256"]
                ):
                    raise ValueError("隔离研究的原件缺失或与登记不符")
    return {
        "study": rid,
        "version": version,
        "parent": task,
        "thread": thread,
        "prompt": hashlib.sha256(prompt.encode()).hexdigest(),
        "tools": hashlib.sha256(tools.encode()).hexdigest(),
        "permission": study["web_search_enabled"],
        "delegations": study["delegations"],
        "requirements": study["requirements"],
    }


def _freeze(runtime, destination):
    if destination.exists():
        raise FileExistsError(destination)
    database = _regular(runtime / DATABASE)
    with maintenance(runtime, offline=True, database=database):
        require_idle(database, runtime / "uploads")
        journal = _regular(journal_path(runtime))
        domain, deleted = read_decisions(journal)
        with read_database(database) as db:
            if deleted or db.execute("SELECT id FROM privacy_domain").fetchall() != [(domain,)]:
                raise ValueError("仅接受未发生删除的原始开发试验")
            identity = _identity(db)
        with TemporaryDirectory(dir=destination.parent) as tmp:
            staged = Path(tmp)
            files = staged / "files"
            db_copy = files / DATABASE
            db_copy.parent.mkdir(parents=True)
            backup_sqlite(database, db_copy)
            with closing(sqlite3.connect(db_copy)) as db:
                db.execute("DELETE FROM sessions")
                db.execute("UPDATE users SET password_hash='', password_salt=''")
                db.commit()
                db.execute("VACUUM")
            (files / "privacy").mkdir()
            shutil.copyfile(journal, journal_path(files))
            # 不复制 CLI 的登录、日志、全局索引或绑定旧绝对路径的状态库。
            for area in (Path("uploads"), Path("code-runs")):
                folder = runtime / area
                if folder.exists() or folder.is_symlink():
                    _inventory(folder)
                    shutil.copytree(folder, files / area)
            sessions = runtime / HOMES / identity["study"] / "sessions"
            logs = list(sessions.rglob("*.jsonl"))
            if len(logs) != 1:
                raise ValueError("需要唯一的持续线程记录")
            log = _regular(logs[0])
            with log.open() as stream:
                first = json.loads(stream.readline())
            if first["type"] != "session_meta" or first["payload"]["id"] != identity["thread"]:
                raise ValueError("会话与研究终点不一致")
            target = files / log.relative_to(runtime)
            target.parent.mkdir(parents=True)
            shutil.copyfile(log, target)
            inventory = _inventory(files)
            with read_database(db_copy) as db:
                if _identity(db, inventory) != identity:
                    raise ValueError("冻结前后的研究终点不一致")
            manifest = {"identity": identity, "files": inventory}
            (staged / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2)
            )
            staged.rename(destination)
    return identity


def verified_manifest(checkpoint):
    """只读核对可信的本机实验副本。摘要用于查出文件增删和误改。"""
    manifest = json.loads(_regular(checkpoint / "manifest.json").read_bytes())
    source = checkpoint / "files"
    if _inventory(source) != manifest["files"]:
        raise ValueError("终点文件与清单不一致")
    with read_database(source / DATABASE) as db:
        identity = _identity(db, manifest["files"])
        if identity != manifest["identity"]:
            raise ValueError("终点记录与清单不一致")
    return manifest


def _restore(checkpoint, runtime):
    manifest = verified_manifest(checkpoint)
    if _inventory(runtime) or any(
        item.relative_to(runtime).as_posix() not in {"cli-state", "cli-state/test"}
        for item in runtime.rglob("*")
    ):
        raise ValueError("复核必须从空白试验目录开始")
    shutil.copytree(checkpoint / "files", runtime, dirs_exist_ok=True)
    if _inventory(runtime) != manifest["files"]:
        raise ValueError("终点还原不完整")
    return manifest["identity"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "restore"))
    args = parser.parse_args()
    os.umask(0o077)
    work = Path.cwd()
    runtime = work / "runtime"
    if (
        len(work.parents) < 5
        or work.parents[2].name != "scratch"
        or work.parents[1].name != "experiments"
        or work.parents[4] != APP / "runtime/development"
        or os.environ.get("GRAMMOSAIC_RUNTIME_ROOT") != str(runtime)
        or os.environ.get("GRAMMOSAIC_CLI_SCOPE") != "test"
        or os.environ.get("GRAMMOSAIC_ENVIRONMENT") != "test"
        or os.environ.get("GRAMMOSAIC_DATABASE_URL_OVERRIDE")
    ):
        parser.error("仅限 scripts.dev.experiment 的隔离试验")
    replay = work.name.startswith("check-")
    evidence = work / "evidence" if replay else work.parents[3] / "experiments" / work.parent.name
    if (
        os.environ.get("GRAMMOSAIC_EVIDENCE_DIR") != str(evidence)
        or not (replay or work.name.startswith("run-"))
        or evidence.resolve() != evidence
    ):
        parser.error("试验目录不一致")
    checkpoint = evidence / "endpoint"
    # check 的 evidence 是原实验副本，复核后的成果写到同级 result，避免覆盖。
    result = work / "result"
    if args.action == "restore":
        if not replay or result.exists():
            parser.error("只能在全新 check 目录重开研究")
        end = _restore(checkpoint, runtime)
        result.mkdir()
        (result / "endpoint.sha256").write_text(digest(checkpoint / "manifest.json") + "\n")
        (result / "workdir").write_text(str(work) + "\n")
    else:
        if replay:
            if result.resolve() != result or not (result / "endpoint.sha256").is_file():
                parser.error("须先重开原研究")
            checkpoint = result / "endpoint"
        end = _freeze(runtime, checkpoint)
    print(json.dumps({"study": end["study"], "manifest": digest(checkpoint / "manifest.json")}))


if __name__ == "__main__":
    main()
