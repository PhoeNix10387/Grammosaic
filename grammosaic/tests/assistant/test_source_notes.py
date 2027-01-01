"""Keep the source reading chosen by the assistant with precisely its own claim."""

from copy import deepcopy

import pytest

from grammosaic.assistant.tools.capability_routes import SOURCE_LOOKUP
from grammosaic.assistant.workflows.runner import Decision
from grammosaic.assistant.workflows.tool_feedback import compact
from tests.fixtures.assistant.advice import driver
from tests.fixtures.assistant.report_author import writing_task
from tests.fixtures.assistant.source_receipts import keep, source
from tests.fixtures.knowledge import make_run, ok, study, upload  # noqa: F401
from tests.fixtures.workspace import op


def _menu(agent):
    return {t["name"]: t["parameters"] for t in agent.native_surface(hosted=True)[0]}


def _features():
    return dict(
        tool="data.connections", status="ok", result_ref="result:original",
        data={"value": {"kind": "object_features", "items": [
            {"observations": []},
            {"observations": [{"observation_id": "same"}, {"observation_id": "same"}]},
        ]}},
    )


def test_only_visible_sources_offer_exact_local_targets_without_changing_the_reading():
    agent = driver()
    receipt = _features()
    before = deepcopy(receipt)
    agent.handles.register(receipt)
    feedback = agent.handles.encode_receipt(compact(receipt))
    agent.offer_source_note(feedback)
    assert "knowledge__save" not in _menu(agent)
    assert "observation_targets" not in feedback
    agent.requirements.discoverable_tools = list(agent.tools.tools)
    agent.offer_source_note(feedback)
    assert receipt == before
    target, other = feedback["observation_targets"]
    assert target["observation_id"] == other["observation_id"]
    assert target["target"] != other["target"]
    assert agent.handles.decode_inputs(other)["target"] == dict(
        kind="observation", id=receipt["result_ref"], pointer="/data/value/items/1/observations/1"
    )
    agent.open_tools(["knowledge.find"], groups=[SOURCE_LOOKUP])
    menu = _menu(agent)
    assert {"knowledge__save", "knowledge__find"} <= menu.keys()
    assert {"knowledge__adopt", "knowledge__retain", "knowledge__review"}.isdisjoint(menu)
    for key in ("knowledge__save", "knowledge__find"):
        assert set(menu[key]["$defs"]["RecordTarget"]["properties"]) == {"id", "kind"}
        assert "SampleReading" not in menu[key]["$defs"]
    assert "reading_title" in menu["finish"]["$defs"]["ReplyClaim"]["properties"]
    agent.apply(Decision(step={"kind": "tools", "names": ["knowledge.save", "knowledge.find"]}))
    agent.offer_source_note(feedback)
    expanded = _menu(agent)
    assert "table" in expanded["knowledge__save"]["$defs"]["ReadingDraft"]["properties"]
    assert "source_record" in expanded["knowledge__find"]["$defs"]["RecordTarget"]["properties"]


def test_directory_permission_request_and_empty_search_issue_no_reading_targets():
    agent = driver()
    agent.requirements.discoverable_tools = list(agent.tools.tools)
    receipt = _features()
    receipt["data"]["value"]["items"] *= 6
    assert isinstance(compact(receipt)["data"]["value"]["items"], dict)
    agent.offer_source_note(compact(receipt))
    for name, value in [
        ("evidence.page", {"delivery": "not_authorized"}),
        ("evidence.find_passages", {"passages": []}),
    ]:
        agent.offer_source_note({"tool": name, "data": {"value": value}, "result_ref": "E1"})
    assert "knowledge__save" not in _menu(agent)
    sample = {"tool": "exploration.sample", "result_ref": "E3", "data": {"value": {
        "observation_evidence": {"observations": [{"observation_id": "a"}]},
    }}}
    agent.offer_source_note(sample)
    assert sample["observation_targets"][0]["target"]["id"] == (
        "E3#/data/value/observation_evidence/observations/0"
    )


def test_native_row_and_linked_example_offer_distinct_note_targets():
    agent = driver()
    agent.requirements.discoverable_tools = list(agent.tools.tools)
    receipt = _features()
    receipt["data"]["value"] = {
        "kind": "observation",
        "observation": {"observation_id": "81A-hix", "_source_row": 17},
        "examples": [None, {"example_id": "igt-1033", "_source_row": 92}],
    }
    agent.handles.register(receipt)
    feedback = agent.handles.encode_receipt(compact(receipt))
    agent.offer_source_note(feedback)
    (row,) = feedback["observation_targets"]
    (example,) = feedback["example_targets"]
    assert row["target"]["id"].endswith("#/data/value/observation")
    assert example["example_id"] == "igt-1033"
    assert agent.handles.decode_inputs(example)["target"] == dict(
        kind="observation", id=receipt["result_ref"], pointer="/data/value/examples/1"
    )
    schema = _menu(agent)["knowledge__save"]["$defs"]
    assert "relations" in schema["ReadingDraft"]["properties"]
    assert set(schema["SourceRelation"]["properties"]["relation"]["enum"]) == {
        "transcription", "independent_readings", "includes", "conflict", "unresolved"
    }


