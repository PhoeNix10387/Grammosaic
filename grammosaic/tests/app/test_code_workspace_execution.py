"""Execute pinned script and data revisions through their normal workbench routes."""

from uuid import uuid4

import pytest

from grammosaic.research.code_workspace import save_file
from tests.fixtures.workspace import ManualExecutor, clients, create  # noqa: F401


def test_inherited_mount_capacity_counts_names_after_replacement(monkeypatch):
    from grammosaic.research import code

    limit = code.MAX_MOUNTED_FILES
    originals = [{"name": f"part_{i}"} for i in range(limit)]
    prior = dict(
        files=originals, resolved_files=originals, inputs={}, source_refs=[], assessment=None
    )
    monkeypatch.setattr(code, "read_run_fields", lambda *_: prior)

    def merge(name):
        command = code.CodeCommand(
            title="Compare", operation_id="split", language="python", code="pass",
            inherit_inputs_from_run_id="baseline",
            files=[{"kind": "run_input", "name": name, "run_id": "second"}],
        )
        return code._execution_source(None, "user", "study", command)[0]

    merged = merge("part_0")
    assert len(merged["files"]) == limit
    assert merged["files"][0]["run_id"] == "second"
    with pytest.raises(code.InvalidInputError, match=f"{limit + 1} files"):
        merge("additional")


@pytest.mark.parametrize(
    "language,entry,helper,program,function",
    [
        (
            "python",
            "test.py",
            "shared.py",
            "from shared import result\n"
            "assert __file__ == '/work/scripts/test.py'\nprint(result())",
            "def result(): return 7",
        ),
        (
            "r",
            "test.R",
            "shared.R",
            "source('scripts/shared.R')\ncat(result())",
            "result <- function() 7",
        ),
    ],
)
def test_queue_pins_helper_and_method_reader(clients, language, entry, helper, program, function):  # noqa: F811
    client, visitor, _ = clients
    rid = create(client)["id"]
    service = client.app.state.research
    scope = (service, client.get("/api/auth/me").json()["id"], rid)
    executor = ManualExecutor()
    service.numerical_executor = executor
    main = save_file(*scope, entry, text=program)
    original = save_file(*scope, helper, text=function)
    url = f"/api/researches/{rid}/code-runs"
    command = {
        "operation_id": uuid4().hex,
        "title": "Helper revision",
        "language": language,
        "workspace_snapshot": {
            "entry": entry,
            "files": {entry: main["revision"], helper: original["revision"]},
        },
        "background": True,
    }
    submitted = client.post(url, json=command)
    assert submitted.status_code == 200, submitted.text
    run_id = submitted.json()["id"]
    save_file(*scope, helper, base_revision=original["revision"], old_text="7", new_text="8")
    run = executor.run()
    assert run.status == "succeeded", (run.error, run.stderr)
    assert run.stdout.strip() == "7"
    assert client.post(url, json=command).json()["id"] == run_id
    source_url = f"{url}/{run_id}/scripts/{helper}"
    assert client.get(source_url).json() == function
    assert visitor.get(source_url).status_code == 404
    assert client.get(f"{url}/{run_id}/scripts/unused.py").status_code == 404


def test_import_retains_frozen_inputs_and_can_override_them(clients):  # noqa: F811
    client, _, _ = clients
    rid = create(client)["id"]
    url = f"/api/researches/{rid}/code-runs"
    service = client.app.state.research
    script = "import json\nprint(json.load(open('input.json')))"
    original = client.post(
        url,
        json={
            "title": "Reference input",
            "operation_id": "original",
            "language": "python",
            "code": script,
            "inputs": {"a": 1, "b": 10},
            "source_refs": [{"name": "a", "reference": "original source"}],
        },
    ).json()
    source = save_file(
        service,
        client.get("/api/auth/me").json()["id"],
        rid,
        "model.py",
        from_run_id=original["id"],
    )
    command = {
        "title": "Follow-up",
        "operation_id": "followup",
        "language": "python",
        "workspace_snapshot": {"entry": "model.py", "files": {"model.py": source["revision"]}},
    }
    retained = client.post(url, json=command).json()
    assert retained["inherit_inputs_from_run_id"] == original["id"]
    assert retained["inputs"] == original["inputs"]
    assert retained["source_refs"] == original["source_refs"]
    overridden = client.post(
        url,
        json={
            **command,
            "operation_id": "updated",
            "inherit_inputs_from_run_id": original["id"],
            "inputs": {"a": 3},
        },
    ).json()
    assert overridden["inputs"] == {"a": 3, "b": 10}
    assert overridden["source_refs"] == []
    replaced = client.post(
        url, json={**command, "operation_id": "new-input", "inputs": {"a": 5}}
    ).json()
    assert replaced["inputs"] == {"a": 5} and replaced["inherit_inputs_from_run_id"] is None


