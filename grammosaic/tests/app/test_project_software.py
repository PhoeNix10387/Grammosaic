"""A software request installs no code on the host and never substitutes a release."""

import hashlib
from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.errors import ConflictError
from grammosaic.research import code, code_environment, project_operations, software_sources
from grammosaic.research.project_software import SoftwarePin
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.project_software import (
    PYTHON,
    URL,
    WHEEL,
    R,
    run_project,
    sample_wheel,
    software_project,
)
from tests.fixtures.project_software import registry as registry
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


@pytest.mark.parametrize("updates", [
    {"name": "--user"}, {"name": "https://example.org"}, {"version": "*"},
    {"version": ">=1"}, {"sha256": "bad"}, {"name": "../data"},
    {"language": "r", "name": "foo/bar"}, {"language": "r", "version": "v1"},
])
def test_requires_literal_public_distribution_coordinates(updates):
    with pytest.raises(ValidationError):
        SoftwarePin.model_validate({**PYTHON, **updates})


def test_scope_inspection_is_local_and_preserves_evidence(clients, registry):
    scope, project = software_project(
        clients[0], ("other/DESCRIPTION", b"Imports: absentThing (>= 9.0)\n"),
        ("analysis/renv.lock", b'{"R":{"Version":"1.0"},"Packages":{}}'),
    )
    request = project_operations.ProjectInspect(
        **project, action="software", path="analysis", limit=1
    )
    page = project_operations.inspect(*scope, request)
    assert page["next_offset"] == 1 and not page["results"][0]["matches"]
    assert page["total"] == 3
    page = project_operations.inspect(*scope, request.model_copy(update={
        "query": "numpy", "limit": 4,
    }))
    assert any(x["kind"] == "installed" and x["name"] == "numpy" for x in page["results"])
    run = run_project(
        scope, {**project, "paths": ["analysis"], "alternative": "核对结构，未运行原模型"}
    )
    assert run.status == "succeeded" and run.stdout.strip() == "started"
    record = code_environment.execution_record(*scope, run.id)
    assert {d.name for d in record.software.differences} == {"sample-verify", "sample_verify", "R"}
    assert record.software.alternative == "核对结构，未运行原模型"
    assert not registry[0]


def test_offline_build_mixed_command_and_repeat(clients, registry, monkeypatch):
    scope, project = software_project(clients[0])
    monkeypatch.setenv("NEVER_SHARE", "credential")
    prepared = {**project, "software": [PYTHON, R]}
    command = """
test ! -e /packages
test ! -w /software/python
test ! -w /software/r
test -z "$NEVER_SHARE"
Rscript --vanilla -e 'library(sampleCheck); source(Sys.getenv("RESEARCH_METHODS_R")); cat(result())'
python -c '
from sample_verify import answer
from research_methods.descriptive import weighted_distribution as w
print(w("continuous", [(answer, 1)])["numeric"]["mean"])'
"""
    run = run_project(scope, prepared, command)
    assert run.status == "succeeded", (run.error, run.stderr)
    assert "4242" in run.stdout
    assert not run.dependency_ids
    report = code_environment.execution_record(*scope, run.id)
    assert not report.software.differences
    assert [x.source for x in report.software.packages] == ["PyPI", "CRAN"]
    assert report.packages["sample-verify"] == "1.0"
    original = code_environment.describe(*scope, run.id)
    assert original["runtime"]["interpreters"]["r"]["packages"]["sampleCheck"] == "1.0"
    for filename in ("progress.py", "progress.R", "regression_view.R", "prediction_worker.R"):
        assert "workbench/" + filename in original["runtime"]["methods"]
    root = code._root(scope[0], scope[-1], run.id)
    assert not (root / "library").exists()
    registry[0].clear()
    again = code.execute(*scope, op(language="python", title="Repeat", repeat_run_id=run.id))
    assert again.status == "succeeded" and again.stdout == run.stdout
    assert again.environment["runtime_matches_original"] and not registry[0]
    assert not code_environment.compare(*scope, again.id, run.id)["software_changes"]
    without = run_project(scope, project, "python -c 'import sample_verify'")
    assert without.status == "failed" and "ModuleNotFoundError" in without.stderr
    assert "sample-verify" not in code_environment.execution_record(*scope, without.id).packages
    (root / "distributions" / WHEEL).write_bytes(b"changed")
    bad = code.execute(*scope, op(language="python", title="Repeat", repeat_run_id=run.id))
    assert bad.status == "failed" and bad.environment["software"]["failure"]["stage"] == "verify"
    assert not registry[0] and not bad.stdout
    (root / "software.json").write_text("{}")
    with pytest.raises(ConflictError):
        code_environment.describe(*scope, run.id)


