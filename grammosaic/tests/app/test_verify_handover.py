"""Test the exported verifier in a separate, isolated Python interpreter."""

import hashlib
import json
import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from grammosaic.research import verify_handover
from grammosaic.research.knowledge.export import archive

_DATA = b"private-content\n"
_TRAP = b"open('executed', 'w').close()\nraise RuntimeError('private-content')"


def _output(name="private-output.csv"):
    return dict(name=name, size=len(_DATA), sha256=hashlib.sha256(_DATA).hexdigest())


def _package(tmp_path, runs):
    files = {
        "verify.py": Path(verify_handover.__file__).read_bytes(),
        "manifest.json": json.dumps({"runs": runs}).encode(),
        "hashlib.py": _TRAP,
        "step-01/work/script": _TRAP,
        "step-01/work/files/中文  数据": _DATA,
    }
    service = SimpleNamespace(config=SimpleNamespace(runtime_root=tmp_path))
    payload = archive(service, files, directories={"step-01/work/outputs"})
    root = tmp_path / "package"
    with ZipFile(BytesIO(payload)) as package:
        package.extractall(root)
    return root


def _check(root, results=None, *, ok=False):
    command = [sys.executable, "-I", "-S", "package/verify.py"]
    if results is not None:
        command.extend(["--results", results])
    result = subprocess.run(command, cwd=root.parent, capture_output=True, text=True, timeout=10)
    assert result.returncode == (0 if ok else 1), result
    assert result.stderr == ""
    assert "private-" not in result.stdout
    assert str(root.parent) not in result.stdout
    assert not (root.parent / "executed").exists()
    return result.stdout


def _write(path, data=_DATA):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_requires_isolation_before_importing_from_script_directory(tmp_path):
    root = _package(tmp_path, [])
    result = subprocess.run(
        [sys.executable, "-S", "verify.py"], cwd=root, capture_output=True, text=True, timeout=10
    )
    assert result.returncode == 1 and "python -I -S" in result.stderr
    assert not (root / "executed").exists()


def test_only_registered_files_and_no_implicit_run(tmp_path):
    first = dict(step="step-01", outputs=[_output()], missing=["private-input"])
    second = dict(step="step-02", outputs=[_output("project/src/表.csv"), _output("a/b")])
    root = _package(tmp_path, [first, second])
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    message = _check(root, ok=True)
    assert "交付包文件与 SHA256SUMS 一致" in message
    assert "缺少 1 项依赖" in message and "未比较新产物" in message
    fresh = tmp_path / "fresh"
    _write(fresh / "step-01/work/outputs/private-output.csv")
    _write(fresh / "step-02/work/project/src/表.csv")
    _write(fresh / "step-02/work/outputs/a/b")
    _write(fresh / "private-unrelated.log")
    message = _check(root, "fresh", ok=True)
    assert message.count("字节一致") == 3
    assert "未运行研究程序" in message and "缺少 1 项依赖" in message
    assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_reports_each_missing_or_changed_output_in_manifest_order(tmp_path):
    outputs = [_output("a"), _output("b"), _output("c") | {"size": 0}, _output("d")]
    root = _package(tmp_path, [dict(step="step-01", outputs=outputs)])
    base = tmp_path / "fresh/step-01/work/outputs"
    _write(base / "a", _DATA.upper())
    _write(base / "c")
    _write(base / "d")
    message = _check(root, tmp_path / "fresh")
    assert "产物 1 字节不一致" in message and "产物 2 缺失" in message
    assert "产物 3 字节不一致" in message and "产物 4 字节一致" in message


@pytest.mark.parametrize("runs", [[], [dict(step="step-01", outputs=[])]])
def test_empty_comparison_is_explicit(tmp_path, runs):
    root = _package(tmp_path, runs)
    (tmp_path / "fresh").mkdir()
    _check(root, ok=True)
    assert "可比较" in _check(root, "fresh")


@pytest.mark.parametrize("problem", ["extra", "removed", "changed", "duplicate", "escape", "link"])
def test_invalid_package_stops_before_comparison(tmp_path, problem):
    root = _package(tmp_path, [dict(step="step-01", outputs=[_output()])])
    sums = root / "SHA256SUMS"
    target = root / "step-01/work/script"
    if problem == "extra":
        _write(root / "private-extra")
    elif problem == "removed":
        target.unlink()
    elif problem == "changed":
        target.write_bytes(_DATA)
    elif problem == "duplicate":
        sums.write_bytes(sums.read_bytes() * 2)
    elif problem == "escape":
        _write(tmp_path / "private-other")
        sums.write_text(sums.read_text() + _output()["sha256"] + "  ../private-other\n")
    else:
        _write(tmp_path / "private-copy", sums.read_bytes())
        sums.unlink()
        sums.symlink_to(tmp_path / "private-copy")
    assert "交付包核对失败" in _check(root, "fresh")


@pytest.mark.parametrize(
    "name",
    ["../private-file", "/abs", "a//b", "C:/file", r"..\file", "project/../../b", ".", "NUL"],
)
def test_manifest_paths_must_be_relative_and_canonical(tmp_path, name):
    root = _package(tmp_path, [dict(step="step-01", outputs=[_output(name)])])
    assert "交付包核对失败" in _check(root)


@pytest.mark.parametrize(
    "runs",
    [
        [dict(step="../step-01", outputs=[_output()])],
        [dict(step="step-01", outputs=[_output()])] * 2,
        [dict(step="step-01", outputs=[_output()] * 2)],
        [dict(step="step-01", outputs=[_output() | {"size": True}])],
        [dict(step="step-01", outputs=[_output() | {"sha256": None}])],
    ],
)
def test_rejects_malformed_or_ambiguous_runs(tmp_path, runs):
    assert "交付包核对失败" in _check(_package(tmp_path, runs))


@pytest.mark.parametrize("problem", ["folder", "file", "hardlink", "fifo", "root", "same"])
def test_result_links_and_non_regular_files_are_never_used(tmp_path, problem):
    root = _package(tmp_path, [dict(step="step-01", outputs=[_output("project/a")])])
    fresh = tmp_path / "fresh"
    output = fresh / "step-01/work/project/a"
    private = tmp_path / "private-dir/a"
    _write(private)
    if problem == "same":
        assert "与原包分开" in _check(root, root)
        return
    if problem == "root":
        _write(tmp_path / "other/step-01/work/project/a")
        fresh.symlink_to(tmp_path / "other")
        assert "不能使用链接" in _check(root, fresh)
        return
    if problem == "folder":
        output.parent.parent.mkdir(parents=True)
        output.parent.symlink_to(private.parent)
    else:
        output.parent.mkdir(parents=True)
        if problem == "file":
            output.symlink_to(private)
        elif problem == "fifo":
            os.mkfifo(output)
        else:
            output.hardlink_to(private)
    assert "无法读取或含链接" in _check(root, fresh)
