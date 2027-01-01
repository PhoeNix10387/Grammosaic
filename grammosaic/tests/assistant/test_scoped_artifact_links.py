"""Reply destinations preserve the scope of an artifact lookup."""

import pytest

from grammosaic.assistant.tools.handlers.code import read_json_fields
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.reply_links import evidence_links
from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.code_results import at_pointer


def _receipt(name, value, **arguments):
    return {
        "research_id": "study", "tool": "code.artifact", "status": "ok",
        "result_ref": "result:lookup", "input": {"run_id": "run", "name": name, **arguments},
        "data": {"value": {"run_id": "run", "name": name, **value}},
    }


def _links(receipt, *paths):
    handles = EvidenceHandles()
    handles.register(receipt)
    resumed = EvidenceHandles()
    resumed.restore_addresses(handles.thread_addresses())
    text = "[Read](E1) " + " ".join(f"[Part](E1#{path})" for path in paths)
    lookup = {receipt["result_ref"]: receipt}.get
    assert not evidence_links("other", text, resumed, lookup)
    links = evidence_links("study", text, resumed, lookup)
    return {key: link["location"] for key, link in links.items()}


def test_field_lookup_alias_and_explicit_pointer_select_the_same_escaped_key():
    key = "a~/b"
    selected = read_json_fields(b'{"a~/b":{"n":17},"other":23}', [key])
    receipt = _receipt("data.json", selected, json_fields=[key])
    field = "/data/value/fields/a~0~1b"
    links = _links(receipt, "/data", "/data/value", "/data/value/fields", field, field + "/n")
    location = dict(kind="code", id="run", artifact_name="data.json", pointer="/a~0~1b")
    assert len(links) == 6
    assert all(value == location for href, value in links.items() if not href.endswith("/n"))
    assert at_pointer(selected["fields"], links["E1#" + field + "/n"]["pointer"]) == 17
    assert cited_objects(receipt, for_write=True)[0].pointer is None


@pytest.mark.parametrize("keys", [["a", "b"], ["missing"], ["a", "missing"]])
def test_field_set_keeps_the_receipt_even_when_only_one_requested_key_was_found(keys):
    selected = read_json_fields(b'{"a":1,"b":2,"c":3}', keys)
    receipt = _receipt("data.json", selected, json_fields=keys)
    links = _links(receipt, "/data/value/fields", "/data/value/fields/a")
    saved = dict(kind="observation", id=receipt["result_ref"], pointer="/data/value")
    assert links["E1"] == saved
    path = "/data/value/fields"
    assert links["E1#" + path] == {**saved, "pointer": path}
    if "a" in keys:
        assert links["E1#" + path + "/a"]["pointer"] == "/a"
    else:
        assert len(links) == 2


@pytest.mark.parametrize("ids", [[], ["a"], ["a", "b"]])
def test_mark_search_and_explicit_mark_keep_their_own_positions(ids):
    marks = {"items": [{"id": key, "values": [[1]]} for key in ids]}
    receipt = _receipt("plot.view.json", {"marks": marks}, mark_query="x")
    item = "/data/value/marks/items/0"
    cell = item + "/values/0/0"
    links = _links(receipt, item, cell)
    saved = dict(kind="observation", id=receipt["result_ref"], pointer="/data/value")
    first = dict(kind="code", id="run", artifact_name="plot.view.json", selection_ids=["a"])
    assert links["E1"] == (first if len(ids) == 1 else saved)
    if ids:
        assert links["E1#" + item] == first
        assert links["E1#" + cell] == {**saved, "pointer": cell}
    else:
        assert len(links) == 1
    receipt["input"]["run_id"] = "different"
    assert not _links(receipt, item)


def test_complete_file_and_existing_json_pointer_links_are_unchanged():
    file = dict(kind="code", id="run", artifact_name="data.json")
    assert _links(_receipt("data.json", {"content": '{"n":17}'})) == {"E1": file}
    part = _receipt("data.json", {"part": 17, "pointer": "/n"}, pointer="/n")
    assert _links(part)["E1"] == {**file, "pointer": "/n"}
    chart = _receipt("plot.view.json", {"content": '{"chart":{}}'})
    assert _links(chart)["E1"] == {**file, "artifact_name": "plot.view.json"}


def test_rereading_a_field_keeps_the_original_receipt_when_file_pointers_are_unsupported():
    fields = read_json_fields(b'{"n":17,"other":2}', ["n"])
    original = _receipt("data.txt", fields, json_fields=["n"])
    path = "/data/value/fields/n"
    reader = {
        "research_id": "study", "tool": "evidence.result", "status": "ok",
        "result_ref": "result:reader", "object_ref": original["result_ref"] + "#" + path,
        "data": {"value": 17},
    }
    roots = {r["result_ref"]: r for r in (reader, original)}
    handles = EvidenceHandles()
    handles.register(reader)
    handles.register_history(reader["object_ref"])
    text = "[Count](E1) [Original](H1)"
    links = evidence_links("study", text, handles, roots.get)
    assert links["H1"] == links["E1"]
    assert links["E1"]["location"] == dict(
        kind="observation", id=original["result_ref"], pointer=path,
    )
