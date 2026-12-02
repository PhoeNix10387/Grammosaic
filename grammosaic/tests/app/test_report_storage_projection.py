"""Report readers retain original prose while source arrays stay in their artifacts."""

from copy import deepcopy
from uuid import uuid4

from sqlalchemy import event

from grammosaic.app.evidence.references import resolve
from grammosaic.app.report_narrative import report_evidence
from grammosaic.app.reports import list_reports, read_report, read_report_preview
from grammosaic.app.research.contracts import CreateResearch
from grammosaic.app.storage import ReportRow
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_evidence_keeps_original_identity_without_nested_reports_or_predictions():
    reference = "result:original"
    artifact = {
        "tool": "analysis.predictive",
        "status": "ok",
        "research_id": "study",
        "evidence": "scope-v1",
        "resource_versions": {"catalog": "original"},
        "input": {"kind": "posterior", "result_id": "fit"},
        "data": {
            "binding": {"analysis_result": "fit", "analysis_input_id": "input"},
            "value": {"draws": [[1, 2, 3]] * 1000},
        },
    }
    artifacts = {reference: artifact}
    before = deepcopy(artifacts)
    evidence = report_evidence(reference, artifact, resolve(artifacts, reference))
    assert evidence.value is None
    assert evidence.reference == reference
    assert evidence.binding == artifact["data"]["binding"]
    assert evidence.evidence == "scope-v1"
    assert "input" not in evidence.model_dump()
    scalar = report_evidence(reference + "#/data/value/draws/0/0", artifact, 1)
    assert scalar.value == 1
    old = {
        **artifact,
        "tool": "workspace.report.read",
        "input": {"report_id": "old"},
        "data": {"value": {"html": "original", "materials": {"evidence": [artifact]}}},
    }
    report = report_evidence("result:old", old, old)
    assert report.value is None and report.reference == "result:old"
    assert artifacts == before
    assert resolve(artifacts, reference + "#/data/value/draws/0") == [1, 2, 3]


def test_comparison_and_literature_keep_only_report_consumed_values():
    specification = {
        "parameters": {"phylogeny": None, "spatial": None},
        "family_heterogeneity": None,
        "family_decomposition": None,
    }
    comparison = {
        "elpd_new_minus_old": 1.25,
        "paired_se": 0.5,
        "reasons": [],
        "limitations": ["original limit"],
        "old": {"input": {"specification": specification}, "draws": [1] * 1000},
        "new": {"input": {"specification": specification}, "draws": [2] * 1000},
    }
    artifact = {
        "tool": "analysis.model_comparison",
        "status": "ok",
        "data": {},
        "input": {"left": {"result_id": "old"}, "right": {"result_id": "new"}},
    }
    item = report_evidence("result:comparison", artifact, {"data": {"value": comparison}})
    assert item.value["old"] == {"input": {"specification": specification}}
    assert item.value["elpd_new_minus_old"] == 1.25
    literature = report_evidence(
        "result:source",
        {**artifact, "tool": "literature.read"},
        {"value": {"title": "Original source", "page": 17, "text": "body", "draws": [1, 2]}},
    )
    assert literature.value["value"]["title"] == "Original source"
    assert literature.value["value"]["page"] == 17
    assert "text" not in literature.value["value"]


