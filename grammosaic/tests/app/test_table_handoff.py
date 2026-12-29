"""An attachment, an explicit reader and a script must select the same frozen rows."""

import csv
import hashlib
import json
from copy import deepcopy

import pytest

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.context import reference_directory
from grammosaic.assistant.tasks.object_readings import bind_screen_selection, object_readings
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.native_bindings import computation_inputs
from grammosaic.assistant.workflows.hosted_prompt import HostedPrompt
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.code import CodeArtifact, _root
from grammosaic.research.code_inputs import ArtifactInput, resolve_files
from grammosaic.research.code_views import ViewSource, save_chart
from grammosaic.research.objects import ChartMemberFocus, CodeReference
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.saved_chart import command
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients

TABLE = ("key,scope\n" + "".join(f"l{i},private row {i}\n" for i in range(200))).encode()


def _screen(agent, ctx, screen, readings):
    before = deepcopy(screen)
    observed = bind_screen_selection(ctx, screen, readings)
    assert observed and not ctx.references
    agent.handles.register(observed)
    prompt = HostedPrompt({}, [], None, {}, agent.handles)
    initial = agent.handles.encode({
        "current_request": {"screen_focus_at_send": screen},
        "object_readings": readings,
    })
    messages = prompt.render(deepcopy(initial), "guide", "this group", None)
    prompt.state["compacted"] = True
    again = prompt.render(deepcopy(initial), "guide", "this group", None)
    context = messages[1]["content"]["research_context"]
    assert not context.get("requested_reads") and not context.get("references")
    changes = again[1]["content"]["research_state_changes"]
    assert next(c["value"] for c in changes if c["path"] == ["object_readings"]) == (
        context["object_readings"]
    )
    assert screen == before
    original = (screen.get("member_focus") or screen)["row_indices"]
    assert str(original) not in json.dumps([messages, again])
    reading, = context["object_readings"]
    assert reading["source"] == "screen"
    raw = agent.tools.call(
        ctx, "evidence.result", agent.handles.decode_inputs(reading["request_read"]["arguments"])
    )
    assert raw.data["value"] == before
    return reading


