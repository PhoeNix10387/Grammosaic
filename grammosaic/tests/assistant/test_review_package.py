"""Saved evidence supports inspection, not automatic scientific assessment."""

import json
from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.review import build_review, export_review, render_review
from scripts.check.assistant_review import main

VERSIONS = {"literature": "lit-old", "variables": "var-old", "public_export": "pub-old"}


def saved():
    return {
        "task": {
            "id": "t1",
            "version": 2,
            "research_id": "r1",
            "question": "Does X measure Y?",
            "resources": dict(VERSIONS),
            "result": {
                "search_plan": {"branches": [{"queries": ["X Y"]}]},
                "candidate_groups": [
                    {
                        "candidates": [
                            {
                                "name": "X",
                                "definition": "Published X",
                                "mapping": "proxy",
                                "limitations": ["Different unit"],
                                "evidence_refs": ["result:a#/data/content/hit/source_text"],
                            }
                        ]
                    }
                ],
            },
        },
        "artifacts": {
            "result:a": {
                "result_ref": "result:a",
                "research_id": "r1",
                "tool": "literature.read",
                "status": "ok",
                "resource_versions": dict(VERSIONS),
                "input": {"query": "X Y"},
                "data": {
                    "source": {"title": "Saved source"},
                    "content": {
                        "hit": {
                            "identity": "h1",
                            "source_text": "A saved passage",
                            "precision": "block",
                            "limitations": ["OCR uncertainty"],
                        },
                        "adjacent_blocks": [{"identity": "a1", "text": "Neighbor context"}],
                        "reading_span": {"identity": "s1", "omitted_text_fields": ["source_text"]},
                        "chunks": [{"identity": "c1"}],
                        "deferred_unit_ids": ["d1"],
                    },
                },
            }
        },
        "events": [],
    }


def test_extract_saved_candidate_passages_and_no_precision_upgrade():
    payload = saved()
    original = deepcopy(payload)
    report, annotations = build_review(payload)
    assert payload == original
    assert report["question"] == payload["task"]["question"]
    assert report["candidates"][0]["definition_status"] == "saved_definition"
    blocks = {item["saved"].get("identity"): item for item in report["passages"]}
    assert blocks["h1"]["body_status"] == blocks["a1"]["body_status"] == "saved_body"
    assert blocks["s1"]["body_status"] == blocks["c1"]["body_status"] == "unread"
    assert blocks["d1"]["body_status"] == "unread"
    assert blocks["h1"]["saved"]["precision"] == "block"
    assert blocks["h1"]["source"]["title"] == "Saved source"
    assert blocks["h1"]["saved"]["limitations"] == ["OCR uncertainty"]
    assert report["references"][0]["locator_status"] == "saved_value_located"
    assert report["references"][0]["source_support"] == "not_assessed"
    assert "Neighbor context" in render_review(report)
    annotations["items"][0]["relevance"] = "useful"
    assert annotations["items"][0]["source_support"] is None
    assert report["candidates"][0]["saved"]["mapping"] == "proxy"
    assert report["saved_input"] == original


def test_missing_definition_body_refs_and_versions_are_gaps():
    payload = saved()
    candidate = payload["task"]["result"]["candidate_groups"][0]["candidates"][0]
    candidate.pop("definition")
    candidate["evidence_refs"] = []
    payload["task"]["resources"] = {}
    artifact = payload["artifacts"]["result:a"]
    artifact["resource_versions"] = {}
    artifact["data"]["content"] = {"identity": "unread", "search_text": "Retrieval rendering"}
    report, _ = build_review(payload)
    assert report["candidates"][0]["definition_status"] == "unread"
    assert report["passages"][0]["body_status"] == "unread"
    assert len([g for g in report["gaps"] if "resource version missing" in g]) == 6
    assert any("Candidate evidence references missing" in g for g in report["gaps"])


def test_wrong_versions_identity_and_broken_references_retained():
    payload = saved()
    artifact = payload["artifacts"]["result:a"]
    artifact["resource_versions"]["literature"] = "wrong"
    candidate = payload["task"]["result"]["candidate_groups"][0]["candidates"][0]
    candidate["evidence_refs"] += [
        "result:missing",
        "result:a#/missing",
        'source:{"release":"old"}',
    ]
    report, _ = build_review(payload)
    assert any("Resource version mismatch" in g for g in report["gaps"])
    assert sum(r["locator_status"] == "unresolved" for r in report["references"]) == 3
    artifact["result_ref"] = "result:wrong"
    artifact["research_id"] = "other"
    report, _ = build_review(payload)
    assert all(r["locator_status"] == "unresolved" for r in report["references"])
    assert any("research identity" in g for g in report["gaps"])


def test_unsuccessful_and_missing_read_bodies_are_unread():
    payload = saved()
    artifact = payload["artifacts"]["result:a"]
    artifact["status"] = "error"
    report, _ = build_review(payload)
    assert all(p["body_status"] == "unread" for p in report["passages"])
    artifact["data"] = None
    report, _ = build_review(payload)
    assert report["passages"][0]["body_status"] == "unread"