def test_report_readers_project_saved_values_and_never_rewrite_them(tools):
    service = tools.service
    study = service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    payload = {
        "id": "original-report",
        "research_id": study["id"],
        "plan_id": None,
        "title": "Original title",
        "created_at": "2026-10-25T00:00:00Z",
        "html": "<p>Original conclusion</p>",
        "materials": {
            "research": {
                key: study[key] for key in ("id", "title", "question", "notes", "version", "bag")
            },
            "plans": [],
            "analyses": [],
            "records": [
                {
                    "id": "original-record",
                    "kind": "evidence",
                    "text": "Original record text",
                    "qualification": "Original sample only",
                    "evidence_refs": ["result:source"],
                }
            ],
            "delegations": [],
            "results": [
                {
                    "kind": "result",
                    "result_handle": "original-handle",
                    "input_id": "frozen-input",
                    "content_result_id": "original-content",
                    "contrast_index": 2,
                }
            ],
            "narrative": {
                "title": "Original narrative",
                "answer": {
                    "text": "Full original qualified explanation. " * 1000,
                    "basis": "inference",
                    "evidence_refs": ["result:source"],
                    "qualification": "Applies only to the original sample",
                },
                "findings": [
                    {
                        "title": "Original authored finding",
                        "claim": {"text": "Original interpretation", "basis": "inference"},
                        "figures": [
                            {
                                "result_handle": "original-handle",
                                "variable_id": "X",
                                "kind": "probability_difference",
                                "estimand": "overall",
                                "title": "Original authored title",
                                "caption": "Original authored caption",
                            }
                        ],
                    }
                ],
            },
            "evidence": [
                {
                    "reference": "result:old",
                    "tool": "workspace.report.read",
                    "value": {"materials": {"large": [1] * 1000}},
                }
            ],
        },
    }
    with service.database.session() as session:
        session.add(ReportRow(id=payload["id"], research_id=study["id"], payload=payload))
        session.commit()
    statements = []
    parameters_seen = []
    # Capture only report SQL; ownership validation uses its own existing query.
    with service.database.session() as session:
        engine = session.get_bind()

    def capture(conn, cursor, statement, parameters, context, executemany):
        if "workspace_reports" in statement:
            statements.append(statement)
            parameters_seen.append(parameters)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        summaries = list_reports(service, "alice", study["id"])
        assert [value.title for value in summaries] == ["Original title"]
        assert len(statements) == 1
        assert statements[0].lower().split("from")[0].count("json_extract(") == 1
        statements.clear()
        preview = read_report_preview(service, "alice", study["id"], payload["id"])
        assert set(preview.model_dump()) == {
            "id",
            "research_id",
            "plan_id",
            "title",
            "created_at",
            "final_review_limitations",
            "authored_for_delegation_id",
            "final_for_delegation_id",
            "publication",
            "request_id",
            "html",
        }
        assert len(statements) == 1
        assert statements[0].lower().split("from")[0].count("json_extract(") == 1
        statements.clear()
        reading = read_report_preview(service, "alice", study["id"], payload["id"], discussion=True)
        assert len(statements) == 1
        assert statements[0].lower().split("from")[0].count("json_extract(") == 1
        assert reading.html == payload["html"]
        assert reading.records[0].qualification == "Original sample only"
        assert "materials" not in reading.model_dump()
        statements.clear()
        discussion = read_report_preview(
            service, "alice", study["id"], payload["id"], discussion=True, include_html=False
        )
        assert discussion.model_dump() == reading.model_dump(exclude={"html"})
        assert (
            discussion.narrative["answer"]["text"]
            == payload["materials"]["narrative"]["answer"]["text"]
        )
        assert discussion.results[0].result_handle == "original-handle"
        assert "html" not in discussion.model_dump() and "materials" not in discussion.model_dump()
        assert len(statements) == 1
        assert statements[0].lower().split("from")[0].count("json_extract(") == 1
        assert "$.html" not in parameters_seen[-1]
        assert "$.materials.narrative" in parameters_seen[-1]
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    original = read_report(service, "alice", study["id"], payload["id"])
    assert original.materials.narrative == payload["materials"]["narrative"]
    assert original.materials.evidence[0].value == payload["materials"]["evidence"][0]["value"]
    with service.database.session() as session:
        assert session.get(ReportRow, payload["id"]).payload == payload


def test_legacy_publication_recognizes_original_reports_and_progress_snapshots(tools):
    service = tools.service
    study = service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    research_id = study["id"]
    payloads = {
        "legacy-authored": {"materials": {"narrative": {"title": "Original narrative"}}},
        "legacy-progress": {"materials": {"narrative": None}},
        "legacy-titled-progress": {"title": "Original · 研究进度报告"},
        "legacy-mandate-draft": {"authored_for_delegation_id": "mandate"},
        "legacy-final": {
            "authored_for_delegation_id": "mandate",
            "final_for_delegation_id": "mandate",
        },
    }
    with service.database.session() as session:
        for identity, payload in payloads.items():
            session.add(ReportRow(
                id=identity,
                research_id=research_id,
                payload={
                    "id": identity,
                    "research_id": research_id,
                    "title": "Original report",
                    "created_at": "2026-10-25T00:00:00Z",
                    **payload,
                },
            ))
        session.commit()
    assert {row.id for row in list_reports(service, "alice", research_id)} == set(payloads)
    assert {
        row.id for row in list_reports(service, "alice", research_id, include_drafts=False)
    } == {"legacy-authored", "legacy-final"}


def test_nested_literature_passage_retains_only_its_source_and_selected_page():
    from grammosaic.app.report_narrative import literature_sources

    artifact = dict(
        tool="literature.search",
        status="ok",
        data=dict(
            value=dict(
                items=[
                    dict(
                        source=dict(
                            work_id="first",
                            title="First paper",
                            authors=["Actual author"],
                            year=2020,
                            source_path="/private/first.pdf",
                        ),
                        passages=[
                            dict(page_label="17", text="Selected long body"),
                            dict(page_label="18", text="Adjacent body"),
                        ],
                    ),
                    dict(
                        source=dict(work_id="second", title="Sibling paper"),
                        passages=[dict(page_label="99", text="Unrelated body")],
                    ),
                ]
            )
        ),
    )
    reference = "receipt#/data/value/items/0/passages/0/text"
    before = deepcopy(artifact)
    evidence = report_evidence(reference, artifact, resolve({"receipt": artifact}, reference))
    assert evidence.value == dict(
        source=dict(work_id="first", title="First paper", authors=["Actual author"], year=2020),
        location=dict(page_label="17"),
    )
    assert literature_sources([evidence]) == [
        ([reference], ["First paper", "Actual author", "2020", "页码：17"])
    ]
    assert artifact == before


