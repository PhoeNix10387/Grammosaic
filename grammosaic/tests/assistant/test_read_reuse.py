"""Saved source reads remain checked and scoped across repeated use."""

import copy
import hashlib
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.accounts.service import AuthService
from grammosaic.assistant.tasks.retrieval import Retrieval
from grammosaic.assistant.tasks.runtime import AssistantRuntime, DurableTools
from grammosaic.assistant.tasks.store import StartTask, TaskCommand
from grammosaic.assistant.tools.contracts import ToolResult
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.config import ResourceConfig
from grammosaic.data.variables.catalog import FoundationCatalog
from grammosaic.platform.database import Base, Database
from grammosaic.research.choices import SaveRequirement
from grammosaic.research.workspace import ResearchService
from grammosaic.storage.workspace import TABLES
from tests.fixtures.assistant.tools import begin, call, source_read_assets


@pytest.fixture(scope="module")
def source_store(tmp_path_factory):
    # A real private SQLite store, shared only for schema/account setup. Each test creates a
    # distinct research and Invocation, so neither task state nor read caches cross tests.
    config = ResourceConfig(runtime_root=tmp_path_factory.mktemp("source-reuse"))
    db = Database(config.database_url)
    initialize_accounts(db)
    Base.metadata.create_all(db.engine, tables=TABLES)
    auth = AuthService(db, session_lifetime_hours=1)
    for name in ("alice", "bob"):
        auth.register(name, "isolated-password")
    service = ResearchService(db, FoundationCatalog(config.research_data_root))
    service.assets = SimpleNamespace(ready=source_read_assets)
    yield service, config
    db.dispose()


@pytest.fixture
def tools(source_store):
    service, config = source_store
    tool = ResearchTools(service, config)
    yield tool
    tool.close()


@pytest.fixture
def durable(tools):
    ctx = begin(tools, "blank")
    runtime = AssistantRuntime(tools.service, tools.config)
    row = runtime.store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=1,
            question="Read saved source evidence",
        ),
    )
    events = []

    def emit(kind, data):
        events.append((kind, data))
        return runtime.store.write(row["id"], row["generation"], kind, data)

    runtime.store.write(row["id"], row["generation"], "progress", {}, status="running")
    worker = DurableTools(runtime, row, row["generation"], emit)
    yield worker, ctx, events
    worker.close()
    runtime.close()


@pytest.mark.parametrize("name", ["variables.source", "variables.read"])
def test_public_database_label_preserves_the_exact_source_code(tools, name):
    ctx = begin(tools, "blank")
    parsed = tools.tools[name].input.model_validate
    canonical = parsed({"ids": ["WALS:85A", "Grambank:GB059", "DPLACE:EA015"]})
    assert canonical.ids == ["wals:85A", "grambank:GB059", "dplace:EA015"]
    assert parsed({"ids": ["Custom:Ab", "WALS:85a", "85A"]}).ids == ["Custom:Ab", "wals:85a", "85A"]
    arguments = parsed({"ids": ["WALS:85A", "WALS:87A"]}).model_dump(mode="json")
    result = tools.call(ctx, name, arguments)
    assert result.status == "ok", result.error
    assert result.input["ids"] == ["wals:85A", "wals:87A"]
    assert tools.call(ctx, name, {"ids": ["WALS:85a"]}).error.code == "invalid_reference"
    if name == "variables.read":
        repeated = tools.call(ctx, name, {"ids": ["wals:85A", "wals:87A"]})
        assert repeated.result_ref == result.result_ref


def saved(tools, ctx, name, arguments, data, *, status="ok"):
    result = ToolResult(
        tool=name,
        input=arguments,
        status=status,
        research_id=ctx.research_id,
        resource_versions=tools.resource_versions(),
        result_ref="result:" + str(uuid4()),
        data=data,
    )
    ctx.results[result.result_ref] = result.model_dump()
    ctx.progress = len(ctx.results)
    return result


