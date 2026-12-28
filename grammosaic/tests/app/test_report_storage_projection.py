"""Report readers retain original prose while source arrays stay in their artifacts."""

from copy import deepcopy
from uuid import uuid4

import pytest
from sqlalchemy import event

from grammosaic.app.report_narrative import report_evidence
from grammosaic.app.reports import list_reports, read_report, read_report_preview
from grammosaic.app.research.contracts import CreateResearch
from grammosaic.app.storage import ReportRow
from grammosaic.research.evidence_readings import resolve
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_evidence_keeps_original_identity_without_nested_reports_or_predictions():
    reference = "result:original"
    artifact = {
        "tool": "code.artifact",
        "status": "ok",
        "research_id": "study",
        "resource_versions": {"catalog": "original"},
        "input": {"run_id": "fit", "name": "data.json"},
        "data": {
            "value": {"run_id": "fit", "name": "data.json", "draws": [[1, 2, 3]] * 1000},
        },
    }
    artifacts = {reference: artifact}
    before = deepcopy(artifacts)
    evidence = report_evidence(reference, artifact, resolve(artifacts, reference))
    assert evidence.value == {"run_id": "fit", "name": "data.json"}
    assert evidence.reference == reference
    assert [(o.kind, o.id, o.artifact_name) for o in evidence.workbench_objects] == [
        ("code", "fit", "data.json")
    ]
    assert evidence.research_id == "study"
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


