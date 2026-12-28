import json

import pytest

from grammosaic.assistant.workflows.code_feedback import code_run_feedback
from grammosaic.research import code
from tests.fixtures.workspace import clients, create, op  # noqa: F401

PYTHON = """
import os, json
assert os.environ['TZ'] == 'UTC'
print('once')
def run_case(parameters, seed, output):
    quantity = json.load(open('input.json'))['n'] * parameters['x']
    (output / 'effect.csv').write_text(f"seed,n,pid\\n{seed},{quantity},{os.getpid()}\\n")
    if quantity == 10:
        raise ValueError("invalid scaling")
"""
R = """
stopifnot(identical(Sys.timezone(), "UTC"))
cat('once\\n')
run_case <- function(parameters, seed, output) {
    quantity <- jsonlite::read_json("input.json")$n * parameters$x
    write.csv(data.frame(seed=seed,n=quantity,pid=Sys.getpid()),
              file.path(output, "effect.csv"), row.names=FALSE)
    if (quantity == 10) stop("invalid scaling")
}
"""


@pytest.mark.parametrize("language,source", [("python", PYTHON), ("r", R)])
def test_cases_reuse_one_process_publish_only_completed_and_repeat_subset(
    clients,  # noqa: F811
    language,
    source,
):
    a, other, _ = clients
    rid = create(a)["id"]
    url = f"/api/researches/{rid}/code-runs"
    cases = [
        dict(key=name, parameters_json=json.dumps({"x": i}), seed=165 + i)
        for i, name in enumerate(("base", "bad", "weak"), 1)
    ]
    command = op(title="Comparison", language=language, code=source, cases=cases, inputs={"n": 5})
    value = a.post(url, json=command).json()
    assert value["status"] == "failed", value
    assert value["timing"]["processes"] == 1
    assert value["stdout"].strip() == "once"
    assert "invalid scaling" in value["stderr"]
    assert "localtime" not in value["stderr"]
    root = code._root(a.app.state.research, rid, value["id"])
    runtime_sha = value["environment"]["runtime_sha256"]
    manifest = root.parent.parent / "environments" / (runtime_sha + ".json")
    assert json.loads(manifest.read_bytes())["timezone"] == "UTC"
    assert json.loads((root / "work/.current-case.json").read_bytes()) == [3, 3, 1]
    assert [item["status"] for item in value["case_results"]] == [
        "succeeded",
        "failed",
        "succeeded",
    ]
    assert [item["name"] for item in value["artifacts"]] == ["base/effect.csv", "weak/effect.csv"]
    first, second = [
        a.get(item["url"]).text.splitlines()[1].split(",") for item in value["artifacts"]
    ]
    assert first[:2] == ["166", "5"] and second == ["168", "15", first[2]]
    assert other.get(value["artifacts"][0]["url"]).status_code == 404
    assert a.get(f"{url}/{value['id']}/files/bad/effect.csv").status_code == 404
    assert a.post(url, json=command).json()["id"] == value["id"]
    feedback = code_run_feedback({"result_ref": "one"}, "code.execute", {"value": value}, value)
    recovery = feedback["data"]["value"]["recovery"]
    assert recovery["state"] == "unverified_failed_output"
    assert len(recovery["files"]) == 1
    mount = recovery["files"][0]["mount"]
    assert mount == {
        "kind": "recovery_file",
        "name": "check_1",
        "run_id": value["id"],
        "filename": "bad/effect.csv",
    }
    inspection = op(
        title="Inspect only",
        language="python",
        code="import csv; row = list(csv.reader(open('files/check_1')))[1]\n"
        "assert row[:2] == ['167', '10']",
        files=[mount],
    )
    checked = a.post(url, json=inspection).json()
    assert checked["status"] == "succeeded" and not checked["artifacts"]
    assert checked["resolved_files"][0]["provenance"]["requires_validation"]
    assert checked["resolved_files"][0]["sha256"] == value["recovery_files"][0]["sha256"]
    assert feedback["data"]["value"]["repeat_incomplete_cases"]["arguments"]["case_keys"] == ["bad"]
    selected = op(title="One", language=language, repeat_run_id=value["id"], case_keys=["weak"])
    repeated = a.post(url, json=selected).json()
    assert repeated["status"] == "succeeded", repeated
    assert [item["key"] for item in repeated["cases"]] == ["weak"]
    assert repeated["cases"][0]["seed"] == 168
    assert repeated["environment"]["runtime_matches_original"]
    assert a.get(f"{url}/{value['id']}").json() == value
    follow_up = op(
        title="Read the successful variant",
        language="python",
        code="print(open('files/base').read().strip())",
        files=[
            dict(name="base", kind="artifact", run_id=value["id"], artifact_name="base/effect.csv")
        ],
    )
    read = a.post(url, json=follow_up).json()
    assert read["status"] == "succeeded" and "166,5," in read["stdout"]


