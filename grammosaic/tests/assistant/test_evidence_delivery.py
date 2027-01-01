"""Compare confirmed requests with exact subsets of immutable results."""

import json

import pytest

from grammosaic.assistant.tasks.evidence_delivery import audit as audit_inputs
from grammosaic.assistant.tasks.evidence_delivery import bind_receipts
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.errors import NotFoundError
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import start
from tests.fixtures.assistant.discussion import Discussion
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients

CSV = ("key,n\n" + "".join(f"example-{i},{i}\n" for i in range(100))).encode()


@pytest.mark.parametrize("saved_csv", [CSV], indirect=True, ids=["100-rows"])
def test_selected_rows_after_compaction_are_per_request(action_lab, saved_csv):
    _, _, owner, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    store = action_lab.runtime.store
    address = {"kind": "code", "run_id": run.id, "artifact_name": "data.csv"}
    log.compact = True
    first = log.ask("这三行的值是什么？", references=[{**address, "row_indices": [5, 1, 8]}])
    log.compact = False
    log.steps = [
        {
            "kind": "tool",
            "name": "code.artifact",
            "arguments": {"run_id": run.id, "name": "data.csv", "row_indices": [99, 23]},
        }
    ]
    second = log.ask("另读两行", parent_id=first)
    for task_id, rows in ((first, [5, 1, 8]), (second, [99, 23])):
        audit = store.evidence_delivery(owner, study, task_id)
        tables = [r for event in audit for r in event["ranges"] if r["kind"] == "table"]
        assert len(tables) == 1, audit
        assert tables[0]["row_indices"] == rows
        assert tables[0]["column_indices"] == [0, 1]
        assert tables[0]["run_id"] == run.id
        assert "example-" not in str(audit)
        assert all(event["status"] == "delivered" for event in audit)
        with pytest.raises(NotFoundError):
            store.evidence_delivery("another-owner", study, task_id)
    sibling = log.ask("不看任何表格", parent_id=first, reading_cleared=True)
    assert store.evidence_delivery(owner, study, sibling) == []


def _save(lab, task, tool, ref, value, **extra):
    receipt = {"status": "ok", "tool": tool, "result_ref": ref, "data": {"value": value}, **extra}
    assert lab.runtime.store.write(
        task["id"],
        task["generation"],
        "tool_completed",
        {"tool": tool, "result_ref": ref},
        artifact=receipt,
    )
    return receipt


def test_image_requires_confirmed_attachment_and_interruption_remains_unknown(action_lab):
    lab = action_lab
    task = start(lab)
    store = lab.runtime.store
    handles = EvidenceHandles()
    image = {
        "source": {"kind": "upload", "id": "f"},
        "page": 4,
        "region": [0.1, 0.2, 0.5, 1],
        "version": "sha",
    }
    receipt = _save(
        lab, task, "evidence.page", "result:crop", {"page_image": image, "delivery": "requested"}
    )
    handles.register(receipt)
    emit = bind_receipts(lambda *a: store.write(task["id"], 1, *a), handles)
    address = lab.owner, lab.research["id"], task["id"]
    assert store.evidence_delivery(*address) == []
    for index, (kind, details) in enumerate(
        [
            ("model_failed", {"outcome": "not_sent"}),
            ("model_completed", {"metrics": {"codex_image_omissions": {"result:crop": "omitted"}}}),
            (
                "model_completed",
                {"metrics": {"codex_image_count": 1, "codex_image_refs": ["result:crop"]}},
            ),
            ("model_failed", {"outcome": "rejected"}),
            (None, {}),
        ]
    ):
        assert emit(
            "model_started",
            {
                "call_id": str(index),
                "input": [{"type": "function_call_output", "output": handles.encode(receipt)}],
            },
        )
        if kind:
            assert emit(kind, {"call_id": str(index), **details})
    entries = store.evidence_delivery(*address)
    assert [e["status"] for e in entries] == [
        "not_sent",
        "not_sent",
        "delivered",
        "rejected",
        "unknown",
    ]
    assert entries[2]["ranges"] == [{"kind": "image", **image}]
    assert entries[-1]["outcome_event_id"] is None

    denied = _save(lab, task, "evidence.page", "result:denied", {
        "page_image": dict(image, permission_required=True), "delivery": "not_authorized",
    })
    handles.register(denied)
    assert emit("model_started", {
        "call_id": "no-access",
        "input": [{"type": "function_call_output", "output": handles.encode(denied)}],
    })
    assert emit("model_completed", {"call_id": "no-access", "metrics": {}})
    assert store.evidence_delivery(*address)[-1]["status"] == "not_sent"
    assert _decision_ranges(lab, task["id"]) == [
        {"kind": "image", **image, "upload_id": "f", "sha256": "sha"}
    ]


