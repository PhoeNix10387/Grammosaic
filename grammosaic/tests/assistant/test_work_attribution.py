"""The same research work may have several copies and independent cited positions."""

from uuid import uuid4

import pytest
from bs4 import BeautifulSoup

from grammosaic.app import reports
from grammosaic.app.report_narrative import literature_sources, report_source_reading
from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage, TaskStore
from grammosaic.assistant.tasks.web_sources import web_artifacts
from grammosaic.errors import ConflictError, NotFoundError
from tests.fixtures.assistant.source_receipts import keep, source, task
from tests.fixtures.assistant.tools import begin, call, tools  # noqa: F401


@pytest.fixture
def study(tools):  # noqa: F811
    tools.service.config = tools.config
    store = TaskStore(tools.service, tools.config)
    ctx = begin(tools)
    task(tools, ctx, store)
    return tools, ctx, store


def web(ctx, store, url, title, action="open_page", *, event_kind="model_completed", **values):
    response = {
        "web_calls": [
            {
                "id": uuid4().hex,
                "action": action,
                "sources": [{"url": url, "title": title, **values}],
            }
        ]
    }
    assert store.write(ctx.task_id, ctx.task_generation, event_kind, {"response": response})
    [item] = web_artifacts(response, research_id=ctx.research_id)
    ctx.results[item["result_ref"]] = item
    return item["result_ref"]


def retain(host, ctx, ref, **fields):
    result = call(host, ctx, "workspace.literature.add", source_ref=ref, **fields)
    return result.data["value"]["retained_source"]


def upload_block(page, passage, text):
    return {
        "file": {
            "id": "collection",
            "purpose": "literature",
            "filename": "abstracts.pdf",
            "sha256": "a" * 64,
        },
        "source": {
            "title": "Collected Abstracts",
            "page_start": page,
            "page_end": page,
            "passage_id": passage,
            "url": "/api/researches/study/files/collection/original",
        },
        "text": text,
        "view": "passage",
        "passage": {"passage_id": passage, "text": text},
    }


def cite(host, ctx, *refs):
    for ref in refs:
        host.saved_result(ctx, ref.partition("#")[0])
    return [host._report_evidence(ctx, ref) for ref in refs]


def test_shared_pdf_independent_works_attribution_and_frozen_report(study):
    host, ctx, store = study
    pdf = "https://example.org/abstracts.pdf"
    saved = source(
        ctx,
        store,
        "web.fetch",
        {"url": pdf, "title": "Previous author", "passages": ["First paper", "Second paper"]},
    )
    first, second = [saved + f"#/data/value/passages/{i}" for i in (0, 1)]
    listed = web(
        ctx,
        store,
        "https://example.org/program",
        "Programme",
        "search",
        snippet="First paper — A. Writer",
    )
    original = retain(host, ctx, first)
    retain(host, ctx, second, metadata={"title": "Second paper", "authors": ["B. Writer"]})
    (before,) = cite(host, ctx, first)
    edit = dict(
        metadata={"title": "First paper", "authors": ["A. Writer"], "year": 2025},
        basis_refs=[listed],
        reason="The programme identifies the author by title.",
        locator={"page_label": "12", "section": "Discussion"},
    )
    retained = retain(host, ctx, first, **edit)
    assert retained["work_id"] == original["work_id"]
    assert retain(host, ctx, first, **edit) == retained
    a, b = ctx.research["literature"]
    assert a["readings"][0]["received"]["title"] == "Previous author"
    assert a["readings"][0]["source_id"] == b["readings"][0]["source_id"]
    assert a["work_id"] != b["work_id"]
    assert len(a["revisions"]) == 1 and a["revisions"][0]["basis_refs"] == [first, listed]
    assert b["authors"] == ["B. Writer"]
    assert "Previous author" in literature_sources([before])[0][1]
    author, neighbor = cite(host, ctx, first, second)
    first_entry, second_entry = literature_sources([author, neighbor])
    assert "A. Writer" in first_entry[1] and "B. Writer" not in first_entry[1]
    assert "印刷页：12" in first_entry[1] and "印刷页：12" not in second_entry[1]
    assert "Previous author" not in first_entry[1]
    assert "B. Writer" in second_entry[1]
    assert "Previous author" in str(call(host, ctx, "evidence.result", result_ref=saved).data)
    assert author.reading_scope == "page_read"
    assert call(host, ctx, "literature.read", source_ref=first).data["value"]["content"][
        "passages"
    ] == ["First paper"]


