"""Check the operator's view of pending knowledge work in a stopped store."""

import fcntl
import json
import os
import subprocess
import sys
from uuid import uuid4

from grammosaic.app.accounts.service import AuthService
from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Database
from grammosaic.research import privacy, private_files
from grammosaic.storage.workspace import KnowledgeUseRow, KnowledgeWithdrawal, ResearchRecord
from scripts.ops.initialize_workspace import initialize


def test_maintenance_cli_counts_withdrawals_and_retries_locked_borrowers(tmp_path):
    root = tmp_path / "store"
    cfg = ResourceConfig(_env_file=None, runtime_root=root, database_url_override=None)
    initialize(cfg)
    database = Database(cfg.database_url)
    study, edition = str(uuid4()), str(uuid4())
    deleted = "2026-12-01T00:00:00+00:00"
    home = root / "cli-state/test/researches" / study
    home.mkdir(parents=True)
    (home / "session").write_text("private note")
    try:
        AuthService(database, session_lifetime_hours=1).register("alice", "synthetic")
        privacy.before_recovery(database, root)
        with database.session() as db:
            db.add(
                ResearchRecord(
                    id=study,
                    owner_id="alice",
                    version=1,
                    view_version=1,
                    payload={},
                    view={},
                    updated_at=deleted,
                )
            )
            db.add(KnowledgeWithdrawal(id=edition, deleted_at=deleted, pending=True))
            db.flush()
            for task in ("first", "second"):
                db.add(
                    KnowledgeUseRow(
                        research_id=study,
                        edition_id=edition,
                        task_id=task,
                        thread_id="private-thread",
                        pending=True,
                    )
                )
            db.commit()
    finally:
        database.dispose()

    def check(*args, expected_exit):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.ops.maintain_privacy",
                "--runtime-root",
                str(root),
                *args,
            ],
            env={
                **os.environ,
                "GRAMMOSAIC_DATABASE_URL_OVERRIDE": cfg.database_url,
                "GRAMMOSAIC_RUNTIME_ROOT": str(root),
            },
            capture_output=True,
            text=True,
            timeout=45,
        )
        assert result.returncode == expected_exit, result.stderr
        for secret in (study, edition, "private-thread", "private note"):
            assert secret not in result.stdout + result.stderr
        report = json.loads(result.stdout)
        assert report["revoked"] == report["pending"] == report["completed"] == 0
        assert report["pending_cleanup"] == []
        return report

    journal = privacy.journal_path(root)
    initial = check(expected_exit=1)
    assert initial["pending_knowledge_withdrawals"] == 1
    assert initial["pending_borrowing_studies"] == 1
    assert initial["pending_knowledge_uses"] == 2
    assert initial["pending_total"] == 2
    assert not privacy.read_decisions(journal)[1]
    with private_files._hold(root, fcntl.LOCK_SH):
        blocked = check("--retry", expected_exit=1)
        assert blocked["pending_knowledge_withdrawals"] == 0
        assert blocked["pending_total"] == blocked["pending_borrowing_studies"] == 1
        assert blocked["pending_knowledge_uses"] == 2
        assert privacy.read_decisions(journal)[1] == {"knowledge:" + edition: deleted}
        assert home.exists()
    done = check("--retry", expected_exit=0)
    assert done["pending_total"] == done["pending_knowledge_withdrawals"] == 0
    assert done["pending_borrowing_studies"] == done["pending_knowledge_uses"] == 0
    assert not home.exists()
