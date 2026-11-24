"""Local parsing contracts verified with fake engines and process telemetry."""

import hashlib
import json
import sys
from types import ModuleType, SimpleNamespace

import pytest

from research_literature.commands import mineru_runner, mineru_runtime, parse_health


def fake_engine(monkeypatch, *, fails=False):
    calls = []

    class Parser:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        def parse(self, source):
            if fails:
                raise ValueError("parser failed")
            return SimpleNamespace(
                save=lambda writer: (
                    (writer / "middle_json.json").write_text('{"is_full_document": true}'),
                    (writer / "markdown.md").write_text("source text"),
                )
            )

    modules = {
        "torch": SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: True),
            set_num_threads=lambda n: calls.append(n),
        ),
        "mineru.config": SimpleNamespace(
            config=SimpleNamespace(
                model=SimpleNamespace(
                    source="local",
                    small_backend="torch",
                    vlm=SimpleNamespace(engine="llama-cpp", server_url=""),
                ),
                llm_aided=SimpleNamespace(
                    features=SimpleNamespace(
                        title_leveling=False, cross_page_table_cell_merge=False
                    )
                ),
            )
        ),
        "mineru.parser": SimpleNamespace(MinerUParser=Parser),
        "mineru.parser.writer": SimpleNamespace(
            FileBasedDataWriter=lambda path: __import__("pathlib").Path(path)
        ),
    }
    for name, value in modules.items():
        module = ModuleType(name)
        module.__dict__.update(vars(value))
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr("importlib.metadata.version", lambda name: "4.0.7")
    monkeypatch.setattr(mineru_runtime, "install_utf8_retry", lambda: None)
    monkeypatch.setenv("MINERU_MODEL_SOURCE", "local")
    return calls


def worker_input(tmp_path):
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(b"isolated fixture")
    entry = {
        "document_id": "x:1",
        "tier": "standard",
        "pdf": str(pdf),
        "sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
    }
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": [entry]}))
    output = tmp_path / "output"
    output.mkdir()
    return manifest, output


def test_worker_full_native_output_contract(tmp_path, monkeypatch):
    calls = fake_engine(monkeypatch)
    manifest, output = worker_input(tmp_path)
    mineru_runner.worker(manifest, "standard", output)
    target = output / "x_1"
    assert calls == [8, {"tier": "standard", "parse_mode": "txt", "image_analysis": False}]
    assert (target / "document.json").is_file()
    assert (target / "document.md").read_text() == "source text"
    assert (target / "complete.json").is_file()
    assert json.loads((target / "input.json").read_text())["page_range"] == ""
    assert json.loads((output / "activity.json").read_text())["state"] == "complete"


def test_worker_failure_and_stop_are_not_complete(tmp_path, monkeypatch):
    fake_engine(monkeypatch, fails=True)
    manifest, output = worker_input(tmp_path)
    with pytest.raises(ValueError, match="parser failed"):
        mineru_runner.worker(manifest, "standard", output)
    assert json.loads((output / "x_1/failed.json").read_text())["type"] == "ValueError"
    assert not (output / "x_1/complete.json").exists()
    (output / "STOP").touch()
    with pytest.raises(RuntimeError, match="Stopped by operator"):
        mineru_runner.worker(manifest, "standard", output)


@pytest.mark.parametrize(
    "state,success,terminal",
    [
        (None, False, False),
        ("running", False, False),
        ("complete", True, True),
        ("complete_with_failures", False, True),
        ("stopped", False, True),
        ("blocked_missing_outputs", False, True),
    ],
)
def test_health_uses_actual_lane_states(tmp_path, state, success, terminal):
    (tmp_path / "manifest.json").write_text(
        json.dumps({"files": [{"tier": "advanced", "document_id": "a"}]})
    )
    if state:
        (tmp_path / "advanced").mkdir()
        (tmp_path / "advanced/status.json").write_text(
            json.dumps({"state": state, "complete": ["a"], "failed": [], "remaining": 0})
        )
    health = parse_health.check(tmp_path)
    assert health["all_succeeded"] is success
    assert health["all_lanes_terminal"] is terminal
    assert bool(health["alerts"]) is (terminal and not success)


