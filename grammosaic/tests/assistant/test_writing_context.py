"""Current writing context preserves qualifications without replaying replaced claims."""

import json
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

from grammosaic.assistant.schema import strict_schema
from grammosaic.assistant.tasks.memory import MemoryRead, current_memory, directory, read_memory
from grammosaic.assistant.tasks.session import SessionPrompt
from grammosaic.research.choices import SaveRequirement
from grammosaic.research.claims import Claim
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.records import SaveResearchRecord, read, save
from grammosaic.research.report_content import ReportDraft
from tests.fixtures.assistant.native import current_frame, expanded_memory
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_claim_qualification_retains_empty_and_substantive_string_contract():
    claim = dict(text="A saved conditional finding", basis="inference", evidence_refs=[])
    for qualification in ("", "Only under the recorded sampling design."):
        report = ReportDraft(
            title="Saved finding",
            blocks=[{"kind": "paragraph", "claims": [{**claim, "qualification": qualification}]}],
        )
        assert report.blocks[0].claims[0].qualification == qualification
        common = report.blocks[0].claims[0].model_dump(include=set(Claim.model_fields))
        assert Claim.model_validate(common).qualification == qualification
    schema = strict_schema(ReportDraft.model_json_schema())["$defs"]["ReportClaim"]
    assert "qualification" in schema["required"]
    assert schema["properties"]["qualification"]["type"] == "string"
    assert "minLength" not in schema["properties"]["qualification"]
    optional = strict_schema(ReportDraft.model_json_schema(), require_all=False)
    claim_schema = optional["$defs"]["ReportClaim"]
    assert "qualification" not in claim_schema["required"]
    assert claim_schema["properties"]["qualification"]["default"] == ""
    unqualified = ReportDraft(title="Scope", blocks=[{"kind": "paragraph", "claims": [claim]}])
    assert unqualified.blocks[0].claims[0].qualification == ""


def test_superseded_directory_retains_original_object_and_detail_reader():
    entry = MemoryEntry(
        id="old",
        kind="evidence",
        title="Historical finding",
        summary="Replaced scientific explanation",
        text="Original full body",
        qualification="Original local condition",
        limitations=["Original uncertainty"],
        status="superseded",
        superseded_by="new",
        evidence_objects=[{"kind": "code", "id": "original-run", "artifact_name": "values.csv"}],
        targets=[{"kind": "analysis", "id": "analysis"}],
    )
    original = deepcopy(entry)
    projected = directory([entry], include_superseded_content=False)[0]
    assert projected["id"] == entry.id and projected["status"] == "superseded"
    assert projected["superseded_by"] == "new"
    assert projected["evidence_objects"] == [obj.model_dump(mode="json") for obj in entry.evidence_objects]
    assert projected["targets"] == [t.model_dump(mode="json") for t in entry.targets]
    assert projected["read"] == {
        "tool": "research.record.read",
        "arguments": {"record_id": entry.id},
    }
    assert {"summary", "qualification", "limitations", "text", "content"}.isdisjoint(projected)
    assert "summary" not in directory([entry])[0]
    assert directory([entry], include_superseded_content=True)[0]["summary"] == entry.summary
    assert entry == original


def test_same_turn_objection_withdrawal_updates_once_and_keeps_original_identity():
    finding = MemoryEntry(id="finding", kind="evidence", text="Conditional answer")
    objection = MemoryEntry(
        id="objection",
        kind="open_question",
        text="Check the source definition",
        judgment_kind="hypothesis",
        challenges_record_ids=[finding.id],
        reconsider_when="The source definition becomes available.",
    )
    frame = {"research_memory": {"entries": directory([finding, objection])}}
    prompt = SessionPrompt(frame, [], SimpleNamespace(catalogue=lambda: []))
    original = prompt.messages("Research guidance", [], [])
    withdrawn = objection.model_copy(update={"status": "superseded", "superseded_by": "withdrawal"})
    withdrawal = MemoryEntry(
        id="withdrawal",
        kind="decision",
        text="The objection is withdrawn after source reading",
        action="retire",
        supersedes=objection.id,
    )
    frame["research_memory"] = {
        "entries": directory([finding, withdrawn, withdrawal], include_superseded_content=False)
    }
    updated = prompt.messages("Research guidance", [], [])
    assert updated[: len(original)] == original
    delta = json.loads(updated[-1]["content"])["memory_update"]
    assert [entry["id"] for entry in delta["upsert"]] == ["withdrawal"]
    fields = delta["entry_updates"][objection.id]
    assert fields["replace"]["status"] == "superseded"
    assert fields["replace"]["superseded_by"] == withdrawal.id
    assert {"summary", "reconsider_when"} <= set(fields["remove"])
    assert "challenges_record_ids" not in fields["replace"]
    tombstone = next(
        entry
        for entry in current_frame(updated)["research_memory"]["entries"]
        if entry["id"] == objection.id
    )
    assert tombstone["challenges_record_ids"] == [finding.id]
    assert "summary" not in tombstone and "reconsider_when" not in tombstone
    assert tombstone["read_by_id"] is True
    assert expanded_memory(current_frame(updated)["research_memory"]) == frame["research_memory"]
    assert prompt.messages("Research guidance", [], []) == updated
    assert frame["research_memory"]["entries"][0]["status"] == "active"