def test_named_working_copy_runs_with_original_helpers_and_overlay(clients):  # noqa: F811
    from grammosaic.assistant.tools.dispatcher import ResearchTools

    client, _, _ = clients
    app = client.app.state
    rid = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    scope = (app.research, owner, rid)
    url = f"/api/researches/{rid}/code-runs"
    program = (
        "import json\nfrom helper import offset\n"
        "values = json.load(open('input.json'))\nprint(offset + sum(values.values()))"
    )
    entry = save_file(*scope, "before.py", text=program)
    helper = save_file(*scope, "helper.py", text="offset = 1")
    original = client.post(
        url,
        json={
            "operation_id": "initial",
            "title": "Start",
            "language": "python",
            "inputs": {"a": 5},
            "workspace_snapshot": {
                "entry": "before.py",
                "files": {
                    "before.py": entry["revision"],
                    "helper.py": helper["revision"],
                },
            },
        },
    ).json()
    assert original["stdout"].strip() == "6"
    save_file(*scope, "helper.py", base_revision=helper["revision"], old_text="1", new_text="20")
    copy = save_file(*scope, "after.py", from_run_id=original["id"])
    tools = ResearchTools(scope[0], app.assistant.config)
    try:
        ctx = tools.begin(owner, rid)
        result = tools.call(
            ctx,
            "code.execute",
            {
                "title": "Continue",
                "workspace_entry": "after.py",
                "inputs": [{"name": "b", "value_json": "7"}],
            },
        )
        assert result.status == "ok", result
        value = result.data["value"]
        assert value["stdout"].strip() == "13"
        assert value["workspace_snapshot"] == {
            "entry": "after.py",
            "files": {
                "after.py": copy["revision"],
                "helper.py": helper["revision"],
            },
        }
        assert value["inherit_inputs_from_run_id"] == original["id"]
        assert client.get(f"{url}/{original['id']}").json()["stdout"].strip() == "6"
    finally:
        tools.close()


def test_repair_named_entry_reuses_failed_runs_added_input(clients):  # noqa: F811
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.workflows.tool_feedback import compact

    client, _, _ = clients
    app = client.app.state
    rid = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    tools = ResearchTools(app.research, app.assistant.config)
    ctx = tools.begin(owner, rid)

    def invoke(tool, **arguments):
        receipt = tools.call(ctx, tool, arguments)
        assert receipt.status == "ok", receipt
        return compact(receipt.model_dump())["data"]["value"]

    try:
        invoke(
            "code.workspace",
            action="create",
            name="counts.py",
            text=("import json\nobs = json.load(open('input.json'))\nprint(obs['wrong_field'])\n"),
        )
        failed = invoke(
            "code.execute",
            title="Counts",
            language="python",
            workspace_entry="counts.py",
            inputs=[{"name": "count", "value_json": "9"}],
        )
        assert failed["status"] == "failed"
        failure = failed["failure"]
        site = failure["locations"][-1]
        assert (site["name"], site["line"]) == ("counts.py", 3)
        locator = site["context_read"]
        invoke(locator["tool"], **locator["arguments"])
        invoke(
            "code.edit",
            name="counts.py",
            edits=[{"old_text": "'wrong_field'", "new_text": "'count'"}],
        )
        retry = failure["retry"]
        succeeded = invoke(retry["tool"], **retry["arguments"], return_stdout=True)
        assert succeeded["status"] == "succeeded"
        assert succeeded["stdout"].strip() == "9"
        assert succeeded["inherit_inputs_from_run_id"] == failed["id"]
        saved = client.get(f"/api/researches/{rid}/code-runs/{failed['id']}").json()
        assert saved["status"] == "failed"
        assert saved["workspace_snapshot"]["files"]["counts.py"] == site["revision"]
    finally:
        tools.close()


def test_isolated_python_keeps_virtual_environment_and_package_identity(tmp_path, monkeypatch):
    """An editable uv installation links to the base interpreter outside the project."""
    import subprocess
    import sys
    import venv

    from grammosaic.research.code import _sandbox

    environment = tmp_path / ".venv"
    venv.EnvBuilder(symlinks=True, with_pip=False).create(environment)
    executable = environment / "bin" / "python"
    packages = next((environment / "lib").glob("python*/site-packages"))
    (packages / "isolated_marker.py").write_text("value = 17\n")
    (tmp_path / "files").mkdir()
    (tmp_path / "work").mkdir()
    for name in ("input.json", "files.json"):
        (tmp_path / name).write_text("{}")
    (tmp_path / "private").write_text("hidden")
    (tmp_path / "script").write_text(
        "import sys, pathlib, isolated_marker\n"
        f"assert sys.prefix == {str(environment)!r}, sys.prefix\n"
        f"assert not pathlib.Path({str(tmp_path / 'private')!r}).exists()\n"
        "print(isolated_marker.value)"
    )
    with monkeypatch.context() as patch:
        patch.setattr(sys, "prefix", str(environment))
        patch.setattr(sys, "executable", str(executable))
        args, inventory_executable = _sandbox(tmp_path, "python")
    assert inventory_executable == str(executable)
    result = subprocess.run(args, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "17"