def test_literature_groups_same_work_passages_and_keeps_search_works_separate():
    from grammosaic.app.report_narrative import literature_sources

    source = dict(work_id="first", title="First paper", authors=["Researcher"], year=2020)
    whole = dict(
        tool="literature.search",
        status="ok",
        data=dict(
            value=dict(
                items=[
                    dict(source=source, text="Huge body"),
                    dict(source=dict(work_id="second", title="Second paper"), text="Other body"),
                ]
            )
        ),
    )
    read = dict(
        tool="literature.read",
        status="ok",
        data=dict(
            value=dict(
                source=source,
                content=dict(page_label="23", text="Another huge body"),
            )
        ),
    )
    search_evidence = report_evidence("search", whole, whole)
    passage_evidence = report_evidence("read#/data/value/content/text", read, "Another huge body")
    bibliography = literature_sources([search_evidence, passage_evidence])
    assert bibliography == [
        (
            ["search", "read#/data/value/content/text"],
            ["First paper", "Researcher", "2020", "页码：23"],
        ),
        (["search"], ["Second paper"]),
    ]
    assert "Huge body" not in str(search_evidence.value)
    assert "Another huge body" not in str(passage_evidence.value)


def test_literature_preserves_actual_chapter_authorship_and_location():
    from grammosaic.app.report_narrative import literature_sources

    chapter = dict(
        id="12",
        title="Actual chapter",
        authors=["Chapter author"],
        citation="Actual citation",
        url="https://example.org/chapter/12",
        anchor="section-2",
        page_idx=11,
    )
    artifact = dict(
        tool="literature.read",
        status="ok",
        data=dict(
            value=dict(
                source=dict(work_id="book", title="Book", editors=["Editor"], chapter=chapter),
                content=dict(text="Long chapter body"),
            )
        ),
    )
    evidence = report_evidence("read#/data/value/content/text", artifact, "Long chapter body")
    assert evidence.value["source"]["chapter"] == chapter
    bibliography = literature_sources([evidence])
    assert "Chapter author" in bibliography[0][1]
    assert "Actual chapter" in bibliography[0][1]
    assert "Actual citation" in bibliography[0][1]
    assert "year" not in evidence.value["source"]
    assert "authors" not in evidence.value["source"]


def test_selected_chapters_of_same_book_have_distinct_bibliography_entries():
    from grammosaic.app.report_narrative import literature_sources

    items = []
    for chapter_id, author in (("12", "First chapter author"), ("13", "Second chapter author")):
        chapter = dict(id=chapter_id, title=f"Chapter {chapter_id}", authors=[author])
        artifact = dict(
            tool="literature.read",
            status="ok",
            data=dict(
                value=dict(
                    source=dict(work_id="book", title="Book", chapter=chapter),
                    content=dict(hit=dict(chapter=chapter, text="Selected passage")),
                )
            ),
        )
        reference = f"read:{chapter_id}#/data/value/content/hit/text"
        items.append(report_evidence(reference, artifact, "Selected passage"))
    bibliography = literature_sources(items)
    assert len(bibliography) == 2
    assert bibliography[0][0] == [items[0].reference]
    assert "First chapter author" in bibliography[0][1]
    assert "Second chapter author" not in bibliography[0][1]
    assert "Second chapter author" in bibliography[1][1]


def test_measured_chapter_citation_needs_a_read_and_points_to_the_selected_source():
    from grammosaic.app.report_narrative import literature_sources

    item = {
        "source_details": {
            "variable": {"name": "Number of Genders"},
            "section": {"document_id": "wals:document:chapter_texts:30:text", "text": "Passage"},
            "bibliography": {
                "citation": "Original chapter citation",
                "url": "https://wals.info/chapter/30",
            },
        }
    }
    directory = {"source_details": {"documents": [{"title": "Another chapter"}]}}
    receipt = {"tool": "variables.source", "data": {"items": [directory, item]}}
    pointer = "read#/data/items/1/source_details/section/text"
    saved = report_evidence(pointer, receipt, "Passage")
    assert literature_sources([saved]) == [
        ([pointer], ["Original chapter citation", "https://wals.info/chapter/30"])
    ]
    for reference in ("read", "read#/data/items/0", "read#/input"):
        assert literature_sources([report_evidence(reference, receipt, receipt)]) == []
    assert "Passage" not in str(saved.value)


def test_variable_document_title_and_text_have_distinct_support():
    from grammosaic.app.report_narrative import report_evidence, report_source_reading

    details = {"section": {"title": "Original title", "text": "Original source statement."},
               "bibliography": {"citation": "Chapter author", "url": "https://example.org/chapter"}}
    receipt = {"tool": "variables.source", "status": "ok", "data": {"items": [
        {"measurement": {"id": "wals:x"}, "source_details": details}]}}
    root = "read#/data/items/0"
    for suffix in ("", "/source_details", "/source_details/section", "/source_details/section/text"):
        item = report_evidence(root + suffix, receipt, "material")
        assert item.reading_scope == "published_source_text" and report_source_reading(item)
    for suffix in ("/measurement/id", "/source_details/section/title", "/source_details/bibliography"):
        item = report_evidence(root + suffix, receipt, "metadata")
        assert item.reading_scope == "citation_only" and not report_source_reading(item)
        assert item.value["source"] == details["bibliography"]
