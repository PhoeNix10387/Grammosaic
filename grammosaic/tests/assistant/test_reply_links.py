"""Delivery links retain original locations independently of a thread's short aliases."""

import pytest

from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.reply_links import evidence_links
from grammosaic.assistant.workflows.runner import Decision, ResearchAgent
from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.objects import RecordTarget
from tests.fixtures.assistant.source_receipts import source, task
from tests.fixtures.assistant.tools import begin, tools  # noqa: F401


def test_private_reply_cites_only_an_opaque_edition_and_comparison_has_one_destination():
    handles = EvidenceHandles()
    roots = {}

    def register(tool, value):
        ref = "result:" + str(len(roots)+1)*64
        item = dict(status="ok", tool=tool, research_id="s", result_ref=ref, data={"value":value})
        handles.register(item)
        roots[ref] = item
        return ref

    edition = {
        "collection": "personal",
        "id": "personal-id",
        "statement": "no duplicate",
        "title": "title",
    }
    register("knowledge.read", edition)
    register("knowledge.find", {"items":[edition]})
    frame = dict(id="a", key=["language"], criteria={"outcome":"observed"})
    receipt = register(
        "knowledge.contrast", {"collection": "study", "left": frame, "right": dict(frame, id="b")}
    )
    text = "[判读](E1) [目录](E2) [命中](E2#/data/value/items/0) [图](E3)"
    links = evidence_links("s", text, handles, roots.get)
    assert (
        links["E1"]
        == links["E2#/data/value/items/0"]
        == {"kind": "personal_note", "id": "personal-id"}
    )
    assert "E2" not in links
    assert links["E3"]["location"] == dict(kind="observation", id=receipt, pointer="/data/value")
    assert not evidence_links("other", text, handles, roots.get)
    roots.clear()
    assert not evidence_links("s", text, handles, roots.get)


@pytest.mark.parametrize("kind", ["answer", "finish"])
def test_inline_citation_survives_delivery_and_points_back_to_the_answer(tools, kind):  # noqa: F811
    store = TaskStore(tools.service, tools.config)
    ctx = begin(tools)
    task(tools, ctx, store)
    root = source(ctx, store, "literature.contents", {
        "source": {"title": "An original study"},
        "units": [{"text": "A neighbouring paragraph."}, {"text": "Selected text.", "page": 8}],
    })
    agent = ResearchAgent(tools, ctx)
    ptr = "/data/value/units/1/text"
    href = agent.handles.references[root] + "#" + ptr
    step = {"kind": kind, "text": f"[原文]({href}) [缺页](E1#/data/value/units/2/text)"}
    if kind == "finish":
        step["disposition"] = "answer"
    result = agent.apply(Decision.model_validate({"step": step}))
    assert store.write(ctx.task_id, ctx.task_generation, "result", result, status="succeeded")
    ctx_ids = ctx.owner, ctx.research_id
    agent.handles.locations.clear()
    for reply in (store.get(*ctx_ids, ctx.task_id, include_products=True), *store.list(*ctx_ids)):
        assert list(reply["reply_links"]) == [href]
        assert "inline_links" not in reply["result"]
        target = reply["reply_links"][href]
        assert target["kind"] == "evidence"
        passage = RecordTarget.model_validate(target["location"])
        assert passage == RecordTarget(kind="passage", id=root, pointer=ptr)
    trace = read_trace(tools.service, *ctx_ids, passage)
    assert trace.original["reading"]["location"]["page"] == 8
    assert trace.original["content"]["text"] == "Selected text."
    answer = RecordTarget(kind="task", id=ctx.task_id)
    [used] = [link for link in trace.uses if link.target == answer]
    assert used.label == "助手答复"
    assert used.detail == "Check the cited works."
    [link] = [item for item in read_trace(tools.service, *ctx_ids, answer).inputs
              if item.target == passage]
    assert link.detail == "原文"