def _turn(f, file):
    tools, ctx, store = writing_task(f.a, f.config, ok(f.a.get(f.root)))
    result = tools.call(ctx, "research.files", {"file_id": file["id"]})
    assert result.status == "ok", result.error
    reference = keep(ctx, store, result.model_dump(mode="json"))
    return ctx, store, reference + "#/data/value/rows/1/1"


def _finding(ref):
    return dict(text="The northern example is equivocal.", basis="inference",
                qualification="Only the reported polar construction.", evidence_refs=[ref])


def test_answer_note_is_atomic_bound_to_one_claim_and_does_not_adopt_or_share(study):  # noqa: F811
    f = study
    file = upload(f, "language,construction\na,other\nb,polar\n")
    ctx, store, ref = _turn(f, file)
    finding = _finding(ref)
    data = dict(text="Answer", disposition="answer", claims=[
        finding, dict(finding, reading_title="What the northern example establishes"),
    ])
    assert not store.write(ctx.task_id, 99, "result", data, status="succeeded")
    assert not ok(f.a.post(f.base + "/find", json={}))["items"]
    assert store.write(ctx.task_id, ctx.task_generation, "result", data, status="succeeded")
    assert not store.write(ctx.task_id, ctx.task_generation, "result", data, status="succeeded")
    target = dict(kind="upload", id=file["id"], row_indices=[1], column="construction")
    page = ok(f.a.post(f.base + "/find", json={"source": target}))
    assert not page["current_uses"]
    (note,) = page["items"]
    full = ok(f.a.get(f.base + "/editions/" + note["id"]))
    assert full["recorded_by"] == "assistant" and not full["review"]["rule_accepted"]
    assert full["statement"] == finding["text"] and full["scope"] == finding["qualification"]
    assert full["sources"][0]["excerpt"] == "polar"
    assert not ok(f.a.post(f.base + "/find", json={"collection": "personal"}))["items"]
    links = ok(f.a.post(f.root + "/evidence/trace", json=note["target"]))["uses"]
    records = [link["target"]["id"] for link in links if link["target"]["kind"] == "record"]
    assert records == [f"task:{ctx.task_id}:claim:1"]
    ctx, store, ref = _turn(f, file)
    assert store.write(ctx.task_id, ctx.task_generation, "result", {
        **data, "claims": [dict(_finding(ref), reading_title="A repeated lookup")],
    }, status="succeeded")
    assert ok(f.a.post(f.base + "/find", json={}))["items"] == [note]


@pytest.mark.parametrize("bad", ["missing", "unresolved", "operation"])
def test_unavailable_or_non_scientific_basis_never_becomes_a_study_note(study, bad):  # noqa: F811
    f = study
    file = upload(f, "language,construction\na,other\nb,polar\n")
    ctx, store, ref = _turn(f, file)
    claim = dict(_finding(ref), reading_title="Do not store a partial note")
    if bad == "unresolved":
        claim["citation_status"] = "unresolved"
    elif bad == "operation":
        claim["basis"] = "operation"
    else:
        claim["evidence_refs"].append("result:unavailable")
    assert store.write(ctx.task_id, ctx.task_generation, "result",
                       dict(text="Answer", claims=[claim]), status="succeeded")
    assert not ok(f.a.post(f.base + "/find", json={}))["items"]


def _finish(f, file, scope_basis="frozen"):
    ctx, store, ref = _turn(f, file)
    claim = dict(
        _finding(ref), reading_title="What the example establishes", scope_basis=scope_basis
    )
    assert store.write(ctx.task_id, ctx.task_generation, "result",
                       dict(text="Answer", claims=[claim]), status="succeeded")
    return ctx.task_id


def test_new_claim_does_not_resurrect_a_corrected_reading(study):  # noqa: F811
    f = study
    file = upload(f, "language,construction\na,other\nb,polar\n")
    earlier = _finish(f, file)
    (first,) = ok(f.a.post(f.base + "/find", json={}))["items"]
    correction = ok(f.a.post(f.base + "/edit", json=op(
        id=first["id"], title=first["title"], statement="Only in questions with focus.",
        scope=first["scope"],
    )))
    later = _finish(f, file)
    assert ok(f.a.post(f.base + "/find", json={}))["items"] == [correction]
    links = ok(f.a.post(f.root + "/evidence/trace", json=first["target"]))["uses"]
    records = [link["target"]["id"] for link in links if link["target"]["kind"] == "record"]
    assert records == [f"task:{earlier}:claim:0"]
    from grammosaic.storage.workspace import TaskRow

    with f.service.database.session() as session:
        current = session.get(TaskRow, later).payload
    assert "笔记已有修订" in current["result"]["direction_notice"]
    assert f"task:{later}:claim:0" not in current["citation_locations"]


def test_identical_text_under_different_scientific_scopes_stays_separate(study):  # noqa: F811
    f = study
    file = upload(f, "language,construction\na,other\nb,polar\n")
    _finish(f, file, "current")
    _finish(f, file, "frozen")
    _finish(f, file, "current")
    assert len(ok(f.a.post(f.base + "/find", json={}))["items"]) == 2