@pytest.mark.parametrize("saved_csv", [TABLE], indirect=True, ids=["ordered-csv"])
def test_long_selection_is_one_binding_for_read_and_mount(saved_csv, tmp_path):
    _, service, owner, research, run, _ = saved_csv
    selected = list(range(169, 1, -2))
    request = CodeReference(
        kind="code", run_id=run.id, artifact_name="data.csv", row_indices=selected
    )
    captured = freeze_reference(service, owner, research, request)
    ref = "result:ordered"
    original = dict(
        tool="workspace.reference",
        status="ok",
        research_id=research,
        result_ref=ref,
        input={"reference": request.model_dump(mode="json")},
        data={"value": captured},
    )
    before = deepcopy(original)
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, research)
        ctx.results[ref] = original
        agent = ResearchAgent(
            tools, ctx, TaskRequirements(allowed_tools=["code.artifact", "code.execute"])
        )
        agent.handles.register(original)
        encoded = agent.handles.encode(compact(original))
        prompt = HostedPrompt({}, [], None, {}, agent.handles)
        directory = agent.handles.encode(reference_directory([captured], [original]))
        unrelated = {**directory[0], "request": {"artifact_name": "different.csv"}}
        frame = dict(
            requested_reads=[encoded],
            references=directory,
            delegated_request={"references": [*directory, unrelated]},
        )
        messages = prompt.render(frame, "guidance", "This selection", None)
        context = messages[1]["content"]["research_context"]
        assert context["references"] == [{"kind": "code", "read": directory[0]["read"]}]
        assert context["delegated_request"]["references"] == [*context["references"], unrelated]
        reading = context["requested_reads"][0]["data"]["value"]
        assert "private row" not in json.dumps(messages)
        assert str(selected) not in json.dumps(messages)
        assert reading["selection"]["records"] == len(selected)
        selector = reading["selected_file"]["row_indices"]
        assert selector["selection_ref"].endswith("/request/row_indices")
        assert reading["read"]["arguments"]["row_indices"] == selector
        assert not reading["complete_file"].get("row_indices")
        assert computation_inputs(reading) == {"artifact", "script"}

        def resolved(tool, args):
            return agent.trusted_arguments(tool, agent.handles.decode_inputs(args))

        args = resolved("code.artifact", reading["read"]["arguments"])
        assert args["row_indices"] == selected
        for _ in range(2):
            observed = tools.call(ctx, "code.artifact", args)
            assert observed.status == "ok", observed.error
            assert observed.data["value"]["selection"]["rows"] == captured["selection"]["rows"]
        files = resolved(
            "code.execute", {"files": [reading["selected_file"], reading["complete_file"]]}
        )["files"]
        folder = tmp_path / "mounted"
        resolve_files(service, owner, research, [ArtifactInput(**f) for f in files], folder)
        with (folder / files[0]["name"]).open(encoding="utf-8-sig") as mounted:
            rows = list(csv.reader(mounted))
        assert rows[1:] == captured["selection"]["rows"]
        assert (folder / files[1]["name"]).read_bytes() == TABLE
        for wrong in ({"name": "other.csv"}, {"run_id": "another-version"}):
            with pytest.raises(ValueError, match="different table or run"):
                resolved("code.artifact", {**reading["read"]["arguments"], **wrong})
        with pytest.raises(ValueError, match="different table or run"):
            resolved("code.execute", {"files": [{**reading["selected_file"], "run_id": "other"}]})
        assert original == before
        (screen,) = object_readings(service, ctx, captured["request"])
        assert screen["selected_file"] == files[0]
        assert screen["complete_file"] == files[1]
        assert screen["workspace_import"]["arguments"]["from_run_id"] == run.id
        passive = _screen(agent, ctx, captured["request"], [screen])
        assert resolved("code.artifact", passive["read"]["arguments"])["row_indices"] == selected
        assert resolved("code.execute", {"files": [passive["selected_file"]]})["files"] == files[:1]
        small = {**captured["request"], "row_indices": selected[:2]}
        assert bind_screen_selection(ctx, small, object_readings(service, ctx, small)) is None
        for method in ("code.execute", "code.read"):
            run_ref = "result:" + method
            outcome = {
                "tool": method, "result_ref": run_ref, "status": "ok", "research_id": research,
                "data": {"value": {"id": "derived", "status": "succeeded", "files": files}},
            }
            ctx.results[run_ref] = outcome
            agent.handles.register(outcome)
            visible = agent.handles.encode(compact(outcome))
            assert str(selected) not in json.dumps(visible)
            first, second = visible["data"]["value"]["files"]
            assert "row_indices" not in second
            if method == "code.read":
                reader = resolved("code.artifact", first.pop("source_read")["arguments"])
                assert reader["row_indices"] == selected
            assert resolved("code.execute", {"files": [first]})["files"] == files[:1]
            with pytest.raises(ValueError, match="different table or run"):
                resolved("code.execute", {"files": [{**first, "run_id": "another-version"}]})
            assert outcome["data"]["value"]["files"][0]["row_indices"] == selected
    finally:
        tools.close()