def test_pdf_page_and_project_characters_are_exact(action_lab):
    import pymupdf

    from tests.fixtures.inquiry import ok
    from tests.fixtures.knowledge import upload
    from tests.fixtures.research_archives import packed, send

    lab = action_lab
    rid = lab.research["id"]
    log = Discussion(lab)
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Unopened page")
        pdf.new_page().insert_text((50, 50), "Reading page")
        document = upload(lab, pdf.tobytes(), "grammar.pdf")
    project = ok(send(lab.a, rid, packed(("文/main.R", "汉字加短句".encode()))))["project"]
    address = {"project_id": project["id"], "revision": project["revision"]}
    log.steps = [
        {
            "kind": "tool",
            "name": "research.files",
            "arguments": {
                **address,
                "path": "文/main.R",
                "offset": 1,
                "limit": 3,
            },
        },
        {
            "kind": "tool",
            "name": "research.files",
            "arguments": {"file_id": document["id"], "page": 2},
        },
    ]
    task = log.ask("阅读程序和论文", references=[{"kind": "project", **address}])
    audit = lab.runtime.store.evidence_delivery(lab.owner, rid, task)
    project_text, pdf_text = [r for event in audit for r in event["ranges"]]
    assert (
        project_text.items()
        >= dict(
            **address,
            path="文/main.R",
            kind="project_text",
            start=1,
            end=4,
        ).items()
    )
    assert (
        pdf_text.items()
        >= dict(
            upload_id=document["id"],
            sha256=document["sha256"],
            page=2,
            kind="text",
            start=0,
            end=len("Reading page\n"),
        ).items()
    )
    assert "Reading page" not in str(audit) and "字加短" not in str(audit)


def test_native_callback_follows_only_returned_cells(action_lab):
    lab = action_lab
    task = start(lab)
    store = lab.runtime.store
    handles = EvidenceHandles()
    address = lab.owner, lab.research["id"], task["id"]
    original = _save(
        lab,
        task,
        "code.artifact",
        "result:table",
        {
            "run_id": "run",
            "name": "result.csv",
            "sha256": "filehash",
            "selection": {
                "row_indices": [15, 8],
                "columns": ["a", "b"],
                "rows": [["x", "p" * 17000], ["x", "y"]],
            },
        },
    )
    target = "result:table#/data/value/selection/rows/0/1"
    cell = _save(
        lab,
        task,
        "evidence.result",
        "result:cell",
        "p" * 17000,
        input={"result_ref": target},
        object_ref=target,
    )
    handles.register(original)
    handles.register(cell)
    emit = bind_receipts(lambda *a: store.write(task["id"], 1, *a), handles)
    assert emit(
        "model_started",
        {
            "call_id": "cli",
            "input": [{"role": "user", "content": json.dumps(handles.encode(original))}],
        },
    )
    for callback, receipt in enumerate([compact(original), cell]):
        assert emit(
            "native_feedback",
            {
                "call_id": "cli",
                "callback_id": str(callback),
                "input": {"results": [handles.encode_receipt(receipt)]},
            },
        )
    assert all(e["status"] == "unknown" for e in store.evidence_delivery(*address))
    assert emit(
        "model_completed",
        {"call_id": "cli", "response": {}, "metrics": {"codex_feedback_ids": ["0", "1"]}},
    )
    overview, selected = store.evidence_delivery(*address)
    assert overview["status"] == selected["status"] == "delivered"
    with store.database.session() as session:
        gaps = []
        [earlier] = audit_inputs(
            session, *address[1:], through_event_id=overview["event_id"], gaps=gaps
        )
        assert not gaps
        assert earlier["status"] == "delivered"
        assert earlier["outcome_event_id"] > earlier["event_id"]
        assert earlier["ranges"] == [
            dict(r, column_count=2, table_format="csv") for r in overview["ranges"]
        ]
    assert [(r["row_indices"], r["column_indices"]) for r in overview["ranges"]] == [
        ([15], [0]),
        ([8], [0, 1]),
    ]
    assert selected["callback_id"] == "1" and selected["source_ref"] == target
    assert selected["ranges"] == [
        dict(
            kind="table",
            run_id="run",
            sha256="filehash",
            artifact_name="result.csv",
            row_indices=[15],
            column_indices=[1],
        )
    ]
    request = store.model_request(*address, selected["event_id"])
    assert request["receipt_refs"] == {"E2": "result:cell"}
    assert emit("model_started", {"call_id": "interrupted", "input": []})
    for callback in ("sent", "pending"):
        assert emit(
            "native_feedback",
            {
                "call_id": "interrupted",
                "callback_id": callback,
                "input": {"results": [handles.encode_receipt(cell)]},
            },
        )
    assert emit(
        "model_completed",
        {
            "call_id": "interrupted",
            "response": {},
            "metrics": {"codex_feedback_ids": ["sent"], "codex_interrupted": True},
        },
    )
    assert [e["status"] for e in store.evidence_delivery(*address)[-2:]] == ["unknown", "not_sent"]


