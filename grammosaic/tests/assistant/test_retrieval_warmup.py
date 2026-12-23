import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from grammosaic.assistant.tasks.retrieval import Retrieval
from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tools.types import Invocation


def retrieval(tmp_path):
    return Retrieval(
        SimpleNamespace(
            research_data_root=tmp_path / "source", runtime_root=tmp_path, models_root=tmp_path
        )
    )


def test_routing_separates_device_availability_from_the_variable_index(tmp_path, monkeypatch):
    service = retrieval(tmp_path)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    assert service.known_unavailable() == {}
    service._semantic_state = "unavailable"
    assert set(service.known_unavailable()) == {"variables.semantic"}
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    assert set(service.known_unavailable()) == {"variables.semantic", "literature.hybrid"}
    assert service.manifest is None and service._encoder is None


def test_only_consumers_of_a_failed_encoder_see_the_outage_and_exact_retry_recovers(
    tmp_path, monkeypatch
):
    from research_literature.errors import SemanticRetrievalUnavailable
    from research_literature.search import qwen

    service = retrieval(tmp_path)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    def unavailable(*args, **kwargs):
        raise SemanticRetrievalUnavailable("Test encoder unavailable")
    monkeypatch.setattr(qwen, "QwenEncoder", unavailable)
    with pytest.raises(SemanticRetrievalUnavailable):
        service.encoder(reranker=True)
    assert set(service.known_unavailable()) == {"variables.semantic"}
    with pytest.raises(SemanticRetrievalUnavailable):
        service.encoder()
    assert set(service.known_unavailable()) == {"variables.semantic", "literature.hybrid"}
    monkeypatch.setattr(qwen, "QwenEncoder", lambda *args, **kwargs: object())
    service.encoder()
    assert set(service.known_unavailable()) == {"variables.semantic"}
    service.encoder(reranker=True)
    assert service.known_unavailable() == {}


def test_bad_gpu_transfer_also_disables_cached_embedding_and_keeps_keyword(tmp_path, monkeypatch):
    from research_literature.errors import RetrievalDeviceError
    from research_literature.search import qwen

    service = retrieval(tmp_path)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")

    def keyword():
        service._keyword_state = "ready"

    monkeypatch.setattr(service, "_foundation_lexical", keyword)
    monkeypatch.setattr(service, "check", lambda: None)
    seen = []

    def load(*args, reranker, **kwargs):
        seen.append(reranker)
        if reranker:
            raise RetrievalDeviceError("transfer mismatch")
        return object()

    monkeypatch.setattr(qwen, "QwenEncoder", load)
    service.warmup()
    assert service.status()["keyword_state"] == "ready"
    assert service.status()["semantic_state"] == "unavailable"
    assert set(service.known_unavailable()) == {"variables.semantic", "literature.hybrid"}
    with pytest.raises(RetrievalDeviceError):
        service.literature_vector("language")
    with pytest.raises(RetrievalDeviceError):
        service.encoder(reranker=True)
    service.warmup()
    assert seen == [False, True]


def test_warmup_loads_existing_resources_once_and_reports_stages(tmp_path, monkeypatch):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    service = retrieval(tmp_path)
    assert service.status() == {
        "state": "idle",
        "stage": "尚未加载检索资源",
        "elapsed_seconds": 0.0,
        "error": None,
        "keyword_state": "not_checked",
        "semantic_state": "not_checked",
    }
    calls = []

    def keyword():
        calls.append("keyword")
        service._keyword_state = "ready"

    monkeypatch.setattr(service, "_foundation_lexical", keyword)
    monkeypatch.setattr(service, "check", lambda: calls.append("check"))
    service.manifest_path = Path(tmp_path) / "manifest.json"

    def encoder(cache, *, reranker, on_stage, profile):
        from grammosaic.assistant.variables.retrieval_profile import VARIABLE_INSTRUCTION

        assert profile["instruction"] == VARIABLE_INSTRUCTION
        assert service.status()["state"] == "loading"
        on_stage("加载本地模型权重")
        assert service.status()["stage"].endswith("加载本地模型权重")
        calls.append("reranker" if reranker else "embedding")
        return object()

    monkeypatch.setattr("research_literature.search.qwen.QwenEncoder", encoder)
    index = object()
    monkeypatch.setattr("grammosaic.assistant.tasks.retrieval.VariableIndex", lambda path: index)
    service.warmup()
    first_status = service.status()
    service.warmup()
    assert service.status() == first_status
    assert first_status["state"] == "ready"
    assert first_status["error"] is None
    assert calls == ["keyword", "check", "embedding", "reranker"]
    assert service._index is index
    service.release()
    assert service._index is service._encoder is service._reranker is None


