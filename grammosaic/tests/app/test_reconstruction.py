"""The researcher and CLI can distinguish a launch, a declaration and an actual estimate."""

import json
from io import BytesIO
from zipfile import ZipFile

import pytest

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research import code, code_environment
from grammosaic.research.knowledge import assets
from tests.fixtures.calculation_runs import command, intake
from tests.fixtures.calculation_runs import exercise as exercise
from tests.fixtures.workspace import clients as clients


def receipt(value, tool="code.read"):
    return compact({
        "tool": tool, "status": "ok", "data": {"value": value}, "result_ref": "E1",
    })


def test_provided_file_is_not_a_member_and_private_bundle_is_owned(clients):
    client, other, _ = clients
    scope, project = intake(client, ("n", b"3"), ("unused", b"unrelated"))
    argv = ["python", "-c", "open('answer','w').write(open('n').read())"]
    first = code.execute(*scope, command(project, argv))
    assert first.status == "succeeded", first.error
    root = f"/api/researches/{scope[-1]}/code-runs/{first.id}"
    info = client.get(root + "/execution").json()["rebuild"]
    assert info["started"] and info["project_files"] == 2
    assert info["declared_uses"] == 0 and "members" not in info
    assert info["stated_randomness"] is None
    assert info["outputs"] == {"project/answer": first.artifacts[0].sha256}
    data = code_environment.reconstruction(*scope, first.id)
    projected = receipt(data)
    brief = projected["data"]["value"]
    assert brief["argv"] == argv and brief["rebuild"]["project_files"] == 2
    assert "Actual members" in brief["evidence_scope"]
    assert not {"runtime", "invocation"}.intersection(brief)
    assert {"runtime", "invocation", "rebuild"} <= projected["detail_reads"].keys()
    assert other.get(root + "/rebuild").status_code == 404
    download = client.get(root + "/rebuild")
    assert download.headers["content-type"] == "application/zip"
    assert "no-store" in download.headers["cache-control"]
    with ZipFile(BytesIO(download.content)) as z:
        assert z.read("work/project/unused") == b"unrelated"
        assert json.loads(z.read("manifest.json"))["command"]["argv"] == argv
    with pytest.raises(InvalidInputError, match="启动命令"):
        assets.program(scope, first.id, "project/answer")
    second = code.execute(*scope, command(project, [*argv, "other-argument"]))
    compare = code_environment.compare(*scope, second.id, first.id)["comparison"]
    assert compare["entry_changed"] and not compare["source_references_changed"]
    assert compare["same_outputs"] == ["project/answer"]


def test_group_seed_zero_is_supplied_and_failure_is_only_diagnostic(exercise):
    _, call, client = exercise
    grouped = call(
        title="Groups", language="python",
        code="def run_case(parameters,seed,output):\n (output/'n').write_text(str(seed))",
        cases=[dict(key="baseline", parameters_json="{}", seed=0)],
    )
    assert grouped["status"] == "succeeded", grouped.get("error")
    identity = grouped["id"]
    data = call("code.read", run_id=identity, environment=True)
    assert receipt(data)["data"]["value"]["rebuild"]["case_seeds"] == {"baseline": 0}
    scope = exercise[0]
    path = f"/api/researches/{scope[-1]}/code-runs/{identity}/rebuild"
    with ZipFile(BytesIO(client.get(path).content)) as z:
        assert "work/case-status/" in z.namelist()
        assert json.loads(z.read("work/cases.json"))[0]["seed"] == 0
    with pytest.raises(ConflictError, match="缺少分组"):
        code_environment.case_fingerprint({})
    failed = call(title="Failure", language="python", code="raise ValueError('not a result')")
    view = receipt(failed, "code.execute")["data"]["value"]
    assert view["execution_evidence"]["refs"]["status"] == "E1#/data/value/status"
    page = call("code.read", run_id=failed["id"], text={"field": "stderr"})
    assert receipt(page)["diagnostic_ref"] == "E1#/data/value/text"
    assert "not a result" in page["text"]


SOURCE = """
import json
from research_methods.results import save_results
data = dict(point=2, calculation=dict(
    statistic=dict(name="weighted mean"), members=[dict(unit_key="L", weight=1, value=2)]))
with open("outputs/estimate.json", "w") as out:
    json.dump(data, out)
save_results("outputs/t.science.json", title="Mean", items=[dict(
    key="x", kind="estimate", label="Mean", fields=dict(point="point"),
    source=dict(file="estimate.json"),
    relations=[dict(role="calculation", source=dict(file="estimate.json", pointer="/calculation"))]
)])
"""


def test_named_result_keeps_its_independent_member_and_weight_readers(exercise):
    scope, call, client = exercise
    first, second = (
        call(title="Estimate", language="python", code=SOURCE.replace("weight=1", f"weight={w}"))
        for w in (1, 3)
    )
    name = "t.science.json"
    record = call("code.read", run_id=second["id"], environment=True)
    assert record["rebuild"]["indexed_results"] == [name]
    assert "estimate.json" in receipt(record)["data"]["value"]["rebuild"]["output_names"]
    item = call(
        "code.artifact", run_id=second["id"], name=name, result_keys=["x"],
        compare_with={"run_id": first["id"], "name": name},
    )
    view = receipt(item, "code.artifact")["data"]["value"]
    proof = view["results"]["items"][0]["calculation"]
    assert proof["origin"] == "script" and proof["member_count"] == 1
    full = call(proof["source"]["tool"], **proof["source"]["arguments"])
    assert full["part"]["members"][0]["weight"] == 3
    delta = view["comparison"]["shared"][0]
    assert delta["values_changed"] == {}
    assert not delta["calculation_changed"]["members"] and delta["calculation_changed"]["weights"]
    assert delta["calculation_changed"]["randomness"] is None
    comparison = call("code.read", run_id=second["id"], compare_run_id=first["id"])
    changes = receipt(comparison)["data"]["value"]["comparison"]
    assert changes["changed_outputs"] == ["estimate.json"]
    url = f"/api/researches/{scope[-1]}/code-runs/{second['id']}/execution"
    assert client.get(url).json()["rebuild"] == record["rebuild"]
    item_url = url.removesuffix("execution") + "results/" + name
    assert client.get(item_url).json()["items"][0]["calculation_count"] == proof["member_count"]