def test_chart_subgroup_and_denominator_survive_compaction_as_separate_inputs(saved_csv, tmp_path):
    _, service, owner, research, run, _ = saved_csv
    name = "members.csv"
    (_root(service, research, run.id) / "work" / "outputs" / name).write_bytes(TABLE)
    artifact = CodeArtifact(
        name=name,
        media_type="text/csv",
        size=len(TABLE),
        sha256=hashlib.sha256(TABLE).hexdigest(),
        url="/members",
    )
    with service.database.session() as session:
        row = session.get(CodeRunRow, run.id)
        row.payload = {
            **row.payload,
            "artifacts": [*row.payload["artifacts"], artifact.model_dump(mode="json")],
        }
        session.commit()
    spec = command()
    subset, base = list(range(120, 12, -2)), list(range(7, 153))
    for role, rows in (("numerator", subset), ("denominator", base)):
        spec.selections[0].sources.append(
            ViewSource(
                artifact_name=name,
                row_indices=rows,
                sample_members=True,
                member_unit="language",
                member_group="observations",
                member_role=role,
            )
        )
    chart = save_chart(service, owner, research, run.id, spec)
    ref = CodeReference(
        kind="code",
        run_id=run.id,
        artifact_name=chart.name,
        selection_ids=["row-0"],
        member_focus=ChartMemberFocus(
            run_id=run.id,
            artifact_name=name,
            role="numerator",
            row_indices=subset,
            reference_rows=base,
        ),
    )
    frozen = freeze_reference(service, owner, research, ref)
    original = dict(
        tool="workspace.reference",
        status="ok",
        research_id=research,
        result_ref="result:chart",
        input={"reference": ref.model_dump(mode="json")},
        data={"value": frozen},
    )
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, research)
        ctx.results[original["result_ref"]] = original
        agent = ResearchAgent(
            tools, ctx, TaskRequirements(allowed_tools=["code.artifact", "code.execute"])
        )
        agent.handles.register(original)
        initial = agent.handles.encode(
            dict(
                requested_reads=[compact(original)],
                references=reference_directory([frozen], [original]),
            )
        )
        prompt = HostedPrompt({}, [], None, {}, agent.handles)
        messages = prompt.render(deepcopy(initial), "guide", "this group", None)
        selected = messages[1]["content"]["research_context"]["requested_reads"]
        prompt.state["compacted"] = True
        again = prompt.render(deepcopy(initial), "guide", "this group", None)
        changes = again[1]["content"]["research_state_changes"]
        assert next(c["value"] for c in changes if c["path"] == ["requested_reads"]) == selected
        wire = json.dumps([messages, again])
        assert str(subset) not in wire and str(base) not in wire and "private row" not in wire
        view = selected[0]["data"]["value"]["visual_selection"]
        focus = view["focus"]
        comparison = focus["denominator"]
        assert (focus["records"], comparison["records"]) == (len(subset), len(base))
        mounts = [view["member_input"], comparison["member_input"]]
        assert mounts[0]["name"] != mounts[1]["name"]
        args = agent.trusted_arguments(
            "code.execute", agent.handles.decode_inputs({"files": mounts})
        )
        folder = tmp_path / "mounted"
        resolve_files(service, owner, research, [ArtifactInput(**f) for f in args["files"]], folder)
        for target, file, indices in zip(
            [focus, comparison], args["files"], [subset, base], strict=True
        ):
            reader = agent.trusted_arguments(
                "code.artifact", agent.handles.decode_inputs(target["read"]["arguments"])
            )
            assert file["row_indices"] == reader["row_indices"] == indices
            reading = tools.call(ctx, "code.artifact", reader)
            assert reading.status == "ok", reading.error
            with (folder / file["name"]).open(encoding="utf-8-sig") as fp:
                assert list(csv.reader(fp))[1:] == reading.data["value"]["selection"]["rows"]
        screen = frozen["request"]
        passive = _screen(agent, ctx, screen, object_readings(service, ctx, screen))
        chart = passive["selected_marks"]
        mounts = [chart["member_input"], chart["focus"]["denominator"]["member_input"]]
        assert str(base) not in json.dumps(passive)
        assert agent.trusted_arguments(
            "code.execute", agent.handles.decode_inputs({"files": mounts})
        )["files"] == args["files"]
        wrong = deepcopy(screen)
        wrong["member_focus"]["reference_rows"] = base[:-1]
        unavailable = object_readings(service, ctx, wrong)
        assert unavailable[0]["status"] == "unavailable"
        assert bind_screen_selection(ctx, wrong, unavailable) is None
    finally:
        tools.close()
