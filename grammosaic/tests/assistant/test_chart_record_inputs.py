"""An issued mark can reopen calculation rows without declaring them participants."""

import csv
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.assistant.tasks.object_readings import bind_screen_selection, object_readings
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.native_bindings import computation_inputs, direct_readers
from grammosaic.assistant.workflows.hosted_prompt import HostedPrompt
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.code_inputs import ArtifactInput, resolve_files
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients

TABLE = ("key,scope\n" + "".join(f"l{i},private row {i}\n" for i in range(200))).encode()


@pytest.mark.parametrize("saved_csv", [TABLE], indirect=True, ids=["ordered-csv"])
def test_record_inputs_from_screen_attachment_and_artifact(saved_csv, tmp_path, monkeypatch):
    _, service, owner, research, run, _ = saved_csv
    rows = list(range(173, 1, -2))
    link = dict(run_id=run.id, artifact_name="data.csv", source_rows_column="basis")
    selection = {"items": [
        {"id": "one", "sources": [], "linked_rows": [{**link, "row_indices": []}]},
        {"id": "two", "sources": [], "linked_rows": [{**link, "row_indices": rows}]},
        {"id": "old", "sources": []},
    ]}
    request = dict(kind="code", run_id="chart", artifact_name="chart.view.json",
                   selection_ids=["one", "two", "old"])

    def read_marks(svc, who, study, source, name, marks):
        assert (svc, who, study) == (service, owner, research)
        assert (source, name, marks) == ("chart", "chart.view.json", request["selection_ids"])
        return SimpleNamespace(model_dump=lambda **kwargs: deepcopy(selection))

    monkeypatch.setattr("grammosaic.research.code_views.read_visual_selection", read_marks)
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, research)
        agent = ResearchAgent(
            tools, ctx, TaskRequirements(allowed_tools=["code.artifact", "code.execute"])
        )
        readings = object_readings(service, ctx, request)
        passive = bind_screen_selection(ctx, request, readings)
        assert passive and not ctx.references
        agent.handles.register(passive)
        frame = agent.handles.encode({
            "current_request": {"screen_focus_at_send": request}, "object_readings": readings,
        })
        prompt = HostedPrompt({}, [], None, {}, agent.handles)
        messages = prompt.render(frame, "guide", "these records", None)
        screen, = messages[1]["content"]["research_context"]["object_readings"]
        views = [screen]
        for tool, value in (
            ("workspace.reference", {
                "kind": "code", "request": request, "value": {"artifacts": []},
            }),
            ("code.artifact", {"run_id": "chart", "name": request["artifact_name"]}),
        ):
            receipt = dict(
                tool=tool, status="ok", result_ref="result:" + tool, research_id=research,
                data={"value": {**value, "visual_selection": selection}},
            )
            ctx.results[receipt["result_ref"]] = receipt
            agent.handles.register(receipt)
            views.append(agent.handles.encode(compact(receipt))["data"]["value"])

        def resolved(tool, args):
            return agent.trusted_arguments(tool, agent.handles.decode_inputs(args))

        for i, view in enumerate(views):
            assert str(rows) not in json.dumps(view) and "private row" not in str(view)
            key = "selected_marks" if i == 0 else "visual_selection"
            chart = view[key]
            assert "member_input" not in chart
            empty, mark, old = chart["items"]
            assert empty["record_inputs"] == [{**link, "records": 0}]
            assert "record_inputs" not in old
            assert not computation_inputs({key: {"items": [empty]}})
            assert computation_inputs(view) == {"artifact"}
            assert direct_readers(["code.artifact"], {key: chart}) == ["code.artifact"]
            entry, = mark["record_inputs"]
            assert entry["records"] == len(rows)
            assert entry["source_rows_column"] == "basis"
            read = entry["read"]["arguments"]
            mount = entry["selected_file"]
            assert mount["row_indices"] == read["row_indices"]
            args = resolved("code.artifact", read)
            assert args["row_indices"] == rows
            actual = tools.call(ctx, "code.artifact", args)
            assert actual.status == "ok", actual.error
            raw = actual.model_dump(mode="json")
            original = deepcopy(raw)
            agent.handles.register(raw)
            reply = agent.handles.encode_receipt(compact(raw))
            assert raw == original
            assert "input" not in reply
            effective = tools.call(ctx, "evidence.result", agent.handles.decode_inputs(
                reply["input_read"]["arguments"]
            ))
            assert effective.data["value"] == raw["input"]
            value = reply["data"]["value"]
            assert value["selection"]["row_indices"] == rows
            assert value["selection"]["rows"] == actual.data["value"]["selection"]["rows"]
            assert value["basis_read"]["arguments"]["target"]["row_indices"] == rows
            assert json.dumps(reply).count(json.dumps(rows)) == 2
            reopened = value["selected_file"]
            assert reopened["row_indices"]["selection_ref"].endswith("/selection/row_indices")
            assert resolved("code.artifact", {
                **read, "row_indices": reopened["row_indices"],
            }) == args
            with pytest.raises(ValueError, match="different table or run"):
                resolved("code.artifact", {
                    **read, "name": "other.csv", "row_indices": reopened["row_indices"],
                })
            files = resolved("code.execute", {"files": [mount]})["files"]
            assert resolved("code.execute", {"files": [reopened]})["files"] == files
            folder = tmp_path / f"mounted-{i}"
            resolve_files(service, owner, research, [ArtifactInput(**files[0])], folder)
            with (folder / files[0]["name"]).open(encoding="utf-8-sig") as mounted:
                records = list(csv.reader(mounted))
            assert records[1:] == actual.data["value"]["selection"]["rows"]
            assert [r[0] for r in records[1:]] == [f"l{n}" for n in rows]
            for wrong in ({"run_id": "other"}, {"artifact_name": "other.csv"}):
                with pytest.raises(ValueError, match="different table or run"):
                    resolved("code.execute", {"files": [{**mount, **wrong}]})
            pointer = read["row_indices"]["selection_ref"]
            assert "/items/1/linked_rows/0/row_indices" in pointer
            with pytest.raises(ValueError):
                resolved("code.artifact", {**read, "row_indices": {
                    "selection_ref": pointer.replace("/items/1/", "/items/0/"),
                }})
            # A saved address does not broaden an independent reviewer's scope.
            decoded = agent.handles.decode_inputs(read)
            root = decoded["row_indices"]["selection_ref"].partition("#")[0]
            ctx.loaded_evidence_refs.add(root)
            ctx.worker_scope = {"review": {"facts": {"nodes": {}}}}
            with pytest.raises(ValueError, match="Independent review"):
                resolved("code.execute", {"files": [mount]})
            ctx.worker_scope = None
        assert not direct_readers(["code.artifact"], {"items": [mark]})
    finally:
        tools.close()