def test_native_url_joins_library_and_uploaded_copies_but_does_not_create_page_text(study):
    host, ctx, store = study
    url = "https://example.org/paper"
    page = web(ctx, store, url, "Landing page")
    library = source(
        ctx,
        store,
        "literature.read",
        {
            "source": {
                "work_id": "installed",
                "title": "The work",
                "document_id": "book",
                "doi": "https://doi.org/10.1234/WORK",
                "file_sha256": "b" * 64,
            },
            "content": {"hit": {"text": "Published statement", "page": 1}},
        },
        resource_versions={"literature": "installed-release"},
    )
    upload = source(ctx, store, "research.files", upload_block(4, "p4", "A table."))
    other = source(ctx, store, "research.files", upload_block(7, "p7", "A different work."))
    retain(
        host, ctx, url, metadata={"title": "The work", "doi": "10.1234/work"}, basis_refs=[library]
    )
    retained = retain(host, ctx, library)
    retain(
        host,
        ctx,
        upload,
        same_work_as=retained["work_id"],
        locator={"table": "2", "page_label": "93"},
    )
    retain(host, ctx, other, metadata={"title": "The work", "authors": ["A. Different"]})
    joint, independent = ctx.research["literature"]
    assert len(joint["readings"]) == 3 and len(independent["readings"]) == 1
    assert {r["origin"] for r in joint["readings"]} == {"web", "upload", "library"}
    selected = call(host, ctx, "literature.read", source_ref=upload)
    assert selected.data["value"]["content"]["text"] == "A table."
    assert selected.data["value"]["reading"]["location"]["page_start"] == 4
    assert selected.object_ref == upload
    a, b, c, d = cite(host, ctx, page, library, upload, other)
    assert a.reading_scope == "citation_only" and not report_source_reading(a)
    assert (a.access, b.access, c.access) == ("web", "collection", "owner_upload")
    assert all(report_source_reading(i) for i in [b, c, d])
    one, two = literature_sources([a, b, c, d])
    assert one[0] == [page, library, upload] and two[0] == [other]
    assert "印刷页：93" in one[1] and "表：2" in one[1]
    assert "A. Different" not in one[1]
    assert (
        host.call(
            ctx, "workspace.literature.add", {"source_ref": "https://unobserved.invalid"}
        ).status
        == "error"
    )
    assert (
        host.call(
            ctx, "workspace.literature.add", {"source_ref": page, "basis_refs": ["unknown"]}
        ).status
        == "error"
    )
    assert len(ctx.research["literature"]) == 2
    report = call(
        host,
        ctx,
        "workspace.report.generate",
        report={
            "title": "A reading",
            "blocks": [
                {
                    "kind": "paragraph",
                    "claims": [
                        {
                            "text": "Two contributions.",
                            "basis": "source",
                            "qualification": "Selected passages.",
                            "evidence_refs": [],
                            "source_refs": [url, library, upload, other],
                        }
                    ],
                }
            ],
        },
    )
    document = reports.read_report(
        host.service, ctx.owner, ctx.research_id, report.data["value"]["id"]
    )
    doc = BeautifulSoup(document.html, "html.parser")
    first, second = doc.select("#research-sources > ol > li")
    assert "A. Different" in second.get_text() and "A. Different" not in first.get_text()
    assert "仅书目信息" in doc.select_one('[data-report-target="report-source-1"]').get_text()
    assert "来源引用待核对" not in document.html
    # Only the library and upload have passages. The printed page belongs to the upload.
    book, table = first.select(".source-position")
    assert book.strong.get_text() == "文件第 1 页"
    assert table.strong.get_text() == "印刷页 93 表格"
    assert "表：2" in table.get_text() and "文件页：4" in table.get_text()
    assert "印刷页" not in second.get_text()