def test_read_script_excerpt_survives_delivery_without_treating_it_as_an_upload(tools):  # noqa: F811
    store = TaskStore(tools.service, tools.config)
    ctx = begin(tools)
    task(tools, ctx, store)
    excerpt = "group A\n    form    label\n    abc     x;y,z\n"
    root = source(ctx, store, "code.read", {
        "run_id": "run", "run_status": "succeeded", "text_field": "stdout", "text": excerpt,
        "start_line": 10, "total_lines": 34,
    }, input={"run_id": "run", "text": {"field": "stdout", "start_line": 10, "line_count": 3}})
    agent = ResearchAgent(tools, ctx)
    ref = agent.handles.references[root]
    step = {
        "kind": "answer",
        "text": f"[备注]({ref}) [重读]({ref}#/data/value/text) [其他]({ref}#/data/value/next_read)",
    }
    result = agent.apply(Decision.model_validate({"step": step}))
    assert store.write(ctx.task_id, ctx.task_generation, "result", result, status="succeeded")
    identity = ctx.owner, ctx.research_id
    links = store.get(*identity, ctx.task_id, include_products=True)["reply_links"]
    assert set(links) == {ref, ref + "#/data/value/text"}
    assert links[ref] == links[ref + "#/data/value/text"]
    target = RecordTarget.model_validate(links[ref]["location"])
    assert target == RecordTarget(kind="observation", id=root, pointer="/data/value/text")
    trace = read_trace(tools.service, *identity, target)
    assert trace.original["text"] == excerpt
    assert trace.title == "脚本输出　第 10–12 行"
    assert trace.inputs[0].target == RecordTarget(kind="code", id="run", pointer="/stdout")


def test_short_upload_and_traced_table_row_links_bind_absolute_records_after_resume():
    from grammosaic.assistant.workflows.tool_feedback import compact

    handles = EvidenceHandles()
    file = {"id": "file", "filename": "samples.tsv", "sha256": "a" * 64}
    target = {"kind": "upload", "id": file["id"], "version": file["sha256"]}
    raw = {
        "research_id": "study", "tool": "research.files", "status": "ok",
        "input": {"offset": 8, "limit": 2}, "result_ref": "result:preview",
        "data": {"value": {
            "file": file, "offset": 8, "format": "tsv", "columns": ["language", "note"],
            "rows": [["x", "yes"], ["x", "no"]],
        }},
    }
    ordered = {
        "research_id": "study", "tool": "workspace.read", "status": "ok",
        "input": {"part": "evidence"}, "result_ref": "result:read",
        "data": {"evidence": {
            "target": {**target, "row_indices": [9, 2]}, "original": {"table": {
                "row_indices": [9, 2], "columns": ["language", "note"],
                "rows": [["x", "no"], ["y", "yes"]],
            }},
        }},
    }
    roots = {row["result_ref"]: row for row in (raw, ordered)}
    for receipt in roots.values():
        handles.register(receipt)
    first = handles.encode_receipt(compact(raw))["data"]["value"]
    second = handles.encode_receipt(compact(ordered))["data"]["evidence"]["original"]["table"]
    assert "reply_row_links" not in raw["data"]["value"]
    assert "reply_row_links" not in ordered["data"]["evidence"]["original"]["table"]
    issued = first["reply_row_links"] + second["reply_row_links"]
    assert issued == ["[10](E1.row10)", "[11](E1.row11)", "[11](E2.row11)", "[4](E2.row4)"]
    recovered = EvidenceHandles()
    recovered.restore_addresses(handles.thread_addresses())
    text = (
        " ".join(issued) + " [unknown](E1.row12) [cell](E2#/data/evidence/original/table/rows/1/1)"
    )
    links = evidence_links("study", text, recovered, roots.get)
    assert len(links) == 5
    assert links["E1.row11"] == links["E2.row11"]
    assert links["E2.row4"]["location"] == {**target, "row_indices": [2]}
    assert links["E2#/data/evidence/original/table/rows/1/1"]["location"] == {
        **target, "row_indices": [2], "column": "note",
    }
    assert evidence_links("other", text, recovered, roots.get) == {}
    large = {**raw, "input": {"offset": 8, "limit": 30}}
    assert "reply_row_links" not in handles.encode_receipt(compact(large))["data"]["value"]


