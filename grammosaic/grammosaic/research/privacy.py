"""Reconcile deletion decisions before recovery, independently of software releases."""

import asyncio
import json
import logging
import os
import tempfile
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text, update

from grammosaic.errors import diagnostic
from grammosaic.research.deletion import deletion_records, erase_rows
from grammosaic.research.private_files import erase_private_files
from grammosaic.storage.workspace import (
    KnowledgeWithdrawal,
    PrivacyDomain,
    ResearchDeletion,
    ResearchRecord,
)

log = logging.getLogger(__name__)


def journal_path(root):
    directory = Path(root).resolve() / "privacy"
    path = directory / "deletions.json"
    if directory.is_symlink() or path.is_symlink():
        raise ValueError("Deletion journal must not be redirected")
    return path


def read_decisions(path):
    """A journal contains no accounts, titles, operation bodies or arbitrary paths."""
    data = json.loads(path.read_bytes())
    domain, decisions = data["installation"], data["deleted"]
    if str(UUID(domain)) != domain:
        raise ValueError("Invalid deletion journal installation")
    for rid, at in decisions.items():
        identity = rid.removeprefix("knowledge:")
        if str(UUID(identity)) != identity or datetime.fromisoformat(at).tzinfo is None:
            raise ValueError("Invalid deletion decision")
    return domain, decisions


def write_decisions(path, domain, decisions):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
        try:
            f.write(
                json.dumps({"installation": domain, "deleted": decisions}, sort_keys=True).encode()
            )
            f.flush()
            os.fsync(f.fileno())
            os.replace(temporary, path)
            fd = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            temporary.unlink(missing_ok=True)


def apply_decisions(session, domain, decisions):
    """Discard the old rows before any recovered task or file can be opened."""
    if session.scalars(select(PrivacyDomain.id)).one() != domain:
        raise ValueError("Deletion journal belongs to a different installation")
    known = dict(
        session.execute(select(ResearchDeletion.research_id, ResearchDeletion.deleted_at)).all()
    )
    withdrawn = {"knowledge:" + key: at for key, at in session.execute(
        select(KnowledgeWithdrawal.id, KnowledgeWithdrawal.deleted_at)
    )}
    for rid, at in decisions.items():
        if rid.startswith("knowledge:"):
            if rid not in withdrawn:
                from grammosaic.research.knowledge.personal import remove

                remove(session, rid.removeprefix("knowledge:"), at)
                withdrawn[rid] = at
            continue
        if rid not in known:
            session.add(ResearchDeletion(research_id=rid, deleted_at=at))
            known[rid] = at
    if known:
        session.flush()
        for record in session.scalars(
            deletion_records().join(
                ResearchDeletion, ResearchRecord.id == ResearchDeletion.research_id
            )
        ):
            erase_rows(session, record)
    return known | withdrawn


def synchronize(database, root):
    """Serialize mirror replacement with deletes. The DB is also a durable retry queue."""
    path = journal_path(root)
    with database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        origin = session.scalars(select(PrivacyDomain)).one()
        try:
            domain, external = read_decisions(path)
        except FileNotFoundError:
            if origin.journal_started:
                raise ValueError(
                    "Missing current deletion journal. Check the runtime directory."
                ) from None
            domain, external = origin.id, {}
        merged = apply_decisions(session, domain, external)
        if merged != external or not origin.journal_started:
            write_decisions(path, domain, merged)
            origin.journal_started = True
        session.execute(update(KnowledgeWithdrawal).where(KnowledgeWithdrawal.pending).values(pending=False))
        session.commit()


def cleanup(database, root, research_id=None, *, recheck=False):
    """No database writer is held during potentially slow directory removal."""
    from grammosaic.research.knowledge.access import cleanup as clean_borrowed
    clean_borrowed(database,root,research_id)
    query = select(ResearchDeletion.research_id, ResearchDeletion.pending)
    if research_id is not None:
        query = query.where(ResearchDeletion.research_id == research_id)
    if not recheck:
        query = query.where(ResearchDeletion.pending)
    with database.session() as session:
        rows = session.execute(query).all()
    remaining = 0
    for rid, was_pending in rows:
        if str(UUID(rid)) != rid:
            raise ValueError("Invalid research deletion identity")
        failures = erase_private_files(root, rid)
        if failures:
            remaining += 1
            log.warning("Pending local research cleanup %s in %s", rid, ", ".join(failures))
        if bool(failures) == was_pending:
            continue
        with database.session() as session:
            session.execute(
                update(ResearchDeletion)
                .where(
                    ResearchDeletion.research_id == rid,
                    ResearchDeletion.pending != bool(failures),
                )
                .values(pending=bool(failures))
            )
            session.commit()
    return remaining


def _remove_after_commit(database, root, rid):
    try:
        cleanup(database, root, rid, recheck=True)
    except Exception as error:
        log.warning("Research %s inaccessible; file cleanup pending (%s)", rid, diagnostic(error))


def finish_deletion(service, rid, *, defer_cleanup=None):
    """Mirror the committed decision before handing off slow file removal.

    The pending row is durable even if the response or its background task is lost.
    Only the database, installation root and identity outlive the request.
    """
    database, root = service.database, service.config.runtime_root
    if retire := getattr(service, "retire_cli", None):
        try:
            retire(rid)
        except Exception as error:
            log.warning("Research CLI cleanup pending (%s)", diagnostic(error))
    try:
        synchronize(database, root)
        if defer_cleanup is None:
            _remove_after_commit(database, root, rid)
        else:
            defer_cleanup(_remove_after_commit, database, root, rid)
    except Exception as error:
        log.warning("Research %s inaccessible; cleanup pending (%s)", rid, diagnostic(error))


def finish_pending(service, rid):
    """The last private writer can complete cleanup without waiting for the next sweep."""
    try:
        from grammosaic.research.knowledge import access
        with service.database.session() as session:
            pending = session.scalar(select(ResearchDeletion.pending).filter_by(research_id=rid))
            borrowed=access.pending(session,rid)
        if pending:
            finish_deletion(service, rid)
        elif borrowed:
            access.cleanup(service.database,service.config.runtime_root,rid,service=service)
    except Exception as error:
        # A maintenance failure must not replace the operation result or leak its content.
        log.warning("Cannot recheck research cleanup %s (%s)", rid, diagnostic(error))


def before_recovery(database, root):
    synchronize(database, root)
    return cleanup(database, root, recheck=True)


def retry_pending(database, root):
    from grammosaic.research.knowledge.access import pending
    with database.session() as session:
        query = select(ResearchDeletion.research_id).where(ResearchDeletion.pending).limit(1)
        if session.scalar(query) is None and session.scalar(
            select(KnowledgeWithdrawal.id).where(KnowledgeWithdrawal.pending).limit(1)
        ) is None and not pending(session):
            return
    synchronize(database, root)
    cleanup(database, root)


@asynccontextmanager
async def retry_during_service(database, root, *, interval=300):
    """Retry interrupted cleanup without holding up requests or abandoning a live DB writer."""
    stop = asyncio.Event()

    async def worker():
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
            except TimeoutError:
                try:
                    await asyncio.to_thread(retry_pending, database, root)
                except Exception as error:
                    log.warning("Cannot complete pending research cleanup (%s)", diagnostic(error))

    task = asyncio.create_task(worker())
    try:
        yield
    finally:
        stop.set()
        await task
