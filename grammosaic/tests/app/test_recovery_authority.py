"""Recovery must preserve committed withdrawals even before journal synchronization."""

import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest

from grammosaic.app.accounts.service import AuthService
from grammosaic.config import ResourceConfig
from grammosaic.platform.database import Database
from grammosaic.research import privacy
from grammosaic.research.knowledge.personal import remove
from grammosaic.storage.workspace import PersonalKnowledgeRow
from scripts.ops.initialize_workspace import initialize
from scripts.ops.restore_workspace import restore_runtime, snapshot_runtime


@pytest.fixture
def pending_withdrawal(tmp_path):
    live, backup = tmp_path / "live", tmp_path / "backup"
    cfg = ResourceConfig(_env_file=None, runtime_root=live, database_url_override=None)
    initialize(cfg)
    database = Database(cfg.database_url)
    edition = str(uuid4())
    try:
        AuthService(database, session_lifetime_hours=1).register("alice", "synthetic")
        with database.session() as session:
            session.add(
                PersonalKnowledgeRow(
                    id=edition,
                    owner_id="alice",
                    series=edition,
                    revision=1,
                    kind="annotation",
                    title="synthetic",
                    created_at="2026-12-01T00:00:00+00:00",
                    search_text="",
                    payload={},
                )
            )
            session.commit()
        privacy.before_recovery(database, live)
        database.dispose()
        snapshot_runtime(live, backup)
        with database.session() as session:
            remove(session, edition, "2026-12-02T00:00:00+00:00")
            session.commit()  # Simulate a stop before the independent journal was updated.
    finally:
        database.dispose()
    assert not privacy.read_decisions(privacy.journal_path(live))[1]
    return live, backup, edition


def test_local_journal_includes_unmirrored_withdrawals(pending_withdrawal, tmp_path):
    live, backup, edition = pending_withdrawal
    target = tmp_path / "restored"
    restore_runtime(backup, target, current=privacy.journal_path(live))
    with closing(sqlite3.connect(target / "state/accounts.sqlite3")) as db:
        assert db.execute("SELECT count(*) FROM personal_knowledge").fetchone() == (0,)
    assert "knowledge:" + edition in privacy.read_decisions(privacy.journal_path(target))[1]


def test_snapshot_journal_hardlink_is_not_an_independent_authority(pending_withdrawal, tmp_path):
    _, backup, _ = pending_withdrawal
    independent = tmp_path / "independent.json"
    independent.hardlink_to(privacy.journal_path(backup))
    target = tmp_path / "restored"
    with pytest.raises(ValueError):
        restore_runtime(backup, target, current=independent)
    assert not target.exists()