def test_shutdown_during_embedding_load_skips_gpu_transfer_and_reranker(tmp_path, monkeypatch):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    service = retrieval(tmp_path)
    monkeypatch.setattr(service, "_foundation_lexical", lambda: None)
    monkeypatch.setattr(service, "check", lambda: None)
    started, release = threading.Event(), threading.Event()
    calls = []

    def load(cache, *, reranker, on_stage, profile):
        calls.append(reranker)
        started.set()
        assert release.wait(5)
        on_stage("将模型传入 GPU")
        pytest.fail("GPU transfer must not start after shutdown")

    monkeypatch.setattr("research_literature.search.qwen.QwenEncoder", load)
    with ThreadPoolExecutor(1) as pool:
        warmup = pool.submit(service.warmup)
        try:
            assert started.wait(5)
            service.stop_warmup()
        finally:
            release.set()
        warmup.result(timeout=5)
    assert calls == [False]
    assert service._encoder is service._reranker is None
    assert service.status()["error"] is None


def test_model_failure_keeps_keyword_ready(tmp_path, monkeypatch):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    service = retrieval(tmp_path)

    def keyword():
        service._keyword_state = "ready"

    def fail(*args):
        raise OSError("offline model unavailable")

    monkeypatch.setattr(service, "_foundation_lexical", keyword)
    monkeypatch.setattr(service, "check", lambda: None)
    monkeypatch.setattr(service, "encoder", fail)
    with pytest.raises(OSError, match="offline model unavailable"):
        service.warmup()
    status = service.status()
    assert status["state"] == status["semantic_state"] == "failed"
    assert status["keyword_state"] == "ready"
    assert "关键词检索仍可使用" in status["error"]


def test_failure_keeps_stage_and_does_not_expose_exception(tmp_path, monkeypatch):
    service = retrieval(tmp_path)

    def fail():
        raise OSError("private /local/model/path token=secret")

    monkeypatch.setattr(service, "_foundation_lexical", fail)
    with pytest.raises(OSError, match="private"):
        service.warmup()
    status = service.status()
    assert status["state"] == "failed"
    assert status["keyword_state"] == "failed"
    assert status["stage"] == "核查现有变量索引"
    assert status["elapsed_seconds"] >= 0
    assert "private" not in status["error"]
    assert "secret" not in status["error"]
    with pytest.raises(RuntimeError, match="initialization failed"):
        service.semantic("query", 5, True)
    loaded = []

    def encoder(*args, **kwargs):
        model = object()
        loaded.append(model)
        return model

    monkeypatch.setattr("research_literature.search.qwen.QwenEncoder", encoder)
    assert service.encoder() is service.encoder() is loaded[0]
    assert len(loaded) == 1
    with pytest.raises(RuntimeError, match="initialization failed"):
        service.semantic("query", 5, True)


def test_encoder_preserves_model_failure_after_variable_index_failure(tmp_path, monkeypatch):
    service = retrieval(tmp_path)
    service._state = "failed"

    def fail(*args, **kwargs):
        raise OSError("offline model unavailable")

    monkeypatch.setattr("research_literature.search.qwen.QwenEncoder", fail)
    with pytest.raises(OSError, match="offline model unavailable"):
        service.encoder()
    assert service._encoder is None


def test_concurrent_encoder_access_reuses_one_loaded_model(tmp_path, monkeypatch):
    service = retrieval(tmp_path)
    loading = threading.Event()
    release = threading.Event()
    calls = []
    model = object()

    def encoder(*args, **kwargs):
        calls.append("load")
        loading.set()
        assert release.wait(timeout=5)
        return model

    monkeypatch.setattr("research_literature.search.qwen.QwenEncoder", encoder)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(service.encoder)
        try:
            assert loading.wait(timeout=5)
            second = pool.submit(service.encoder)
        finally:
            release.set()
        assert first.result(timeout=5) is second.result(timeout=5) is model
    assert calls == ["load"]