def test_replacement_restores_prior_attribution_and_leaves_unrelated_changes(study):
    host, ctx, store = study
    saved = web(ctx, store, "https://example.org/a", "Originally retained")
    manual = web(ctx, store, "https://example.org/manual", "Later manual selection")
    retain(host, ctx, saved)
    assert store.write(
        ctx.task_id, ctx.task_generation, "result", {"text": "Done"}, status="succeeded"
    )
    child = host.begin(ctx.owner, ctx.research_id)
    task(host, child, store, ctx.task_id)
    new = web(child, store, "https://example.org/b", "New author evidence")
    retain(host, child, saved, metadata={"title": "Revised"}, basis_refs=[new])
    untouched = web(ctx=child, store=store, url="https://example.org/c", title="Third")
    assert store.write(
        child.task_id, child.task_generation, "result", {"text": "Done"}, status="succeeded"
    )
    assert host.service.get(ctx.owner, ctx.research_id)["literature"][0]["title"] == "Revised"
    host.service.add_literature(ctx.owner, ctx.research_id, {"source_ref": manual})
    host.service.add_literature(ctx.owner, ctx.research_id, {"source_ref": untouched})
    saved_ref = next(
        t.editable_message.event_id
        for t in store.summaries(ctx.owner, ctx.research_id)
        if t.id == child.task_id
    )
    with pytest.raises(ConflictError, match="撤回"):
        replace_message(
            store,
            ctx.owner,
            ctx.research_id,
            ReplaceUserMessage(
                operation_id=uuid4().hex,
                event_id=saved_ref,
                text="With withdrawn source",
                references=[{"kind": "literature", "source_ref": new}],
            ),
        )
    assert len(host.service.get(ctx.owner, ctx.research_id)["literature"]) == 3
    replace_message(
        store,
        ctx.owner,
        ctx.research_id,
        ReplaceUserMessage(
            operation_id=uuid4().hex,
            event_id=saved_ref,
            text="Only discuss the original.",
            references=[{"kind": "literature", "source_ref": saved}],
        ),
    )
    current, separate = host.service.get(ctx.owner, ctx.research_id)["literature"]
    assert separate["source_ref"] == manual
    assert current["title"] == "Originally retained" and not current["revisions"]
    replacement = host.begin(ctx.owner, ctx.research_id)
    assert call(host, replacement, "literature.read", source_ref=saved).status == "ok"
    for ref in (new, untouched):
        with pytest.raises(NotFoundError):
            host.saved_result(replacement, ref)
    assert not store.write(
        child.task_id, child.task_generation, "model_completed", {"response": {}}
    )
    other = begin(host)
    assert host.call(other, "literature.read", {"source_ref": saved}).status == "error"


def test_upload_aliases_use_one_block_and_keep_the_container_separate(study):
    from grammosaic.assistant.tasks.writing_sources import mark_retained_sources, source_entries
    from grammosaic.assistant.workflows.runner import ResearchAgent

    host, ctx, store = study
    common = {
        "fields": {"authors": ["Editor"], "title": "Book", "doi": "10.1234/book", "year": 2000}
    }
    value = {**upload_block(4, "block-A", "First passage"), "metadata": common}
    first = source(ctx, store, "research.files", value)
    another = source(
        ctx,
        store,
        "research.files",
        {**upload_block(4, "block-B", "Second passage"), "metadata": common},
    )
    hit = (
        source(
            ctx,
            store,
            "research.files",
            {
                "file": value["file"],
                "source": {"title": "Book"},
                "view": "search",
                "metadata": common,
                "items": [{"page": 4, "passage_id": "block-A", "text": "First passage"}],
            },
        )
        + "#/data/value/items/0"
    )
    retained = retain(
        host,
        ctx,
        hit,
        metadata={"title": "Contribution 1", "authors": ["Author 1"]},
        locator={"table": "4"},
    )
    assert retain(host, ctx, first)["work_id"] == retained["work_id"]
    retain(host, ctx, another, metadata={"title": "Contribution 2", "authors": ["Author 2"]})
    a, b = ctx.research["literature"]
    assert len(a["readings"]) == 1 and a["work_id"] != b["work_id"]
    assert a["readings"][0]["received"]["doi"] == "10.1234/book"
    assert not a.get("doi") and not b.get("doi")
    result = call(host, ctx, "literature.read", source_ref=first)
    reread = keep(ctx, store, result.model_dump(mode="json"))
    one, two = literature_sources(cite(host, ctx, first, hit, another, reread))
    assert one[0] == [first, hit, reread] and two[0] == [another]
    assert "表：4" in one[1] and "表：4" not in two[1]
    assert not any("Editor" in item or "10.1234/book" in item for item in one[1] + two[1])
    assert cite(host, ctx, reread)[0].source_reference == first
    entries = list(source_entries(ctx.results).values())
    mark_retained_sources(entries, ctx.research["literature"])
    matching = [i for i in entries if i.get("work", {}).get("work_id") == a["work_id"]]
    assert len(matching) == 1
    agent = ResearchAgent(host, ctx)
    raw = result.model_dump(mode="json")
    assert agent.compact_tool_result(raw)["work"]["authors"] == ["Author 1"]
    retain(host, ctx, first, metadata={"authors": ["Correct author"]})
    assert agent.compact_tool_result(raw)["work"]["authors"] == ["Correct author"]
    assert "work" not in raw