def test_code_previews_and_selections_preserve_their_own_table_and_data_row_numbers():
    from grammosaic.assistant.workflows.tool_feedback import compact

    table = {"columns": ["form"], "row_indices": [7, 1], "rows": [["uno"], ["dos"]]}
    handles = EvidenceHandles()
    roots = {}
    issued = []
    for name, value in (
        ("code.artifact", {"run_id": "run", "name": "a.csv", "selection": table}),
        ("code.execute", {
            "id": "run", "status": "succeeded", "artifacts": [{"name": "a.csv"}, {"name": "b.csv"}],
            "saved_tables": [{**table, "name": name} for name in ("a.csv", "b.csv")],
        }),
    ):
        ref = "result:" + name
        receipt = {
            "research_id": "study", "tool": name, "status": "ok", "result_ref": ref,
            "data": {"value": value}, "input": {},
        }
        roots[ref] = receipt
        handles.register(receipt)
        view = handles.encode_receipt(compact(receipt))["data"]["value"]
        for page in view["saved_tables"] if name == "code.execute" else [view["selection"]]:
            issued.extend(page["reply_row_links"])
    links = evidence_links("study", " ".join(issued), handles, roots.get)
    assert len(links) == 6
    assert links["E1.row8"] == links["E2.table1.row8"]
    assert links["E2.table2.row2"]["location"] == {
        "kind": "code", "id": "run", "artifact_name": "b.csv", "row_indices": [1],
    }


def test_delivered_report_can_be_opened_by_its_published_id_after_a_new_edition(tools):  # noqa: F811
    store = TaskStore(tools.service, tools.config)
    ctx = begin(tools)
    task(tools, ctx, store)
    for edition in ("first", "second"):
        source(ctx, store, "workspace.report.generate", {
            "id": edition, "report_id": edition, "research_id": ctx.research_id,
            "title": "比较", "publication": "published",
        })
    agent = ResearchAgent(tools, ctx)
    reply = agent.bind_reply_links({"text": "[原报告](first) [未知](third)"})
    assert reply["inline_links"] == {"first": {"kind": "report", "id": "first"}}


def test_only_links_the_issued_published_report_and_its_own_edition():
    handles, results = EvidenceHandles(), {}

    def record(tool, **changes):
        ref = "result:" + str(len(results) + 1) * 64
        value = dict(id="first", title="比较", research_id="study", publication="published")
        value.update(changes)
        item = dict(
            tool=tool, result_ref=ref, research_id="study", status="ok", data={"value": value}
        )
        handles.register(item)
        results[ref] = item

    record("workspace.report.generate", publication="draft", report_id="first")
    record("workspace.report.generate", report_id="first")
    record("workspace.report.read", id="second")
    record("workspace.report.generate", research_id="other")
    record("workspace.report.generate", report_id="wrong-id")
    text = (
        "[草稿](E1) [成稿](E2) [同一版本](E2#/data/value/report_id) [另版](E3) "
        "[其他研究](E4) [冲突](E5) [未知](E6)"
    )
    first = {"kind": "report", "id": "first"}
    assert evidence_links("study", text, handles, results.get) == {
        "E2": first, "E2#/data/value/report_id": first, "E3": {"kind": "report", "id": "second"},
    }
    assert not evidence_links("different", text, handles, results.get)


