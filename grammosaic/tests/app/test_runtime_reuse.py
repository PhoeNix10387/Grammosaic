import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from grammosaic.research import code, code_environment


def test_package_metadata_changes_in_place_and_concurrent_inventory(tmp_path, monkeypatch):
    python = tmp_path / "bin/python"
    python.parent.mkdir()
    python.write_bytes(b"runtime")
    metadata = tmp_path / "lib/python3/site-packages/thing.dist-info/METADATA"
    metadata.parent.mkdir(parents=True)
    metadata.write_text("one")
    calls = []

    def inventory(*args, **kwargs):
        calls.append(1)
        return SimpleNamespace(stdout='{"version":"3","packages":{}}')

    monkeypatch.setattr(subprocess, "run", inventory)
    with ThreadPoolExecutor(4) as workers:
        records = list(
            workers.map(lambda _: code_environment._manifest("python", str(python)), range(4))
        )
    assert len(calls) == 1
    records[0]["methods"]["assessment"] = "not shared"
    assert "assessment" not in records[1]["methods"]
    metadata.write_text("new version")
    code_environment._manifest("python", str(python))
    assert len(calls) == 2


def test_warmed_font_index_is_read_only_and_other_cache_is_private(tmp_path):
    service = SimpleNamespace()
    cache = tmp_path / "public"
    cache.mkdir()
    code_environment.warm_public_runtime(service, cache)
    (cache / "private").write_text("hidden")
    root = tmp_path / "experiment"
    (root / "work").mkdir(parents=True)
    (root / "files").mkdir()
    for name in ("files.json", "input.json"):
        (root / name).write_text("{}")
    (root / "script").write_text(
        "from pathlib import Path\n"
        "font, = Path('/tmp/matplotlib').glob('fontlist-v*.json')\n"
        f"assert not Path({str(cache / 'private')!r}).exists()\n"
        "try: font.write_text('modified')\n"
        "except OSError: pass\n"
        "else: raise AssertionError('index writable')\n"
        "assert not Path('/tmp/user-cache').exists()\n"
        "Path('/tmp/user-cache').touch()\n"
    )
    args, _ = code._sandbox(root, "python")
    mounted = code_environment.with_public_fonts(service, args)
    assert mounted != args and sys.executable in mounted
    for _ in range(2):
        subprocess.run(mounted, env={}, check=True, timeout=20)
    _, font = service.public_font_index
    service.public_font_index = (), font
    assert code_environment.with_public_fonts(service, args) == args