def test_source_and_selected_calculation_keep_distinct_roles_in_one_reading(study):  # noqa: F811
    from grammosaic.research.knowledge.answer import prepare

    f = study
    _, result = make_run(f)
    original = upload(f, "language,construction\na,other\nb,polar\n")
    loc = {
        "record": [dict(kind="upload", id=original["id"], row_indices=[1], column="construction")],
        "table": [dict(kind="code", id=result.id, artifact_name="groups.csv", row_indices=[0, 1])],
    }
    ctx = (f.service, f.owner, f.id)
    claim = dict(_finding("record"), reading_title="Reading the table")
    claim["evidence_refs"].append("table")
    selected, skipped = prepare(ctx, {"claims": [claim]}, loc)
    assert not skipped
    (source, comparison), _, _ = selected[0][1]
    assert source.role == "original" and source.excerpt == "polar"
    assert comparison.role == "context" and comparison.excerpt is None
    assert comparison.target.artifact_name == "groups.csv"
    assert comparison.address["rows"] == [0, 1]
    claim["evidence_refs"] = ["table"]
    assert prepare(ctx, {"claims": [claim]}, loc) == ({}, True)


def test_checked_empty_lookups_qualify_a_reading_without_becoming_originals(study):  # noqa: F811
    from grammosaic.research.evidence_trace import read_original, read_trace
    from grammosaic.research.knowledge.answer import prepare
    from grammosaic.research.objects import RecordTarget

    f = study
    ctx, store, ref = _turn(f, upload(f, "language,construction\na,other\nb,polar\n"))
    empty = dict(
        kind="objects", total=0, items=[], offset=0, next_offset=None,
        summary={"filters": {"source": "wals", "glottocode": "agut1237"}},
    )
    ids = ["wals:90A", "wals:90B"]
    features = dict(
        kind="object_features", total=len(ids), offset=0, next_offset=None,
        summary={"object": {"object_id": "wals:aab"}},
        items=[dict(object_id="wals:aab", measurement_id=k, observations=[]) for k in ids],
    )
    query = source(ctx, store, "data.connections", empty)
    by_language = source(ctx, store, "data.connections", features, input={"measurement_ids": ids})
    path = "#/data/value/items"
    claim = dict(_finding(ref), reading_title="Scope of the catalogue check")
    claim["evidence_refs"].extend([query + path, by_language + path])
    assert store.write(ctx.task_id, ctx.task_generation, "result",
                       dict(text="Answer", claims=[claim]), status="succeeded")
    (note,) = ok(f.a.post(f.base + "/find", json={}))["items"]
    full = ok(f.a.get(f.base + "/editions/" + note["id"]))
    original, *scopes = full["sources"]
    assert original["role"] == "original" and len(scopes) == 2
    owned = (f.service, f.owner, f.id)
    answer = read_trace(*owned, RecordTarget(kind="task", id=ctx.task_id))
    names = {link.target.id: link.detail for link in answer.inputs if link.role == "cited"}
    assert names[query] == "WALS　Glottocode agut1237　未找到对应条目"
    assert names[by_language] == "wals:aab　WALS 90A、90B 无观察记录"
    assert names[note["id"]] == "Scope of the catalogue check（第 1 版）"
    locations = {}
    expected = [(query, ["agut1237"]), (by_language, ["wals:aab", *ids])]
    for scope, (key, words) in zip(scopes, expected, strict=True):
        target = RecordTarget.model_validate(scope["target"])
        assert target.id == key and target.pointer == path[1:]
        assert scope["role"] == "context" and not scope.get("excerpt")
        lookup = read_original(*owned, target)
        assert lookup.original["query_scope"] and "value" not in lookup.original
        assert all(w in lookup.original["text"] for w in words)
        locations[key + path] = [scope["target"]]
    claim["evidence_refs"] = list(locations)
    assert prepare(owned, {"claims": [claim]}, locations) == ({}, True)


def test_only_a_complete_successful_empty_lookup_describes_query_scope():
    from grammosaic.research.evidence_trace import _empty_lookup_scope

    path = "/data/value/items"
    ok_query = {"status": "ok", "input": {"measurement_ids": ["m"]}}
    item = dict(object_id="a", measurement_id="m", observations=[])
    data = dict(kind="object_features", offset=0, total=1, next_offset=None,
                items=[item], summary={"object": {"object_id": "a"}})
    assert _empty_lookup_scope(ok_query, path, data)
    for item_change in ({"object_id": "b"}, {"measurement_id": "n"}, {"observations": [{}]}):
        changed = dict(data, items=[dict(item, **item_change)])
        assert not _empty_lookup_scope(ok_query, path, changed)
    for partial in ({"total": 2}, {"offset": 1}, {"next_offset": 1}, {"items": []}):
        assert not _empty_lookup_scope(ok_query, path, dict(data, **partial))
    for failure in ("error", "no_matches"):
        assert not _empty_lookup_scope(dict(ok_query, status=failure), path, data)
    assert not _empty_lookup_scope(ok_query, path + "/0/observations", data)