def test_grouped_reading_opens_only_the_returned_text_and_its_exact_sources(tools):  # noqa: F811
    store = TaskStore(tools.service, tools.config)
    ctx = begin(tools)
    task(tools, ctx, store)
    body = ["Intro. Definition.", "Not read.", "Table note."]
    doc = source(ctx, store, "web.fetch", {
        "url": "https://example.org/grammar.pdf", "title": "A language",
        "passages": body, "locations": [{"page": i} for i in (20, 21, 22)],
    })
    refs = [f"{doc}#/data/value/passages/0/@7:18", f"{doc}#/data/value/passages/2"]
    hit = {
        "matched_passages": refs,
        "locations": [
            {"page": page, "start_line": i, "end_line": i} for page, i in [(20, 8), (22, 12)]
        ],
    }
    index = source(ctx, store, "evidence.find_passages", hit)
    selection = source(ctx, store, "evidence.find_passages", {
        **hit, "original_text": dict(zip(refs, ["Definition.", "Table note."], strict=True)),
    })
    handles = ResearchAgent(tools, ctx).handles
    view = handles.references[selection] + "#/data/value"
    individual = view + "/passages/0/text"
    answer = " ".join(f"[text]({k})" for k in (
        view, individual, view + "/passages/9/text", handles.references[index],
    ))
    links = evidence_links(ctx.research_id, answer, handles, ctx.results.get)
    assert set(links) == {view, individual}
    handles.locations.clear()

    def read(position):
        target = RecordTarget.model_validate(position)
        return read_trace(tools.service, ctx.owner, ctx.research_id, target)

    trace = read(links[view]["location"])
    parts = trace.original["passage_selection"]
    assert [(p["page"], p["text"]) for p in parts] == [(20, "Definition."), (22, "Table note.")]
    assert parts[0]["target"] == links[individual]["location"]
    assert [read(p["target"]).original["text"] for p in parts] == ["Definition.", "Table note."]


def test_inline_sample_and_filtered_view_reopen_their_own_scope():
    from grammosaic.research.delivery import visualization_delivery

    handles = EvidenceHandles()
    view = {"id": "v", "research_id": "s", "title": "两列语序"}
    sample = {"kind": "visualization", "visualization_id": "v", "reading": "sample"}
    subset = dict(sample, reading="missing", object_keys=["wals:a", "wals:b"])
    results = {}
    for name, body in [
        ("workspace.visualize", dict(view, reference=sample)),
        ("workspace.visualization.read", dict(request=subset, value=view, deliver=True)),
        ("workspace.visualization.read", dict(request=sample, value=view)),
    ]:
        ref = "result:" + str(len(results))
        receipt = dict(
            result_ref=ref, status="ok", research_id="s", tool=name, data={"value": body}
        )
        results[ref] = receipt
        handles.register(receipt)
    assert visualization_delivery(receipt) is None
    text = "[样本](E1) [选区](E2) [回读](E3#/data/value) [未签发](E4)"
    links = evidence_links("s", text, handles, results.get)
    assert set(links) == {"E1", "E2", "E3#/data/value"}
    assert links["E1"] == links["E3#/data/value"]
    assert links["E2"] == visualization_delivery(results["result:1"])["target"]
    assert links["E2"]["visualization_reading"]["object_keys"] == subset["object_keys"]
    assert not evidence_links("other", text, handles, results.get)
    view["id"] = "different"
    assert not evidence_links("s", "[无法核对](E2)", handles, results.get)


def test_chart_save_cites_the_saved_edition_only():
    handles = EvidenceHandles()
    chart = {"kind": "code", "id": "run", "artifact_name": "edited.view.json"}
    result = {
        "result_ref": "result:plot", "status": "ok", "tool": "chart.save",
        "research_id": "s", "input": {"run_id": "run", "name": "original.view.json"},
        "data": {"value": {
            "record_target": chart, "artifact": {"name": "edited.view.json"},
            "activity_source": {"kind": "code", "id": "run"},
        }},
    }
    handles.register(result)
    text = (
        "[Figure](E1) [Chart](E1#/data/value/record_target) [Run](E1#/data/value/activity_source)"
    )
    lookup = {result["result_ref"]: result}.get
    links = evidence_links("s", text, handles, lookup)
    assert set(links) == {"E1", "E1#/data/value/record_target"}
    assert all(link["location"] == chart for link in links.values())
    assert not evidence_links("other", text, handles, lookup)
    result["data"]["value"]["artifact"]["name"] = "mismatch.view.json"
    assert not evidence_links("s", text, handles, lookup)