def test_large_directory_then_local_segment_rereads_only_one_matching_row(action_lab):
    lab = action_lab
    task = start(lab)
    store = lab.runtime.store
    handles = EvidenceHandles()
    table = _save(
        lab,
        task,
        "research.files",
        "result:upload",
        {
            "file": {"id": "f", "sha256": "version"},
            "format": "csv",
            "columns": ["code"],
            "offset": 0,
            "lookup": {"source_rows": 1000},
            "row_numbers": [2 + i * 5 for i in range(100)],
            "rows": [[str(i * 5)] for i in range(100)],
        },
    )
    row = _save(
        lab,
        task,
        "evidence.result",
        "result:row",
        ["35"],
        object_ref="result:upload#/data/value/rows/7",
    )
    handles.register(table)
    handles.register(row)
    emit = bind_receipts(lambda *a: store.write(task["id"], 1, *a), handles)
    page = handles.encode_receipt(compact(table))
    assert "rows" not in page["data"]["value"]
    assert emit(
        "model_started",
        {
            "call_id": "local",
            "input": [
                {"type": "function_call_output", "output": json.dumps(page)},
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "read that row"},
                        {
                            "type": "input_text",
                            "text": json.dumps(
                                {
                                    "workbench_readings": [
                                        {"receipt": handles.encode_receipt(row)}
                                    ],
                                }
                            ),
                        },
                    ],
                },
            ],
        },
    )
    assert emit("model_completed", {"call_id": "local", "response": {}})
    directory, exact = store.evidence_delivery(lab.owner, lab.research["id"], task["id"])
    assert directory["ranges"] == []
    assert exact["ranges"] == [
        dict(kind="table", upload_id="f", sha256="version", row_indices=[35], column_indices=[0])
    ]


def test_chart_selection_locates_the_mark_and_only_its_plotted_values(action_lab, saved_csv):
    from grammosaic.research.code_views import save_chart
    from tests.fixtures.saved_chart import command

    _, service, owner, study, run, _ = saved_csv
    chart = save_chart(service, owner, study, run.id, command())
    log = Discussion(action_lab, study)
    task = log.ask(
        "解释选中的图形",
        references=[
            {
                "kind": "code",
                "run_id": run.id,
                "artifact_name": chart.name,
                "selection_ids": ["row-0"],
            }
        ],
    )
    [receipt] = action_lab.runtime.store.evidence_delivery(owner, study, task)
    marks, plotted = receipt["ranges"]
    assert marks["selection_ids"] == ["row-0"] and marks["sha256"] == chart.sha256
    assert plotted["artifact_name"] == "data.csv"
    assert plotted["row_indices"] == [0] and plotted["column_indices"] == [0, 1, 2]


