"""A selected CSV retains one ordered source position across the CLI boundary."""

import json
from copy import deepcopy

import pytest

from grammosaic.assistant.tasks.actions import register_reference
from grammosaic.assistant.tasks.discussion_scope import prior_readers
from grammosaic.assistant.tasks.object_readings import bind_previous_tables
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.workflows.code_feedback import selected_output
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.artifact_csv import csv_records
from grammosaic.research.code_inputs import ArtifactInput, resolve_files
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.discussion import Discussion, context, reading
from tests.fixtures.record_links import upload
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients

LONG = "特殊原值" + "x" * 170_000
SYNTHETIC = (
    f"key,note\nl0,{LONG}\n"
    + "".join(f"l{i},original-{i}-{'y' * 72}\n" for i in range(1, 321))
).encode()
ROWS = [*range(317, 0, -1), 0]


def previous_reader(request):
    for message in request["input"]:
        if isinstance(message.get("content"), dict):
            body = message["content"]
            if "research_context" in body:
                return body["research_context"]["previous_subject"]["readers"][0]
            for delta in body.get("research_state_changes", ()):
                if delta["path"] == ["previous_subject"]:
                    return delta["value"]["readers"][0]
    raise AssertionError("missing previous subject")


@pytest.mark.parametrize("saved_csv", [SYNTHETIC], indirect=True, ids=["ordered"])
def test_large_attachment_survives_another_turn_and_branch_without_transmitting_it(
    saved_csv, action_lab
):
    _, _, _, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    ref = dict(kind="code", run_id=run.id, artifact_name="data.csv", row_indices=ROWS)
    log.read = lambda request: context(request)["requested_reads"][0]["data"]["value"]["read"]
    first = log.ask("看一下这组记录。", references=[ref])
    for prompt in ("原行有哪些？", "另一种解释呢？"):
        log.read = previous_reader
        log.ask(prompt, parent_id=first)
        reader = previous_reader(log.requests[-2])
        assert reader["records"] == len(ROWS)
        assert reader["arguments"]["row_indices"]["selection_ref"].endswith("/request/row_indices")
        selected = reading(log.requests[-1])["value"]
        assert selected["selection"]["records"] == len(ROWS)
        assert selected["selected_file"]["row_indices"]["selection_ref"].endswith(
            "/selection/row_indices"
        )
    for i in range(len(log.requests)):
        body = log.body(i)
        assert "特殊原值" not in body
        assert json.dumps(ROWS) not in body
        assert "original-317" not in body


@pytest.mark.parametrize("saved_csv", [SYNTHETIC], indirect=True, ids=["long-field"])
def test_exact_field_basis_and_mount_resolve_only_in_the_issuing_study(saved_csv, tmp_path):
    _, service, owner, study, run, _ = saved_csv
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, study)
        agent = ResearchAgent(
            tools, ctx,
            TaskRequirements(allowed_tools=["code.artifact", "code.execute", "workspace.read"]),
        )
        subject = {
            "targets": [dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=ROWS)]
        }
        (index, located), = bind_previous_tables(ctx, subject)
        agent.handles.register(located)
        subject["_table_refs"] = {index: located["result_ref"] + "#/data/value/request"}
        reader, = prior_readers(subject)
        args = agent.trusted_arguments(reader["tool"], reader["arguments"])
        assert args["row_indices"] == ROWS
        result = tools.call(ctx, reader["tool"], args).model_dump(mode="json")
        original = deepcopy(result)
        agent.handles.register(result)
        value = agent.handles.encode_receipt(compact(result))["data"]["value"]
        assert result == original
        assert "rows" not in value["selection"]
        assert value["selection"]["records"] == len(ROWS)
        assert len(json.dumps(value)) < 4096
        target = agent.handles.decode_inputs(value["basis_read"]["arguments"])
        assert agent.trusted_arguments("workspace.read", target)["target"] == subject["targets"][0]
        with pytest.raises(ValueError):
            agent.trusted_arguments("workspace.read", {
                **target, "target": {**target["target"], "id": "other-run"},
            })
        with pytest.raises(ValueError):
            agent.trusted_arguments("workspace.read", {
                **target,
                "target": {"selection_ref": result["result_ref"] + "#/data/value/selection"},
            })
        first = value["selection"]["first_row_read"]["arguments"]
        item = tools.call(ctx, "evidence.result", agent.handles.decode_inputs(first))
        assert item.data["value"] == original["data"]["value"]["selection"]["rows"][0]
        assert item.data["value"][0] == "l317"
        mount = agent.handles.decode_inputs(value["selected_file"])
        files = agent.trusted_arguments("code.execute", {"files": [mount]})["files"]
        assert files[0]["row_indices"] == ROWS
        folder = tmp_path / "mounted"
        resolve_files(service, owner, study, [ArtifactInput(**files[0])], folder)
        with (folder / files[0]["name"]).open(encoding="utf-8-sig", newline="") as mounted:
            assert list(csv_records(mounted))[1:] == original["data"]["value"]["selection"]["rows"]
        for changed in ({"artifact_name": "folder/data.csv"}, {"run_id": "other"}):
            with pytest.raises(ValueError, match="different table or run"):
                agent.trusted_arguments("code.execute", {"files": [{**mount, **changed}]})
        ctx.results[result["result_ref"]]["research_id"] = "another-study"
        with pytest.raises(ValueError):
            agent.trusted_arguments("code.execute", {"files": [mount]})
        ctx.results[result["result_ref"]]["research_id"] = study

        single = tools.call(
            ctx, reader["tool"], {**args, "row_indices": [0]}
        ).model_dump(mode="json")
        agent.handles.register(single)
        view = agent.handles.encode_receipt(compact(single))["data"]["value"]["selection"]
        assert view["row_indices"] == [0] and view["rows"][0][0] == "l0"
        cell = view["rows"][0][1]
        assert cell["characters"] == len(LONG)
        args = agent.handles.decode_inputs(cell["original_read"]["arguments"])
        assert tools.call(ctx, "evidence.result", args).data["value"] == LONG
    finally:
        tools.close()


