"""Bridge confirmed program exit and registration of scientific products."""

import hashlib
import logging

from sqlalchemy import delete, select, text

from grammosaic.app.storage import CodeExitRow, CodeRunRow, ResearchRecord
from grammosaic.errors import ConflictError, NotFoundError, diagnostic

log = logging.getLogger(__name__)


def collect(root, run):
    """Read streams and output files once. Keep only their identities in the receipt."""
    from grammosaic.research.code import _artifacts

    streams = {}
    for field in ("stdout", "stderr"):
        path = root / (field + ".txt")
        if path.is_file() and not path.is_symlink():
            raw = path.read_bytes()
            streams[field] = hashlib.sha256(raw).hexdigest()
            setattr(run, field, raw.decode("utf-8", errors="replace"))
    run.artifacts = _artifacts(root, run.research_id, run.id)
    return {
        "streams": streams,
        "files": {item.name: item.sha256 for item in run.artifacts},
    }


def seal(service, owner, run, context, outputs):
    """Never infer completion from files left by an unconfirmed process."""
    if not run.started_at or run.status not in {"succeeded", "failed", "timed_out"}:
        return
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        current = session.execute(select(CodeRunRow.payload["task_context"]).where(
            CodeRunRow.id == run.id,
            CodeRunRow.operation_id == run.operation_id,
            CodeRunRow.research_id == run.research_id,
            CodeRunRow.payload["status"].as_string() == "running",
        )).one_or_none()
        if current is None or current[0] != context:
            return
        session.add(CodeExitRow(run_id=run.id, payload={
            "owner": owner,
            "research_id": run.research_id,
            "operation_id": run.operation_id,
            "task_context": context,
            "status": run.status,
            "exit_code": run.exit_code,
            "error": run.error,
            "at": run.finished_at,
            "outputs": outputs,
        }))
        session.commit()


def consume(session, run_id):
    session.execute(delete(CodeExitRow).where(CodeExitRow.run_id == run_id))


def restore(service):
    """Restore only indexing. Never invoke a program or dispatch a model here."""
    from grammosaic.research.code import _output, _publish, _root

    with service.database.session() as session:
        receipts = session.execute(select(CodeExitRow.run_id, CodeExitRow.payload)).all()
    unresolved = set()
    for run_id, proof in receipts:
        try:
            with service.database.session() as session:
                row = session.get(CodeRunRow, run_id)
                if row is None or row.payload["status"] != "running":
                    consume(session, run_id)
                    session.commit()
                    continue
                record = session.get(ResearchRecord, row.research_id)
                if (
                    record is None or record.owner_id != proof["owner"]
                    or row.research_id != proof["research_id"]
                    or row.operation_id != proof["operation_id"]
                    or row.payload.get("task_context") != proof["task_context"]
                ):
                    unresolved.add(run_id)
                    continue
                run = _output(record, row.payload)
            if collect(_root(service, run.research_id, run_id), run) != proof["outputs"]:
                unresolved.add(run_id)
                continue
            run.finished_at = proof["at"]
            run.status = proof["status"]
            run.exit_code = proof["exit_code"]
            run.error = proof["error"]
            _publish(service, proof["owner"], run.research_id, run, proof["task_context"],
                     notify=False)
        except (ConflictError, NotFoundError, OSError, ValueError, KeyError, TypeError) as error:
            log.warning(
                "Cannot confirm files for saved execution %s (%s)", run_id, diagnostic(error)
            )
            unresolved.add(run_id)
    return unresolved
