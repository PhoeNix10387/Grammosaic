"""Literature search scopes and quality policy reach the reader and survive tool reuse."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.schema import strict_schema
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.tools.contracts import (
    CatalogueQuery,
    LiteratureHybridQuery,
    LiteratureKeywordQuery,
    LiteratureQuery,
    Query,
)
from grammosaic.assistant.workflows.tool_feedback import compact
from tests.fixtures.assistant.tools import begin, call, tools  # noqa: F401


@pytest.fixture
def library_tools(tools, monkeypatch):  # noqa: F811
    calls = []

    def read(name, **arguments):
        calls.append((name, arguments))
        if name == "catalogue":
            return [{"work_id": "work", "classification": {"priority": "P1"}}]
        return [
            {
                "hit": {"ordinal": 1, "document_id": "doc"},
                "source": {
                    "work_id": "work",
                    "document_id": "doc",
                    "classification": {
                        "categories": ["linguistic-concepts"],
                        "priority": "P1",
                        "reason": "Core definition",
                    },
                },
                "context": {
                    "hit": {"id": "chunk", "text": "Source definition"},
                    "adjacent_blocks": [{"id": "nearby", "text": "An adjacent qualification."}],
                },
            }
        ]

    library = SimpleNamespace(
        release={},
        holdings=lambda: {
            "work_count": 1, "categories": {}, "priorities": {}, "availability_counts": {}
        },
        **{
            name: (lambda _name=name, **arguments: read(_name, **arguments))
            for name in ("catalogue", "lexical", "hybrid")
        }
    )
    monkeypatch.setattr(tools, "library", lambda: library)
    monkeypatch.setattr(tools, "check_source", lambda name, arguments=None: None)
    monkeypatch.setattr(tools, "check_saved_source", lambda *args: None)
    monkeypatch.setattr(
        tools,
        "retrieval_service",
        lambda: SimpleNamespace(
            literature_vector=lambda query: [1.0, 0.0]
        ),
    )
    return tools, calls


def test_installed_hit_retained_as_exact_activity_source(library_tools, monkeypatch):
    worker, _ = library_tools
    ctx = begin(worker)
    store = TaskStore(worker.service, worker.config)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=ctx.research["version"],
            question="Retain and read the selected installed source.",
        ),
    )
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    assert store.write(ctx.task_id, ctx.task_generation, "started", {}, status="running")
    versions = worker.resource_versions()
    monkeypatch.setattr(worker, "resource_versions", lambda: {**versions, "literature": "test-v1"})
    from research_literature.search import knowledge_base

    def metadata(root, work, release):
        assert (work, release) == ("work", "test-v1")
        return {
            "work_id": work,
            "release": release,
            "title": "Installed",
            "authors": [],
            "readable": True,
        }

    monkeypatch.setattr(knowledge_base, "material_metadata", metadata)
    search = call(worker, ctx, "literature.keyword", query="possession")
    assert store.write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {"tool": search.tool, "status": search.status, "result_ref": search.result_ref},
        artifact=search.model_dump(mode="json"),
    )
    source_ref = compact(search.model_dump())["data"]["items"][0]["source_ref"]
    original_item = search.data["items"][0]
    exact = call(worker, ctx, "evidence.result", result_ref=source_ref)
    assert exact.data["value"] == original_item
    passage = compact(exact.model_dump(), result_lookup=ctx.results.__getitem__)["data"]["value"]
    assert passage["source_ref"] == source_ref
    assert passage["text"] == original_item["context"]["hit"]["text"]
    assert call(worker, ctx, "evidence.result", result_ref=passage["context_ref"]).data["value"] == original_item["context"]
    reading = call(worker, ctx, "literature.read", source_ref=source_ref)
    assert reading.object_ref == exact.object_ref == source_ref
    from grammosaic.assistant.tasks.object_readings import object_readings

    ctx.references = [{"kind": "literature", "request": {"kind": "literature", "source_ref": source_ref},
                       "value": {"title": "Installed"}}]
    [selected] = object_readings(worker.service, ctx, {"kind": "common_sample", "sample_ref": "another"})
    assert selected["text"] == original_item["context"]["hit"]["text"]
    assert selected["location"]["id"] == original_item["context"]["hit"]["id"]
    assert selected["source"] == "attachment"
    assert selected["citation"]["release"] == "test-v1"
    assert selected["read"]["arguments"]["source_ref"] == source_ref
    assert "adjacent_blocks" not in selected
    ctx.references = []
    from grammosaic.assistant.tasks.writing_sources import source_entries
    from grammosaic.assistant.workflows.evidence_directory import evidence_reading

    directory = evidence_reading(reading.model_dump(), ctx.results)
    assert directory["original_ref"] == directory["read"]["arguments"]["result_ref"] == source_ref
    writing = source_entries(ctx.results)
    assert set(writing) == {source_ref, passage["context_ref"]}
    assert writing[source_ref]["read"]["arguments"]["result_ref"] == source_ref
    shown = compact(reading.model_dump())["data"]
    assert shown["source"]["release"] == "test-v1"
    assert shown["content"]["hit"] == original_item["context"]["hit"]
    assert shown["content"]["adjacent_blocks"] == original_item["context"]["adjacent_blocks"]
    retained = call(worker, ctx, "workspace.literature.add", source_ref=source_ref)
    receipt = retained.data["value"]["retained_source"]
    assert receipt["activity_source"] == {"kind": "literature", "id": "work"}
    reader = receipt["read"]
    original = call(worker, ctx, reader["tool"], **reader["arguments"])
    assert original.data["value"]["source"]["release"] == "test-v1"


@pytest.mark.parametrize("name", ["literature.keyword", "literature.hybrid"])
def test_search_scope_priority_feedback_and_distinct_reuse(library_tools, name):
    worker, calls = library_tools
    ctx = begin(worker)
    result = worker.call(ctx, name, {"query": "possession", "categories": ["linguistic-concepts"]})
    assert result.status == "ok", result.error
    assert calls[-1][1]["categories"] == ["linguistic-concepts"]
    assert calls[-1][1]["work_ids"] is None
    assert len(calls) == 1
    assert calls[0][1]["prefer_p1"] is True
    assert "priority" not in calls[0][1]
    schema = LiteratureKeywordQuery if name == "literature.keyword" else LiteratureHybridQuery
    assert result.input == schema(
        query="possession", categories=["linguistic-concepts"]
    ).model_dump()
    assert (
        compact(result.model_dump())["data"]["sources"][0]["priority"]
        == "P1"
    )
    assert worker.saved_read(ctx, name, result.input) == result
    assert worker.saved_read(ctx, name, result.input | {"prefer_p1": False}) is None
    assert worker.saved_read(ctx, name, result.input | {"categories": None}) is None
    assert worker.saved_read(ctx, name, result.input | {"work_ids": ["other"]}) is None

    supplementary = worker.call(ctx, name, {"query": "possession", "prefer_p1": False})
    assert supplementary.status == "ok", supplementary.error
    assert "priority" not in calls[-1][1]
    assert calls[-1][1]["prefer_p1"] is False
    assert calls[-1][1]["categories"] is None
    assert calls[-1][1]["work_ids"] is None

    ctx.results.clear()
    old = result.model_dump()
    old["input"] = {"query": "possession", "categories": ["linguistic-concepts"]}
    ctx.results[old["result_ref"]] = old
    assert worker.saved_read(ctx, name, result.input) is None


def test_catalogue_scope_and_bad_category_rejected_before_read(library_tools):
    worker, calls = library_tools
    ctx = begin(worker)
    result = worker.call(
        ctx,
        "literature.catalogue",
        {"priority": "P1", "categories": ["data-resources"], "work_ids": ["work"]},
    )
    assert result.status == "ok", result.error
    assert result.input["include_study"] is False
    assert calls == [("catalogue", {
        k: v for k, v in result.input.items() if k != "include_study"
    })]
    assert worker.saved_read(ctx, "literature.catalogue", result.input) == result
    for name in ("literature.catalogue", "literature.keyword", "literature.hybrid"):
        error = worker.call(ctx, name, {"query": "kinship", "categories": ["not-a-category"]})
        assert error.error.code == "invalid_input"
        assert "category" in error.error.message
    assert len(calls) == 1


def test_locating_a_title_rechecks_study_metadata_without_exposing_unrelated_uploads(library_tools):
    from io import BytesIO

    import pymupdf

    from grammosaic.research import files, upload_jobs

    host, _ = library_tools
    host.library().catalogue = lambda **arguments: []
    ctx = begin(host)
    other = begin(host)
    title = "Language Contact"
    request = {"query": title, "include_study": True}
    assert call(host, ctx, "literature.catalogue", **request).status == "no_matches"
    empty = host.call(ctx, "literature.catalogue", {"include_study": True})
    assert empty.error.code == "invalid_input"

    def save(target, filename, identifier):
        with pymupdf.open() as document:
            document.new_page().insert_text((50, 50), "A private passage in the original edition.")
            upload = files.save_upload(
                host.service, target.owner, target.research_id, BytesIO(document.tobytes()),
                filename, "literature", uuid4().hex,
            )
        directory = host.config.runtime_root / "uploads" / target.research_id / upload["id"]
        upload_jobs.save(directory, "metadata", {
            "status": "local", "fields": {"title": title, "doi": identifier},
        })
        return upload

    old = save(ctx, "edition-one.pdf", "10.1234/a")
    separate = save(other, "private-edition.pdf", "10.1234/a")
    first = call(host, ctx, "literature.catalogue", **request)
    assert first.status == "ok" and len(first.data["study_matches"]) == 1
    fresh = save(ctx, "edition-two.pdf", "10.1234/ab")
    second = call(host, ctx, "literature.catalogue", **request)
    assert second.result_ref != first.result_ref
    view = compact(second.model_dump())["data"]
    assert view["study_match_count"] == 2 and view["work_count"] == 0
    assert {m["sha256"] for m in view["study_matches"]} == {old["sha256"], fresh["sha256"]}
    assert "private passage" not in str(second.data)
    assert separate["id"] not in str(view) and "private-edition" not in str(view)
    matched = call(host, ctx, "literature.catalogue", query="doi:10.1234/A", include_study=True)
    one, = matched.data["study_matches"]
    assert one["matched_by"] == ["doi"]
    read = one["read"]
    status = call(host, ctx, read["tool"], **read["arguments"])
    assert status.data["value"]["file"]["id"] == old["id"]
    assert "study_matches" not in call(host, ctx, "literature.catalogue", query=title).data
    other_result = call(host, other, "literature.catalogue", **request)
    only, = other_result.data["study_matches"]
    assert only["read"]["arguments"]["file_id"] == separate["id"]
    assert host.call(ctx, only["read"]["tool"], only["read"]["arguments"]).status == "error"


def test_study_lookup_keeps_native_lead_and_saved_edition_distinct(library_tools, monkeypatch):
    from research_literature.errors import LiteratureUnavailableError

    from grammosaic.assistant.tasks.web_sources import web_artifacts
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.tools.handlers import public_text

    local, _ = library_tools
    host = ResearchTools(local.service, local.config.model_copy(update={"web_provider": "codex"}))
    title = "Case agreement"
    url = "https://example.org/edition"
    transfers = []

    def unavailable():
        raise LiteratureUnavailableError("No library")

    def fetch(address, **_):
        transfers.append(address)
        return address, "text/html", b"<title>Case agreement</title><p>Evidence in the paper.</p>"

    monkeypatch.setattr(host, "library", unavailable)
    monkeypatch.setattr(public_text, "download", fetch)
    try:
        ctx = begin(host)
        other = begin(host)
        native, = web_artifacts(
            {"web_calls": [{"action": "search", "id": "s", "sources": [
                {"url": url, "title": title, "snippet": "Unverified search excerpt."},
            ]}]},
            research_id=ctx.research_id,
        )
        ctx.results[native["result_ref"]] = native
        args = {"query": title, "include_study": True}
        found = call(host, ctx, "literature.catalogue", **args)
        data = compact(found.model_dump())["data"]
        assert data["library_status"] == "unavailable" and "work_count" not in data
        lead, = data["study_matches"]
        assert lead["saved_scope"] == "search_snippet" and "Unverified" not in str(data)
        assert not transfers
        fetch_page = lead["read"]
        assert fetch_page["tool"] == "web.fetch"
        saved = call(host, ctx, fetch_page["tool"], **fetch_page["arguments"])
        assert transfers == [url]
        store = TaskStore(host.service, host.config)
        task = store.command(
            ctx.owner, ctx.research_id, "start",
            StartTask(operation_id=uuid4().hex, expected_version=ctx.research["version"],
                      question="Check the published examples."),
        )
        assert store.write(task["id"], task["generation"], "started", {}, status="running")
        assert store.write(
            task["id"], task["generation"], "tool_completed",
            {"tool": saved.tool, "status": saved.status, "result_ref": saved.result_ref},
            artifact=saved.model_dump(mode="json"),
        )
        ctx.task_id = task["id"]
        del ctx.results[saved.result_ref]
        both = call(host, ctx, "literature.catalogue", **args)
        assert "Evidence in the paper" not in str(both.data)
        rows = {m["origin"]: m for m in both.data["study_matches"]}
        assert set(rows) == {"literature.web", "web.fetch"}
        assert rows["web.fetch"]["saved_scope"] == "returned_page_text"
        read = rows["web.fetch"]["read"]
        assert read == {"tool": "evidence.result", "arguments": {"result_ref": saved.result_ref}}
        assert call(host, ctx, read["tool"], **read["arguments"]).status == "ok"
        assert not call(host, other, "literature.catalogue", **args).data["study_matches"]
        assert transfers == [url]
        monkeypatch.delitem(local.tools, "web.fetch", raising=False)
        offline = call(local, ctx, "literature.catalogue", **args)
        assert {row["read"]["tool"] for row in offline.data["study_matches"]} == {"evidence.result"}
    finally:
        host.close()


def test_scopes_available_in_native_contract_without_changing_variable_search():
    from jsonschema import Draft202012Validator

    for model in (CatalogueQuery, LiteratureQuery):
        values = {"query": "kinship", "categories": [], "work_ids": None}
        complete = model(**values).model_dump()
        Draft202012Validator(strict_schema(model.model_json_schema())).validate(complete)
        assert complete["categories"] == []
    assert set(Query.model_fields) == {"query", "limit"}


def test_uninstalled_search_has_actionable_feedback_and_catalogue_still_works(library_tools):
    from research_literature.errors import LiteratureUnavailableError

    worker, _ = library_tools
    library = worker.library()

    def unavailable(**kwargs):
        raise LiteratureUnavailableError("Search is not installed; catalogue remains available")

    library.lexical = unavailable
    ctx = begin(worker)
    result = worker.call(ctx, "literature.keyword", {"query": "kinship"})
    assert result.error.code == "service_unavailable"
    assert "catalogue remains available" in result.error.message
    summary = worker.call(ctx, "literature.catalogue", {})
    assert summary.status == "ok" and summary.data["items"] == []
    assert compact(summary.model_dump())["data"]["work_count"] == 1


def test_reader_uses_external_package_and_selected_library(tools, monkeypatch, tmp_path):  # noqa: F811
    from unittest.mock import Mock

    from research_literature.search.knowledge_base import LiteratureKnowledgeBase

    from grammosaic.assistant.tools import dispatcher

    assert dispatcher.LiteratureKnowledgeBase is LiteratureKnowledgeBase
    selected = tmp_path / "independent-library"
    tools.config = tools.config.model_copy(update={"literature_root": selected})
    reader = Mock()
    constructor = Mock(return_value=reader)
    monkeypatch.setattr(dispatcher, "LiteratureKnowledgeBase", constructor)
    assert tools.library() is reader
    assert tools.library() is reader
    constructor.assert_called_once_with(selected)
    assert reader.check.call_count == 2


@pytest.mark.parametrize("prefer_p1", [True, False])
def test_priority_is_a_single_ranking_preference_without_mutating_scope(prefer_p1):
    from grammosaic.assistant.literature import search_literature

    calls = []

    def search(**kwargs):
        calls.append(kwargs)
        identities = [1, 2, 3]
        return [{"hit": {"ordinal": identity}} for identity in identities]

    arguments = {
        "query": "possession",
        "limit": 3,
        "prefer_p1": prefer_p1,
        "categories": ["linguistic-concepts"],
        "work_ids": ["a", "b"],
    }
    hits = search_literature(search, arguments)
    assert [hit["hit"]["ordinal"] for hit in hits] == [1, 2, 3]
    assert arguments["prefer_p1"] is prefer_p1
    assert all(call["categories"] == arguments["categories"] for call in calls)
    assert all(call["work_ids"] == arguments["work_ids"] for call in calls)
    assert calls == [arguments]


def test_default_search_preference_never_filters_less_curated_works():
    from grammosaic.assistant.literature import search_literature

    calls = []

    def search(**kwargs):
        calls.append(kwargs)
        return [{"hit": {"ordinal": 2}}]

    assert search_literature(search, {"query": "kinship", "limit": 1})
    assert calls == [{"query": "kinship", "limit": 1, "prefer_p1": True}]


def test_keyword_literal_does_not_reuse_a_fuzzy_keyword_receipt(library_tools):
    worker, calls = library_tools
    ctx = begin(worker)
    normal = call(worker, ctx, "literature.keyword", query="-miş")
    exact = call(worker, ctx, "literature.keyword", query="-miş", literal=True)
    assert [args["literal"] for name, args in calls if name == "lexical"] == [False, True]
    assert normal.input["literal"] is False
    assert exact.input["literal"] is True
    assert exact.input["query"] == "-miş"


def test_empty_chinese_keyword_receipt_keeps_retrieval_path_and_literal_boundary(library_tools):
    worker, _ = library_tools

    def lexical(trace, literal, **kwargs):
        trace.update(channels=["literal" if literal else "lexical"], status="no_matches")
        return []

    worker.library().lexical = lexical
    ctx = begin(worker)
    for literal in (True, False):
        result = worker.call(
            ctx, "literature.keyword", {"query": "两种语序是怎么划分的", "literal": literal}
        )
        assert result.status == "no_matches"
        trace = compact(result.model_dump())["data"]["retrieval"]
        assert trace["status"] == "no_matches"
        assert ("hint" in trace) is not literal


def test_quote_locator_mismatch_does_not_claim_a_host_failure(library_tools):
    from research_literature.errors import InvalidQuotation

    worker, _ = library_tools

    def reject(**kwargs):
        raise InvalidQuotation("Source text checksum mismatch")

    worker.library().quote = reject
    result = worker.call(begin(worker), "literature.quote", {
        "document_id": "doc", "unit_id": "unit:1", "start": 0, "end": 1, "text_sha256": "0" * 64,
    })
    assert result.error.code == "invalid_reference"
    assert "text_sha256" in result.error.message
