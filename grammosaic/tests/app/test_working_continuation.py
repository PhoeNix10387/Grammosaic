"""An edited program, an input binding and a research analysis have separate identities."""

from uuid import uuid4

import pytest

from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research import code, code_environment, code_workspace
from tests.fixtures.calculation_runs import exercise as exercise
from tests.fixtures.workspace import ManualExecutor
from tests.fixtures.workspace import clients as clients


def test_edit_continues_named_run_and_exact_repetition_preserves_live_inputs(exercise):
    scope, call, client = exercise
    entry = "chapter/test.py"
    values = [{"name": "n", "value_json": "5"}]
    a = call(
        title="A",
        language="python",
        code="import json\nprint(json.load(open('input.json'))['n']*1)",
        inputs=values,
    )
    file = call("code.workspace", action="fork", name=entry, from_run_id=a["id"])
    b = call(title="B", workspace_entry=entry, inputs=[{"name": "n", "value_json": "7"}])
    changed = call(
        "code.edit",
        name=entry,
        base_revision=file["revision"],
        edits=[{"old_text": "*1", "new_text": "*2"}],
    )
    assert changed["source_run_id"] == a["id"]
    assert changed["working_runs"] == [{"run_id": b["id"], "analysis_id": b["analysis_id"]}]
    diff = call("code.workspace", name=entry, action="diff")
    assert diff["from_revision"] == file["revision"] and "*2" in diff["diff"]
    c = call(title="C", workspace_entry=entry)
    info = client.get(f"/api/researches/{scope[-1]}/code-runs/{c['id']}/execution").json()
    assert info["previous_title"] == "B" and info["entry_changed"]
    assert info["changed_inputs"] == [] and not info["runtime_changed"]
    assert c["inherit_inputs_from_run_id"] == b["id"] and c["analysis_id"] == b["analysis_id"]
    assert [item["stdout"].strip() for item in (a, b, c)] == ["5", "7", "14"]
    exact = call(title="Repeat B", repeat_run_id=b["id"])
    assert exact["stdout"].strip() == "7" and exact["id"] != b["id"]
    assert exact["environment"]["runtime_matches_original"]
    assert code_workspace.head_identity(*scope, entry)["working_runs"][0]["run_id"] == c["id"]
    d = call(title="D", workspace_entry=entry, inherit_inputs_from_run_id=a["id"])
    assert d["stdout"].strip() == "10"
    assert code.read_run(*scope, b["id"]).inputs == {"n": 7}
    diff = call("code.read", run_id=c["id"], compare_run_id=b["id"])
    assert diff["runtime_changes"] == {} and "scripts" in diff["invocation_changes"]
    assert "values" not in diff["invocation_changes"]
    before = call("code.read", run_id=b["id"], environment=True)
    assert before["runtime"]["packages"]["scipy"]
    assert "descriptive.py" in before["runtime"]["methods"]
    assert (
        "n"
        in call("code.read", run_id=d["id"], compare_run_id=c["id"])["invocation_changes"]["values"]
    )


def test_later_completion_and_identical_basename_cannot_switch_working_bindings(exercise):
    scope, call, client = exercise
    executor = ManualExecutor()
    scope[0].numerical_executor = executor
    text = "import json\nfrom common.shared import k\nprint(json.load(open('input.json'))['n'] * k)"
    x = code_workspace.save_file(*scope, "x/main.py", text=text)
    y = code_workspace.save_file(*scope, "y/main.py", text=text)
    helper = code_workspace.save_file(*scope, "common/shared.py", text="k = 3")

    def launch(entry, n, analysis=None):
        return call(
            title="test",
            analysis_id=analysis,
            workspace_snapshot={
                "entry": entry["name"],
                "files": [{"name": f["name"], "revision": f["revision"]} for f in (entry, helper)],
            },
            inputs=[{"name": "n", "value_json": str(n)}],
            background=True,
        )

    early = launch(x, 4)
    later = launch(x, 5, early["analysis_id"])
    another = launch(y, 8)
    code_workspace.save_file(
        *scope, helper["name"], base_revision=helper["revision"], old_text="3", new_text="7"
    )
    executor.jobs.reverse()
    assert [executor.run().stdout.strip() for _ in range(3)] == ["24", "15", "12"]
    assert call(title="X", workspace_entry="x/main.py")["stdout"].strip() == "15"
    assert call(title="Y", workspace_entry="y/main.py")["stdout"].strip() == "24"
    url = f"/api/researches/{scope[-1]}/code-runs/{later['id']}/scripts/common/shared.py"
    assert client.get(url).json() == "k = 3"
    third = launch(x, 6, another["analysis_id"])
    assert executor.run().stdout.strip() == "18"
    with pytest.raises(InvalidInputError, match="Several analyses"):
        code.working_copy_source(*scope, "x/main.py")
    assert (
        call(title="Continue X", analysis_id=third["analysis_id"], workspace_entry="x/main.py")[
            "stdout"
        ].strip()
        == "18"
    )
    assert (
        call(title="Earlier X", analysis_id=early["analysis_id"], workspace_entry="x/main.py")[
            "stdout"
        ].strip()
        == "15"
    )