def fail_handler(*_):
    pytest.fail("A saved read must not execute its source handler")


def test_turn_imports_parent_read_once_and_keeps_it_on_continue(tools, monkeypatch):
    ctx = begin(tools, "blank")
    evidence = call(tools, ctx, "variables.read", ids=["grambank:GB059"]).model_dump()
    runtime = AssistantRuntime(tools.service, tools.config)

    def start(parent_id=None):
        return runtime.store.command(
            ctx.owner,
            ctx.research_id,
            "start",
            StartTask(
                operation_id=str(uuid4()),
                expected_version=1,
                question="Read the saved definition",
                parent_id=parent_id,
            ),
        )

    try:
        for _ in range(2):
            prior = start()
            runtime.store.write(prior["id"], prior["generation"], "progress", {}, status="running")
            runtime.store.write(
                prior["id"], prior["generation"], "tool_completed", {}, artifact=evidence
            )
            runtime.store.write(
                prior["id"], prior["generation"], "result", {"text": "Read"}, status="succeeded"
            )
        current = start(parent_id=prior["id"])
        artifact_reads = []
        restored = []
        original_artifacts = runtime.store.artifacts

        def inherited(attempt):
            return [
                item["data"]
                for item in runtime.store.events(ctx.owner, ctx.research_id, attempt["id"])
                if item["kind"] == "evidence_inherited"
                and item["generation"] == attempt["generation"]
            ]

        def read_artifacts(owner, research_id, task_id, *, reusable_tools=None):
            if reusable_tools is not None:
                artifact_reads.append((owner, research_id, task_id))
            return original_artifacts(owner, research_id, task_id, reusable_tools=reusable_tools)

        async def assist(_tools, invocation, _row, _emit):
            restored.append(invocation.results[evidence["result_ref"]])
            raise RuntimeError("Stop after inspecting restored evidence; no model dispatch")

        monkeypatch.setattr(runtime.store, "artifacts", read_artifacts)
        monkeypatch.setattr(runtime, "_assist", assist)
        runtime._execute(ctx.owner, ctx.research_id, current)
        expected = [{"from_task": prior["id"], "result_refs": [evidence["result_ref"]]}]
        assert inherited(current) == expected
        reads = [(ctx.owner, ctx.research_id, task["id"]) for task in (current, prior)]
        assert artifact_reads == reads
        assert restored == [evidence]
        failed = runtime.store.get(ctx.owner, ctx.research_id, current["id"])
        assert failed["status"] == "failed"
        continued = runtime.store.command(
            ctx.owner,
            ctx.research_id,
            "continue",
            TaskCommand(operation_id=str(uuid4()), expected_version=failed["version"]),
            current["id"],
        )
        runtime._execute(ctx.owner, ctx.research_id, continued)
        assert inherited(continued) == expected
        assert evidence["result_ref"] not in runtime.store.artifacts(
            ctx.owner, ctx.research_id, current["id"]
        )
        assert artifact_reads == reads * 2
        assert restored == [evidence, evidence]
    finally:
        runtime.close()


def test_unrelated_release_does_not_block_context_or_card_read(durable):
    worker, ctx, _ = durable
    worker._literature_pointer = b'{"sha256": "another-literature-edition"}'
    worker._variable_pointer = b'{"manifest_sha256": "another-search-index"}'
    assert worker.call(ctx, "research.context", {}).status == "ok"
    assert worker.call(ctx, "variables.read", {"ids": ["grambank:GB059"]}).status == "ok"
    assert (
        worker.call(ctx, "literature.keyword", {"query": "possession"}).error.code
        == "stale_version"
    )


def test_saved_card_reuse_ignores_unrelated_literature_and_index(tools):
    ctx = begin(tools, "blank")
    original = call(tools, ctx, "variables.read", ids=["grambank:GB059"])
    tools.tools["variables.read"] = replace(tools.tools["variables.read"], handler=fail_handler)
    tools._literature_pointer = b'{"sha256": "another-literature-edition"}'
    tools._variable_pointer = b'{"manifest_sha256": "another-search-index"}'
    assert tools.source_read(ctx, "variables.read", original.input) == original


