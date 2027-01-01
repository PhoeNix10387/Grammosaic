"""Follow only the statement's own readings, within its saved edition."""

import json
from types import SimpleNamespace

import pytest
from research_methods.method_references import method_references

from grammosaic.app.reports import read_report_preview
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.research.report_audit import _Uses, audit, draft_checks
from grammosaic.research.report_content import ReportDraft
from grammosaic.research.report_contracts import ReportDiscussion
from grammosaic.research.report_trace import trace
from grammosaic.storage.workspace import ReportRow, StudyKnowledgeRow
from tests.fixtures.assistant.report_author import writing_task
from tests.fixtures.assistant.source_receipts import source, upload_receipt
from tests.fixtures.assistant.tools import call, create, tools  # noqa: F401
from tests.fixtures.workspace import clients  # noqa: F401
from tests.fixtures.workspace import create as create_workspace


def test_data_example_reopens_original_and_method_keeps_its_own_role(clients):  # noqa: F811
    client, _, config = clients
    host, ctx, store = writing_task(client, config, create_workspace(client))
    data = upload_receipt(purpose="data")["data"]["value"]
    data["text"] = "li ta mus."
    original = source(ctx, store, "research.files", data) + "#/data/value/text"
    ref = call(host, ctx, "evidence.result", result_ref=original).result_ref
    url = method_references("sampling-diversity")[0]["url"]
    document = {
        "title": "Possession",
        "blocks": [
            {
                "kind": "example",
                "language": "Sample",
                "text": "li ta mus.",
                "translation": "My axe.",
                "locator": "p. 3",
                "basis": "source",
                "source_use": "passage",
                "evidence_refs": [ref],
            },
            {
                "kind": "quotation",
                "text": "li ta mus.",
                "locator": "p. 3",
                "basis": "source",
                "evidence_refs": [original],
            },
            {
                "kind": "paragraph",
                "claims": [
                    {
                        "text": "Sampling procedure.",
                        "basis": "source",
                        "source_use": "method",
                        "method_references": [url],
                    },
                ],
            },
        ],
    }
    response = call(host, ctx, "workspace.report.generate", report=document)
    report = read_report_preview(
        host.service,
        ctx.owner,
        ctx.research_id,
        response.data["value"]["report_id"],
        discussion=True,
        include_drafts=True,
        include_html=False,
    )
    example, quote, paragraph = report.narrative["blocks"]
    with host.service.database.session() as session:
        study = host.service.owned(session, ctx.owner, ctx.research_id)
        links = _Uses(session, study, report)
        assert links.at["upload", "upload-a"] == {example["id"], quote["id"]}
        # A later marginal note can concern a different reading of the same source.
        # No similarity search, no revival of a superseded edition and no full text.
        study.payload = {**study.payload, "files": [{"id": "upload-a", "sha256": "hash-a",
                                                      "filename": "a", "purpose": "data"}]}
        for note_id, series, version, digest in [
            ("old", "one", 1, "hash-a"), ("latest", "one", 2, "hash-a"),
            ("unrelated", "two", 1, "hash-b"),
        ]:
            session.add(StudyKnowledgeRow(
                id=note_id, research_id=study.id, kind="note", title=note_id,
                series=series, revision=version, created_at="2025", search_text="",
                payload={
                    "sources": [{"address": {"sha256": digest}}, {"address": {}}],
                    "statement": "unselected text" * 500,
                    "relations": [{"left": 0, "right": 1, "relation": "conflict",
                                   "basis": "The speakers disagree."}],
                },
            ))
        session.flush()
        check = draft_checks(session, study, report)
        (conflict,) = check["recorded_disagreements"]
        assert conflict["read"]["arguments"]["id"] == "latest"
        assert set(conflict["shared_source_paths"]) == {example["id"], quote["id"]}
        notes = audit(session, study, None, report, section="notes", offset=0, limit=3)
        assert {n["title"] for n in notes["items"]} == {"latest", "unrelated"}
        assert "unselected text" not in str(notes)
        result = trace(session, study, report, example["id"])
        method = trace(session, study, report, paragraph["claims"][0]["id"])
        assert trace(session, study, report, "title")["part"]["text"] == document["title"]
        with pytest.raises(NotFoundError):
            trace(session, study, report, paragraph["id"])
    assert result["part"]["translation"] == "My axe."
    requested = call(
        host,
        ctx,
        "workspace.report.read",
        reading="trace",
        report_id=report.id,
        claim_path=example["id"],
    )
    assert requested.data["value"] == result
    assert [x["claim_path"] for x in result["related"]] == [quote["id"]]
    assert "same_reading" in result["related"][0]["via"]
    (item,) = result["evidence"]
    assert item["reference"] == ref and item["source_reference"] == original
    assert item["reading_scope"] == "data_passage" and item["access"] == "owner_upload"
    assert item["location"]["page_start"] == 3
    read = item["read"]
    assert host.call(ctx, read["tool"], read["arguments"]).data["value"] == example["text"]
    (citation,) = method["evidence"]
    assert citation["reference"] == url and citation["access"] == "method_catalogue"
    assert "read" not in citation and citation["source"]["supports"]
    assert method["related"] == [] and method["results"] == []


