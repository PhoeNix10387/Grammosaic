"""Only the frozen program, mounts and recorded runtime can stand for an exact repeat."""

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research import code, code_environment, code_workspace
from tests.fixtures.workspace import ManualExecutor, create, op
from tests.fixtures.workspace import clients as clients


@pytest.fixture
def scope(clients):
    client = clients[0]
    service = client.app.state.research
    service.numerical_executor = ManualExecutor()
    return service, client.get("/api/auth/me").json()["id"], create(client)["id"]


def execute(scope, **fields):
    return code.execute(*scope, op(title="Rebuild", language="python", **fields))


@pytest.mark.parametrize("path", ["untracked.csv", "outputs/old.csv", "files.json"])
def test_reject_leftovers_without_adopting_old_results(scope, path):
    queued = execute(scope, code="pass", background=True)
    root = code._root(scope[0], scope[-1], queued.id)
    (root / "work" / path).write_text("name\nold")
    (root / "stdout.txt").write_text("previous result")
    result = scope[0].numerical_executor.run()
    assert result.status == "failed" and "工作目录" in result.error
    assert not result.started_at and not result.stdout
    assert not result.artifacts and not result.recovery_files


def test_runtime_change_requires_explicit_derivation(scope, monkeypatch):
    first = execute(scope, code="print(42)", timeout_seconds=30)
    assert first.status == "succeeded"
    manifest = code_environment._manifest

    def changed(*args, **kwargs):
        return {**manifest(*args, **kwargs), "executable_sha256": "1" * 64}

    monkeypatch.setattr(code_environment, "_manifest", changed)
    repeat = execute(scope, repeat_run_id=first.id)
    assert repeat.environment["runtime_matches_original"] is False
    assert not repeat.started_at and not repeat.stdout
    assert repeat.status == "failed" and "runtime" in repeat.error
    assert repeat.timeout_seconds == 30
    with pytest.raises(InvalidInputError, match="Preparation"):
        execute(scope, repeat_run_id=repeat.id)
    derived = execute(scope, code=first.code, inherit_inputs_from_run_id=first.id)
    assert derived.status == "succeeded" and derived.stdout == first.stdout
    assert code_environment.execution_record(*scope, derived.id).runtime_changed


def test_reject_changed_bytes_after_queue_admission(scope):
    producer = execute(scope, code="open('outputs/x','w').write('42')")
    first = execute(
        scope, code="print(open('files/x').read())",
        files=[dict(kind="artifact", run_id=producer.id, artifact_name="x", name="x")],
    )
    assert first.stdout.strip() == "42"
    for path in ("script", "input.json", "files.json", "files/x", "files/extra"):
        queued = execute(scope, repeat_run_id=first.id, background=True)
        target = code._root(scope[0], scope[-1], queued.id) / path
        target.parent.chmod(0o755)
        if target.exists():
            target.chmod(0o644)
        target.write_text("print(43)")
        result = scope[0].numerical_executor.run()
        assert not result.started_at and not result.stdout, path
        assert result.status == "failed" and "frozen" in result.error.lower(), path


def test_repeat_uses_saved_helpers_and_seeds_independently_of_working_copy(scope):
    entry = code_workspace.save_file(
        *scope, "run.py", text="from lib.helper import n\ndef run_case(parameters, seed, output):\n"
        "    (output / 'result.txt').write_text(str(n + seed))"
    )
    helper = code_workspace.save_file(*scope, "lib/helper.py", text="n = 3")
    first = execute(
        scope,
        workspace_snapshot=dict(
            entry="run.py", files={s["name"]: s["revision"] for s in (entry, helper)}
        ),
        cases=[dict(key="one", parameters_json="{}", seed=7)],
    )
    assert first.status == "succeeded", first.stderr
    execute(scope, repeat_run_id=first.id, background=True)
    code_workspace.save_file(
        *scope, helper["name"], base_revision=helper["revision"], old_text="3", new_text="8"
    )
    repeat = scope[0].numerical_executor.run()
    assert repeat.status == "succeeded"
    assert repeat.artifacts[0].sha256 == first.artifacts[0].sha256
    for path in ("scripts/lib/helper.py", "cases.json"):
        queued = execute(scope, repeat_run_id=first.id, background=True)
        (code._root(scope[0], scope[-1], queued.id) / path).write_text("")
        result = scope[0].numerical_executor.run()
        assert result.status == "failed" and not result.started_at
        assert path.split("/")[-1] in result.error


def test_unchanged_bytes_in_an_unregistered_script_tree_never_launch(scope):
    entry = "a/main.py"
    saved = code_workspace.save_file(*scope, entry, text="print(3)")
    for change in ("link", "extra_directory", "extra_file", "flat"):
        queued = execute(
            scope, workspace_snapshot=dict(entry=entry, files={entry: saved["revision"]}),
            background=True,
        )
        scripts = code._root(scope[0], scope[-1], queued.id) / "scripts"
        if change == "link":
            parent = (scripts / "a").rename(scripts.parent / "outside")
            (scripts / "a").symlink_to(parent)
        elif change == "extra_directory":
            (scripts / "a/more").mkdir()
        elif change == "extra_file":
            (scripts / "a/unknown.py").touch()
        else:
            (scripts / entry).rename(scripts / "main.py")
        result = scope[0].numerical_executor.run()
        assert result.status == "failed" and not result.started_at, (change, result.error)


def test_old_logical_script_names_are_insufficient_for_exact_repeat_or_handover(scope):
    import hashlib
    import json

    from grammosaic.errors import ConflictError
    from grammosaic.research.code_handover import bundle
    from grammosaic.storage.workspace import CodeRunRow

    entry = "a/main.py"
    saved = code_workspace.save_file(*scope, entry, text="print(3)")
    helper = code_workspace.save_file(*scope, "lib/helper.py", text="n = 1")
    files = {entry: saved["revision"], helper["name"]: helper["revision"]}
    snapshot = dict(entry=entry, files=files)
    original = execute(scope, workspace_snapshot=snapshot)
    assert original.status == "succeeded"
    root = code._root(scope[0], scope[-1], original.id)
    path = root / "invocation.json"
    legacy = json.loads(path.read_bytes())
    del legacy["script_paths"]
    path.write_bytes(json.dumps(legacy).encode())
    (root / "scripts" / entry).rename(root / "scripts/main.py")
    (root / "scripts" / helper["name"]).rename(root / "scripts/helper.py")
    with scope[0].database.session() as session:
        row = session.get(CodeRunRow, original.id)
        environment = dict(row.payload["environment"], invocation_sha256=hashlib.sha256(
            path.read_bytes()
        ).hexdigest())
        row.payload = dict(row.payload, environment=environment)
        session.commit()
    assert code.read_run(*scope, original.id).stdout.strip() == "3"
    assert code_workspace.read_file(*scope, entry, saved["revision"])["text"] == "print(3)"
    with pytest.raises(ConflictError, match="原路径"):
        execute(scope, repeat_run_id=original.id)
    with pytest.raises(ConflictError, match="原路径"):
        bundle(*scope, original.id)
    fresh = execute(scope, workspace_snapshot=snapshot)
    comparison = code_environment.compare(*scope, fresh.id, original.id)["comparison"]
    assert comparison["entry_changed"] and comparison["changed_helpers"] == [helper["name"]]