def test_link_requires_issued_alias_and_owned_original_across_a_reread():
    ptr = "/data/value/units/0/text"
    parent = {"tool": "literature.contents", "status": "ok", "result_ref": "result:parent",
              "research_id": "study", "data": {"value": {"units": [{"text": "original"}]}}}
    reader = {"tool": "evidence.result", "status": "ok", "result_ref": "result:reader",
              "research_id": "study", "object_ref": "result:parent#" + ptr,
              "data": {"value": "original"}}
    other = {**parent, "research_id": "other", "result_ref": "result:other"}
    results = {r["result_ref"]: r for r in (parent, reader, other)}
    handles = EvidenceHandles()
    handles.register(reader)
    handles.register(other)
    handles.register_history("result:parent#" + ptr)
    text = (
        "[引文](E1#/data/value) [同一出处](H1) [错误研究](E2) [不存在](E9) "
        "[猜的](result:parent) [日志](E1#/input) `[示例](E1)`"
    )
    links = evidence_links("study", text, handles, results.__getitem__)
    assert set(links) == {"E1#/data/value", "H1"}
    assert links["E1#/data/value"] == links["H1"]
    assert links["H1"]["id"] == parent["result_ref"]
    assert links["H1"]["location"]["pointer"] == ptr
    assert not evidence_links("study", text, handles, {reader["result_ref"]: reader}.get)


def test_reply_opens_a_saved_script_revision_even_before_it_is_executed():
    handles = EvidenceHandles()
    roots = {}

    def issue(tool, **value):
        ref = f"result:{len(roots) + 1:064x}"
        roots[ref] = dict(
            status="ok", tool=tool, research_id="s", result_ref=ref, data={"value": value}
        )
        handles.register(roots[ref])
        return handles.references[ref]

    first = {"name": "analysis.py", "revision": "one"}
    next_version = {**first, "revision": "two"}
    script = issue("code.workspace", **first, text="print(1)")
    edit = issue("code.edit", **next_version, parent_revision="one")
    listing = issue("code.workspace", files=[next_version, {"name": "b.R", "revision": "b"}])
    diff = issue("code.workspace", **next_version, from_revision="one", diff="change")
    missing_end = issue("code.workspace", **next_version, diff="change")

    def ref(revision):
        return {"kind": "script_revision", "id": revision}

    hrefs = {
        script: ref("one"),
        script + "#/data/value/text": ref("one"),
        edit: ref("two"),
        listing + "#/data/value/files/1": ref("b"),
        diff: {**ref("two"), "from_revision": "one"},
        diff + "#/data/value/diff": {**ref("two"), "from_revision": "one"},
        diff + "#/data/value/from_revision": ref("one"),
        diff + "#/data/value/revision": ref("two"),
    }
    invalid = [
        missing_end, diff + "#/data/value/name", listing, listing + "#/data/value/files/2",
        edit + "#/data/value/parent_revision", script + "#/data/value/missing",
    ]
    text = " ".join(f"[脚本]({key})" for key in [*hrefs, *invalid])
    assert evidence_links("s", text, handles, roots.get) == hrefs
    assert evidence_links("other", text, handles, roots.get) == {}
    roots[handles.locations[edit]]["status"] = "error"
    assert edit not in evidence_links("s", text, handles, roots.get)


def test_edition_id_and_evidence_alias_open_only_the_same_issued_publication():
    handles, results = EvidenceHandles(), {}

    def receipt(identity, *, outcome="published", study="s", registered=True, status="ok"):
        ref = f"result:{len(results) + 1:064x}"
        value = dict(id=identity, report_id=identity, research_id=study, publication=outcome)
        record = dict(
            tool="workspace.report.generate", result_ref=ref, research_id=study,
            status=status, data={"value": value},
        )
        if registered:
            handles.register(record)
        results[ref] = record

    receipt("same", outcome="draft")
    receipt("outside", study="other")
    receipt("notissued", registered=False)
    receipt("failed", status="error")
    text = (
        "[草稿](E1) [阅读](same) [同名](outside) [未发出](notissued) [失败](failed) "
        "[局部](same#unknown) [其他](https://example.org/same)"
    )
    assert not evidence_links("s", text, handles, results.get, issued=results)
    receipt("same")
    receipt("later")
    target = {"kind": "report", "id": "same"}
    assert evidence_links("s", text + " [原件](E4)", handles, results.get, issued=results) == {
        "same": target, "E4": target,
    }
    assert not evidence_links("s", text, handles, lambda _: None, issued=results)
