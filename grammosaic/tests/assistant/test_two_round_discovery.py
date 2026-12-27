"""Bounded discovery with saved-source facts and synthetic strict responses; no model loading."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.store import StartTask, TaskResult, TaskStore
from grammosaic.assistant.tools.contracts import ToolError, ToolResult
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.variables.batch import (
    SearchQuery,
    publish_screening,
    recall_candidates,
    screening_schema,
)
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.runner import ResearchAgent
from grammosaic.assistant.workflows.tool_feedback import compact
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401

QUERIES = [
    SearchQuery(
        concept="Clusivity", natural_language="inclusive exclusive pronouns", keywords="clusivity"
    ),
    SearchQuery(
        concept="Subsistence", natural_language="dominant subsistence", keywords="subsistence"
    ),
]


def card(identity, definition):
    return {
        "measurement": {"id": identity, "sha256": "saved-hash-" + identity},
        "card": {
            "id": identity,
            "variable_id": identity.partition(":")[2],
            "database": identity.partition(":")[0],
            "name": identity,
            "object_kind": "society" if identity.startswith("dplace:") else "language",
        },
        "source_definition": definition,
        "matches": [
            {
                "channel": "definition",
                "relation": "direct_definition",
                "excerpt": definition,
                "read": {"tool": "variables.read", "arguments": {"ids": [identity]}},
            }
        ],
    }


def measurement_item(item):
    from grammosaic.data.measurements.models import (
        Category,
        MeasurementDefinition,
        SourceBinding,
        SourceIdentity,
        ValueDomain,
    )
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.data.measurements.store import content_reference

    card = item["card"]
    identity = item["measurement"]["id"]
    definition = MeasurementDefinition(
        id=identity,
        name=card["name"],
        definition=item["source_definition"],
        object_kind=card["object_kind"],
        observation_unit=card["object_kind"],
        value_domain=ValueDomain(
            categories=[
                Category(
                    code="equal",
                    label="Two or more sources",
                    description="Two or more sources contribute equally",
                )
            ] if item.get("has_source_categories", True) else []
        ),
        bindings=[
            SourceBinding(
                source=SourceIdentity(source=card["database"], version="synthetic"),
                table="values.csv",
                object_fields=["Object_ID"],
                object_table="objects.csv",
                object_key_fields=["ID"],
                value_path=["Value"],
            )
        ],
    )
    reading = default_interpretation(definition)
    return {
        "measurement": item["measurement"],
        "definition": definition.model_dump(mode="json"),
        "measurement_ref": content_reference(definition).model_dump(mode="json"),
        "interpretations": [reading.model_dump(mode="json")],
        "interpretation_refs": [content_reference(reading).model_dump(mode="json")],
    }


class Replay:
    def __init__(self):
        self.ctx = SimpleNamespace(owner="owner", research_id="research", results={})
        self.cards = [
            card("wals:39A", "Independent pronoun distinction"),
            card("dplace:EA042", "Dominant mode of subsistence"),
        ]
        self.calls, self.models, self.events = [], [], []
        self.blocked = None
        self.bad_pick = None

    def check(self, ctx):
        if self.blocked:
            raise ToolFailure(self.blocked, "Stopped or changed")

    def source_read(self, ctx, name, args):
        return self.call(ctx, name, args)

    def call(self, ctx, name, args):
        self.check(ctx)
        self.calls.append((name, args))
        if name == "variables.read":
            items = [
                measurement_item(item)
                for item in self.cards
                if item["measurement"]["id"] in args["ids"]
            ]
        else:
            source = self.cards[1 if "subsistence" in args["query"] else 0]
            items = [{key: value for key, value in source.items() if key != "source_definition"}]
        response = ToolResult(
            tool=name,
            input=args,
            status="ok",
            research_id="research",
            resource_versions={"variables": "saved-version"},
            data={"items": deepcopy(items)},
            result_ref=f"result:read-{len(self.calls)}",
        )
        ctx.results[response.result_ref] = response.model_dump()
        return response

    def emit(self, kind, value):
        self.check(self.ctx)
        self.events.append((kind, deepcopy(value)))
        return True


def recall(r, queries=QUERIES):
    return recall_candidates(r, r.ctx, "Clusivity and subsistence", queries, r.emit)


def read_selected(replay, observed):
    return replay.call(
        replay.ctx,
        "variables.read",
        {"ids": [item["measurement"]["id"] for item in observed["candidates"]]},
    )


def selection(batch, picks=None):
    return {
        "batch": batch,
        "text": "Review the original coding in the cards.",
        "groups": [
            {
                "group": i,
                "candidates": picks
                if i == 1 and picks is not None
                else [{"candidate": i, "correspondence": "direct"}],
            }
            for i in (1, 2)
        ],
    }


def test_host_stages_keep_source_values_without_model_calls():
    r = Replay()
    observed = recall(r)
    for candidate, item in zip(observed["candidates"], r.cards, strict=True):
        assert candidate["measurement"] == item["measurement"]
        assert candidate["card"] == item["card"]
        assert "definition" not in candidate
        assert "reading_note" not in candidate
    read_selected(r, observed)
    result = publish_screening(r, r.ctx, selection(observed["batch"]), r.emit)
    assert [call[0] for call in r.calls] == ["variables.semantic"] * 2 + ["variables.read"]
    assert all(args["rerank"] is True for name, args in r.calls if name == "variables.semantic")
    assert all("card" not in c for g in result["candidate_groups"] for c in g["candidates"])
    saved = r.ctx._discovery_batches[observed["batch"]]["published"]
    assert [g["candidates"][0]["measurement_definition"] for g in saved["candidate_groups"]] == [
        measurement_item(item)["definition"] for item in r.cards
    ]
    assert result["delivery"]["status"] == "complete"
    TaskResult.model_validate(r.ctx._discovery_batches[observed["batch"]]["published"], strict=True)


def test_explicitly_read_measurement_can_be_added_to_bag_without_another_source_read(
    tools, monkeypatch
):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=ctx.research["version"],
            question="Discover a source variable and save its original measurement.",
        ),
    )
    store.write(task["id"], task["generation"], "progress", {}, status="running")
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    identity = "wals:39A"
    search_hit = tools.variable_hit(tools.evidence.card(identity))
    original_read = tools.source_read
    source_reads = []

    def source_read(context, name, arguments):
        source_reads.append(name)
        if name == "variables.read":
            return original_read(context, name, arguments)
        assert name in {"variables.keyword", "variables.semantic"}
        return ToolResult(
            tool=name,
            input=arguments,
            status="ok",
            research_id=ctx.research_id,
            data={
                "items": [
                    measurement_item(search_hit)
                    if name == "variables.read"
                    else deepcopy(search_hit)
                ]
            },
            result_ref="result:" + name,
        )

    monkeypatch.setattr(tools, "source_read", source_read)
    observed = recall_candidates(
        tools, ctx, "Recall the original clusivity variable", QUERIES[:1], lambda *_args: True
    )
    candidate = observed["candidates"][0]
    assert all(value["tool"] != "variables.read" for value in ctx.results.values())
    original = tools.source_read(
        ctx,
        **{
            "name": candidate["definition_read"]["tool"],
            "arguments": candidate["definition_read"]["arguments"],
        },
    ).model_dump()
    assert candidate["measurement"] == original["data"]["items"][0]["measurement"]
    assert candidate["candidate"] == 1
    assert observed["retrieval_paths"][0]["ranking"][0]["candidate"] == 1
    assert "definition" not in candidate
    handles = EvidenceHandles()
    handles.register(original)
    locator = handles.encode(original["result_ref"] + "#/data/items/0")
    assert locator == "E1.definition1"
    expanded = call(tools, ctx, "evidence.result", result_ref=handles.decode(locator)).model_dump()
    assert expanded["data"]["value"] == original["data"]["items"][0]
    shown = compact(expanded, candidate_read=True)["data"]["value"]
    assert shown["definition"] == original["data"]["items"][0]["definition"]
    assert "card" not in shown

    def unexpected_read(*_args, **_kwargs):
        pytest.fail("Adoption must consume the issued measurement without another source read")

    monkeypatch.setattr(tools, "source_read", unexpected_read)
    tools.tools["variables.read"] = replace(tools.tools["variables.read"], handler=unexpected_read)
    added = tools.call(ctx, "workspace.bag.add", {"variables": [candidate["measurement"]]})
    assert added.status == "ok", added.error
    research = tools.service.get(ctx.owner, ctx.research_id)
    assert research["materials"][0]["measurement"] == candidate["measurement"]
    assert research["bag"] == [research["materials"][0]["id"]]
    assert source_reads == ["variables.semantic", "variables.read"]
    agent = ResearchAgent(tools, ctx)
    for status, expected in (("complete", "partial"), ("blocked", "blocked")):
        final = agent.with_discovery({"delivery": {"status": status, "items": []}})
        assert final["delivery"]["status"] == expected
        assert final["candidate_groups"][0]["status"] == "partial"
        assert final["delivery"]["items"][0]["state"] == "missing"


def test_search_feedback_exposes_candidates_without_embedding_an_instruction_document():
    from grammosaic.assistant.skills.registry import SkillRegistry

    replay = Replay()
    observed = recall(replay)
    assert observed["candidates"]
    assert "instruction" not in observed
    assert "guidance" not in observed
    assert observed["review_guidance"]["skill"] == "materials"
    assert observed["review_guidance"]["part"] == "discovery"
    assert "content" not in observed["review_guidance"]
    # Knowledge remains independently discoverable and readable, rather than
    # becoming repeated text inside every candidate response.
    skills = SkillRegistry()
    entry = next(item for item in skills.catalogue() if item["id"] == "materials")
    assert entry["part_summaries"]["discovery"].strip()
    assert skills.load("materials", "discovery")["content"].strip()


def test_duplicate_query_paths_share_one_retrieval_and_preserve_order():
    r = Replay()
    observed = recall(r, [*QUERIES, QUERIES[0]])
    assert len(r.calls) == 2
    assert len(observed["retrieval_paths"]) == 2
    assert observed["retrieval_paths"][0]["ranking"][0]["ranks"] == {"retrieval": 1}


@pytest.mark.parametrize("all_failed", [False, True])
def test_retrieval_failure_keeps_available_cards_and_explicit_gaps(all_failed):
    r = Replay()
    read = r.source_read

    def unavailable(ctx, name, arguments):
        result = read(ctx, name, arguments)
        if name == "variables.semantic" or (all_failed and name == "variables.keyword"):
            return result.model_copy(
                update={
                    "status": "error",
                    "data": None,
                    "error": ToolError(code="service_unavailable", message="GPU unavailable"),
                }
            )
        return result

    r.source_read = unavailable
    observed = recall(r)
    if all_failed:
        result = r.ctx._discovery_batches[observed["batch"]]["published"]
        assert not observed["candidates"]
    else:
        assert len(observed["candidates"]) == 2
        assert observed["retrieval_paths"][0]["ranking"][0]["ranks"] == {"retrieval": 1}
        assert observed["retrieval_paths"][0]["errors"][0]["message"] == "GPU unavailable"
        read_selected(r, observed)
        result = publish_screening(r, r.ctx, selection(observed["batch"]), r.emit)
    assert result["delivery"]["status"] == "partial"
    assert all(g["status"] == "partial" and g["gaps"] for g in result["candidate_groups"])
    TaskResult.model_validate(r.ctx._discovery_batches[observed["batch"]]["published"], strict=True)


@pytest.mark.parametrize(
    "bad",
    [
        [{"candidate": 999, "correspondence": "direct"}],
        [{"candidate": 1, "correspondence": "direct"}] * 2,
    ],
)
def test_invalid_selection_preserves_pending_cards(bad):
    r = Replay()
    observed = recall(r)
    read_selected(r, observed)
    with pytest.raises(ValueError, match="unknown or duplicate"):
        publish_screening(r, r.ctx, selection(observed["batch"], bad), r.emit)
    assert all(
        value["status"] == "partial" for kind, value in r.events if kind == "candidate_group"
    )


@pytest.mark.parametrize("code", ["cancelled", "stale_version"])
def test_stop_or_changed_sources_reject_late_screening(code):
    r = Replay()
    observed = recall(r)
    r.blocked = code
    with pytest.raises(ToolFailure) as error:
        publish_screening(r, r.ctx, selection(observed["batch"]), r.emit)
    assert error.value.code == code
    assert all(
        value["status"] == "partial" for kind, value in r.events if kind == "candidate_group"
    )


def test_no_matches_returns_observations_without_forcing_a_final_response():
    r = Replay()
    original = r.call

    def empty(ctx, name, args):
        return original(ctx, name, args).model_copy(
            update={"status": "no_matches", "data": {"items": []}}
        )

    r.call = empty
    observed = recall(r)
    assert not observed["candidates"]
    assert all(group["status"] == "no_matches" for group in observed["candidate_groups"])
    assert all(name != "variables.read" for name, _ in r.calls)


def test_failed_semantic_reader_exposes_partial_lexical_path():
    r = Replay()
    original = r.call

    def failed(ctx, name, args):
        if name == "variables.semantic":
            return ToolResult(
                tool=name,
                input=args,
                status="error",
                research_id="research",
                error={"code": "service_unavailable", "message": "Unavailable"},
            )
        return original(ctx, name, args)

    r.call = failed
    observed = recall(r)
    assert all(
        path["errors"][0]["code"] == "service_unavailable" for path in observed["retrieval_paths"]
    )
    assert [name for name, _ in r.calls] == [
        "variables.keyword",
        "variables.keyword",
    ]
    assert all(value["gaps"] for kind, value in r.events if kind == "candidate_group")
    read_selected(r, observed)
    published = publish_screening(r, r.ctx, selection(observed["batch"]), r.emit)
    assert published["delivery"]["status"] == "partial"
    assert all(
        group["status"] == "partial" and group["gaps"] == ["variables.semantic: Unavailable"]
        for group in published["candidate_groups"]
    )


def test_cross_query_classification_preserves_retrieval_provenance():
    r = Replay()
    observed = recall(r)
    read_selected(r, observed)
    result = publish_screening(
        r,
        r.ctx,
        selection(observed["batch"], [{"candidate": 2, "correspondence": "adjacent"}]),
        r.emit,
    )
    cross = result["candidate_groups"][0]["adjacent_candidates"][0]
    assert cross["measurement"] == r.cards[1]["measurement"]
    assert "card" not in cross
    cross = r.ctx._discovery_batches[observed["batch"]]["published"]["candidate_groups"][0][
        "adjacent_candidates"
    ][0]
    assert cross["measurement_definition"] == measurement_item(r.cards[1])["definition"]
    assert cross["matched_queries"] == [QUERIES[1].natural_language, QUERIES[1].keywords]
    assert cross["evidence_refs"]


def test_multiple_batches_preserve_independent_handles_and_original_reads():
    r = Replay()
    first = recall(r)
    read_selected(r, first)
    r.cards[0]["measurement"]["sha256"] = "changed-card"
    r.cards[0]["source_definition"] = "New definition"
    second = recall(r)
    read_selected(r, second)
    schema = screening_schema()
    assert schema["properties"]["batch"]["type"] == "string"
    assert "enum" not in schema["properties"]["batch"]
    original = publish_screening(r, r.ctx, selection(first["batch"]), r.emit)
    updated = publish_screening(r, r.ctx, selection(second["batch"]), r.emit)
    assert (
        original["candidate_groups"][0]["candidates"][0]["measurement"]["sha256"] != "changed-card"
    )
    assert (
        updated["candidate_groups"][0]["candidates"][0]["measurement"]["sha256"] == "changed-card"
    )
    assert (
        original["candidate_groups"][0]["branch"]["id"]
        != updated["candidate_groups"][0]["branch"]["id"]
    )
    assert len(r.calls) == 6


def test_screening_requires_each_actual_group_once_and_known_batch():
    r = Replay()
    observed = recall(r)
    value = selection(observed["batch"])
    value["groups"][1] = value["groups"][0]
    with pytest.raises(ValueError, match="each issued group"):
        publish_screening(r, r.ctx, value, r.emit)
    value["batch"] = "unknown"
    with pytest.raises(ValueError, match="unknown retrieval batch"):
        publish_screening(r, r.ctx, value, r.emit)


def test_unscreened_read_cards_remain_partial_in_final_delivery():
    r = Replay()
    observed = recall(r)
    state = r.ctx._discovery_batches[observed["batch"]]
    assert "published" not in state
    pending = state["pending"]
    TaskResult.model_validate(pending, strict=True)
    assert pending["delivery"]["status"] == "partial"
    assert all(item["state"] == "missing" for item in pending["delivery"]["items"])
    assert all(item["evidence_refs"] for item in pending["delivery"]["items"])
    assert all(group["status"] == "partial" for group in pending["candidate_groups"])
    assert all(group["gaps"] for group in pending["candidate_groups"])
    assert [
        group["candidates"][0]["measurement_definition"] for group in pending["candidate_groups"]
    ] == [None, None]
    read_selected(r, observed)
    publish_screening(r, r.ctx, selection(observed["batch"]), r.emit)
    assert state["published"]["delivery"]["status"] == "complete"
    assert pending["delivery"]["status"] == "partial"


def test_supporting_definition_search_creates_a_candidate_deliverable_only_on_publication():
    replay = Replay()
    observed = recall_candidates(replay, replay.ctx, "A question about a paradigm", QUERIES,
                                 replay.emit, for_delivery=False)
    assert observed["candidates"] and not replay.events
    agent = SimpleNamespace(ctx=replay.ctx)
    answer = {"text": "Answer", "delivery": {"status": "complete", "items": []}}
    assert ResearchAgent.with_discovery(agent, answer) == answer
    read_selected(replay, observed)
    publish_screening(replay, replay.ctx, selection(observed["batch"]), replay.emit)
    assert [kind for kind, _ in replay.events].count("search_plan") == 1
    assert ResearchAgent.with_discovery(agent, answer)["candidate_groups"]


def test_direct_publication_requires_explicit_selected_definition_read():
    replay = Replay()
    observed = recall(replay)
    assert all(name != "variables.read" for name, _ in replay.calls)
    with pytest.raises(ValueError, match="variables.read"):
        publish_screening(replay, replay.ctx, selection(observed["batch"]), replay.emit)
    read_selected(replay, observed)
    published = publish_screening(replay, replay.ctx, selection(observed["batch"]), replay.emit)
    assert published["delivery"]["status"] == "complete"


@pytest.mark.parametrize(
    ("body_kind", "role", "same_version", "linked", "expected_complete"),
    [
        ("section", "definition", True, True, True),
        ("section", "coding", True, True, True),
        ("document", "coding", True, True, True),
        ("directory", "definition", True, True, False),
        ("section", "references", True, True, False),
        ("section", "comment", True, True, False),
        ("section", "definition", False, True, False),
        ("section", "definition", True, False, False),
    ],
)
def test_publication_uses_bound_definition_body_reads(
    body_kind, role, same_version, linked, expected_complete
):
    replay = Replay()
    replay.cards[0]["source_definition"] = ""
    replay.cards[0]["has_source_categories"] = False
    observed = recall(replay)
    read_selected(replay, observed)
    measurement = deepcopy(replay.cards[0]["measurement"])
    if not same_version:
        measurement["sha256"] = "another-source-version"
    section = {"section_id": "section-1", "content_role": role}
    details = {"links": [{"section_id": "section-1"}] if linked else []}
    if body_kind == "section":
        details["section"] = {**section, "text": "Complete defining source passage"}
    else:
        details["sections"] = [section]
        if body_kind == "document":
            details["document"] = {"text": "Complete chapter including its defining passage"}
    source = {
        "status": "ok",
        "tool": "variables.source",
        "result_ref": "result:source-body",
        "data": {"items": [{"measurement": measurement, "source_details": details}]},
    }
    replay.ctx.results[source["result_ref"]] = source
    before = deepcopy(replay.ctx.results)
    published = publish_screening(replay, replay.ctx, selection(observed["batch"]), replay.emit)
    assert (published["delivery"]["status"] == "complete") == expected_complete
    candidate = replay.ctx._discovery_batches[observed["batch"]]["published"]["candidate_groups"][
        0
    ]["candidates"][0]
    assert candidate["measurement_definition"]["definition"] == ""
    assert candidate["definition"] == ""
    assert candidate["data_gaps"] == (
        [] if expected_complete else ["Source definition not provided"]
    )
    if expected_complete:
        from grammosaic.research.evidence_readings import resolve

        pointer = candidate["evidence_refs"][-1]
        assert resolve(replay.ctx.results, pointer) == details[body_kind]
    assert replay.ctx.results == before


def test_single_query_routes_keywords_and_complete_rerank_concept():
    replay = Replay()
    recall(replay)
    assert replay.calls == [
        (
            "variables.semantic",
            {
                "query": query.natural_language,
                "keywords": query.keywords,
                "rerank_query": query.concept,
                "limit": 10,
                "rerank": True,
            },
        )
        for query in QUERIES
    ]


def test_known_semantic_outage_only_runs_real_keyword_searches():
    replay = Replay()
    replay.known_unavailable = lambda ctx: {"variables.semantic": "Encoder unavailable"}
    observed = recall(replay)
    assert [name for name, _ in replay.calls] == ["variables.keyword"] * len(QUERIES)
    for path in replay.ctx._discovery_batches[observed["batch"]]["paths"]:
        assert [error["tool"] for error in path["errors"]] == ["variables.semantic"]
        assert len(path["source_refs"]) == 1


def test_conflicting_formulations_fail_before_any_retrieval_or_publication():
    replay = Replay()
    changed = QUERIES[0].model_copy(update={"natural_language": "another formulation"})
    with pytest.raises(ValueError, match="another search invocation"):
        recall(replay, [QUERIES[0], changed])
    assert not replay.calls
    assert not replay.events


def test_shared_query_across_concepts_keeps_distinct_reranking():
    replay = Replay()
    changed = QUERIES[0].model_copy(update={"concept": "Inclusive first person plural"})
    observed = recall(replay, [QUERIES[0], changed])
    assert len(replay.calls) == 2
    assert [args["rerank_query"] for _, args in replay.calls] == [
        QUERIES[0].concept,
        changed.concept,
    ]
    assert len(observed["retrieval_paths"]) == 2


@pytest.mark.parametrize("code", ["cancelled", "stale_version", "internal_error", "invalid_input"])
def test_semantic_terminal_errors_do_not_start_lexical_fallback(code):
    replay = Replay()
    original = replay.call

    def failed(ctx, name, args):
        return original(ctx, name, args).model_copy(
            update={
                "status": "error",
                "data": None,
                "error": ToolError(code=code, message="Cannot continue"),
            }
        )

    replay.call = failed
    with pytest.raises(ToolFailure) as error:
        recall(replay)
    assert error.value.code == code
    assert [name for name, _ in replay.calls] == ["variables.semantic"]


def test_final_service_order_is_preserved_after_reranking():
    replay = Replay()
    original = replay.call

    def ordered(ctx, name, args):
        result = original(ctx, name, args)
        return result.model_copy(
            update={
                "data": {
                    "items": [
                        {key: value for key, value in item.items() if key != "source_definition"}
                        for item in reversed(replay.cards)
                    ]
                }
            }
        )

    replay.call = ordered
    observed = recall(replay, QUERIES[:1])
    assert [item["measurement"]["id"] for item in observed["candidates"]] == [
        item["measurement"]["id"] for item in reversed(replay.cards)
    ]
    assert [hit["ranks"] for hit in observed["retrieval_paths"][0]["ranking"]] == [
        {"retrieval": 1},
        {"retrieval": 2},
    ]


def test_batch_preserves_definition_ranking_without_duplicate_candidates():
    replay = Replay()
    original = replay.call
    ranking_metadata = {"method": "hybrid", "fused_rank": 1, "score": 0.75}

    def layered(ctx, name, args):
        result = original(ctx, name, args)
        item = deepcopy(replay.cards[0])
        item["ranking"] = ranking_metadata
        item["matches"][0].update(channel="definition")
        result = result.model_copy(update={"data": {"items": [item, deepcopy(item)]}})
        ctx.results[result.result_ref] = result.model_dump()
        return result

    replay.call = layered
    observed = recall(replay, QUERIES[:1])
    assert len(observed["candidates"]) == 1
    ranking = observed["retrieval_paths"][0]["ranking"]
    assert len(ranking) == 1
    assert set(ranking[0]) == {"candidate", "ranks"}
    reader = observed["retrieval_paths"][0]["evidence_reads"][0]
    saved = replay.ctx.results[reader["arguments"]["result_ref"]]
    assert saved["data"]["items"][0]["ranking"] == ranking_metadata
    assert saved["data"]["items"][0]["matches"][0]["channel"] == "definition"


def test_keyword_only_delivery_reports_coverage_and_the_basis_of_an_indirect_answer():
    from types import SimpleNamespace

    r = Replay()
    r.retrieval = SimpleNamespace(lexical_only=True)
    observed = recall(r)
    assert all(
        p["retrieval_method"] == "variables.keyword" and not p["errors"]
        for p in observed["retrieval_paths"]
    )
    read_selected(r, observed)
    reply = publish_screening(
        r,
        r.ctx,
        selection(
            observed["batch"],
            [{"candidate": 1, "correspondence": "adjacent", "applicability": "Only one context."}],
        ),
        r.emit,
    )
    first = reply["candidate_groups"][0]
    assert not first["candidates"] and first["status"] == "available"
    (adjacent,) = first["adjacent_candidates"]
    assert adjacent["applicability"] == "Only one context."
    assert adjacent["definition_status"] == "definition"
    assert reply["delivery"]["items"][0]["evidence_refs"] == adjacent["evidence_refs"]
