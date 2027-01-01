"""An explicit download covers exactly one sealed invocation."""

import hashlib
import json
from io import BytesIO
from zipfile import ZipFile

import pytest

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research import archives, code, code_workspace
from grammosaic.research.code_handover import bundle
from grammosaic.research.knowledge.export import archive
from tests.fixtures.knowledge import new_study, ok, run, upload
from tests.fixtures.knowledge import study as study
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import op


def unpack(f, result):
    assert result.status == "succeeded", (result.error, result.stderr)
    with ZipFile(BytesIO(bundle(f.service, f.owner, f.id, result.id))) as z:
        files = {name: z.read(name) for name in z.namelist()}
    sums = files.pop("SHA256SUMS").decode().splitlines()
    assert sums == [
        hashlib.sha256(data).hexdigest() + "  " + name
        for name, data in sorted(files.items())
        if not name.endswith("/")
    ]
    return files, json.loads(files["manifest.json"])


def test_original_tree_and_argv_only(study):
    f = study
    script = b"from pathlib import Path\nPath('notes').write_text('later')"
    data = packed(("src/main.py", script), ("src/empty/", b""), ("private.txt", b"secret"))
    project = ok(send(f.a, f.id, data))["project"]
    argv = ["python", "main.py", "one argument"]
    result = code.execute(
        f.service,
        f.owner,
        f.id,
        op(
            title="project",
            language="python",
            project=dict(
                project_id=project["id"],
                revision=project["revision"],
                cwd="src",
                paths=["src"],
                argv=argv,
            ),
        ),
    )
    files, info = unpack(f, result)
    assert {k for k in files if k.startswith("work/project/")} == {
        "work/project/",
        "work/project/src/",
        "work/project/src/empty/",
        "work/project/src/main.py",
    }
    assert files["work/project/src/main.py"] == script
    assert info["command"] == dict(cwd="/work/project/src", argv=argv)
    assert info["outputs"][0]["name"] == "project/src/notes"
    assert info["invocation"]["project"]["revision"] == project["revision"]
    assert not info["missing"]


def test_frozen_inputs_authorization_and_corruption(study, monkeypatch):
    f = study
    raw = upload(f, "n\n1")
    script = "print(7*11); open('outputs/n.txt','w').write('23')"
    result = run(f, script, [dict(name="data", kind="upload", file_id=raw["id"])], inputs={"n": 1})
    files, info = unpack(f, result)
    assert files["work/script"] == script.encode()
    assert files["work/files/data"] == b"n\n1"
    assert json.loads(files["work/input.json"]) == {"n": 1}
    assert info["outputs"][0]["sha256"] == hashlib.sha256(b"23").hexdigest()
    assert "work/outputs/n.txt" not in files
    assert raw["id"].encode() not in b"".join(files.values())
    assert not any("stdout" in key or "stderr" in key for key in files)
    with pytest.raises(NotFoundError):
        bundle(f.service, f.b.get("/api/auth/me").json()["id"], f.id, result.id)
    with pytest.raises(NotFoundError):
        bundle(f.service, f.owner, new_study(f).id, result.id)
    root = code._root(f.service, f.id, result.id)
    (root / "input.json").write_bytes(b"{}")
    with pytest.raises(ConflictError):
        bundle(f.service, f.owner, f.id, result.id)
    monkeypatch.setattr(archives, "MAX_EXPANDED", 1)
    with pytest.raises(InvalidInputError):
        bundle(f.service, f.owner, f.id, result.id)


def test_workspace_snapshot_and_private_path(study):
    f = study
    scope = f.service, f.owner, f.id
    main = code_workspace.save_file(*scope, "main.py", text="import helper")
    helper = code_workspace.save_file(*scope, "helper.py", text="x=1")
    result = code.execute(
        *scope,
        op(
            title="helper",
            language="python",
            workspace_snapshot=dict(
                entry="main.py",
                files={"main.py": main["revision"], "helper.py": helper["revision"]},
            ),
        ),
    )
    code_workspace.save_file(
        *scope,
        "helper.py",
        base_revision=helper["revision"],
        old_text="1",
        new_text="2",
    )
    files, info = unpack(f, result)
    assert files["work/scripts/helper.py"] == b"x=1"
    assert info["command"]["argv"][-1] == "/work/scripts/main.py"
    private = run(f, f"# {f.config.runtime_root}/local\npass", [])
    with pytest.raises(InvalidInputError, match="本机路径"):
        bundle(*scope, private.id)


def test_reject_ambiguous_archive_paths(study):
    for name in ["../bad", "A", "a", "a.", "CON", "a/b:c", "a/../x"]:
        with pytest.raises(InvalidInputError):
            archive(study.service, {name: b"x"}, directories={"a"})


def test_borrowed_and_image_inputs_are_gaps(study):
    from grammosaic.research.knowledge.borrowing import fingerprint
    from tests.fixtures.code_images import mount, original, permit
    from tests.fixtures.knowledge import SECRET, lend, read

    table, rule = lend(study)
    f = new_study(study)
    image = upload(f, original("png"), "page.png")
    permit(f, image, "document", 0)
    borrowed = read(f, table)["table"]["complete_file"]
    ref = dict(
        edition_id=rule["id"], pointer="/statement", sha256=fingerprint(read(f, rule)["statement"])
    )
    result = run(
        f,
        "print(1)",
        [borrowed, mount(image)],
        inputs={"other": 3},
        source_refs=[dict(name="criterion", borrowed=ref)],
    )
    files, info = unpack(f, result)
    assert not any(name.startswith("work/files/") and not name.endswith("/") for name in files)
    assert json.loads(files["work/input.json"]) == {"other": 3}
    assert len(info["missing"]) == 3
    for value in (SECRET, rule["id"], table["id"], image["id"]):
        assert value.encode() not in b"".join(files.values())