def test_record_receipt_retains_scientific_conditions_and_actual_evidence_reader():
    from grammosaic.assistant.workflows.tool_feedback import compact

    entry = MemoryEntry(
        id="objection",
        kind="open_question",
        text="Full source argument",
        content="Full source argument",
        summary="The proposed explanation has no direct evidence yet.",
        qualification="Only a candidate explanation",
        limitations=["Definition not yet read"],
        judgment_kind="hypothesis",
        challenges_record_ids=["finding"],
        reconsider_when="Direct source evidence is available.",
        evidence_refs=["source:actual"],
    )
    result = {
        "tool": "research.record.save",
        "status": "ok",
        "result_ref": "receipt:actual",
        "data": {"value": entry.model_dump(mode="json")},
    }
    receipt = compact(result)
    value = receipt["data"]["value"]
    for field in (
        "qualification",
        "limitations",
        "challenges_record_ids",
        "reconsider_when",
        "evidence_refs",
    ):
        assert value[field] == entry.model_dump(mode="json")[field]
    assert "content" not in value and "text" not in value
    assert receipt["record_read"]["arguments"] == {"record_id": entry.id}
    assert receipt["detail_reads"]["content"]["arguments"] == {
        "result_ref": "receipt:actual#/data/value/content"
    }
    assert compact(result) == receipt
    assert result["data"]["value"]["content"] == entry.content


def test_correction_delta_replaces_old_prose_and_preserves_guidance_review_and_history(tools):
    ctx = begin(tools)

    def record(**changes):
        return save(
            tools.service,
            ctx.owner,
            ctx.research_id,
            SaveResearchRecord(
                operation_id=str(uuid4()),
                record_type="reason",
                title=changes.pop("title", "Interpretation"),
                summary=changes.pop("summary", "Original finding"),
                content=changes.pop("content", "Original scientific reasoning"),
                basis="inference",
                **changes,
            ),
        )

    old = record(qualification="Only the original measurement")
    dependent = record(
        title="Dependent assessment",
        summary="Assessment needing reassessment after a correction",
        qualification="Preserve this local condition",
        limitations=["Preserve this uncertainty"],
        related_record_ids=[old.id],
        concern={
            "question": "Is the interpretation supported?",
            "why_it_matters": "It determines the scope of the answer.",
            "status": "addressed",
            "conclusion_impact": "Limited to the original measurement.",
            "next_step_or_reason": "The original definition was read.",
        },
    )
    tools.service.save_requirement(
        ctx.owner,
        ctx.research_id,
        SaveRequirement(operation_id=str(uuid4()), text="Keep the categories distinct"),
    )
    frame = {"research_memory": current_memory(tools.service, ctx.owner, ctx.research_id, None, [])}
    prompt = SessionPrompt(frame, [], SimpleNamespace(catalogue=lambda: []))
    opening = prompt.messages("Research guidance", [], [])
    corrected = record(
        title="Correction",
        summary="Corrected finding",
        content="Corrected scientific reasoning",
        action="correct",
        supersedes=old.id,
    )
    frame["research_memory"] = current_memory(tools.service, ctx.owner, ctx.research_id, None, [])
    updated = prompt.messages("Research guidance", [], [])
    entries = {e["id"]: e for e in current_frame(updated)["research_memory"]["entries"]}
    assert "summary" not in entries[old.id] and "qualification" not in entries[old.id]
    assert entries[old.id]["status"] == "superseded"
    assert entries[old.id]["superseded_by"] == corrected.id
    assert entries[corrected.id]["summary"] == "Corrected finding"
    assert entries[corrected.id]["supersedes"] == old.id
    assert any(
        e.get("summary") == "Keep the categories distinct" and e["status"] == "active"
        for e in entries.values()
    )
    review = entries[dependent.id]
    assert review["status"] == "needs_review" and not review.get("review_reasons")
    (impact,) = review["pending_impacts"]
    assert impact["trigger_record_id"] == corrected.id
    assert impact["dependency_record_id"] == old.id
    assert review["qualification"] == dependent.qualification
    assert review["limitations"] == dependent.limitations
    assert review["concern"] == dependent.concern.model_dump(mode="json")
    delta = json.loads(updated[-1]["content"])["memory_update"]
    assert [entry["id"] for entry in delta["upsert"]] == [corrected.id]
    old_update = delta["entry_updates"][old.id]
    assert old_update["replace"]["status"] == "superseded"
    assert old_update["replace"]["superseded_by"] == corrected.id
    assert {"summary", "qualification"} <= set(old_update["remove"])
    dependent_update = delta["entry_updates"][dependent.id]
    assert dependent_update["replace"]["status"] == "needs_review"
    assert dependent_update["replace"]["pending_impacts"] == review["pending_impacts"]
    assert not {"qualification", "limitations", "concern"} & set(dependent_update["replace"])
    assert updated[: len(opening)] == opening

    # Explicitly discussing the old object keeps its identity and status, with
    # the complete historical explanation available through the existing readers.
    explicit = current_memory(
        tools.service,
        ctx.owner,
        ctx.research_id,
        None,
        [{"kind": "research_path", "value": {"node": {"record_id": old.id}}}],
    )
    assert entries[old.id]["read_by_id"] is True
    restored = expanded_memory(current_frame(updated)["research_memory"])
    assert next(e for e in explicit["entries"] if e["id"] == old.id) == next(
        e for e in restored["entries"] if e["id"] == old.id
    )
    historical = read(tools.service, ctx.owner, ctx.research_id, old.id)
    assert historical.status == "superseded"
    assert historical.content == old.content and historical.qualification == old.qualification
    with tools.service.database.session() as session:
        research = tools.service.owned(session, ctx.owner, ctx.research_id)
        current = read_memory(session, research, MemoryRead())
        history = read_memory(session, research, MemoryRead(include_superseded=True))
    assert old.id not in {e.id for e in current.entries}
    assert next(e for e in history.entries if e.id == old.id) == historical