def test_duplicate_and_unsafe_keys_and_invalid_settings_are_rejected():
    default = {"key": "x", "parameters_json": "{}"}
    for cases in (
        [default, default],
        [{**default, "key": "../other"}],
        [{**default, "parameters_json": "[1]"}],
        [{**default, "parameters_json": '{"x":NaN}'}],
    ):
        with pytest.raises(ValueError):
            code.CodeCommand(**op(title="cases", language="python", code=PYTHON, cases=cases))


def test_recovery_warns_when_a_failed_write_reached_the_actual_file_limit(
    clients, monkeypatch,  # noqa: F811
):
    # Exercise a short hard limit independently of the publication boundary.
    monkeypatch.setattr("grammosaic.research.code_environment.FILE_LIMIT_BYTES", 1024**2)
    from grammosaic.research.code_environment import FILE_LIMIT_BYTES

    a, *_ = clients
    ctx = a.app.state.research, a.get("/api/auth/me").json()["id"], create(a)["id"]
    script = """
import resource
limit, _ = resource.getrlimit(resource.RLIMIT_FSIZE)
with open('outputs/part', 'wb', buffering=0) as f:
    f.seek(limit - 1)
    f.write(b'a')
    f.write(b'b')
"""
    run = code.execute(*ctx, op(title="Full file", language="python", code=script))
    assert run.status == "failed" and not run.artifacts
    assert run.environment["file_limit_bytes"] == FILE_LIMIT_BYTES
    raw = run.model_dump(mode="json")
    feedback = code_run_feedback({"result_ref": "one"}, "code.execute", {"value": raw}, raw)
    (file,) = feedback["data"]["value"]["recovery"]["files"]
    assert file["bytes"] == FILE_LIMIT_BYTES and "truncated" in file["warning"]


def test_numeric_scratch_is_not_limited_to_the_published_artifact_size(clients):  # noqa: F811
    from grammosaic.research import code_environment as limits

    a, *_ = clients
    ctx = a.app.state.research, a.get("/api/auth/me").json()["id"], create(a)["id"]
    script = """
import os, resource
from pathlib import Path
cap = os.statvfs('/tmp')
print(cap.f_blocks * cap.f_frsize, resource.getrlimit(resource.RLIMIT_FSIZE)[0])
with open('/tmp/solver', 'wb') as stream:
    for _ in range(65):
        stream.write(b'X' * 1024**2)
Path('outputs/n.csv').write_text('n\\n' + str(os.stat('/tmp/solver').st_size))
"""
    run = code.execute(*ctx, op(title="Numerical scratch", language="python", code=script))
    assert run.status == "succeeded", run.stderr
    assert run.stdout.strip() == f"{limits.TMPFS_LIMIT_BYTES} {limits.FILE_LIMIT_BYTES}"
    assert run.environment["artifact_limit_bytes"] == limits.ARTIFACT_LIMIT_BYTES == 16 * 1024**2
    assert run.environment["temporary_storage_bytes"] == limits.TMPFS_LIMIT_BYTES
    assert [file.name for file in run.artifacts] == ["n.csv"]
    data, _ = code.calculation_input(*ctx, run.id, "n.csv")
    assert data.decode() == f"n\n{65 * 1024**2}"