@pytest.mark.parametrize("focus", ["screen", "attachment"])
def test_uploaded_positions_stay_small_and_readable_on_screen_and_in_a_reply(
    saved_csv, action_lab, focus
):
    client, _, _, study, _, _ = saved_csv
    item = upload(client, f"/api/researches/{study}", SYNTHETIC, "records.csv")
    ref = dict(kind="upload", file_id=item["id"], sha256=item["sha256"], row_indices=ROWS)
    log = Discussion(action_lab, study)
    if focus == "screen":
        log.read = lambda request: context(request)["object_readings"][0]["read"]
        initial = log.ask("请核对现在这组记录。", viewing=ref)
    else:
        log.read = lambda request: context(request)["requested_reads"][0]["data"]["value"]["read"]
        initial = log.ask("请核对这组记录。", references=[ref])
    log.read = previous_reader
    log.ask("同一组里有没有缺失？", parent_id=initial)
    for reply in [log.requests[1], log.requests[-1]]:
        evidence = reading(reply)["evidence"]
        table = evidence["original"]["table"]
        assert table["records"] == evidence["position"]["records"] == len(ROWS)
        assert table["columns"] == ["key", "note"]
        assert "rows" not in table
        assert evidence["original"]["positions_for_code"]["reference"].endswith(
            "/target/row_indices"
        )
    for i in range(len(log.requests)):
        body = log.body(i)
        assert "特殊原值" not in body
        assert json.dumps(ROWS) not in body


def test_issued_upload_and_positions_run_together_in_exact_order(saved_csv):
    client, service, owner, study, _, _ = saved_csv
    root = f"/api/researches/{study}"
    source = 'key\tnote\nA\t"首\n条"\nB\t\n' + "".join(f"A\t例 {i}\n" for i in range(2, 70))
    item = upload(client, root, source.encode("utf-16"))
    other = upload(client, root, b"key\tnote\nA\tother\n")
    assert other["filename"] == item["filename"] and other["id"] != item["id"]
    rows = [*range(69, 34, -1), 1, 0]
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, study)
        agent = ResearchAgent(
            tools, ctx, TaskRequirements(allowed_tools=["workspace.read", "code.execute"])
        )
        request = dict(kind="upload", file_id=item["id"], sha256=item["sha256"], row_indices=rows)
        record = register_reference(ctx, {"kind": "upload", "value": item, "request": request})
        agent.handles.register(record)
        view = agent.handles.encode_receipt(selected_output(compact(record)))["data"]["value"]
        assert view["records"] == len(rows)
        args = agent.handles.decode_inputs(view["read"]["arguments"])
        resolved = agent.trusted_arguments("workspace.read", args)
        assert resolved["target"] == {
            "kind": "upload", "id": item["id"], "version": item["sha256"], "row_indices": rows,
        }
        with pytest.raises(ValueError):
            agent.trusted_arguments("workspace.read", {
                **args, "target": {**args["target"], "id": other["id"]},
            })
        with pytest.raises(ValueError):
            agent.trusted_arguments("workspace.read", {
                **args,
                "target": {"selection_ref": args["target"]["selection_ref"] + "/row_indices"},
            })
        bindings = agent.handles.decode_inputs({
            "files": [view["complete_file"]], "input_refs": [view["positions_for_code"]],
        })
        file, = bindings["files"]
        assert file["file_id"] == item["id"]
        output = tools.call(ctx, "code.execute", {
            "title": "核对上传原行", "language": "python", **bindings,
            "code": (
                "import csv, json\n"
                "positions=json.load(open('/work/input.json'))['positions']\n"
                f"with open('/work/files/{file['name']}',encoding='utf-16',newline='') as f:\n"
                "    table=list(csv.reader(f,delimiter='\\t'))[1:]\n"
                "print(json.dumps([table[i] for i in positions]))\n"
            ),
        })
        assert output.status == "ok", output.error.message
        assert json.loads(output.data["value"]["stdout"]) == [
            *[["A", f"例 {i}"] for i in rows[:-2]], ["B", ""], ["A", "首\n条"]
        ]
    finally:
        tools.close()


def test_judgment_and_inquiry_link_the_same_large_upload_without_repeating_it():
    target = dict(kind="upload", id="file", version="a"*64, row_indices=ROWS, column="note")
    receipt = dict(tool="workspace.read", status="ok", result_ref="R")
    for collection, items, field, destination in [
        ("judgments", "answers", "evidence", "evidence_reads"),
        ("inquiry", "findings", "readings", "readings_read"),
    ]:
        raw = {**receipt, "data": {collection: {items: [{field: [target]}]}}}
        given = compact(raw)["data"][collection][items][0]
        assert field not in given
        reference = given[destination]
        if isinstance(reference, list):
            reference, = reference
        source = "R#/data/" + collection + "/" + items + "/0/" + field
        assert reference == {
            "tool": "evidence.result",
            "arguments": {"result_ref": source + ("/0" if field == "evidence" else "")},
        }
        assert raw["data"][collection][items][0][field] == [target]