def test_explicit_new_inputs_and_runtime_manifest_for_r(exercise):
    scope, call, _ = exercise
    code_workspace.save_file(*scope, "one.R", text="cat(readLines('input.json',warn=FALSE))")
    first = call(title="R", workspace_entry="one.R", inputs=[{"name": "x", "value_json": "7"}])
    second = call(title="New", fresh_inputs=True, workspace_entry="one.R")
    assert second["stdout"] == "{}" and second["inherit_inputs_from_run_id"] is None
    manifest = code_environment.describe(*scope, first["id"])
    assert manifest["runtime"]["packages"]["stats"] == first["environment"]["r_version"]
    assert first["environment"]["runtime_sha256"] == second["environment"]["runtime_sha256"]
    assert first["environment"]["invocation_sha256"] != second["environment"]["invocation_sha256"]
    root = code._root(scope[0], scope[2], first["id"])
    (root / "invocation.json").write_text("{}")
    with pytest.raises(ConflictError):
        code_environment.describe(*scope, first["id"])


def test_restart_does_not_execute_unknown_effects_and_allows_explicit_repeat(exercise):
    scope, call, _ = exercise
    executor = ManualExecutor()
    scope[0].numerical_executor = executor
    original = call(
        title="prepare", code="open('outputs/s.csv','w').write('a\\n3')", language="python"
    )
    request = code.CodeCommand(
        title="reopen",
        language="python",
        operation_id=uuid4().hex,
        background=True,
        files=[
            {
                "kind": "artifact",
                "name": "sheet",
                "run_id": original["id"],
                "artifact_name": "s.csv",
            }
        ],
        code="print(open('files/sheet').read())",
    )
    run = code.execute(*scope, request)
    code.recover(scope[0])
    assert executor.run().interrupted_at == "queued"
    assert code.read_run(*scope, run.id).status == "stopped"
    repeated = call(title="repeat", repeat_run_id=run.id)
    assert "runtime_matches_original" not in repeated["environment"]
    assert repeated["stdout"].strip() == "a\n3"
    assert code.read_run(*scope, run.id).stdout == ""


def test_environment_timeout_leaves_an_explicit_preparation_failure(exercise, monkeypatch):
    import subprocess

    def slow_inventory(*args):
        raise subprocess.TimeoutExpired("inventory", 30)

    scope, call, _client = exercise
    monkeypatch.setattr(code_environment, "_manifest", slow_inventory)
    result = call(title="Inventory", language="python", code="print(1)")
    assert result["status"] == "failed" and "before the program started" in result["error"]
    with pytest.raises(InvalidInputError, match="new calculation"):
        code.execute(
            *scope,
            code.CodeCommand(
                operation_id=uuid4().hex,
                title="No snapshot",
                language="python",
                repeat_run_id=result["id"],
            ),
        )


def test_fork_and_edit_keep_the_helper_with_the_same_filename(exercise):
    scope, call, client = exercise
    entry, helper = "a/main.py", "b/src/main.py"
    script = "from b.src.main import n\nprint(n + 1)"
    first = call("code.workspace", action="create", name=entry, text=script)
    second = call("code.workspace", action="create", name=helper, text="n = 3")
    snapshot = {
        "entry": entry,
        "files": [dict(name=f["name"], revision=f["revision"]) for f in (first, second)],
    }
    original = call(title="试算", workspace_snapshot=snapshot)
    assert original["stdout"].strip() == "4", original["stderr"]
    fork = "另一个/分析/main.py"
    copied = call("code.workspace", action="fork", name=fork, from_run_id=original["id"])
    assert copied["parent_name"] == entry
    call("code.edit", name=helper, base_revision=second["revision"],
         edits=[dict(old_text="3", new_text="9")])
    edited = call("code.edit", name=fork, base_revision=copied["revision"],
                  edits=[dict(old_text="+ 1", new_text="+ 2")])
    head = call(**edited["execute"]["arguments"])
    assert head["stdout"].strip() == "5", head["stderr"]
    assert head["workspace_snapshot"]["files"] == {
        fork: edited["revision"], helper: second["revision"],
    }
    url = f"/api/researches/{scope[-1]}/code-runs/{head['id']}/scripts/"
    assert client.get(url + helper).json() == "n = 3"
    assert client.get(url + fork).json() == script.replace("+ 1", "+ 2")
    assert client.get(url + "main.py").status_code == 404