@pytest.fixture
def archive(tools):  # noqa: F811
    identity = create(tools)["id"]
    with tools.service.database.session() as session:
        study = tools.service.owned(session, "alice", identity)

        def save(blocks, *, evidence=(), science=None, **annotations):
            draft = ReportDraft(title="Findings", blocks=blocks)
            doc = draft.model_dump(mode="json")
            report = ReportDiscussion(
                id="one-edition",
                research_id=identity,
                created_at="2026",
                publication="draft",
                title=draft.title,
                narrative=doc,
                **annotations,
            )
            materials = {
                "evidence": evidence,
                "science": science,
                "code_artifacts": [{"html": "sibling image" * 10000}],
            }
            session.add(
                ReportRow(
                    id=report.id,
                    research_id=identity,
                    payload={
                        "materials": materials,
                        "html": "not a reading" * 1000,
                    },
                )
            )
            session.flush()
            return report

        yield session, study, save


def test_long_article_has_separate_address_links_table_rows_and_related_pages(archive):
    session, study, save = archive
    report = save([
        *[{"kind": "heading", "title": f"{i} " + "文" * 180} for i in range(300)],
        {"kind": "table", "text": "Source observations", "columns": ["First"],
         "rows": [[str(i) + "x" * 200] for i in range(700)], "basis": "source",
         "source_refs": ["book"]},
        {"kind": "paragraph", "claims": [
            {"basis": "source", "source_refs": ["book"], "text": str(i)} for i in range(25)
        ]},
    ])
    common = audit(session, study, None, report, offset=0, limit=3)
    assert len(str(common)) < 4000
    assert common["outline"]["totals"]["headings"] == 300
    positions = audit(session, study, None, report, offset=299, limit=2, section="outline")
    assert positions["items"][0]["excerpt"].startswith("299 ")
    assert positions["next_read"]["arguments"]["offset"] == 301
    path = positions["items"][1]["read"]["arguments"]["claim_path"]
    first = trace(session, study, report, path)
    assert len(str(first)) < 6000
    assert first["total"] == 700 and len(first["part"]["rows"]) == 12
    assert first["next_read"]["arguments"]["offset"] == 12
    assert first["related_total"] == 25
    assert first["related_read"]["arguments"]["section"] == "related"
    last = trace(session, study, report, path, offset=697)
    assert len(last["part"]["rows"]) == 3 and "next_read" not in last
    related = trace(session, study, report, path, section="related", offset=24)
    assert len(related["related"]) == 1 and "part" not in related
    assert len(report.narrative["blocks"][300]["rows"]) == 700


def test_shared_work_does_not_merge_disjoint_readings_or_unsaved_refs(archive):
    session, study, save = archive
    report = save(
        [
            {
                "kind": "paragraph",
                "claims": [
                    {
                        "text": text,
                        "basis": "source",
                        "source_refs": [ref],
                        "source_use": "author_view",
                    }
                    for ref, text in [
                        ("a", "Author's claim."),
                        ("b", "Second passage."),
                        ("c", "Same title."),
                        ("d", "No reading."),
                    ]
                ],
            }
        ],
        evidence=[
            {
                "reference": ref,
                "tool": "literature.read",
                "reading_scope": "page_read",
                "value": {
                    "source": {"work_id": work, "title": "Study"},
                    "location": {"page": page},
                    "html": "not this",
                    "materials": {"evidence": ["hidden"]},
                },
            }
            for ref, work, page in [("a", "one", 10), ("b", "one", 12), ("c", "two", 10)]
        ],
    )
    a, b, _, d = report.narrative["blocks"][0]["claims"]
    result = trace(session, study, report, a["id"])
    assert result["related"] == [{"claim_path": b["id"], "via": ["same_work"]}]
    assert result["evidence"][0]["location"] == {"page": 10}
    assert "hidden" not in json.dumps(result)
    assert trace(session, study, report, d["id"])["evidence"] == [
        {"reference": "d", "unavailable": True}
    ]
    with pytest.raises(NotFoundError):
        trace(session, SimpleNamespace(id="other"), report, a["id"])
    with pytest.raises(InvalidInputError):
        trace(session, study, report.model_copy(update={"narrative": None}), a["id"])