def test_uploaded_visual_gap_follows_the_saved_excerpt_without_changing_its_location(study):
    from grammosaic.assistant.tasks.writing_sources import located_writing_source, source_entries
    from grammosaic.assistant.workflows.evidence_directory import evidence_reading

    host, ctx, store = study
    block = upload_block(4, "p4", "first\nsecond\nthird")
    search = {
        "file": block["file"],
        "view": "search",
        "items": [{**block["passage"], "page": 4, "visual_gap": True}],
    }
    root = source(ctx, store, "research.files", search)
    result = call(
        host, ctx, "evidence.find_passages", result_ref=root, text="second", include_text=True
    )
    [ref] = result.data["value"]["matched_passages"]
    keep(ctx, store, result.model_dump(mode="json"))
    [entry] = call(host, ctx, "evidence.sources").data["items"]
    assert entry["passage_returned"] and entry["result_ref"] == ref
    selected = call(host, ctx, "evidence.result", result_ref=ref)
    keep(ctx, store, selected.model_dump(mode="json"))
    direct = source_entries(ctx.results)[ref]
    reread = call(host, ctx, "literature.read", source_ref=ref)
    assert reread.data["value"]["content"]["text"] == "second\n"
    saved = keep(ctx, store, reread.model_dump(mode="json"))
    for receipt in (selected, reread):
        indexed = evidence_reading(receipt.model_dump(mode="json"), ctx.results)["reading"]
        assert indexed["visual_gap"] is True and "visual_gap" not in indexed["location"]
    for path in ("#/data/value/source/title", "#/input/source_ref"):
        metadata = call(host, ctx, "evidence.result", result_ref=saved + path)
        indexed = evidence_reading(metadata.model_dump(mode="json"), ctx.results)
        assert "visual_gap" not in indexed["reading"]
    pointer = saved + "#/data/value/content/text"
    for page, expected in ((4, [4]), (5, [])):
        missing = call(
            host, ctx, "evidence.find_passages", result_ref=pointer, text="absent", page=page
        ).data["value"]
        assert missing["matching_ranges"] == 0
        assert missing.get("visual_gap_pages", []) == expected
    linked = located_writing_source(ref, ctx.results.get)
    assert "visual_gap" not in linked["citation"]["location"]
    restored = source_entries({saved: ctx.results[saved]})[ref]
    for item in (entry, direct, linked, reread.data["value"], restored):
        assert item["reading"]["visual_gap"] is True
        location = item["reading"]["location"]
        assert location["passage_id"] == "p4"
        assert (location["character_start"], location["character_end"]) == (6, 13)
        assert "visual_gap" not in location


