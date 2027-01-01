"""Run-to-file dependencies. Edges may point only at already submitted producers."""

import hashlib
import json

from sqlalchemy import func, select, text

from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.research import code_basis
from grammosaic.research.code_environment import freeze_invocation
from grammosaic.research.code_inputs import resolve_files
from grammosaic.storage.workspace import CodeRunRow


def statuses(session, research_id, identities):
    if not identities:
        return {}
    return dict(
        session.execute(
            select(CodeRunRow.id, CodeRunRow.payload["status"].as_string()).where(
                CodeRunRow.research_id == research_id, CodeRunRow.id.in_(identities)
            )
        ).all()
    )


def pending(session, run):
    ids = {item.run_id for item in run.files if item.kind == "artifact"}
    states = statuses(session, run.research_id, ids)
    return sorted(key for key, status in states.items() if status in {"queued", "running"})


def has_products(status, case_results, artifacts):
    """A failed program can only publish complete products of successful cases."""
    return status == "succeeded" or (status == "failed" and bool(case_results and artifacts))


def catch_up(service, run):
    """A producer may have committed during preparation, before this job was enqueued."""
    with service.database.session() as session:
        current = statuses(session, run.research_id, [run.id])
        # A completion in this gap must release the same dependents as normal
        # publication, including when another producer is still running.
        payload = CodeRunRow.payload
        producers = {
            key: (state, cases, files)
            for key, state, cases, files in session.execute(
                select(
                    CodeRunRow.id, payload["status"].as_string(),
                    func.json_array_length(payload["case_results"]),
                    func.json_array_length(payload["artifacts"]),
                ).where(
                    CodeRunRow.research_id == run.research_id, CodeRunRow.id.in_(run.dependency_ids)
                )
            )
        }
    if current.get(run.id) in {None, "stopped"}:
        service.numerical_executor.cancel_pending(run.id)
        return
    for identity in run.dependency_ids:
        state, cases, files = producers.get(identity, (None, 0, 0))
        if state not in {"queued", "running"}:
            service.numerical_executor.registered(
                identity, unavailable=not has_products(state, cases, files)
            )


def deferred(run, item):
    return item.kind == "artifact" and item.run_id in run.dependency_ids


def waiting_fingerprint(root, run, args, executable, owner, context):
    """Bind an unstarted dependency wait to the same program, inputs and installation."""
    from grammosaic.research.code_environment import _runtime_stamp, interpreters

    bins = interpreters() if run.project else {run.language: executable}
    manifest = [
        owner, context, run.id, run.operation_id, run.research_id, run.dependency_ids,
        run.project_members, run.model_dump(mode="json", include={
            "files", "inputs", "resolved_files", "source_refs", "project", "workspace_snapshot",
            "code", "cases", "assessment", "timeout_seconds", "science_choices",
        }),
        args, [_runtime_stamp(k, v) for k, v in sorted(bins.items())],
    ]
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode())
    if root.is_symlink() or root.parent.is_symlink() or not root.is_dir():
        raise ValueError("Missing prepared calculation")
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("Unexpected link in prepared calculation")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError("Unexpected entry in prepared calculation")
        with path.open("rb") as stream:
            key = [str(path.relative_to(root)), hashlib.file_digest(stream, "sha256").hexdigest()]
        digest.update(json.dumps(key).encode())
    return digest.hexdigest()


def claim_wait(service, run):
    """Consume the right to start *before* binding files or building an environment."""
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        row = session.get(CodeRunRow, run.id)
        detaching = getattr(service.numerical_executor, "detaching", None)
        if (
            not row or row.payload["status"] != "queued" or not row.payload.get("waiting_sha256")
            or (detaching and detaching.is_set())
        ):
            return None
        expected = row.payload["waiting_sha256"]
        row.payload = {k: v for k, v in row.payload.items() if k != "waiting_sha256"}
        session.commit()
        return expected


def freeze_files(root, run, scripts, serialized):
    code_basis.validate_rows(run.science_choices, run.resolved_files, root / "files")
    (root / "files.json").write_text(
        json.dumps([f.model_dump(mode="json") for f in run.resolved_files], ensure_ascii=False),
        encoding="utf-8",
    )
    run.environment = freeze_invocation(root, run, scripts, serialized)


def bind(service, owner, root, run):
    """Resolve only the predeclared products. Keep earlier snapshots and input order."""
    waiting = [item for item in run.files if deferred(run, item)]
    try:
        resolved = resolve_files(
            service, owner, run.research_id, waiting, root / "files", append=True
        )
    except NotFoundError as exc:
        raise InvalidInputError(f"The required upstream file is unavailable. {exc}") from exc
    lookup = {item.name: item for item in (*run.resolved_files, *resolved)}
    run.resolved_files = [lookup[item.name] for item in run.files]
    scripts = {}
    if run.workspace_snapshot:
        from grammosaic.research.code import _safe_file

        scripts = {
            name: _safe_file(root / "scripts", name).read_bytes().decode()
            for name in run.workspace_snapshot.files
        }
    freeze_files(root, run, scripts, (root / "input.json").read_text(encoding="utf-8"))