@pytest.mark.parametrize(
    "saved_csv", [b"category,hidden,value,group\nB,private,2,g1\nA,secret,3,g2\n"], indirect=True
)
def test_whole_chart_in_context_exposes_only_plotted_columns(action_lab, saved_csv):
    from grammosaic.research.code_views import save_chart
    from tests.fixtures.saved_chart import command

    _, service, owner, study, run, _ = saved_csv
    chart = save_chart(service, owner, study, run.id, command())
    log = Discussion(action_lab, study)
    task = log.ask("查看整张图", references=[
        {"kind": "code", "run_id": run.id, "artifact_name": chart.name},
    ])
    summary, plotted = _decision_ranges(action_lab, task)
    assert summary["kind"] == "table_summary" and summary["column_indices"] == [2]
    assert plotted["sha256"] == run.artifacts[0].sha256
    assert plotted["artifact_name"] == "data.csv" and plotted["column_count"] == 4
    assert plotted["column_indices"] == [0, 2, 3] and plotted["row_indices"] == [0, 1]
    log.steps = [{"kind": "tool", "name": "code.artifact", "arguments": {
        "run_id": run.id, "name": chart.name, "mark_query": "B",
    }}]
    task = log.ask("只检索 B")
    assert _decision_ranges(action_lab, task) == [dict(
        kind="chart_values", run_id=run.id, artifact_name="data.csv",
        sha256=run.artifacts[0].sha256,
    )]


def test_two_readings_on_the_same_page_preserve_their_passage_ids(action_lab):
    lab = action_lab
    task = start(lab)
    store = lab.runtime.store
    handles = EvidenceHandles()
    emit = bind_receipts(lambda *a: store.write(task["id"], 1, *a), handles)
    outputs = []
    for passage in ("first", "second"):
        receipt = _save(lab, task, "research.files", "result:" + passage, {
            "file": {"id": "paper", "sha256": "v1"},
            "source": {"passage_id": passage, "page_start": 5},
            "text": "same", "page": 5,
        })
        handles.register(receipt)
        outputs.append({"type": "function_call_output", "output": handles.encode(receipt)})
    assert emit("model_started", {"call_id": "comparison", "input": outputs})
    assert emit("model_completed", {"call_id": "comparison", "metrics": {}})
    log = store.evidence_delivery(lab.owner, lab.research["id"], task["id"])
    assert [
        (span["page"], span["passage_id"], span["start"], span["end"])
        for entry in log for span in entry["ranges"]
    ] == [(5, "first", 0, 4), (5, "second", 0, 4)]


def test_decision_distinguishes_overview_full_csv_and_execution_output(action_lab):
    lab = action_lab
    task = start(lab)
    store = lab.runtime.store
    handles = EvidenceHandles()
    emit = bind_receipts(lambda *a: store.write(task["id"], 1, *a), handles)
    outputs = []

    def send(tool, ref, value, **kwargs):
        receipt = _save(lab, task, tool, "result:" + ref, value, **kwargs)
        handles.register(receipt)
        outputs.append({
            "type": "function_call_output", "output": handles.encode_receipt(compact(receipt))
        })

    for name, content in [
        ("large.csv", CSV.decode()),
        ("small.csv", '\ufeffitem,n\r\n"one\ntwo",1\r\nthree,2\r\n'),
    ]:
        send("code.artifact", name, dict(run_id="r", name=name, sha256=name, content=content))
    send("code.execute", "calc", {
        "id": "r", "status": "succeeded", "stdout": "hidden",
        "case_results": [{"key": "first", "status": "succeeded"}],
        "saved_tables": [{
            "name": "tiny.csv", "sha256": "tiny", "columns": ["v"], "row_indices": [0],
            "rows": [["secret"]],
        }],
    })
    send("code.read", "page", {
        "run_id": "r", "text_field": "stdout", "text": "字\n", "offset_bytes": 17,
    })
    assert emit("model_started", {"call_id": "first", "input": outputs})
    assert emit("model_completed", {"call_id": "first", "metrics": {}})
    address = lab.research["id"], task["id"]
    initial = store.evidence_delivery(lab.owner, *address)
    assert initial[0]["ranges"] == []
    assert [r["kind"] for r in initial[1]["ranges"]] == ["text"]
    with store.database.session() as session:
        gaps = []
        readings = audit_inputs(
            session, *address, through_event_id=initial[0]["event_id"], gaps=gaps
        )
    assert not gaps and "secret" not in str(readings) and "hidden" not in str(readings)
    large, small, calc, page = [item["ranges"] for item in readings]
    assert large == [dict(
        kind="table_summary", run_id="r", artifact_name="large.csv", sha256="large.csv",
        table_format="csv", column_count=2, column_indices=[1], total_rows=100,
    )]
    assert small[0]["full_table"] and small[0]["row_indices"] == [0, 1]
    assert small[0]["column_indices"] == [0, 1]
    assert [r["kind"] for r in calc] == ["run_status", "case_status", "table"]
    assert calc[-1]["total_rows"] == 1 and calc[-1]["column_indices"] == [0]
    assert page == [dict(
        kind="run_text", run_id="r", text_field="stdout", characters=2, offset_bytes=17,
    )]