def test_export_isolated_and_never_overwrites(tmp_path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    source = runtime / "saved.json"
    source.write_text(json.dumps(saved()))
    before = source.read_bytes()
    output = runtime / "review-v1"
    export_review(source, output, runtime)
    assert sorted(p.name for p in output.iterdir()) == [
        "annotations.json",
        "review.json",
        "review.md",
    ]
    annotation = output / "annotations.json"
    annotation.write_text("human work")
    with pytest.raises(ValueError, match="already exists"):
        export_review(source, output, runtime)
    assert annotation.read_text() == "human work"
    assert source.read_bytes() == before
    with pytest.raises(ValueError, match="runtime_root"):
        export_review(source, tmp_path / "outside", runtime)
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(saved()))
    with pytest.raises(ValueError, match="runtime_root"):
        export_review(outside, runtime / "other", runtime)
    (runtime / "escape").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="runtime_root"):
        export_review(source, runtime / "escape" / "package", runtime)
    assert not (tmp_path / "package").exists()


def test_cli_uses_configured_runtime_only(tmp_path, monkeypatch):
    monkeypatch.setenv("GRAMMOSAIC_RUNTIME_ROOT", str(tmp_path / "runtime"))
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    source = runtime / "saved.json"
    source.write_text(json.dumps(saved()))
    assert main(["--input", str(source), "--output", str(runtime / "package")]) == 0
    with pytest.raises(SystemExit) as error:
        main(["--input", str(source), "--output", str(tmp_path / "outside")])
    assert error.value.code == 2


def test_invalid_input_has_no_output_side_effects(tmp_path):
    source = tmp_path / "bad.json"
    source.write_text('{"task": {}, "artifacts": []}')
    with pytest.raises(ValueError, match="artifacts"):
        export_review(source, tmp_path / "package", tmp_path)
    assert not (tmp_path / "package").exists()


def test_empty_context_and_nested_full_result_paths():
    payload = saved()
    artifact = payload["artifacts"]["result:a"]
    content = artifact["data"]["content"]
    content["adjacent_blocks"] = [{}]
    artifact["data"] = {"value": artifact["data"]}
    candidate = payload["task"]["result"]["candidate_groups"][0]["candidates"][0]
    candidate["evidence_refs"] = ["result:a#/data/value/content/hit/source_text"]
    report, _ = build_review(payload)
    context = next(p for p in report["passages"] if p["path"].endswith("/adjacent_blocks/0"))
    assert context["body_status"] == "unread"
    assert context["path"].startswith("/data/value/content")
    assert report["references"][0]["locator_status"] == "saved_value_located"


def test_judgments_are_local_and_do_not_duplicate_candidate_containers():
    payload = saved()
    result = payload["task"]["result"]
    result["claims"] = [
        {
            "id": "claim1",
            "text": "Agent claim",
            "basis": "source",
            "evidence_refs": ["result:a"],
            "qualifications": ["Needs review"],
        }
    ]
    result["candidate_groups"][0]["gaps"] = ["More evidence needed"]
    candidate = result["candidate_groups"][0]["candidates"][0]
    candidate["measurement"] = {"id": "measure1"}
    candidate["card"] = {"large_source_payload": "Must remain only in original/candidate record"}
    report, _ = build_review(payload)
    judgments = report["agent_judgments_and_limitations"]
    assert all(
        not {"claims", "candidate_groups", "candidates", "card", "definition"}.intersection(
            item["saved"]
        )
        for item in judgments
    )
    claim = next(item for item in judgments if item["subject"].get("id") == "claim1")
    assert claim["saved"]["text"] == "Agent claim"
    mapping = next(item for item in judgments if item["subject"].get("name") == "X")
    assert mapping["subject"]["measurement"] == {"id": "measure1"}
    assert mapping["saved"]["mapping"] == "proxy"
    assert report["saved_input"] == payload


def test_readable_prose_and_quote_preserve_locators_and_escape_source_markup():
    payload = saved()
    candidate = payload["task"]["result"]["candidate_groups"][0]["candidates"][0]
    candidate["measurement"] = {"id": "measure1"}
    candidate["definition"] = "Full first paragraph.\n\nSecond paragraph with ``` and <script>."
    candidate["limitations"] = ["Saved ``` marker"]
    payload["artifacts"]["result:q"] = {
        "tool": "literature.quote",
        "status": "ok",
        "result_ref": "result:q",
        "research_id": "r1",
        "resource_versions": dict(VERSIONS),
        "data": {
            "value": {
                "text": "Quoted passage.\n```\n# source heading\n<script>",
                "unit_id": "unit1",
                "start": 10,
                "end": 70,
                "file_sha256": "original-file-hash",
                "precision": "block",
                "limitations": ["OCR uncertainty"],
            }
        },
    }
    report, _ = build_review(payload)
    quote = next(item for item in report["passages"] if item["artifact_ref"] == "result:q")
    assert quote["body_status"] == "saved_body"
    assert quote["saved"] == payload["artifacts"]["result:q"]["data"]["value"]
    assert quote["source_support"] == "not_assessed"
    markdown = render_review(report)
    assert "### Candidate 1: X" in markdown and "ID: measure1" in markdown
    assert "> Full first paragraph" in markdown and "> Second paragraph" in markdown
    assert "> Quoted passage" in markdown
    assert "&lt;script&gt;" in markdown and "<script>" not in markdown
    assert "\n```\n# source heading" not in markdown
    assert "````json" in markdown
    assert '"precision": "block"' in markdown and '"start": 10' in markdown
