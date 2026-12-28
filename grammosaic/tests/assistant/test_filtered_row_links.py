"""A matched page retains the same original positions in links, excerpts and scripts."""

import json
from io import BytesIO
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.reply_links import evidence_links
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.errors import InvalidInputError
from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.code import read_run_fields
from grammosaic.research.evidence_readings import resolve
from grammosaic.research.files import save_upload
from grammosaic.research.source_excerpts import selected_excerpt
from tests.fixtures.assistant.source_receipts import keep, task
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools


def filtered():
    # A column and literal key happen to look like issued addresses.
    key = "result:source"
    return {
        "research_id": "study", "tool": "research.files", "status": "ok", "result_ref": key,
        "input": {"offset": 1, "limit": 2, "lookup_column": key, "lookup_values": [key]},
        "data": {"value": {
            "file": {"id": "u", "filename": "notes.tsv", "sha256": "a" * 64},
            "source": {"upload_id": "u", "sha256": "a" * 64, "row_citation": {"rows": [10, 22]}},
            "columns": [key, "note"], "rows": [[key, "a"], [key, "b"]],
            "lookup": {"column": key, "counts": {key: 4}, "source_rows": 26, "missing_cells": 0},
            "format": "tsv", "offset": 1, "total_rows": 4, "next_offset": 3,
        }},
    }


@pytest.mark.parametrize("pointer", [None, "", "#/data", "#/data/value"])
def test_short_filtered_page_and_transparent_rereads_keep_original_links(pointer):
    raw = filtered()
    roots = {raw["result_ref"]: raw}
    handles = EvidenceHandles()
    handles.register(raw)
    selected = raw
    if pointer is not None:
        ref = raw["result_ref"] + pointer
        selected = {
            "research_id": "study", "tool": "evidence.result", "status": "ok",
            "result_ref": "result:reread", "input": {"result_ref": ref},
            "data": {"value": resolve(roots, ref)},
        }
        roots[selected["result_ref"]] = selected
        handles.register(selected)
    receipt = handles.encode_receipt(compact(selected, result_lookup=roots.get))
    page = receipt["data"]["value"]
    if pointer == "":
        page = page["data"]["value"]
    elif pointer == "#/data":
        page = page["value"]
    value = raw["data"]["value"]
    assert page["lookup"] == value["lookup"] and page["rows"] == value["rows"]
    if pointer is None:
        assert receipt["input"] == raw["input"]
    assert "reply_rows_link" not in value
    assert page["reply_rows_link"].startswith("[本页匹配记录](")
    resumed = EvidenceHandles()
    resumed.restore_addresses(handles.thread_addresses())
    text = " ".join([page["reply_rows_link"], *page["reply_row_links"]])
    links = evidence_links("study", text, resumed, roots.get)
    assert sorted(t["location"]["row_indices"] for t in links.values()) == [[8], [8, 20], [20]]
    assert not evidence_links("other", text, resumed, roots.get)
    handle = receipt["result_ref"]
    assert page["reply_row_links"] == [f"[10]({handle}.row10)", f"[22]({handle}.row22)"]
    row = selected_excerpt(raw, "/data/value/rows/1", value["rows"][1]).row
    assert row.number == 22 and row.cells == value["rows"][1]


@pytest.mark.parametrize(("offset", "next_offset"), [(0, 2), (2, None)])
def test_long_cell_directory_links_only_the_verified_page(offset, next_offset):
    raw = filtered()
    value = raw["data"]["value"]
    raw["input"]["offset"] = offset
    value.update(offset=offset, next_offset=next_offset, row_numbers=[10, 22])
    value["rows"][1][1] = "x" * 18_000
    handles = EvidenceHandles()
    handles.register(raw)
    directory = compact(raw)
    page = handles.encode_receipt(directory)["data"]["value"]
    assert "rows" not in page and "reply_row_links" not in page
    assert page["reply_rows_link"] == "[本页匹配记录](E1#/data/value/rows)"
    links = evidence_links("study", page["reply_rows_link"], handles, lambda _: raw)
    assert links[page["page_rows_ref"]]["location"]["row_indices"] == [8, 20]

    for change in (
        {"page_rows": 1}, {"row_numbers": [10, 21]}, {"row_numbers": None},
        {"source": {"row_citation": {}}}, {"source": {**value["source"], "count": 1}},
    ):
        altered = {**directory, "data": {"value": {**directory["data"]["value"], **change}}}
        assert "reply_rows_link" not in handles.encode_receipt(altered)["data"]["value"]