def test_only_explicit_selection_or_confirmed_doi_can_join_retained_readings(study):
    host, ctx, store = study
    a, b, c = [web(ctx, store, "https://example.org/" + path, "Same title") for path in "abc"]
    retain(host, ctx, a, locator={"section": "Introduction"})
    retain(host, ctx, b)
    retain(host, ctx, c, metadata={"doi": "10.1234/other"})
    assert len(ctx.research["literature"]) == 3
    retain(host, ctx, b, same_work_as=a, metadata={"doi": "10.1234/work"})
    one, two = ctx.research["literature"]
    assert one["readings"][0]["locator"]["section"] == "Introduction"
    assert len(one["readings"]) == 2 and two["source_ref"] == c
    assert (
        host.call(ctx, "workspace.literature.add", {"source_ref": c, "same_work_as": a}).status
        == "error"
    )
    assert ctx.research["literature"] == [one, two]
    other = web(ctx, store, "https://example.org/other", "Same title")
    assert (
        host.call(
            ctx,
            "workspace.literature.add",
            {"source_ref": other, "other_readings": [{"source_ref": a}, {"source_ref": c}]},
        ).status
        == "error"
    )
    assert len(ctx.research["literature"]) == 2
    web(ctx, store, "https://example.org/a", "A different observation")
    ambiguous = host.call(ctx, "workspace.literature.add", {"source_ref": "https://example.org/a"})
    assert ambiguous.status == "error" and a in ambiguous.error.message


@pytest.mark.parametrize("event_kind", ["model_completed", "native_request"])
def test_branch_access_history_only_sees_its_own_lineage(study, event_kind):
    from grammosaic.assistant.tasks.session import recent_history

    host, ctx, store = study
    base = web(ctx, store, "https://example.org/parent", "Parent", event_kind=event_kind)
    assert store.write(
        ctx.task_id, ctx.task_generation, "result", {"text": "Done"}, status="succeeded"
    )
    sibling = host.begin(ctx.owner, ctx.research_id)
    task(host, sibling, store, ctx.task_id)
    other = web(sibling, store, "https://example.org/sibling", "Sibling", event_kind=event_kind)
    assert store.write(
        sibling.task_id, sibling.task_generation, "result", {"text": "Done"}, status="succeeded"
    )
    branch = host.begin(ctx.owner, ctx.research_id)
    task(host, branch, store, ctx.task_id)
    history = recent_history(
        host.service, ctx.owner, ctx.research_id, branch.task_id, branch_only=True
    )
    assert base in str(history) and "https://example.org/parent" in str(history)
    assert other not in str(history) and "https://example.org/sibling" not in str(history)


@pytest.mark.parametrize(
    "earlier, later", [("model_completed", "native_request"), ("native_request", "model_completed")]
)
def test_withdrawing_part_of_a_generation_keeps_shared_web_artifact(study, earlier, later):
    from sqlalchemy import select

    from grammosaic.assistant.tasks.replacement import _retire_events
    from grammosaic.storage.workspace import ArtifactRow, EventRow

    host, ctx, store = study
    seen = {
        "web_calls": [
            {
                "id": "shared",
                "action": "open_page",
                "sources": [{"title": "Shared", "url": "https://example.org/shared"}],
            }
        ]
    }
    assert store.write(ctx.task_id, ctx.task_generation, earlier, {"response": seen})
    with host.service.database.session() as session:
        boundary = max(session.scalars(select(EventRow.id).where(EventRow.task_id == ctx.task_id)))
    assert store.write(ctx.task_id, ctx.task_generation, later, {"response": seen})
    new = web(ctx, store, "https://example.org/new", "Withdrawn", event_kind=later)
    [item] = web_artifacts(seen, research_id=ctx.research_id)
    with host.service.database.session() as session:
        _retire_events(session, ctx.task_id, EventRow.id > boundary, set(), remove_reads=True)
        session.commit()
        refs = set(
            session.scalars(select(ArtifactRow.ref).where(ArtifactRow.task_id == ctx.task_id))
        )
        assert item["result_ref"] in refs and new not in refs
        _retire_events(session, ctx.task_id, EventRow.id == boundary, set(), remove_reads=True)
        session.commit()
        assert session.get(ArtifactRow, (ctx.task_id, item["result_ref"])) is None
        assert session.get(EventRow, boundary).payload["call_kind"] == earlier