def test_decision_missing_archive_is_a_gap_only_after_the_request(action_lab):
    from grammosaic.storage.workspace import ModelRequestRow

    lab = action_lab
    task = start(lab)
    store = lab.runtime.store
    address = lab.research["id"], task["id"]
    assert store.write(task["id"], 1, "model_started", {"call_id": "gone", "input": []})
    last = store.events(lab.owner, *address)[-1]["id"]
    with store.database.session() as session:
        session.delete(session.get(ModelRequestRow, last))
        session.flush()
        gaps = []
        assert not audit_inputs(session, *address, through_event_id=last - 1, gaps=gaps)
        assert not gaps
        assert not audit_inputs(session, *address, through_event_id=last, gaps=gaps)
        assert gaps == [{"event_id": last, "reason": "missing_request"}]


def test_decision_reopens_only_the_requested_part_of_a_prior_task(action_lab):
    lab = action_lab
    store = lab.runtime.store
    old = start(lab)
    _save(lab, old, "code.artifact", "result:earlier", {
        "run_id": "old-run", "name": "a.csv", "sha256": "version",
        "selection": {
            "row_indices": [7, 1], "columns": ["item", "n"], "rows": [["a", "1"], ["b", "2"]],
        },
    })
    assert store.write(old["id"], 1, "result", {}, status="succeeded")
    task = start(lab)
    target = "result:earlier#/data/value/selection/rows/1/0"
    cell = _save(lab, task, "evidence.result", "result:cell", "b", object_ref=target)
    assert store.write(task["id"], 1, "model_started", {
        "call_id": "reread", "input": [{"type": "function_call_output", "output": cell}],
    })
    assert store.write(task["id"], 1, "model_completed", {"call_id": "reread"})
    address = lab.research["id"], task["id"]
    last = store.events(lab.owner, *address)[-1]["id"]
    with store.database.session() as session:
        gaps = []
        [reading] = audit_inputs(session, *address, through_event_id=last, gaps=gaps)
        assert not gaps and reading["source_ref"] == target
        assert reading["ranges"] == [dict(
            kind="table", run_id="old-run", artifact_name="a.csv", sha256="version",
            table_format="csv", column_count=2, row_indices=[1], column_indices=[0],
        )]


def _decision_ranges(lab, task):
    store = lab.runtime.store
    address = lab.research["id"], task
    last = store.events(lab.owner, *address)[-1]["id"]
    with store.database.session() as session:
        gaps = []
        entries = audit_inputs(session, *address, through_event_id=last, gaps=gaps)
        assert not gaps
        return [
            part for entry in entries if entry["status"] == "delivered" for part in entry["ranges"]
        ]


def test_evidence_trace_positions_for_an_upload_and_its_output_copy(action_lab, saved_csv):
    from tests.fixtures.inquiry import ok
    from tests.fixtures.workspace import op

    client, _, _, study, run, raw = saved_csv
    log = Discussion(action_lab, study)
    file = ok(client.post(
        f"/api/researches/{study}/files", params=op(filename="copy.csv", purpose="data"),
        content=raw, headers={"Content-Type": "application/octet-stream"},
    ))
    log.steps = [
        {"kind": "tool", "name": "workspace.read", "arguments": {
            "part": "evidence", "target": target,
        }}
        for target in (
            dict(kind="upload", id=file["id"], version=file["sha256"], row_indices=[1]),
            dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[0]),
        )
    ]
    task = log.ask("复核原件和产物各一行")
    first, second = _decision_ranges(action_lab, task)
    assert first["upload_id"] == file["id"] and first["row_indices"] == [1]
    assert second["run_id"] == run.id and second["row_indices"] == [0]
    for part in first, second:
        assert part["sha256"] == file["sha256"] and part["table_format"] == "csv"
        assert part["column_indices"] == [0, 1, 2] and part["column_count"] == 3