def test_runtime_warmup_shares_gpu_lock_and_future():
    runtime = AssistantRuntime.__new__(AssistantRuntime)
    runtime.lock = threading.RLock()
    runtime.gpu = threading.Lock()
    runtime.warmup_pool = ThreadPoolExecutor(max_workers=1)
    runtime._retrieval_warmup = None
    loaded = threading.Event()

    def warmup():
        assert runtime.gpu.locked()
        loaded.set()

    warmed = []
    runtime.retrieval = SimpleNamespace(
        warmup=warmup, warmup_library=lambda: warmed.append(not runtime.gpu.locked()),
    )
    runtime.gpu.acquire()
    try:
        future = runtime.start_retrieval_warmup()
        assert runtime.start_retrieval_warmup() is future
        assert not loaded.is_set()
    finally:
        runtime.gpu.release()
    try:
        future.result(timeout=5)
        assert loaded.is_set()
        assert warmed == [True]
    finally:
        runtime.warmup_pool.shutdown()


def test_runtime_logs_and_propagates_failure(caplog):
    runtime = AssistantRuntime.__new__(AssistantRuntime)
    runtime.gpu = threading.Lock()

    def fail():
        raise RuntimeError("offline model unavailable")

    runtime.retrieval = SimpleNamespace(warmup=fail)
    with pytest.raises(RuntimeError, match="offline model unavailable"):
        runtime._warmup_retrieval()
    assert "Retrieval resource warmup failed" in caplog.text
    assert not runtime.gpu.locked()


def test_retrieval_wait_is_measured_separately_and_keyword_search_bypasses_it(monkeypatch):
    from grammosaic.assistant.retrieval_metrics import stage
    from grammosaic.assistant.tasks import execution

    tools = execution.DurableTools.__new__(execution.DurableTools)
    gpu = threading.Lock()
    starts = []
    tools.emit = lambda kind, data: starts.append((kind, data)) or True
    tools.runtime = SimpleNamespace(gpu=gpu)
    tools.check = lambda ctx: None
    clock = iter([0.0, 0.1, 0.9, 1.1, 1.2, 1.3])
    monkeypatch.setattr(execution, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    timing = {}
    def hybrid(*_):
        assert not gpu.locked()
        with stage("query_embedding", device=True):
            assert gpu.locked()
        assert not gpu.locked()

    ctx = Invocation("owner", "research", {})
    tools.execute_handler(ctx, "variables.semantic", {}, hybrid, None, timing=timing)
    semantic_id = timing.pop("invocation_id")
    assert semantic_id and starts[-1][1]["invocation_id"] == semantic_id
    assert timing.pop("query_embedding_ms") >= 0
    assert timing == {"retrieval_wait_ms": 800, "retrieval_ms": 300}
    assert not gpu.locked()
    tools.runtime.gpu = None  # A keyword search cannot acquire the device.
    timing = {}
    tools.execute_handler(ctx, "literature.keyword", {}, lambda *a: None, None, timing=timing)
    keyword_id = timing.pop("invocation_id")
    assert keyword_id and keyword_id != semantic_id and starts[-1][1]["invocation_id"] == keyword_id
    assert timing == {"retrieval_ms": 100}


@pytest.mark.parametrize(
    ("tool", "subject"), [("variables.semantic", "变量"), ("literature.hybrid", "文献")]
)
def test_gpu_wait_reports_only_changed_stages_and_checks_stop(tool, subject):
    from grammosaic.assistant.tasks.execution import DurableTools
    from grammosaic.assistant.tools.dispatcher import ToolFailure

    tools = DurableTools.__new__(DurableTools)
    tools.row = {}
    tools.preparation_delivery_target = tools.delivery_binding = tools.comparison_delivery = None
    events = []
    tools.emit = lambda kind, data: events.append((kind, data))
    attempts = 0

    def acquire(timeout):
        nonlocal attempts
        attempts += 1
        return False

    def check(ctx):
        if attempts == 4:
            raise ToolFailure("cancelled", "stopped")

    tools.check = check
    tools.runtime = SimpleNamespace(
        gpu=SimpleNamespace(acquire=acquire),
        retrieval=SimpleNamespace(
            status=lambda: {
                "state": "loading",
                "stage": "加载权重" if attempts < 2 else "传入 GPU",
                "error": None,
            }
        ),
    )
    def query(*_):
        from grammosaic.assistant.retrieval_metrics import stage

        with stage("query_embedding", device=True):
            pytest.fail("Cancelled while waiting for the device")

    timing = {}
    with pytest.raises(ToolFailure, match="stopped"):
        tools.execute_handler(
            Invocation("owner", "research", {}), tool, {}, handler=query, parsed=None, timing=timing
        )
    waits = [data["text"] for kind, data in events if kind == "progress"]
    assert timing["invocation_id"]
    assert events[0] == (
        "tool_started", {"tool": tool, "arguments": {}, "invocation_id": timing["invocation_id"]}
    )
    assert waits == [f"正在准备查找{subject}"]
    assert attempts == 4


def test_encoder_reports_actual_loading_stages(tmp_path, monkeypatch):
    import sys

    from research_literature.search import qwen as qwen_retrieval

    stages = []
    calls = []
    model = SimpleNamespace(
        to=lambda device: calls.append(device) or SimpleNamespace(eval=lambda: "model")
    )

    def pretrained(snapshot, **kwargs):
        assert kwargs["local_files_only"] is True
        calls.append(stages[-1])
        return model

    factory = SimpleNamespace(from_pretrained=pretrained)
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: True, device_count=lambda: 1),
            set_num_threads=lambda count: None,
            bfloat16="bfloat16",
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(AutoModel=factory, AutoModelForCausalLM=factory, AutoTokenizer=factory),
    )
    from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE

    profile = {
        **VARIABLE_PROFILE, "embedding": {**VARIABLE_PROFILE["embedding"], "revision": "isolated"}
    }
    def snapshot(cache, spec):
        assert spec["revision"] == "isolated"
        return tmp_path

    monkeypatch.setattr(qwen_retrieval, "snapshot_path", snapshot)
    monkeypatch.setattr(qwen_retrieval, "_verify_transfer", lambda torch: calls.append("verify"))
    encoder = qwen_retrieval.QwenEncoder(tmp_path, on_stage=stages.append, profile=profile)
    assert stages == [
        "导入模型依赖",
        "检查 GPU 配置",
        "读取分词器",
        "加载本地模型权重",
        "将模型传入 GPU",
        "模型已就绪",
    ]
    assert calls == ["verify", "读取分词器", "加载本地模型权重", "cuda"]
    assert encoder.model == "model"