@pytest.mark.parametrize("stop", [False, True])
def test_monitor_module_worker_and_stop_evidence(tmp_path, monkeypatch, stop):
    import psutil

    output = tmp_path / "output"
    calls = []

    class Process:
        pid = 12345
        returncode = None

        def poll(self):
            calls.append("poll")
            if calls.count("poll") > 1:
                self.returncode = 0
            return self.returncode

    proc = Process()

    def launch(command, **kwargs):
        calls.append((command, kwargs))
        if stop:
            (output / "STOP").touch()
        return proc

    monkeypatch.setattr(mineru_runner.os, "sched_setaffinity", lambda *args: None)
    monkeypatch.setattr(mineru_runner.subprocess, "Popen", launch)
    monkeypatch.setattr(mineru_runner.subprocess, "check_output", lambda *a, **k: "2, 0")
    monkeypatch.setattr(mineru_runner.time, "sleep", lambda _: None)
    monkeypatch.setattr(mineru_runner, "stop_tree", lambda p: setattr(p, "returncode", 130))
    monkeypatch.setattr(
        psutil,
        "Process",
        lambda pid: SimpleNamespace(
            children=lambda **k: [], memory_info=lambda: SimpleNamespace(rss=1)
        ),
    )
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(available=100 * 1024**3))
    args = SimpleNamespace(
        output=output,
        manifest=tmp_path / "manifest.json",
        tier="standard",
        python=__import__("pathlib").Path(sys.executable),
        gpu=2,
        vulkan_gpu=1,
        cpus="0",
        max_rss_gib=18,
        min_available_gib=8,
    )
    if stop:
        with pytest.raises(RuntimeError, match="Stopped by operator"):
            mineru_runner.monitor(args)
        assert json.loads((output / "resource-stop.json").read_text())["reason"] == "operator_stop"
    else:
        assert mineru_runner.monitor(args) == 0
    command, kwargs = calls[0]
    assert command[1:3] == ["-m", "research_literature.commands.mineru_runner"]
    assert kwargs["env"]["HF_HUB_OFFLINE"] == "1"
    assert kwargs["env"]["CUDA_VISIBLE_DEVICES"] == "2"
    assert (output / "profile.json").is_file()


def test_source_hash_failure_preserves_document_evidence(tmp_path, monkeypatch):
    fake_engine(monkeypatch)
    manifest, output = worker_input(tmp_path)
    (tmp_path / "source.pdf").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Source hash changed"):
        mineru_runner.worker(manifest, "standard", output)
    assert (output / "x_1/failed.json").exists()
    assert json.loads((output / "activity.json").read_text())["document_id"] == "x:1"


@pytest.mark.parametrize(
    "setting,value",
    [
        ("source", "auto"),
        ("small_backend", "auto"),
        ("engine", "auto"),
        ("server_url", "https://example.invalid"),
    ],
)
def test_worker_rejects_implicit_or_remote_configuration(tmp_path, monkeypatch, setting, value):
    fake_engine(monkeypatch)
    config = sys.modules["mineru.config"].config
    owner = config.model if setting in {"source", "small_backend"} else config.model.vlm
    setattr(owner, setting, value)
    manifest, output = worker_input(tmp_path)
    with pytest.raises(RuntimeError):
        mineru_runner.worker(manifest, "standard", output)
    assert not list(output.glob("*/complete.json"))


def test_malformed_complete_status_is_terminal_failure(tmp_path):
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "files": [
                    {"tier": "advanced", "document_id": "missing"},
                ]
            }
        )
    )
    (tmp_path / "advanced").mkdir()
    (tmp_path / "advanced/status.json").write_text('{"state": "complete"}')
    health = parse_health.check(tmp_path)
    assert health["all_lanes_terminal"] and not health["all_succeeded"]
    assert health["alerts"][0]["state"] == "blocked_invalid_complete_status"