def test_excess_output_affects_only_its_case_and_never_registers_a_prefix(clients):  # noqa: F811
    a, *_ = clients
    ctx = a.app.state.research, a.get("/api/auth/me").json()["id"], create(a)["id"]
    source = """
def run_case(parameters, seed, output):
    (output / 'a.csv').write_text('x\\n1\\n')
    with (output / 'z.bin').open('wb') as f:
        f.truncate(parameters['size'])
"""
    run = code.execute(*ctx, op(
        title="Case integrity", language="python", code=source,
        cases=[
            dict(key="oversize", parameters_json='{"size":16777217}'),
            dict(key="fits", parameters_json='{"size":20}'),
        ],
    ))
    assert run.exit_code == 0 and run.status == "failed"
    assert "oversize/z.bin" in run.error and "16 MiB" in run.error
    assert [c.status for c in run.case_results] == ["failed", "succeeded"]
    assert [x.name for x in run.artifacts] == ["fits/a.csv", "fits/z.bin"]
    assert [x.name for x in run.recovery_files] == ["oversize/a.csv"]


def test_oversize_output_cannot_be_published_or_remounted_as_a_recovery_file(clients):  # noqa: F811
    from grammosaic.errors import InvalidInputError

    a, *_ = clients
    ctx = a.app.state.research, a.get("/api/auth/me").json()["id"], create(a)["id"]
    run = code.execute(*ctx, op(
        title="Size bound", language="python",
        code="with open('outputs/data.bin', 'wb') as f: f.truncate(16777217)",
    ))
    assert run.status == "failed" and "16 MiB" in run.error
    assert not run.artifacts and not run.recovery_files
    with pytest.raises(InvalidInputError):
        code.recovery_input(*ctx, run.id, "data.bin")


def test_only_failed_sealed_outputs_may_be_reopened_for_validation(clients):  # noqa: F811
    from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError

    a, b, _ = clients
    ctx = a.app.state.research, a.get("/api/auth/me").json()["id"], create(a)["id"]
    source = """
from pathlib import Path
Path('outputs/measurement.csv').write_text('x\\n1\\n')
Path('outputs/link').symlink_to('measurement.csv')
raise ValueError('failed after saving data')
"""
    failed = code.execute(*ctx, op(title="Failed", language="python", code=source))
    name = "measurement.csv"
    assert failed.status == "failed" and not failed.artifacts
    assert [item.name for item in failed.recovery_files] == [name]
    with pytest.raises(NotFoundError):
        code.read_artifact(*ctx, failed.id, name)
    with pytest.raises(NotFoundError):
        code.recovery_input(ctx[0], ctx[1], create(a)["id"], failed.id, name)
    with pytest.raises(NotFoundError):
        code.recovery_input(ctx[0], b.get("/api/auth/me").json()["id"], ctx[2], failed.id, name)
    with pytest.raises(InvalidInputError):
        code.recovery_input(*ctx, failed.id, "../script")
    directory = code._root(ctx[0], ctx[2], failed.id) / "work/outputs"
    (directory / name).write_text("x\n2\n")
    with pytest.raises(ConflictError):
        code.recovery_input(*ctx, failed.id, name)
    timed = code.execute(
        *ctx,
        op(
            title="Stopped",
            language="python",
            timeout_seconds=1,
            code=source.split("raise ValueError")[0] + "import time; time.sleep(10)",
        ),
    )
    assert timed.status == "timed_out" and not timed.artifacts and not timed.recovery_files


@pytest.mark.parametrize("language", ["python", "r"])
def test_case_cannot_display_the_previous_variants_count(clients, language):  # noqa: F811
    client, _, _ = clients
    rid = create(client)["id"]
    source = (
        """
from pathlib import Path
from grammosaic.research.progress import report
def run_case(parameters, seed, output):
    assert not Path('/work/.calculation-progress.json').exists()
    report('sample', 1, 1)
"""
        if language == "python"
        else """
source(Sys.getenv("WORKBENCH_PROGRESS_R"))
run_case <- function(parameters, seed, output) {
    stopifnot(!file.exists("/work/.calculation-progress.json"))
    report_progress("sample", 1, 1)
}
"""
    )
    cases = [dict(key=key, parameters_json="{}") for key in ("first", "second")]
    run = client.post(
        f"/api/researches/{rid}/code-runs",
        json=op(
            title="Count",
            language=language,
            code=source,
            cases=cases,
        ),
    ).json()
    assert run["status"] == "succeeded", run
    assert "sample" in run["timing"]["program_ms"]