def test_variable_instruction_does_not_change_literature_profile():
    from research_literature.search.profile import PROFILE
    from research_literature.search.qwen import QwenEncoder

    from grammosaic.assistant.variables.retrieval_profile import (
        VARIABLE_INSTRUCTION,
        VARIABLE_PROFILE,
    )

    encoder = QwenEncoder.__new__(QwenEncoder)
    encoder.profile = PROFILE
    encoder.instruction = VARIABLE_INSTRUCTION
    encoder.documents = lambda texts: texts
    query = encoder.encode("possession")
    assert VARIABLE_INSTRUCTION in query
    assert PROFILE["instruction"] not in query
    assert VARIABLE_PROFILE["embedding"] == PROFILE["embedding"]
    assert VARIABLE_PROFILE["instruction"] != PROFILE["instruction"]


def test_optional_device_failure_keeps_keyword_lookup_ready(tmp_path, monkeypatch):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    from research_literature.errors import SemanticRetrievalUnavailable
    service = retrieval(tmp_path)
    monkeypatch.setattr(
        service, "_foundation_lexical", lambda: setattr(service, "_keyword_state", "ready")
    )
    monkeypatch.setattr(service, "check", lambda: None)
    def no_device(*args):
        raise SemanticRetrievalUnavailable("No configured retrieval device.")
    monkeypatch.setattr(service, "encoder", no_device)
    service.warmup()
    status = service.status()
    assert (status["state"], status["keyword_state"], status["semantic_state"]) == (
        "ready", "ready", "unavailable"
    )


def test_planned_keyword_only_search_does_not_warm_an_encoder(tmp_path, monkeypatch):
    service = retrieval(tmp_path)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    monkeypatch.setattr(
        service, "_foundation_lexical", lambda: setattr(service, "_keyword_state", "ready")
    )
    monkeypatch.setattr(service, "encoder", lambda *args: pytest.fail("Disabled encoder"))
    monkeypatch.setattr(service, "check", lambda: pytest.fail("Disabled semantic index"))
    service.warmup()
    assert service.status()["state"] == "ready"
    assert service.status()["semantic_state"] == "unavailable"