def test_library_chapters_and_report_corrections_are_position_specific(study):
    host, ctx, store = study
    root = source(
        ctx,
        store,
        "literature.contents",
        {
            "source": {
                "work_id": "collected",
                "document_id": "volume",
                "file_sha256": "c" * 64,
                "location_kind": "chapter",
                "doi": "10.1234/container",
                "title": "One volume",
            },
            "units": [
                {"id": name, "chapter": {"id": name, "title": name}, "text": name + " body"}
                for name in ("A", "B")
            ],
        },
        resource_versions={"literature": "version"},
    )
    a, b = [f"{root}#/data/value/units/{i}" for i in (0, 1)]
    retain(host, ctx, a, metadata={"authors": ["First author"]}, locator={"page_label": "36"})
    retain(host, ctx, b, metadata={"authors": ["Second author"]})
    author, neighbor = ctx.research["literature"]
    assert author["work_id"] != neighbor["work_id"]
    assert author["readings"][0]["source_id"] == neighbor["readings"][0]["source_id"]
    assert not author["doi"] and not neighbor["doi"]
    old = cite(host, ctx, a)[0]
    retain(host, ctx, a, metadata={"authors": ["Corrected"]}, locator={"table": "2"})
    one, two = literature_sources(cite(host, ctx, a + "/text", b))
    assert "印刷页：36" in one[1] and "表：2" in one[1] and "Corrected" in one[1]
    assert "First author" in literature_sources([old])[0][1]
    assert "Second author" in two[1] and "Corrected" not in two[1]


def test_exact_readings_cross_turns_without_promoting_search_leads_or_unread_ranges(study):
    host, ctx, store = study
    url = "https://example.org/grammar"
    for snippet in ("first excerpt", "first excerpt", "different excerpt"):
        web(ctx, store, url, "Grammar", action="search", snippet=snippet)
    web(ctx, store, url, "Grammar")
    root = source(
        ctx,
        store,
        "web.fetch",
        {
            "title": "Grammar",
            "url": url,
            "passages": ["start\nactual wording\nlast line"],
        },
    )
    refs = []
    for text, include in (("actual", True), ("last", False)):
        result = call(
            host, ctx, "evidence.find_passages", result_ref=root, text=text, include_text=include
        )
        keep(ctx, store, result.model_dump(mode="json"))
        refs.extend(result.data["value"]["matched_passages"])
    assert store.write(
        ctx.task_id, ctx.task_generation, "result", {"text": "Read."}, status="succeeded"
    )
    other = host.begin(ctx.owner, ctx.research_id)
    task(host, other, store, ctx.task_id)
    directory = call(host, other, "evidence.sources").data["items"]
    by_ref = {row["result_ref"]: row for row in directory}
    assert set(by_ref) == {root, refs[0]}
    assert "actual wording" not in str(directory)
    entry = by_ref[refs[0]]
    assert entry["reading"]["location"]["start_line"] == 2
    assert entry["source"]["url"] == url
    assert (
        call(host, other, "evidence.result", **entry["read"]["arguments"]).data["value"]
        == "actual wording\n"
    )
    assert literature_sources(cite(host, other, refs[0]))
    all_items = call(host, other, "evidence.sources", include_leads=True).data["items"]
    leads = [item for item in all_items if not item["available_for_writing"]]
    assert sorted(item["reading"]["scope"] for item in leads) == [
        "citation_only",
        "search_snippet",
        "search_snippet",
    ]
    assert "first excerpt" not in str(leads)
    assert call(host, begin(host), "evidence.sources", include_leads=True).data["items"] == []