def test_table_delivery_from_a_complete_project_member_never_a_prefix(action_lab):
    from tests.fixtures.inquiry import ok
    from tests.fixtures.research_archives import packed, send

    lab = action_lab
    raw = b"item,n\nA,1\nB,2\n"
    project = ok(send(lab.a, lab.research["id"], packed(("data.csv", raw))))["project"]
    args = {"project_id": project["id"], "revision": project["revision"], "path": "data.csv"}
    log = Discussion(lab)
    log.steps = [
        {"kind": "tool", "name": "research.files", "arguments": dict(args, limit=n)}
        for n in (len(raw) - 4, len(raw))
    ]
    task = log.ask("先看开头，再看全表")
    prefix, whole, table = _decision_ranges(lab, task)
    assert prefix["end"] < whole["end"]
    assert prefix["sha256"] == whole["sha256"] == table["sha256"]
    assert table["row_indices"] == [0, 1] and table["table_format"] == "csv"


def test_input_preview_counts_only_literal_fields_and_never_a_mount(action_lab):
    from grammosaic.research.code_inputs import file_preview

    lab = action_lab
    task = start(lab)
    store = lab.runtime.store
    preview = file_preview(b"id,value\nA," + b"x" * 140 + b"\nB,2\nC,3\n", "csv")
    item = dict(name="copy", format="csv", sha256="identical", preview=preview)
    run = _save(lab, task, "code.execute", "result:run", {
        "id": "r", "resolved_files": [item], "status": "succeeded",
    })
    read = _save(lab, task, "code.read", "result:preview", {
        "id": "r", "input_file": "copy", **item,
    })
    for receipt in (run, read):
        call_id = receipt["result_ref"]
        assert store.write(task["id"], 1, "model_started", {
            "call_id": call_id,
            "input": [{"type": "function_call_output", "output": compact(receipt)}],
        })
        assert store.write(task["id"], 1, "model_completed", {"call_id": call_id})
    ranges = _decision_ranges(lab, task["id"])
    assert [r["kind"] for r in ranges] == ["run_status", "table", "table"]
    assert [(r["row_indices"], r["column_indices"]) for r in ranges[1:]] == [
        ([0], [0]), ([1], [0, 1]),
    ]
    assert all(r["sha256"] == "identical" and r["table_format"] == "csv" for r in ranges[1:])


def test_mark_reread_counts_one_cell_of_an_unplotted_upload(action_lab):
    lab = action_lab
    task = start(lab)
    store = lab.runtime.store
    upload = {"file_id": "original", "sha256": "saved", "filename": "a.tab"}
    _save(lab, task, "code.artifact", "result:mark", {
        "run_id": "run", "name": "chart.view.json", "visual_selection": {
            "items": [{"id": "bar", "sources": [{
                "sha256": "saved", "reference": {"upload": upload},
                "selection": {
                    "columns": ["x", "hidden"], "rows": [["x", "yes"]], "row_indices": [9],
                },
            }]}],
        },
    })
    target = "result:mark#/data/value/visual_selection/items/0/sources/0/selection/rows/0/1"
    cell = _save(lab, task, "evidence.result", "result:cell", "yes", object_ref=target)
    assert store.write(task["id"], 1, "model_started", {
        "call_id": "one", "input": [{"type": "function_call_output", "output": cell}],
    })
    assert store.write(task["id"], 1, "model_completed", {"call_id": "one"})
    assert _decision_ranges(lab, task["id"]) == [dict(
        kind="table", sha256="saved", mark="bar", upload_id="original", table_format="tsv",
        column_count=2, row_indices=[9], column_indices=[1],
    )]