def test_literature_keep_only_report_consumed_values():
    literature = report_evidence(
        "result:source",
        {"tool": "literature.read"},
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
        "edition": {"work_id": "study-paper", "number": 1},
        "research_id": study["id"],
        "publication": "published",
        "final_review_limitations": [],
        "title": "Original title",
        "created_at": "2026-10-25T00:00:00Z",
        "html": "<p>Original conclusion</p>",
        "materials": {
            "research": {
                key: study[key] for key in ("id", "title", "question", "notes", "version", "bag")
            },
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
                        "artifacts": [
                            {
                                "run_id": "fit",
                                "name": "data.view.json",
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
            "title",
            "created_at",
            "final_review_limitations",
            "authored_for_delegation_id",
            "final_for_delegation_id",
            "publication",
            "request_id",
            "edition",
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
        assert discussion.narrative["findings"][0]["artifacts"][0]["run_id"] == "fit"
        assert "html" not in discussion.model_dump() and "materials" not in discussion.model_dump()
        assert len(statements) == 1
        assert statements[0].lower().split("from")[0].count("json_extract(") == 1
        assert "$.html" not in parameters_seen[-1]
        assert "$.materials.narrative" in parameters_seen[-1]
        assert "$.proposal.state" in parameters_seen[-1]
        assert "$.proposal" not in parameters_seen[-1]
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    original = read_report(service, "alice", study["id"], payload["id"])
    assert original.materials.narrative == payload["materials"]["narrative"]
    assert original.materials.evidence[0].value == payload["materials"]["evidence"][0]["value"]
    with service.database.session() as session:
        assert session.get(ReportRow, payload["id"]).payload == payload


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
    assert bibliography[0][1] == ["Actual citation", "https://example.org/chapter/12"]
    assert evidence.value["source"]["chapter"]["authors"] == ["Chapter author"]
    assert "year" not in evidence.value["source"]
    assert "authors" not in evidence.value["source"]


def test_two_readers_of_same_public_chapter_share_one_citation():
    from types import SimpleNamespace

    from grammosaic.app.report_narrative import literature_sources

    chapter = {"id": "39", "citation": "Chapter author. Chapter in edited volume.", "url": "https://example.org/chapter/39"}
    common = {"value": {"source": {"work_id": "book", "authors": ["Editor"], "chapter": chapter}}}
    library = SimpleNamespace(tool="literature.read", reference="original#passage", **common)
    feature = SimpleNamespace(tool="variables.source", reference="original#definition",
                              value={"source": {k: chapter[k] for k in ("url", "citation")}})
    assert literature_sources([library, feature]) == [(
        [library.reference, feature.reference], [chapter["citation"], chapter["url"]]
    )]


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


def test_exact_feature_passage_resolves_its_own_parameter_page_from_the_native_id():
    from grammosaic.app.report_narrative import literature_sources, report_source_reading

    item = {"source_details": {"source": {"database": "grambank", "version": "release"},
                              "variable": {"variable_id": "GB028", "name": "First person"},
                              "section": {"document_id": "grambank:document:variables:GB028:description",
                                          "heading_path": ["Examples"], "text": "Attested forms."}}}
    receipt = {"tool": "variables.source", "data": {"items": [item]}}
    selected = report_evidence("r#/data/items/0", receipt, item)
    assert report_source_reading(selected)
    assert "https://grambank.clld.org/parameters/GB028" in literature_sources([selected])[0][1]
    assert selected.value["location"]["section"] == "Examples"
    metadata = report_evidence("r#/data/items/0/source_details/variable/name", receipt, "First person")
    assert not report_source_reading(metadata)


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


@pytest.mark.parametrize("html", [True, False])
def test_citing_a_matched_passage_retains_its_own_source_location(html):
    from grammosaic.app.report_narrative import literature_sources
    hit = {"pages": [35], "section_path": ["Book", "A chapter", "Examples"], "text": "Example"}
    item = {"source": {"title": "Source", "location_kind": "chapter" if html else "page"},
            "hit": {"pages": [35]}, "context": {"hit": hit, "adjacent_blocks": [{"pages": [99]}]}}
    receipt = {"tool": "literature.keyword", "status": "ok", "data": {"items": [item]}}
    ref = "E8#/data/items/0"
    evidence = report_evidence(ref, receipt, item)
    assert evidence.value["location"] == ({"section": "Examples"} if html else {"pages": [35]})
    assert "99" not in str(literature_sources([evidence]))
    if html:
        assert "页码" not in str(literature_sources([evidence]))


def test_exact_library_unit_retains_its_chapter_across_reopening_and_in_the_writing_index():
    from grammosaic.app.report_narrative import literature_sources
    from grammosaic.assistant.tasks.writing_sources import source_entries
    from grammosaic.research.evidence_readings import saved_library_unit

    def chapter(n):
        return {"id": str(n), "citation": f"Author {n}", "url": f"https://example.org/ch/{n}"}

    page = {
        "source": {"work_id": "book", "title": "Book", "location_kind": "chapter"},
        "units": [{"text": f"Passage {n}", "chapter": chapter(n)} for n in (1, 2)],
    }
    original = {"tool": "literature.contents", "status": "ok", "data": {"value": page}}
    readings = []
    for i in range(2):
        pointer = f"/data/value/units/{i}/text"
        direct = report_evidence("P#" + pointer, original, page["units"][i]["text"])
        unit = saved_library_unit(original, pointer)
        target = "P#" + pointer
        read = {"tool": "literature.read", "status": "ok", "data": {"value": unit},
                "result_ref": f"R{i}", "input": {"source_ref": target}, "object_ref": target}
        entry = source_entries({f"R{i}": read})[target]
        assert entry["reading"]["location"]["chapter"] == chapter(i + 1)
        reopened = report_evidence(f"R{i}", read, read)
        assert reopened.value["source"]["chapter"] == direct.value["source"]["chapter"] == chapter(i + 1)
        readings.extend((direct, reopened))
    assert "chapter" not in page["source"]
    assert [entries for _, entries in literature_sources(readings)] == [
        [chapter(i)["citation"], chapter(i)["url"]] for i in (1, 2)
    ]


def test_selected_neighbor_uses_its_own_page_instead_of_the_hit_page_range():
    from grammosaic.app.report_narrative import literature_sources

    reading = {"source": {"work_id": "A", "title": "Book"},
               "content": {"hit": {"pages": [3, 4], "text": "Hit"},
                           "adjacent_blocks": [{"page": 5, "text": "Exception"}]}}
    artifact = {"tool": "literature.read", "status": "ok", "data": {"value": reading}}
    ref = "R#/data/value/content/adjacent_blocks/0/text"
    selected = report_evidence(ref, artifact, "Exception")
    assert selected.value["location"] == {"page": 5}
    assert literature_sources([selected]) == [([ref], ["Book", "页码：5"])]


def test_source_directory_can_credit_the_dataset_without_claiming_a_passage_was_read():
    from grammosaic.app.report_narrative import literature_sources, report_source_reading

    details = {"variable": {"name": "Feature"}, "dataset": {"citation": "Dataset credit"}}
    receipt = {"tool": "variables.source", "data": {"items": [{"source_details": details}]}}
    for pointer in ("", "/data/items/0", "/data/items/0/source_details/variable/name"):
        item = report_evidence("R#" + pointer, receipt, None)
        assert literature_sources([item])[0][1] == ["Dataset credit"]
        assert item.reading_scope == "citation_only" and not report_source_reading(item)


@pytest.mark.parametrize("kind,role,section", [
    ("page_number", "marginal", "section"), ("header", "marginal", "section"),
    ("doc_title", "body", "block"), ("paragraph_title", "body", "block"),
    ("index", "navigation", "block"),
])
def test_library_navigation_does_not_become_source_prose_on_selection_or_quotation(kind, role, section):
    from grammosaic.app.report_narrative import literature_sources, report_source_reading
    from grammosaic.assistant.tasks.writing_sources import source_entries
    from grammosaic.research.evidence_readings import saved_library_unit

    source = {"work_id": "A", "title": "Title", "venue": "Venue"}
    label = {"kind": kind, "role": role, "anchor": "block", "section": section, "text": "Label"}
    body = {"kind": "text", "role": "body", "text": "Original wording."}
    page = {"tool": "literature.contents", "status": "ok", "result_ref": "P",
            "data": {"value": {"source": source, "units": [label, body]}}}
    chosen = "/data/value/units/0/text"
    selected = saved_library_unit(page, chosen)
    assert selected["content"]["text"] == "Label"
    for ref in ("P#/data/value/units/0", "P#" + chosen):
        assert not report_source_reading(report_evidence(ref, page, None))
    for tool, value in (("literature.read", selected), ("literature.quote", {**label, "source": source})):
        receipt = {"tool": tool, "result_ref": "R", "status": "ok", "data": {"value": value}}
        assert not report_source_reading(report_evidence("R", receipt, receipt))
        assert not source_entries({"R": receipt})
    reading = report_evidence("P#/data/value/units/1/text", page, body["text"])
    assert report_source_reading(reading) and "Venue" in literature_sources([reading])[0][1]
    assert report_source_reading(report_evidence("P", page, page))


def test_public_definition_can_be_cited_without_a_second_copy_of_the_source():
    from grammosaic.app.report_narrative import (
        literature_sources,
        report_evidence,
        report_source_reading,
    )
    def item(id):
        return {"measurement":{"id":id}, "definition":{"id":id, "name":"Word order",
            "definition":"Both orders can occur in this construction.",
            "value_domain":{"categories":[{"code":"x", "description":"Either order."}]}},
            "interpretations":[{"meaning":"Expert's proposed grouping"}]}
    items=[item("grambank:GB193"),item("wals:81A")]
    receipt={"tool":"variables.read","data":{"items":items}}
    for suffix in ("", "/definition", "/definition/definition", "/definition/value_domain/categories/0/description"):
        evidence=report_evidence("r#/data/items/0"+suffix, receipt, None)
        assert evidence.reading_scope == "measurement_definition" and report_source_reading(evidence)
        assert "https://grambank.clld.org/parameters/GB193" in literature_sources([evidence])[0][1]
    wals=report_evidence("r#/data/items/1/definition",receipt,None)
    assert "https://wals.info/feature/81A" in literature_sources([wals])[0][1]
    for suffix in ("", "#/data/items", "#/data/items/0/interpretations/0",
                   "#/data/items/0/measurement/id", "#/data/items/0/definition/value_domain/categories/0/code"):
        assert not report_source_reading(report_evidence("r"+suffix,receipt,None))
    items[0]["definition"]["research_id"]="r"
    assert not report_source_reading(report_evidence("r#/data/items/0/definition",receipt,None))