def test_literal_column_survives_reply_workspace_and_scalar_reread(tools):
    ctx = begin(tools)
    handles = EvidenceHandles()
    first = call(tools, ctx, "research.files").model_dump(mode="json")
    handles.register(first)
    key = first["result_ref"]
    source = f"{key},E1,x\nexact,other,1\nother,exact,2\n"
    item = save_upload(
        tools.service, ctx.owner, ctx.research_id, BytesIO(source.encode()), "labels.csv",
        "data", uuid4().hex,
    )
    ctx = tools.begin(ctx.owner, ctx.research_id)
    hit = call(
        tools, ctx, "research.files", file_id=item["id"], lookup_column=key, lookup_values=["exact"]
    ).model_dump(mode="json")
    handles.register(hit)
    address = "E2#/data/value/rows/0/0"
    links = evidence_links(ctx.research_id, f"[单元格]({address})", handles, lambda _: hit)
    target = links[address]["location"]
    assert target["column"] == key and target["row_indices"] == [0]
    for _ in range(2):
        args = handles.decode_inputs({"part": "evidence", "target": target})
        trace = call(tools, ctx, "workspace.read", **args).model_dump(mode="json")
        handles.register(trace)
        view = handles.encode_receipt(compact(trace))
        target = view["data"]["evidence"]["target"]
        assert target["column"] == view["input"]["target"]["column"] == key
        table = view["data"]["evidence"]["original"]["table"]
        assert table["rows"][0][table["columns"].index(target["column"])] == "exact"
    ref = trace["result_ref"] + "#/data/evidence/target/column"
    scalar = call(tools, ctx, "evidence.result", result_ref=ref).model_dump(mode="json")
    handles.register(scalar)
    assert handles.encode_receipt(compact(scalar))["data"]["value"] == key
    assert handles.decode({"target": {"column": "E1"}})["target"]["column"] == "E1"


@pytest.mark.parametrize("issue", ["missing", "conflict", "file", "version", "range", "repeat"])
def test_unverified_filtered_rows_never_revert_to_the_page_offset(issue):
    raw = filtered()
    value = raw["data"]["value"]
    source = value["source"]
    if issue == "missing":
        source.pop("row_citation")
    elif issue == "conflict":
        value["row_numbers"] = [10, 20]
    elif issue == "file":
        source["upload_id"] = "another"
    elif issue == "version":
        source["sha256"] = "b" * 64
    elif issue == "range":
        source["row_citation"]["rows"] = [10, 28]
    else:
        source["row_citation"]["rows"] = [10, 10]
    handles = EvidenceHandles()
    handles.register(raw)
    view = handles.encode_receipt(compact(raw))["data"]["value"]
    assert "reply_rows_link" not in view and "reply_row_links" not in view
    row = "/data/value/rows/1"
    assert selected_excerpt(raw, row, value["rows"][1]).unavailable
    for pointer in ("", "/data/value/rows", row, row + "/1"):
        assert not cited_objects(raw, pointer)
        with pytest.raises(InvalidInputError):
            cited_objects(raw, pointer, for_write=True)


def test_later_script_can_use_either_the_original_or_just_the_cited_matches(tools):
    ctx = begin(tools)
    ids = tools.service, ctx.owner, ctx.research_id

    def upload(body):
        return save_upload(*ids, BytesIO(body), "notes.csv", "data", uuid4().hex)

    original = upload(b'id,note\nx,first\n001,"a\nb"\n1,other\n001,third\n')
    store = TaskStore(tools.service, tools.config)
    ctx = tools.begin(*ids[1:])
    task(tools, ctx, store)
    result = call(
        tools, ctx, "research.files", file_id=original["id"],
        lookup_column="id", lookup_values=["001"],
    )
    raw = result.model_dump(mode="json")
    keep(ctx, store, raw)
    handles = EvidenceHandles()
    handles.register(raw)
    page = handles.encode_receipt(compact(raw))["data"]["value"]
    assert page["reply_row_links"] == ["[3](E1.row3)", "[5](E1.row5)"]
    assert page["reply_rows_link"] == "[匹配记录](E1#/data/value/rows)"
    assert store.write(ctx.task_id, ctx.task_generation, "result", {"text": "已查到。"},
                       status="succeeded")
    upload(b"id,note\n001,different version\n")
    followup = tools.begin(*ids[1:])
    restored = EvidenceHandles()
    restored.restore_addresses(handles.thread_addresses())
    args = restored.decode_inputs({
        "input_refs": [{"name": "matches", "reference": page["page_rows_ref"]}],
        "files": [page["complete_file"]],
    })
    run = call(
        tools, followup, "code.execute", **args, language="python", title="Compare readings",
        return_stdout=True, code=(
            "import csv, json\n"
            "all_rows = list(csv.reader(open(json.load(open('files.json'))[0]['path'])))\n"
            "selected = json.load(open('input.json'))['matches']\n"
            "assert len(all_rows) == 5 and selected == [all_rows[2], all_rows[4]]\n"
            "print(json.dumps(selected))"
        ),
    ).data["value"]
    assert run["status"] == "succeeded", run.get("error")
    assert json.loads(run["stdout"]) == [["001", "a\nb"], ["001", "third"]]
    saved = read_run_fields(*ids, run["id"], "source_refs")
    target, = saved["source_refs"][0]["locations"]
    assert target == {
        "kind": "upload", "id": original["id"], "version": original["sha256"],
        "row_indices": [1, 3],
    }
    links = evidence_links(
        ctx.research_id, page["reply_rows_link"], restored,
        lambda root: tools.saved_result(followup, root),
    )
    assert links[page["page_rows_ref"]]["location"] == target
    reread = call(tools, followup, "workspace.read", part="evidence", target=target)
    assert reread.data["evidence"]["original"]["table"]["rows"] == page["rows"]