def test_unavailable_and_external_forbidden_stop_before_execution(clients, registry):
    scope, project = software_project(clients[0])
    method = {**project, "software": [PYTHON]}
    task_id = uuid4().hex
    with scope[0].database.session() as session:
        session.add(TaskRow(
            id=task_id, research_id=scope[-1], kind="assistant", status="running", version=1,
            generation=1, payload={"operation_scope": {
                "mode": "research", "target": "local", "products": [], "forbid": ["external"],
            }},
        ))
        session.commit()
    refused = run_project(scope, method, task_context=dict(task_id=task_id, generation=1))
    assert not registry[0] and refused.status == "failed" and not refused.started_at
    assert "不允许外部请求" in refused.error
    private = run_project(scope, {**project, "software": [{**PYTHON, "name": "my-private-module"}]})
    assert not registry[0] and private.status == "failed"
    missing = run_project(scope, {**project, "software": [{**PYTHON, "version": "23.0"}]})
    assert missing.status == "failed" and not missing.stdout and not missing.timing.processes
    failure = code_environment.execution_record(*scope, missing.id).software.failure
    assert failure.stage == "resolve" and "23.0" in failure.message
    assert registry[0] == ["https://pypi.org/pypi/sample-verify/json"]
    registry[2]["url"] = "https://unknown.invalid/" + WHEEL
    unknown = run_project(scope, method)
    assert unknown.status == "failed" and "unknown.invalid" not in "".join(registry[0])
    registry[2]["url"] = URL
    registry[1][URL] = b"changed"
    changed = run_project(scope, method)
    assert changed.status == "failed" and "摘要不一致" in changed.error


def test_incomplete_transitive_requirements_stop_before_project(clients, registry):
    scope, project = software_project(clients[0])
    data = sample_wheel("Requires-Dist: unfound-granularity>=1\n")
    registry[1][URL] = data
    registry[2]["digests"]["sha256"] = hashlib.sha256(data).hexdigest()
    run = run_project(scope, {**project, "software": [PYTHON]})
    assert run.status == "failed" and not run.started_at and not run.stdout
    assert run.error.startswith("项目环境未恢复，未启动命令。")
    assert "unfound-granularity" in run.error


def test_precise_build_identity_and_first_directory_cancellation(monkeypatch):
    from grammosaic.research.project_software import exact_release, version_satisfies
    from grammosaic.research.software_build import check_python_entry

    assert not exact_release(SoftwarePin(**PYTHON), "1.0+local")
    assert version_satisfies("python", "1.0+local", "==1.0")
    assert version_satisfies("r", "1.2-6", ">=1.2.5")
    assert not version_satisfies("r", "2.3", ">2.3.0")
    assert version_satisfies("r", "1.10", ">1.9")
    with pytest.raises(software_sources.PreparationError, match="忽略项目软件"):
        check_python_entry(["python3.12", "-uI", "main.py"])
    check_python_entry(["python", "main.py", "-I"])
    monkeypatch.setattr(software_sources, "_directories", {})
    active_calls = []

    def active():
        active_calls.append(True)
        if len(active_calls) > 1:
            raise ConflictError("Stop")

    def get(url, *, active, **kw):
        active()
        return b"ignored"

    monkeypatch.setattr(software_sources, "_get", get)
    with pytest.raises(ConflictError, match="Stop"):
        software_sources._directory("python", active)
    assert not software_sources._directories


def test_disable_public_software_allows_only_installed_pins(clients, registry, monkeypatch):
    scope, project = software_project(clients[0])
    service = scope[0]
    monkeypatch.setattr(service, "config", service.config.model_copy(update={
        "public_software": False,
    }))
    blocked = run_project(scope, {**project, "software": [PYTHON]})
    assert blocked.status == "failed" and "停用公开软件" in blocked.error
    import packaging

    pin = dict(language="python", name="packaging", version=packaging.__version__)
    ready = run_project(scope, {**project, "software": [pin]})
    assert ready.status == "succeeded"
    assert ready.environment["software"]["packages"][0]["source"] == "installed"
    assert not registry[0]