def test_unresolved_readers_cannot_supply_a_transferable_input(study):
    from types import SimpleNamespace

    from grammosaic.app.report_science import _calculation
    from grammosaic.research import report_dependencies, report_project

    local = run(study, "print(1)", [])
    # A reader of a reader can preserve a citation without identifying the
    # original tool or all the runs that supplied the value.
    location = dict(kind="code", id=local.id)
    refs = [
        dict(name="script", tool="evidence.result", reference="E1#/data/value"),
        dict(name="page", tool="evidence.result", reference="E2#/data/value",
             locations=[dict(kind="observation", id="E0", pointer="/data/value/text")]),
        dict(name="nested", tool="evidence.result", reference="E3#/data/value",
             locations=[location]),
        dict(name="local", tool="code.read", reference="E5#/data/value/stdout",
             locations=[location]),
    ]
    result = run(
        study, "import shutil\nshutil.copyfile('input.json', 'outputs/copy.json')", [],
        inputs={r["name"]: r["name"] for r in refs}, source_refs=refs,
    )
    files, info = unpack(study, result)
    assert json.loads(files["work/input.json"]) == {"local": "local"}
    assert {gap["key"] for gap in info["missing"]} == {"script", "page", "nested"}

    # A downstream artifact has no per-key separation.
    foreign = run(new_study(study), "print(2)", [])
    downstream = run(
        study, "open('outputs/n.txt', 'w').write('1')",
        [dict(kind="artifact", name="derived", run_id=result.id, artifact_name="copy.json")],
        inputs={"comparison": "foreign"},
        source_refs=[dict(name="comparison", tool="code.read", reference="E4#/data/value",
                          source_runs=[local.id, foreign.id])],
    )
    ctx = study.service, study.owner, study.id
    science = SimpleNamespace(calculations=[_calculation(ctx, downstream.id, {"n.txt"})])
    report = SimpleNamespace(
        research_id=study.id, materials=SimpleNamespace(science=science, code_artifacts=[]),
    )
    steps = report_dependencies.resolve(study.service, study.owner, report)
    candidates = list(report_project.inventory(steps, []))
    assert [json.loads(c.data) for c in candidates if c.path == "work/input.json"] == [
        {"local": "local"}
    ]
    derived, = [c for c in candidates if c.path == "work/files/derived"]
    assert derived.reason and derived.data is None


@pytest.mark.parametrize(
    "language,entry,helper,program,source",
    [
        (
            "python", "甲/分析/main.py", "乙/分析/main.py",
            "from 乙.分析.main import n\n"
            "assert __file__ == '/work/scripts/甲/分析/main.py'\nprint(n)",
            "n = 42",
        ),
        (
            "r", "甲/分析/main.R", "乙/分析/main.R",
            "source('scripts/乙/分析/main.R')\ncat(n)",
            "n <- 42",
        ),
    ],
)
def test_nested_scripts_execute_from_granted_revisions_and_offline_archive(
    study, tmp_path, language, entry, helper, program, source,
):
    import subprocess
    from pathlib import Path

    from grammosaic.research.code_environment import interpreters

    f = study
    scope = f.service, f.owner, f.id
    scripts = {entry: program, helper: source}
    revisions = {
        name: code_workspace.save_file(*scope, name, text=text)["revision"]
        for name, text in scripts.items()
    }
    code_workspace.save_file(*scope, "乙/分析/private.py", text="not included")
    result = code.execute(
        *scope,
        op(title="复算", language=language, workspace_snapshot=dict(entry=entry, files=revisions)),
    )
    assert result.status == "succeeded" and result.stdout.strip() == "42", (
        result.error, result.stderr,
    )
    code_workspace.save_file(*scope, helper, base_revision=revisions[helper],
                             old_text="42", new_text="77")
    files, manifest = unpack(f, result)
    assert manifest["workspace_snapshot"] == {"entry": entry, "files": revisions}
    assert manifest["invocation"]["script_paths"] == {
        name: "/work/scripts/" + name for name in scripts
    }
    assert {k for k in files if k.startswith("work/scripts/") and not k.endswith("/")} == {
        "work/scripts/" + name for name in scripts
    }
    target = tmp_path / "offline"
    with ZipFile(BytesIO(bundle(*scope, result.id))) as z:
        z.extractall(target)
    command = manifest["command"]
    assert command["argv"][-1] == "/work/scripts/" + entry
    interpreter = interpreters()[language]
    offline = subprocess.run(
        [
            *code._runtime_mounts({language: interpreter}),
            "--setenv", "LANG", "C.UTF-8", "--setenv", "HOME", "/tmp",
            "--setenv", "PATH", str(Path(interpreter).parent) + ":/usr/bin:/bin",
            "--ro-bind", str(target / "work"), "/work", "--chdir", command["cwd"],
            "--", *command["argv"],
        ],
        capture_output=True, text=True, timeout=30,
    )
    assert offline.returncode == 0, offline.stderr
    assert offline.stdout == result.stdout

    # Even a link to matching bytes cannot replace a registered directory.
    scripts_dir = code._root(f.service, f.id, result.id) / "scripts"
    (scripts_dir / "乙").rename(scripts_dir / "other")
    (scripts_dir / "乙").symlink_to("other")
    with pytest.raises(NotFoundError):
        bundle(*scope, result.id)