def test_missing_literature_is_not_a_negative_search_result(tools, tmp_path):
    tools.config = tools.config.model_copy(update={"literature_root": tmp_path / "missing"})
    tools._literature_pointer = None
    ctx = begin(tools, "blank")
    result = tools.call(ctx, "literature.keyword", {"query": "possession"})
    assert result.error.code == "service_unavailable"
    tools._literature_pointer = b'{"sha256":"selected"}'
    changed = tools.call(ctx, "literature.keyword", {"query": "possession"})
    assert changed.error.code == "stale_version"
    assert not tools.config.literature_root.exists()


def test_real_foundation_keyword_reuses_current_hashed_cache(tools, tmp_path, monkeypatch):
    from grammosaic.assistant.variables.search import foundation_lexical_path

    ctx = begin(tools, "blank")
    config = tools.config.model_copy(
        update={
            "runtime_root": tmp_path / "isolated",
            "variable_search_root": None,
            "environment": "test",
            "cli_scope": "test",
        }
    )
    catalog = FoundationCatalog(config.research_data_root)
    retrieval = Retrieval(config, catalog=catalog)
    tools.retrieval = retrieval
    monkeypatch.setattr(retrieval, "encoder", fail_handler)
    original = tools.source_read(ctx, "variables.keyword", {"query": "pronouns"})
    assert original.status == "ok" and original.data["items"]
    cache = foundation_lexical_path(retrieval.root, catalog)
    assert cache.is_file() and not (retrieval.root / "lexical.sqlite").exists()
    tools.tools["variables.keyword"] = replace(
        tools.tools["variables.keyword"], handler=fail_handler
    )
    assert tools.source_read(ctx, "variables.keyword", original.input) == original
    cache.rename(cache.with_suffix(".removed"))
    assert tools.source_read(ctx, "variables.keyword", original.input) == original
    assert cache.is_file()
    cache.write_bytes(b"corrupt cache")
    assert tools.source_read(ctx, "variables.keyword", original.input).status == "error"


@pytest.mark.parametrize("name", ["variables.keyword", "variables.semantic"])
@pytest.mark.parametrize("policy", [None, "old-ranking-policy"])
def test_saved_search_requires_current_retrieval_policy(tools, name, policy):
    ctx = begin(tools, "blank")
    card = tools.variable_hit(tools.evidence.card("grambank:GB059"))
    original = saved(tools, ctx, name, {"query": "x"}, {"items": [card]})
    assert tools.saved_read(ctx, name, original.input) == original
    versions = ctx.results[original.result_ref]["resource_versions"]
    if policy is None:
        versions.pop("variable_retrieval_policy")
    else:
        versions["variable_retrieval_policy"] = policy
    assert tools.saved_read(ctx, name, original.input) is None
    definition = call(tools, ctx, "variables.read", ids=["grambank:GB059"])
    ctx.results[definition.result_ref]["resource_versions"].pop("variable_retrieval_policy")
    assert tools.saved_read(ctx, "variables.read", definition.input) is not None