def test_grouped_source_directory_keeps_addresses_and_distinguishes_text_from_uploads(study):
    from grammosaic.assistant.workflows.tool_feedback import compact

    host, ctx, store = study
    roots = [
        source(
            ctx,
            store,
            "web.fetch",
            {
                "title": "Article",
                "url": "https://example.org",
                "passages": ["first\nsecond\nthird"],
            },
        ),
        source(ctx, store, "research.files", upload_block(4, "p1", "first\nsecond\nthird")),
        source(
            ctx,
            store,
            "literature.read",
            {
                "source": {
                    "title": "Article",
                    "document_id": "installed",
                    "work_id": "work",
                    "file_sha256": "b" * 64,
                },
                "content": {"hit": {"text": "first\nsecond\nthird", "page": 4}},
            },
            resource_versions={"literature": "installed-release"},
        ),
    ]
    selected = set()
    for root in roots:
        for text in ("first", "second"):
            result = call(
                host, ctx, "evidence.find_passages", result_ref=root, text=text, include_text=True
            )
            selected.update(result.data["value"]["matched_passages"])
            keep(ctx, store, result.model_dump(mode="json"))
    raw = call(host, ctx, "evidence.sources").model_dump(mode="json")
    groups = compact(raw)["data"]["items"]
    recovered = {row["result_ref"] for group in groups for row in group.get("readings", [group])}
    assert selected <= recovered
    assert len(selected) == 6
    assert all(
        len({r["result_ref"].partition("#")[0] for r in g.get("readings", [g])}) == 1
        for g in groups
    )
    assert "first" not in str(groups)
    for ref in selected:
        assert call(host, ctx, "evidence.result", result_ref=ref).data["value"].strip() in {
            "first",
            "second",
        }


def test_reader_index_only_actual_words_in_this_branch_and_owned_trace(study):
    from grammosaic.research.evidence_trace import read_trace
    from grammosaic.research.objects import RecordTarget
    from grammosaic.research.web_readings import web_documents

    host, ctx, store = study
    root = source(ctx, store, "web.fetch", {
        "title": "Grammar", "url": "https://example.org/book",
        "format": "pdf",
        "passages": ["Previous page", "one\nactual wording\nnext\n", "Same page", "Other page"],
        "locations": [{"page": 42}, {"page": 43}, {"page": 43}, {"page": 44}],
    })
    for word, include in (("Previous", False), ("actual", True), ("actual", True)):
        receipt = call(host, ctx, "evidence.find_passages", result_ref=root, text=word,
                       include_text=include)
        keep(ctx, store, receipt.model_dump(mode="json"))
    assert store.write(
        ctx.task_id, ctx.task_generation, "result", {"text": "Done."}, status="succeeded"
    )
    follow = host.begin(ctx.owner, ctx.research_id)
    task(host, follow, store, ctx.task_id)
    args = host.service, ctx.owner, ctx.research_id
    doc, = web_documents(*args, follow.task_id)
    position, = doc.positions
    assert position.page == 43 and "actual wording" not in doc.model_dump_json()
    assert web_documents(*args, "missing-task") == []
    whole = read_trace(*args, RecordTarget(kind="passage", id=root, pointer="/data/value/passages"))
    assert whole.title == "Grammar"
    assert whole.original["value"][1] == "one\nactual wording\nnext\n"
    assert whole.original["web_excerpt"]["collection"] is True
    assert whole.original["web_excerpt"]["format"] == "pdf"
    original = read_trace(*args, RecordTarget(
        kind="passage", id=root, pointer=position.reference.partition("#")[2],
    )).original
    assert original["text"].strip() == "actual wording"
    assert original["web_excerpt"]["location"]["page"] == 43
    assert original["web_excerpt"]["more_on_page"]
    assert "Previous page" not in str(original)
    assert "Same page" not in str(original)
    expanded = read_trace(*args, RecordTarget(
        kind="passage", id=root, pointer=position.reference.partition("#")[2],
    ), include_page=True).original
    assert expanded["text"] == original["text"]
    assert expanded["web_excerpt"]["location"] == original["web_excerpt"]["location"]
    assert expanded["web_excerpt"]["after"] == "next\nSame page"
    assert "Previous page" not in str(expanded)
    assert "Other page" not in str(expanded)
    assert store.write(
        follow.task_id, follow.task_generation, "result", {"text": "Done."}, status="succeeded"
    )
    other = host.begin(ctx.owner, ctx.research_id)
    task(host, other, store)
    assert web_documents(*args, other.task_id) == []