def test_application_comparison_and_new_review_do_not_replace_frozen_claim(archive):
    session, study, save = archive
    first, second = "p_1111111111111111", "p_2222222222222222"
    selection = {"run_id": "run", "artifact_name": "table.csv"}
    record = {
        "id": "count",
        "kind": "evidence",
        "record_type": "finding",
        "text": "Original count",
        "qualification": "Selected areas",
        "evidence_refs": ["record-source#/data/value"],
        "question_uses": [
            {
                "record_id": "count",
                "question_id": key,
                "decision_id": key,
                "question": key,
                "scope_basis": "frozen",
                "scope_limit": scope,
                "decision": "apply",
                "reason": "Shared count",
                "origin": {"actor": "assistant"},
            }
            for key, scope in [("q1", "Within areas"), ("q2", "Other application")]
        ],
        "key_comparisons": [
            {
                "kind": "proportion",
                "scope": label,
                "caption": label,
                "outcome": "Recorded",
                "focal": {
                    "label": "All",
                    "numerator": selection,
                    "denominator": selection,
                    "numerator_count": 1,
                    "denominator_count": 4,
                    "rate": 0.25,
                },
            }
            for label in ["Not selected", "Chosen"]
        ],
    }
    report = save(
        [
            {
                "kind": "paragraph",
                "claims": [
                    {
                        "id": first,
                        "text": "A quarter.",
                        "basis": "program_fact",
                        "qualification": "Local",
                        "comparison_refs": [{"record_id": "count", "comparison_index": 1}],
                    },
                    {
                        "id": second,
                        "text": "Extrapolation.",
                        "basis": "inference",
                        "judgment_uses": [{"record_id": "count", "question_id": "q2"}],
                    },
                ],
            }
        ],
        records=[record],
        judgment_citations=[
            {"claim_path": path, "record_id": "count", "question_id": key, "decision_id": key}
            for path, key in [(first, "q1"), (second, "q2")]
        ],
        judgment_updates={
            first + ":count": {
                "claim_path": first,
                "question_id": "q1",
                "record_id": "count",
                "current_id": "new",
                "summary": "Recount",
                "reason": "Missing card",
            }
        },
        evidence_updates={first: [{"kind": "fact", "id": "new", "reason": "Correction"}]},
    )
    result = trace(session, study, report, first)
    assert result["part"]["qualification"] == "Local"
    assert "Not selected" not in json.dumps(result) and "Other application" not in json.dumps(
        result
    )
    (comparison,) = result["comparisons"]
    assert comparison["read"]["arguments"]["target"]["pointer"] == "/key_comparisons/1"
    assert comparison["scope"] == "Chosen" and comparison["focal"]["denominator"] == "4"
    (item,) = result["judgments"]
    assert item["application"]["scope_limit"] == "Within areas"
    assert item["finding"]["statement"] == record["text"]
    assert item["finding"]["reads"][0]["arguments"]["result_ref"] == record["evidence_refs"][0]
    assert item["update"]["current_id"] == "new"
    assert result["evidence_updates"][0]["reason"] == "Correction"
    assert "same_finding" in result["related"][0]["via"]
    assert "same_application" not in result["related"][0]["via"]
    assert "update" not in trace(session, study, report, second)["judgments"][0]