def test_saved_semantic_read_precedes_gpu_on_every_reuse(durable, monkeypatch):
    worker, ctx, events = durable
    name = "variables.semantic"
    card = worker.evidence.card("grambank:GB059")
    original = saved(
        worker, ctx, name, {"query": "possession"}, {"items": [worker.variable_hit(card)]}
    )
    frozen_input = copy.deepcopy(ctx.research)
    worker.tools[name] = replace(worker.tools[name], handler=fail_handler)
    # This test uses a synthetic saved semantic result, so validate its source
    # through a checked stub rather than require an installed GPU release.
    source_checks = []
    monkeypatch.setattr(worker.retrieval, "check", lambda: source_checks.append(True))
    monkeypatch.setattr(worker.retrieval, "encoder", fail_handler)
    monkeypatch.setattr(worker.retrieval, "semantic", fail_handler)

    class ForbiddenGPU:
        acquire = staticmethod(fail_handler)

    worker.runtime.gpu = ForbiddenGPU()
    first = worker.call(ctx, name, {"query": "possession", "limit": 10, "rerank": True})
    assert first == original
    assert source_checks == [True]
    assert [kind for kind, _ in events] == ["evidence_reused"]
    assert ctx.progress == 1 and ctx.research == frozen_input
    assert worker.call(ctx, name, {"query": "possession"}) == original
    assert source_checks == [True, True]
    assert [kind for kind, _ in events] == ["evidence_reused", "evidence_reused"]
    assert events[0][1]["arguments"] != events[1][1]["arguments"]
    assert (
        events[0][1]["object_ref"]
        == events[1][1]["object_ref"]
        == original.result_ref + "#/data/items"
    )
    # Adding another observation preserves the saved read.
    call(worker, ctx, "variables.read", ids=["wals:58A"])
    progress = ctx.progress
    assert worker.call(ctx, name, {"query": "possession"}).result_ref == original.result_ref
    assert ctx.progress == progress


def test_internal_discovery_shares_reads_without_model_action_loop(tools):
    ctx = begin(tools, "blank")
    original = call(tools, ctx, "variables.read", ids=["grambank:GB059"])
    tools.tools["variables.read"] = replace(tools.tools["variables.read"], handler=fail_handler)
    progress = ctx.progress
    assert tools.source_read(ctx, "variables.read", original.input) == original
    assert tools.source_read(ctx, "variables.read", original.input) == original
    assert ctx.progress == progress
    assert tools.call(ctx, "variables.read", original.input) == original


def test_discovery_fetch_and_reuse_leave_first_direct_read_available(durable):
    worker, ctx, _ = durable
    name = "variables.read"
    arguments = {"ids": ["grambank:GB059"]}
    discovered = worker.source_read(ctx, name, arguments)
    assert discovered.status == "ok"
    worker.tools[name] = replace(worker.tools[name], handler=fail_handler)
    assert worker.source_read(ctx, name, arguments) == discovered
    assert worker.call(ctx, name, arguments) == discovered
    assert worker.source_read(ctx, name, arguments) == discovered
    assert worker.call(ctx, name, arguments) == discovered


def test_corrected_expert_guidance_allows_source_reread(durable):
    worker, ctx, _ = durable
    name = "variables.read"
    arguments = {"ids": ["grambank:GB059"]}
    worker.service.save_requirement(
        ctx.owner,
        ctx.research_id,
        SaveRequirement(operation_id=str(uuid4()), text="Check whether the feature is binary."),
    )
    first = worker.call(ctx, name, arguments)
    assert first.status == "ok"
    assert worker.call(ctx, name, arguments) == first
    requirement = worker.service.get(ctx.owner, ctx.research_id)["requirements"][0]
    worker.service.save_requirement(
        ctx.owner,
        ctx.research_id,
        SaveRequirement(
            operation_id=str(uuid4()),
            requirement_id=requirement["id"],
            expected_version=requirement["version"],
            text="Recheck the actual coding: the source distinguishes three cases.",
        ),
    )
    worker.tools[name] = replace(worker.tools[name], handler=fail_handler)
    assert worker.call(ctx, name, arguments) == first
    assert worker.call(ctx, name, arguments) == first


def test_saved_source_still_requires_permission_in_current_turn(durable):
    from grammosaic.assistant.workflows.runner import CallStep, ResearchAgent, TaskRequirements

    host, ctx, _ = durable
    name = "variables.read"
    args = {"ids": ["grambank:GB059"]}
    assert host.call(ctx, name, args).status == "ok"
    agent = ResearchAgent(host, ctx, TaskRequirements(allowed_tools=["evidence.result"]))
    with pytest.raises(ValueError, match="outside host task scope"):
        agent.call_arguments(CallStep(kind="tool", name=name, arguments=args))


