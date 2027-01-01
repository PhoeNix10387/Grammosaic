"""ZIP projects retain their whole tree without widening public dataset ingestion."""

import stat
import zipfile
from io import BytesIO

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research import archives
from tests.fixtures.research_archives import packed


def project(data, *, skipped=None, limit=1024):
    return archives.project_members(
        BytesIO(data), {".csv", ".txt"}, limit, [] if skipped is None else skipped
    )


def test_project_tree_retains_empty_marker_directories_and_uninterpreted_bytes():
    nested = packed(("../not-expanded.csv", b"x"))
    raw = packed(
        ("./", b""),
        ("./项目/a/main.R", b"stop('do not run this')"),
        ("项目/a/", b""),
        ("项目/b/main.R", b"second"),
        ("项目/b/.gitignore", b"out/"),
        ("项目/b/settings.yaml", b"run: true"),
        ("项目/empty/", b""),
        ("项目/done.txt", b""),
        ("项目/数据.CSV", b"v\n42"),
        ("only.bin", b"\xff"),
        ("inside.zip", nested),
        ("__MACOSX/._data.csv", b"meta"),
    )
    skipped = []
    entries = list(project(raw, skipped=skipped))
    tree = {e.path: e.data for e in entries}
    assert len(tree) == len(entries)
    assert list(tree)[:4] == ["项目", "项目/a", "项目/a/main.R", "项目/b"]
    assert {p for p, data in tree.items() if data is None} == {
        "项目", "项目/a", "项目/b", "项目/empty", "__MACOSX"
    }
    with zipfile.ZipFile(BytesIO(raw)) as archive:
        assert {p: data for p, data in tree.items() if data is not None} == {
            e.filename.removeprefix("./"): archive.read(e)
            for e in archive.infolist() if not e.is_dir()
        }
    assert [e.path for e in entries if e.data is not None and not e.reason] == ["项目/数据.CSV"]
    assert skipped == [{"path": e.path, "reason": e.reason} for e in entries if e.reason]
    assert {"path": "inside.zip", "reason": "不展开嵌套压缩包"} in skipped
    assert {"path": "项目/done.txt", "reason": "空文件"} in skipped
    assert list(archives.members(BytesIO(raw), {".csv", ".txt"}, 1024, [])) == [
        ("项目/数据.CSV", b"v\n42")
    ]


def test_only_scripts_or_only_empty_directory_are_project_contents():
    raw = packed(("main.py", b"raise RuntimeError()"), ("config.ini", b"n=1"))
    assert [e.path for e in project(raw)] == ["main.py", "config.ini"]
    with pytest.raises(InvalidInputError, match="没有可导入"):
        list(archives.members(BytesIO(raw), {".csv"}, 1024, []))
    assert list(project(packed(("empty/", b"")))) == [archives.ArchiveEntry("empty", None)]
    with pytest.raises(InvalidInputError, match="没有项目"):
        list(project(packed()))


@pytest.mark.parametrize(
    "paths",
    [
        ("../out",), ("/absolute",), ("path\\hidden",), ("./C:/drive",), ("dir/D:file",),
        ("a//b",), ("a/.",), ("a/\n",), ("a/\u202e",), ("a" * 241,), ("a/" * 512 + "b",),
        ("dir/file", "dir"), ("dir", "dir/file"), ("node", "node/"),
        ("dir/", "./dir/"), ("a/./file", "a/file"), ("é/main.R", "e\u0301/main.R"),
    ],
)
def test_reject_dangerous_or_ambiguous_tree_before_first_file(paths):
    raw = packed(("ok.csv", b"ok"), *((path, b"") for path in paths))
    with pytest.raises(InvalidInputError):
        next(project(raw))


def test_edits_share_canonical_paths_and_need_real_ancestors():
    assert archives.project_path("./e\u0301/./分析.R") == "é/分析.R"
    archives.validate_project_paths({"é": True, "é/分析.R": False})
    for tree in (
        {"./noncanonical": False}, {"e\u0301": True}, {"a/b": False}, {"a": False, "a/b": False}
    ):
        with pytest.raises(InvalidInputError):
            archives.validate_project_paths(tree)


def test_special_entries_corruption_and_encryption_even_for_unpreviewed_files():
    link = zipfile.ZipInfo("link")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    fifo = zipfile.ZipInfo("fifo")
    fifo.external_attr = stat.S_IFIFO << 16
    raw = packed(("main.R", b"print(1)"))
    encrypted = bytearray(raw)
    encrypted[raw.index(b"PK\x01\x02") + 8] |= 1
    for damaged in (
        packed((link, b"file")), packed((fifo, b"")), packed(("folder/", b"data")),
        raw.replace(b"main.R", b"\x00ain.R"), raw.replace(b"print(1)", b"print(2)"), encrypted,
    ):
        with pytest.raises(InvalidInputError):
            list(project(damaged))


def test_project_compression_and_size_limits_include_implicit_dirs_and_scripts(monkeypatch):
    body = BytesIO()
    with zipfile.ZipFile(body, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("main.R", b"1" * 200)
    assert list(project(body.getvalue()))[0].data == b"1" * 200
    with pytest.raises(InvalidInputError, match="单个文件"):
        list(project(body.getvalue(), limit=199))
    other = BytesIO()
    with zipfile.ZipFile(other, "w", compression=zipfile.ZIP_BZIP2) as archive:
        archive.writestr("main.R", b"1")
    with pytest.raises(InvalidInputError, match="Deflate"):
        list(project(other.getvalue()))
    monkeypatch.setattr(archives, "MAX_ENTRIES", 2)
    with pytest.raises(InvalidInputError, match="目录"):
        list(project(packed(("a/b/main.R", b"1"))))
    monkeypatch.setattr(archives, "MAX_EXPANDED", 1)
    with pytest.raises(InvalidInputError, match="总量"):
        list(project(packed(("first.R", b"1"), ("second.R", b"2"))))
