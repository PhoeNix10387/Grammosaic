"""Candidate source scope and source-preserving first-question delivery."""

from copy import deepcopy
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.store import TaskResult
from grammosaic.assistant.variables.review import CandidateReview, review_groups
from grammosaic.research.evidence_readings import resolve
from grammosaic.research.workbench.state import CreateResearch
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_candidate_request_keeps_latest_request_separate_from_original_research_question():
    from types import SimpleNamespace

    from grammosaic.assistant.tasks.context import worker_context

    ctx = SimpleNamespace(
        research={"view": {}, "question": "Language and social life", "materials": []},
        results={},
        task_id="current",
        unknown_operations=set(),
    )
    latest = "Clusivity and principal subsistence; only find variable facts"
    view = worker_context(
        ctx,
        {},
        latest,
        None,
        {},
        [],
    )
    assert view["current_request"]["text"] == latest
    assert view["research_state"]["question"] == "Language and social life"
    assert ctx.research["question"] == "Language and social life"


def test_structured_delivery_joins_source_card_without_model_transcription(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    hit = tools.call(ctx, "variables.keyword", {"query": "inclusive exclusive"})
    assert all(
        item["card"]["database"] in {"grambank", "wals", "dplace"} for item in hit.data["items"]
    )
    read = tools.call(ctx, "variables.read", {"ids": ["grambank:GB028"]})
    before = deepcopy(ctx.results)
    from grammosaic.assistant.variables.batch import source_description

    groups = review_groups(
        [
            CandidateReview(
                concept="Clusivity",
                candidates=[
                    source_description("grambank:GB028", {"grambank:GB028": read.data["items"][0]})
                ],
            )
        ],
        ctx.results,
    )
    result = {"candidate_groups": [group.model_dump() for group in groups]}
    candidate = result["candidate_groups"][0]["candidates"][0]
    assert "candidate_reviews" not in result
    assert (
        TaskResult.model_validate({"candidate_groups": result["candidate_groups"]})
        .candidate_groups[0]
        .candidates[0]
        .source_summary
    )
    assert candidate["measurement_definition"] == read.data["items"][0]["definition"]
    assert candidate["card"] == {}
    assert candidate["interpretations"] == read.data["items"][0]["interpretations"]
    assert candidate["measurement"] == read.data["items"][0]["measurement"]
    assert candidate["read_status"] == "read"
    assert resolve(ctx.results, candidate["evidence_refs"][0]) == read.data["items"][0]
    assert not {"recommendation", "limitations", "mapping"} & candidate.keys()
    assert candidate["data_gaps"] == []
    assert candidate["match_note"].startswith("Requested concept: Clusivity; source field:")
    assert ctx.results == before
    assert tools.service.get("alice", study["id"])["materials"] == []


def test_search_only_cards_are_unread_and_foreign_or_duplicate_ids_are_rejected(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    tools.call(ctx, "variables.keyword", {"query": "inclusive exclusive"})

    def review(identity):
        return CandidateReview(
            concept="Clusivity",
            candidates=[
                {
                    "measurement_id": identity,
                    "source_summary": "The source title names clusivity.",
                }
            ],
        )

    group = review_groups([review("grambank:GB028")], ctx.results)[0]
    assert group.status == "partial"
    assert group.candidates[0].read_status == "unread"
    assert group.gaps == ["Full definition unread: grambank:GB028"]
    assert group.candidates[0].interpretations == []
    with pytest.raises(ValueError, match="unique issued"):
        review_groups([review("autotyp:Clusivity")], ctx.results)
    duplicate = review("grambank:GB028")
    duplicate.candidates.append(duplicate.candidates[0])
    with pytest.raises(ValueError, match="unique issued"):
        review_groups([duplicate], ctx.results)


def test_adjacent_cards_remain_separate_unread_and_recoverable(tools):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    search = tools.call(ctx, "variables.keyword", {"query": "inclusive exclusive pronoun"})
    tools.call(ctx, "variables.read", {"ids": ["grambank:GB028"]})
    adjacent_id = next(
        item["measurement"]["id"]
        for item in search.data["items"]
        if item["measurement"]["id"] != "grambank:GB028"
    )
    review = CandidateReview(
        concept="Clusivity",
        candidates=[{"measurement_id": "grambank:GB028", "source_summary": "Codes clusivity."}],
        adjacent_candidates=[
            {"measurement_id": adjacent_id, "source_summary": "Nearby source field; unexpanded."}
        ],
    )
    group = review_groups([review], ctx.results)[0]
    assert [c.measurement.id for c in group.candidates] == ["grambank:GB028"]
    assert group.candidates[0].read_status == "read"
    assert group.adjacent_candidates[0].read_status == "unread"
    assert group.adjacent_candidates[0].data_gaps == ["Full definition unread"]
    assert group.status == "available"
    assert group.gaps == []
    saved = TaskResult.model_validate({"candidate_groups": [group.model_dump()]})
    nearby = saved.candidate_groups[0].adjacent_candidates[0]
    assert resolve(ctx.results, nearby.evidence_refs[0])["card"] == nearby.card
    review.adjacent_candidates[0].measurement_id = "grambank:GB028"
    with pytest.raises(ValueError, match="unique issued"):
        review_groups([review], ctx.results)


def test_measurement_read_preserves_definition_codes_and_evidence_locations():
    from grammosaic.assistant.workflows.tool_feedback import compact
    from grammosaic.data.measurements.models import (
        Category,
        MeasurementDefinition,
        SourceBinding,
        SourceIdentity,
        SourceLocation,
        ValueDomain,
    )
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.data.measurements.store import content_reference

    source = SourceIdentity(source="synthetic", version="fixed")
    location = SourceLocation(source=source, table="parameters.csv", ordinal=1)
    definition = MeasurementDefinition(
        id="wals:sample",
        name="Original field",
        definition="Full field definition",
        object_kind="language",
        observation_unit="language",
        value_domain=ValueDomain(
            categories=[
                Category(code="sample-0", label="0-5%"),
                Category(code="sample-9", label="86-100%"),
                Category(code="sample-NA", label="Missing data"),
            ]
        ),
        evidence=[location],
        bindings=[
            SourceBinding(
                source=source,
                table="values.csv",
                object_fields=["Language_ID"],
                object_table="languages.csv",
                object_key_fields=["ID"],
                value_path=["Value"],
            )
        ],
    )
    interpretation = default_interpretation(definition)
    item = {
        "measurement": {"id": "wals:sample", "sha256": "original"},
        "definition": definition.model_dump(mode="json"),
        "measurement_ref": content_reference(definition).model_dump(mode="json"),
        "interpretations": [interpretation.model_dump(mode="json")],
        "interpretation_refs": [content_reference(interpretation).model_dump(mode="json")],
    }
    original = {
        "tool": "variables.read",
        "status": "ok",
        "result_ref": "result:original",
        "data": {"items": [item]},
    }
    before = deepcopy(original)
    shown = compact(original, candidate_read=True)["data"]["items"][0]
    from grammosaic.research.evidence_readings import resolve

    exact = resolve({original["result_ref"]: original}, shown["definition_ref"])
    assert exact == item
    assert resolve({original["result_ref"]: original}, shown["value_domain_ref"]) == item["definition"]["value_domain"]
    assert exact["definition"]["evidence"] == [location.model_dump(mode="json")]
    assert shown["definition"]["definition"] == item["definition"]["definition"]
    assert shown["interpretations"][0]["category_rules"] == item["interpretations"][0]["category_rules"]
    assert "card" not in shown and "semantics" not in shown
    assert original == before
    # Explicit original-source reads remain expandable without the measurement
    # reader injecting a duplicated source chapter into its public definition.
    expanded = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "result:expanded",
        "data": {"value": "Long original chapter with examples"},
    }
    assert compact(expanded, candidate_read=True) == expanded


def test_description_allows_scoped_applicability_but_not_unstructured_advice(tools):
    from pydantic import ValidationError

    from grammosaic.assistant.variables.review import CandidateDescription

    assert set(CandidateDescription.model_json_schema()["properties"]) == {
        "measurement_id",
        "source_summary",
        "applicability",
        "correspondence",
    }
    with pytest.raises(ValidationError):
        CandidateDescription.model_validate(
            {
                "measurement_id": "grambank:GB028",
                "source_summary": "Source description",
                "match_note": "Named construct",
                "reason": "Best measure",
                "mapping": "direct",
                "limitations": ["Samples overlap only partly"],
            }
        )


def test_normalized_descriptor_review_and_feedback_preserve_source_facts():
    from grammosaic.assistant.variables.discovery import definition
    from grammosaic.assistant.workflows.tool_feedback import compact

    descriptor = {
        "id": "dplace:BirdRichness",
        "database": "dplace",
        "variable_id": "BirdRichness",
        "name": "Number of coexisting bird species",
        "description": "Number of coexisting bird species.",
        "object_kind": "society",
        "dataset_id": "dplace-dataset-jenkins",
        "source_version": "fixed",
        "codes": [{"code_id": "unknown", "name": "Unknown", "description": "Unknown count"}],
    }
    item = {"measurement": {"id": descriptor["id"], "sha256": "original"}, "card": descriptor}
    result = {
        "tool": "variables.keyword",
        "status": "ok",
        "result_ref": "result:flat",
        "input": {"query": "bird richness"},
        "data": {"items": [item]},
    }
    before = deepcopy(result)
    review = CandidateReview(
        concept="Bird richness",
        candidates=[
            {
                "measurement_id": descriptor["id"],
                "source_summary": "Counts coexisting bird species.",
            }
        ],
    )
    candidate = review_groups([review], {"result:flat": result})[0].candidates[0]
    assert candidate.name == descriptor["name"]
    assert candidate.unit == "society"
    assert candidate.definition == descriptor["description"]
    assert candidate.card == descriptor
    assert candidate.read_status == "unread"
    shown = compact(result, candidate_read=True)["data"]["items"][0]
    assert shown["card"] == descriptor
    assert shown["card_evidence_ref"] == "result:flat#/data/items/0/card"
    expanded = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "result:expanded-flat",
        "input": {"result_ref": "result:flat#/data/items/0"},
        "data": {"value": item},
    }
    full = compact(expanded, candidate_read=True, result_lookup={"result:flat": result}.get)
    assert full["data"]["value"]["card"] == descriptor
    assert "search descriptor" in full["data"]["value"]["reading_note"]
    assert result == before
    assert definition({"definition": "Direct definition"}) == "Direct definition"