def test_background_read_of_evidence_never_authorizes_mutations(durable):
    host, ctx, _ = durable
    evidence = call(host, ctx, "variables.read", ids=["grambank:GB059"])
    host.row["background_delivery"] = True
    selected = {"result_ref": evidence.result_ref + "#/data"}
    assert call(host, ctx, "evidence.result", **selected).data["value"] == evidence.data
    for name in ("code.execute", "chart.save", "workspace.bag.add", "research.record.save"):
        with pytest.raises(ToolFailure) as error:
            host.call(ctx, name, {})
        assert error.value.code == "invalid_authorization"


def test_cache_inputs_preserve_defaults_and_distinctions(tools):
    ctx = begin(tools, "blank")
    cases = [
        (
            "variables.keyword",
            {"query": "x"},
            {"query": "x", "limit": 10},
            {"query": "x", "limit": 11},
        ),
        (
            "variables.semantic",
            {"query": "x"},
            {"query": "x", "limit": 10, "rerank": True},
            {"query": "x", "rerank": False},
        ),
        (
            "literature.read",
            {"document_id": "d", "identity": "c"},
            {"document_id": "d", "identity": "c", "kind": "chunks", "adjacent": True},
            {"document_id": "d", "identity": "c", "adjacent": False},
        ),
        (
            "literature.contents",
            {"document_id": "d"},
            {"document_id": "d", "offset": 0, "limit": 40},
            {"document_id": "d", "offset": 40},
        ),
        (
            "literature.quote",
            {"document_id": "d", "unit_id": "u", "start": 0, "end": 1, "text_sha256": "a" * 64},
            {"document_id": "d", "unit_id": "u", "start": 0, "end": 1, "text_sha256": "a" * 64},
            {"document_id": "d", "unit_id": "u", "start": 0, "end": 1, "text_sha256": "b" * 64},
        ),
    ]
    for name, initial, equal, different in cases:
        data = (
            {"items": [tools.variable_hit(tools.evidence.card("grambank:GB059"))]}
            if name.endswith(("keyword", "semantic"))
            else {"value": {}}
        )
        original = saved(tools, ctx, name, initial, data)
        assert tools.saved_read(ctx, name, equal) == original
        assert tools.saved_read(ctx, name, different) is None
    # Optional semantic inputs are part of source identity, not extra searches.
    for key, value in (("keywords", "source terminology"), ("rerank_query", "original concept")):
        assert tools.saved_read(ctx, "variables.semantic", {"query": "x", key: value}) is None
    assert (
        tools.saved_read(
            ctx, "variables.semantic", {"query": "x", "keywords": None, "rerank_query": None}
        )
        is not None
    )
    assert tools.saved_read(ctx, "variables.keyword", {"query": " x"}) is None
    assert tools.saved_read(ctx, "variables.keyword", {"query": "X"}) is None
    assert (
        tools.call(ctx, "variables.keyword", {"query": "x", "limit": "10"}).error.code
        == "invalid_input"
    )


@pytest.mark.parametrize("mutation", ["missing", "public_export", "no_matches", "error"])
def test_incompatible_saved_artifacts_are_read_again(tools, mutation):
    ctx = begin(tools, "blank")
    arguments = {"ids": ["grambank:GB059"]}
    original = call(tools, ctx, "variables.read", **arguments)
    prior = ctx.results[original.result_ref]
    if mutation == "missing":
        prior.pop("resource_versions")
    elif mutation in {"no_matches", "error"}:
        prior["status"] = mutation
    else:
        prior["resource_versions"][mutation] = "different"
    snapshot = copy.deepcopy(prior)
    handler = tools.tools["variables.read"].handler
    count = []

    def counted(*args):
        count.append(1)
        return handler(*args)

    tools.tools["variables.read"] = replace(tools.tools["variables.read"], handler=counted)
    result = call(tools, ctx, "variables.read", **arguments)
    assert len(count) == 1 and result.resource_versions == tools.resource_versions()
    assert prior == snapshot  # The saved historical artifact itself was not rewritten.


