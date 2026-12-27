"""Bridge confirmed program exit and registration of scientific products."""

import hashlib
import logging
from pathlib import Path

from sqlalchemy import delete, select, text

from grammosaic.app.storage import CodeExitRow, CodeRunRow, ResearchRecord
from grammosaic.errors import ConflictError, NotFoundError, diagnostic

log = logging.getLogger(__name__)


def collect(root, run):
    """Read streams and output files once. Keep only their identities in the receipt."""
    from grammosaic.research.code import _artifacts
    from grammosaic.research.code_progress import reported

    if progress := reported(root):
        run.timing.program_ms = progress.elapsed_ms

    streams = {}
    for field in ("stdout", "stderr"):
        path = root / (field + ".txt")
        if path.is_file() and not path.is_symlink():
            raw = path.read_bytes()
            streams[field] = hashlib.sha256(raw).hexdigest()
            setattr(run, field, raw.decode("utf-8", errors="replace"))
    completed_cases = None
    if run.cases:
        from grammosaic.research.code_cases import collect as collect_cases

        completed_cases = collect_cases(root, run)
    run.artifacts = _artifacts(root, run, completed_cases=completed_cases)
    return {
        "streams": streams,
        "files": {item.name: item.sha256 for item in run.artifacts},
        "recovery": {item.name: item.sha256 for item in run.recovery_files},
        "cases": [result.model_dump() for result in run.case_results],
    }


def proof_of_exit(owner, run, context, outputs):
    return {
        "owner": owner,
        "research_id": run.research_id,
        "operation_id": run.operation_id,
        "task_context": context,
        "status": run.status,
        "exit_code": run.exit_code,
        "error": run.error,
        "at": run.finished_at,
        "timing": run.timing.model_dump(),
        "outputs": outputs,
    }


def seal(service, owner, run, context, outputs):
    """Never infer completion from files left by an unconfirmed process."""
    if not run.started_at or run.status not in {"succeeded", "failed", "timed_out"}:
        return
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        current = session.execute(
            select(CodeRunRow.payload["task_context"]).where(
                CodeRunRow.id == run.id,
                CodeRunRow.operation_id == run.operation_id,
                CodeRunRow.research_id == run.research_id,
                CodeRunRow.payload["status"].as_string() == "running",
            )
        ).one_or_none()
        if current is None or current[0] != context:
            return
        if session.get(CodeExitRow, run.id) is None:
            session.add(
                CodeExitRow(run_id=run.id, payload=proof_of_exit(owner, run, context, outputs))
            )
        session.commit()


def consume(session, run_id):
    session.execute(delete(CodeExitRow).where(CodeExitRow.run_id == run_id))


def _register(service, run_id, proof, *, live):
    from grammosaic.research.code import _output, _publish, _root, discard_unpublished_files

    with service.database.session() as session:
        row = session.get(CodeRunRow, run_id)
        if row is None or row.payload["status"] not in {"running", "queued", "stopped"}:
            consume(session, run_id)
            session.commit()
            return True
        stopped = row.payload["status"] == "stopped"
        saved = session.get(CodeExitRow, run_id)
        if saved is not None:
            proof = saved.payload
        elif not live:
            return False
        record = session.get(ResearchRecord, row.research_id)
        if (
            record is None
            or record.owner_id != proof["owner"]
            or row.research_id != proof["research_id"]
            or row.operation_id != proof["operation_id"]
            or row.payload.get("task_context") != proof["task_context"]
            or proof["status"] not in {"succeeded", "failed", "timed_out"}
            or (row.payload["status"] == "queued" and proof["status"] != "failed")
        ):
            return False
        run = _output(record, row.payload)
        if (
            run.id != run_id
            or run.research_id != row.research_id
            or run.operation_id != row.operation_id
            or run_id in {"", ".", ".."}
            or Path(run_id).name != run_id
        ):
            return False
        if stopped and (
            not run.started_at or run.artifacts or run.recovery_files or run.timing.registered_at
        ):
            return False
    run.finished_at = proof["at"]
    run.timing = type(run.timing).model_validate(proof["timing"])
    run.status = proof["status"]
    run.exit_code = proof["exit_code"]
    run.error = proof["error"]
    matched = collect(_root(service, run.research_id, run_id), run) == proof["outputs"]
    if stopped:
        # A stop can commit between sealing and registration. Only the sealed
        # execution (or its live observer) can identify files for disposal.
        if matched:
            discard_unpublished_files(service, run.research_id, run_id)
            return True
        log.warning("Keeping unverified files for stopped execution %s", run_id)
        with service.database.session() as session:
            consume(session, run_id)
            session.commit()
        return True
    if not matched:
        if not live:
            return False
        run.status = "failed"
        run.error = "登记时原件与程序退出时不一致，未采用这些结果。"
        run.artifacts = []
        run.recovery_files = []
        run.case_results = []
        run.stderr = run.stdout = ""
    elif live and saved is None:
        # A failed receipt commit can be retried only by the observing process.
        seal(service, proof["owner"], run, proof["task_context"], proof["outputs"])
    _publish(service, proof["owner"], run.research_id, run, proof["task_context"], notify=live)
    return True


def retry_registration(service, run_id, proof):
    from grammosaic.research.private_files import writing

    with writing(service, proof["research_id"], "code-runs", owner=proof["owner"]):
        _register(service, run_id, proof, live=True)


def restore(service):
    """Restore only indexing. Never invoke a program or dispatch a model here."""
    with service.database.session() as session:
        receipts = session.execute(select(CodeExitRow.run_id, CodeExitRow.payload)).all()
    unresolved = set()
    for run_id, proof in receipts:
        try:
            if not _register(service, run_id, proof, live=False):
                unresolved.add(run_id)
        except (ConflictError, NotFoundError, OSError, ValueError, KeyError, TypeError) as error:
            log.warning(
                "Cannot confirm files for saved execution %s (%s)", run_id, diagnostic(error)
            )
            unresolved.add(run_id)
    return unresolved