def test_writing_index_only_names_the_search_passage_that_was_opened():
    from grammosaic.assistant.tasks.writing_sources import source_entries

    def item(title, passage):
        return {
            "source": {"work_id": title.lower(), "title": title},
            "context": {"hit": {"id": "exact-block", "source_text": passage}},
        }

    left, right = item("Left", "Unread original text"), item("Right", "Verified passage")
    search = {
        "tool": "literature.keyword", "status": "ok", "data": {"items": [left, right]}
    }
    metadata = {
        "tool": "evidence.result",
        "status": "ok",
        "input": {"result_ref": "result:search#/data/items/0/context/hit/id"},
        "data": {"value": "exact-block"},
    }
    ref = "result:search#/data/items/1/context"
    opening = {
        "tool": "evidence.result", "status": "ok", "input": {"result_ref": ref},
        "data": {"value": right["context"]},
    }
    sources = source_entries(
        {"result:search": search, "result:metadata": metadata, "result:opened": opening}
    )
    assert list(sources) == [ref]
    assert sources[ref]["available_for_writing"] is True
    assert sources[ref]["source"]["title"] == "Right"
    assert sources[ref]["read"]["arguments"] == {"result_ref": ref}
    assert "Verified passage" not in str(sources)

def test_adopted_source_remains_citable_without_its_parent_in_the_turn(tools, monkeypatch):
    from grammosaic.assistant.workflows.runner import ResearchAgent

    context = begin(tools)
    root = "result:edition-a"
    ref = root + "#/data/items/0"
    source = {
        "tool": "variables.source", "status": "ok", "result_ref": root,
        "data": {"items": [{
            "measurement": {"id": "measure:a"},
            "source_details": {
                "source": {"database": "wals"},
                "bibliography": {"title": "Source A", "url": "https://example.org/edition-a"},
                "section": {"section_id": "para-7", "text": "Words from the selected edition."}
            },
        }]},
    }
    context.results["result:located"] = {
        "result_ref": "result:located", "status": "ok", "tool": "evidence.result",
        "input": {"result_ref": ref}, "data": {"value": source["data"]["items"][0]},
    }
    calls = []

    def lookup(ctx, key):
        assert ctx is context and key == root
        calls.append(key)
        return source

    monkeypatch.setattr(tools, "saved_result", lookup)
    agent = ResearchAgent(tools, context)
    assert not agent.evidence_index()[0].get("available_for_writing") and not calls
    first = agent.evidence_index(adopted_sources={ref})[0]
    assert first["available_for_writing"]
    descriptor = first["citation"]
    assert descriptor["source_ref"] == ref and descriptor["scope"] == "published_source_text"
    assert descriptor["location"]["section_id"] == "para-7"
    assert descriptor["bibliography"] == ["Source A", "https://example.org/edition-a"]
    assert "Words from the selected edition." not in json.dumps(descriptor)
    assert agent.evidence_index(adopted_sources={ref})[0] == first
    assert calls == [root]


def test_report_citation_requires_actual_selected_wording_not_the_neighbour_or_title():
    from grammosaic.assistant.tasks.writing_sources import located_writing_source

    root = "result:sources"
    docs = [{"measurement": {"id": str(i)}, "source_details": {
        "bibliography": {"title": f"Source {i}", "url": f"https://example.org/{i}"},
        "section": {"text": f"Words of edition {i}."},
    }} for i in range(2)]
    data = {"tool": "variables.source", "status": "ok", "result_ref": root, "data": {"items": docs}}
    lookup = {root: data}.get
    assert not located_writing_source(root, lookup)
    title = root + "#/data/items/1/source_details/bibliography/title"
    assert not located_writing_source(title, lookup)
    descriptor = located_writing_source(root + "#/data/items/1", lookup)["citation"]
    assert "https://example.org/1" in descriptor["bibliography"]
    assert "https://example.org/0" not in descriptor["bibliography"]