def test_table_cell_and_judgment_share_location_only_in_selected_application(archive):
    session, study, save = archive
    table, first, second = (f"p_{n:016d}" for n in range(3))
    target = {"kind": "code", "id": "one", "artifact_name": "count.csv", "row_indices": [5]}
    citation = {"record_id": "count", "decision_id": "d", "question_id": "q"}
    role = {
        "role": "limit",
        "decision_id": "d",
        "reason": "One observation missing",
        "origin": {"actor": "assistant"},
        "source": target,
    }
    report = save(
        [
            {
                "kind": "table",
                "id": table,
                "text": "Coverage",
                "columns": ["Complete?"],
                "rows": [["No"]],
                "basis": "program_fact",
                "evidence_refs": ["exact"],
            },
            {
                "kind": "paragraph",
                "claims": [
                    {"id": key, "text": "Interpretation", "basis": "inference"}
                    for key in (first, second)
                ],
            },
            {
                "kind": "visualization",
                "visualization_id": "map",
                "reading": "map",
                "object_keys": ["A"],
                "caption": "Subset",
            },
        ],
        evidence=[
            {
                "tool": "code.artifact",
                "reference": "exact",
                "value": False,
                "workbench_objects": [target],
            },
        ],
        records=[
            {
                "id": "count",
                "kind": "evidence",
                "text": "Partial coverage",
                "question_uses": [
                    {
                        **citation,
                        "origin": {"actor": "assistant"},
                        "scope_basis": "frozen",
                        "decision": "apply",
                        "reason": "Shared count",
                        "evidence_roles": [role],
                    }
                ],
            }
        ],
        judgment_citations=[
            {**citation, "claim_path": first},
            {**citation, "claim_path": second, "question_id": "other", "decision_id": "other"},
        ],
    )
    result = trace(session, study, report, table)
    assert result["related"] == [{"claim_path": first, "via": ["same_location"]}]
    assert result["evidence"][0]["value"] is False
    assert "application" not in trace(session, study, report, second)["judgments"][0]
    chart = trace(session, study, report, report.narrative["blocks"][-1]["id"])
    assert chart["figure_read"]["arguments"] == {
        "visualization_id": "map",
        "reading": "map",
        "object_keys": ["A"],
    }


def test_exact_result_diagnostics_and_caption_share_only_selected_estimate(archive):
    session, study, save = archive
    caption, sentence, other = (f"p_{n:016d}" for n in range(3))
    item = {
        "key": "estimate",
        "label": "Average",
        "position": 4,
        "kind": "rate",
        "fields": {"point": "p"},
        "values": {"point": 0.5},
        "scope": "Subset",
        "source": {
            "run_id": "run",
            "artifact_name": "est.csv",
            "row_indices": [6],
            "role": "original",
            "sha256": "saved",
        },
        "relations": [],
        "references": [
            {"url": "https://example.org", "citation": "Method", "supports": "Estimation"}
        ],
        "diagnostics": [{"affects": "interval", "severity": "warning", "message": "Wide"}],
    }
    report = save(
        [
            {
                "kind": "artifact",
                "id": caption,
                "name": "view.svg",
                "run_id": "run",
                "caption": "Estimated rate",
                "result_refs": ["saved"],
            },
            {
                "kind": "paragraph",
                "claims": [
                    {
                        "id": sentence,
                        "text": "Half.",
                        "basis": "program_fact",
                        "result_refs": ["saved"],
                    },
                    {"id": other, "text": "Another.", "basis": "program_fact"},
                ],
            },
        ],
        evidence=[{"reference": "saved", "tool": "code.artifact", "value": 0.5}],
        science={
            "results": [
                {
                    "run_id": "run",
                    "manifest": "values.science.json",
                    "item": item,
                    "uses": [caption, sentence],
                },
                {"run_id": "another", "item": {"not": "selected"}, "uses": [other]},
            ],
            "calculations": [
                {"run_id": "run", "unassigned": [
                    {"manifest": "values.science.json", "message": "Run caution"},
                    {"manifest": "unrelated.science.json", "message": "Unrelated manifest"},
                ]},
                {"run_id": "another", "unassigned": [{"message": "Unrelated"}]},
            ],
        },
    )
    result = trace(session, study, report, caption)
    assert result["figure_read"]["arguments"] == {"run_id": "run", "name": "view.svg"}
    assert result["evidence"][0]["value"] == 0.5
    (reading,) = result["results"]
    assert reading["read"]["arguments"]["result_keys"] == ["estimate"]
    assert reading["original"]["read"]["arguments"]["row_indices"] == [6]
    assert reading["diagnostics"][0]["message"] == "Wide"
    assert reading["references"][0]["supports"] == "Estimation"
    assert result["related"] == [{"claim_path": sentence, "via": ["same_reading", "same_result"]}]
    assert "Run caution" in json.dumps(result) and "Unrelated" not in json.dumps(result)