def test_unchanged_pointer_does_not_hide_changed_lexical_asset(tools, tmp_path):
    ctx = begin(tools, "blank")
    card = tools.evidence.card("grambank:GB059")
    saved(tools, ctx, "variables.semantic", {"query": "x"}, {"items": [tools.variable_hit(card)]})
    tools.tools["variables.semantic"] = replace(
        tools.tools["variables.semantic"], handler=fail_handler
    )
    retrieval = Retrieval.__new__(Retrieval)
    retrieval.root = tmp_path / "lexical"
    retrieval.root.mkdir()
    retrieval.pointer = b"fixed pointer"
    (retrieval.root / "current.json").write_bytes(retrieval.pointer)
    retrieval.lexical_path = retrieval.root / "lexical.sqlite"
    retrieval.lexical_path.write_bytes(b"saved index")
    retrieval.manifest = {"lexical_sha256": hashlib.sha256(b"saved index").hexdigest()}
    tools.retrieval = retrieval
    retrieval.lexical_path.write_bytes(b"changed index")
    result = tools.call(ctx, "variables.semantic", {"query": "x"})
    assert result.error.code == "internal_error"


@pytest.mark.parametrize("change", ["catalogue", "shard", "late_stop"])
def test_saved_literature_preserves_source_checks(tools, change, monkeypatch):
    ctx = begin(tools, "blank")
    arguments = {"document_id": "d", "identity": "chunk:c"}
    saved(
        tools,
        ctx,
        "literature.read",
        arguments,
        {"value": {"source": {"document_id": "d"}, "content": {"id": "chunk:c"}}},
    )
    tools.tools["literature.read"] = replace(tools.tools["literature.read"], handler=fail_handler)

    class CheckedLibrary:
        def check(self):
            if change == "catalogue":
                raise ValueError("Selected catalogue changed during reading")

        @contextmanager
        def reader(self, identity):
            assert identity == "d"
            if change == "shard":
                raise ValueError("Selected chunk shard changed")
            ctx.cancel()
            yield None

        def close(self):
            pass

    monkeypatch.setattr(
        "grammosaic.assistant.tools.dispatcher.LiteratureKnowledgeBase",
        lambda root: CheckedLibrary(),
    )
    result = tools.call(ctx, "literature.read", arguments)
    expected = {
        "catalogue": "stale_version",
        "shard": "internal_error",
        "late_stop": "cancelled",
    }
    assert result.error.code == expected[change]


def test_cache_cannot_bypass_task_stop_or_old_generation(durable):
    worker, ctx, events = durable
    original = call(worker, ctx, "variables.read", ids=["grambank:GB059"])
    worker.tools["variables.read"] = replace(worker.tools["variables.read"], handler=fail_handler)
    worker.generation -= 1
    with pytest.raises(ToolFailure, match="Task stopped"):
        worker.call(ctx, "variables.read", original.input)
    assert not any(kind == "evidence_reused" for kind, _ in events)


def test_source_cache_does_not_extend_to_current_research_reads(tools):
    ctx = begin(tools, "blank")
    for name in (
        "research.context",
        "research.memory",
        "exploration.sample",
        "samples.resolve",
        "code.list",
    ):
        assert tools.saved_read(ctx, name, {}) is None