def test_missing_definition_gap_requires_an_actual_source_read(tools):
    identity = "wals:39A"
    reference = {"id": identity, "sha256": "original"}
    review = CandidateReview(
        concept="Sample",
        candidates=[{"measurement_id": identity, "source_summary": "Published sample field."}],
    )
    search = {
        "status": "ok",
        "tool": "variables.keyword",
        "result_ref": "result:search",
        "data": {
            "items": [
                {
                    "measurement": reference,
                    "card": {"id": identity, "name": "Sample", "object_kind": "language"},
                }
            ]
        },
    }
    unread = review_groups([review], {"result:search": search})[0].candidates[0]
    assert unread.data_gaps == ["Full definition unread"]
    read = {
        "status": "ok",
        "tool": "variables.read",
        "result_ref": "result:read",
        "data": {
            "items": [
                {
                    "measurement": reference,
                    "definition": {
                        **tools.service.source_measurement_reading(
                            "wals:39A"
                        ).measurement.model_dump(mode="json"),
                        "definition": "",
                    },
                }
            ]
        },
    }
    group = review_groups([review], {"result:search": search, "result:read": read})[0]
    inspected = group.candidates[0]
    assert inspected.measurement_definition.value_domain.categories
    assert group.status == "available"
    assert group.gaps == []
    assert inspected.data_gaps == ["Source definition not provided"]
    assert inspected.read_status == "read"