def test_discovery_cannot_reuse_a_source_failure_or_wrong_variable_identity(tools):
    from grammosaic.assistant.variables.batch import checked_read

    ctx = begin(tools, "blank")
    original = call(tools, ctx, "variables.read", ids=["grambank:GB059"])
    artifact = ctx.results[original.result_ref]
    artifact["input"] = {"ids": ["wals:58A"]}
    tools.tools["variables.read"] = replace(tools.tools["variables.read"], handler=fail_handler)
    with pytest.raises(ToolFailure) as failure:
        checked_read(tools, ctx, "variables.read", {"ids": ["wals:58A"]})
    assert failure.value.code == "internal_error"
    assert not any(
        trace["result"]["status"] == "ok" and trace["arguments"] == artifact["input"]
        for trace in ctx.trace
    )


def test_real_literature_directory_body_and_quote_reuse_checked_sources(tools):
    ctx = begin(tools, "blank")
    library = tools.library()
    if library.release.get("empty"):
        assert not library.documents
        pytest.skip("A nonempty library is required to exercise quotation reuse")
    document = next(iter(library.documents))
    directory = call(tools, ctx, "literature.contents", document_id=document, view="units", limit=1)
    unit = directory.data["value"]["units"][0]
    body = call(
        tools, ctx, "literature.read", document_id=document, identity=unit["id"], kind="units"
    )
    quote = call(
        tools,
        ctx,
        "literature.quote",
        document_id=document,
        unit_id=unit["id"],
        start=0,
        end=1,
        text_sha256=unit["text_sha256"],
    )
    progress = ctx.progress
    for original in (directory, body, quote):
        tools.tools[original.tool] = replace(tools.tools[original.tool], handler=fail_handler)
        replay = tools.source_read(ctx, original.tool, original.input)
        assert replay == original
    assert ctx.progress == progress and quote.data["value"]["precision"] == "block"


def test_one_reader_compares_cards_and_normalizes_repeated_ids(tools):
    ctx = begin(tools, "blank")
    assert "variables.compare" not in tools.tools
    original = call(
        tools, ctx, "variables.read", ids=["grambank:GB059", "dplace:EA066", "grambank:GB059"]
    )
    tools.tools["variables.read"] = replace(tools.tools["variables.read"], handler=fail_handler)
    assert tools.source_read(ctx, "variables.read", original.input) == original
    assert len(original.data["items"]) == 2


def test_attempts_have_separate_outcomes_and_one_saved_reading(durable):
    from sqlalchemy import select

    from grammosaic.storage.workspace import ArtifactRow, EventRow

    worker, ctx, _ = durable
    root = "result:table"
    ctx.results[root] = {"tool": "code.artifact", "status": "ok", "result_ref": root,
                         "data": {"value": {"rows": [{"count": 2}]}}}
    target = root + "#/data/value/rows/0/count"

    def read(ref):
        return worker.call(ctx, "evidence.result", {"result_ref": ref})

    first = read(target)
    wrong = read(first.result_ref + "#/data/absent")
    second = read(first.result_ref + "#/data")
    third = read(second.object_ref)
    assert first.result_ref == second.result_ref == third.result_ref
    assert wrong.status == "error" and wrong.object_ref is None
    with worker.runtime.store.database.session() as session:
        task = worker.row["id"]
        events = session.scalars(
            select(EventRow).where(EventRow.task_id == task).order_by(EventRow.id)
        ).all()
        completions = [e.payload["data"] for e in events if e.payload["kind"] == "tool_completed"]
        assert [e.get("object_ref") for e in completions] == [target, None, target, target]
        assert [e["status"] for e in completions] == ["ok", "error", "ok", "ok"]
        assert all(e["duration_ms"] >= 0 for e in completions)
        starts = [
            e.payload["data"]["arguments"]["result_ref"]
            for e in events
            if e.payload["kind"] == "tool_started"
        ]
        assert starts == [
            target,
            first.result_ref + "#/data/absent",
            first.result_ref + "#/data",
            target,
        ]
        artifacts = session.scalars(
            select(ArtifactRow.ref).where(ArtifactRow.task_id == task)
        ).all()
        assert artifacts == [first.result_ref]
