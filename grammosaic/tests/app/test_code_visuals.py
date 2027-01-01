"""Interactive selections retain their exact scientific source records."""

# ruff: noqa: F401,F811
import json

import pytest
from pydantic import ValidationError

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.discussion_contracts import CodeReference
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.workspace import clients, create, op


@pytest.fixture
def visual(clients):
    client, _, config = clients
    research = create(client)
    service = client.app.state.research
    owner = client.get("/api/auth/me").json()["id"]
    tools = ResearchTools(service, config)
    ctx = tools.begin(owner, research["id"])
    csv_text = (
        'id,name,note,value\na,Same,"line one\nline two",1\n'
        'b,Same,"comma, quote ""yes""",2\nc,Other,ordinary,3\n'
    )
    manifest = dict(
        title="Synthetic records",
        description="Exact objects and group",
        chart=dict(kind="bar", source=dict(artifact_name="records.csv"), x="name", y="value"),
        primary=True,
        replaces=None,
        selections=[
            dict(
                id="b",
                label="Same",
                unit="society",
                sources=[dict(run_id=None, artifact_name="records.csv", row_indices=[1])],
            ),
            dict(
                id="a",
                label="Same",
                unit="society",
                sources=[dict(run_id=None, artifact_name="records.csv", row_indices=[0])],
            ),
            dict(
                id="group",
                label="Two societies",
                unit="society",
                sources=[dict(run_id=None, artifact_name="records.csv", row_indices=[1, 0])],
            ),
        ],
    )

    def execute(manifest_value=None, *, context=None):
        payload = dict(
            csv=csv_text, manifest=manifest if manifest_value is None else manifest_value
        )
        result = tools.call(
            context or ctx,
            "code.execute",
            dict(
                title="Synthetic interactive view",
                language="python",
                inputs=[dict(name="payload", value_json=json.dumps(payload))],
                code="""import json
from pathlib import Path
payload = json.load(open('input.json'))['payload']
Path('outputs/records.csv').write_text(payload['csv'])
Path('outputs/records.view.json').write_text(json.dumps(payload['manifest']))
""",
            ),
        )
        assert result.status == "ok", result
        return result.data["value"]

    run = execute()
    assert run["status"] == "succeeded", run
    ref = dict(
        kind="code",
        run_id=run["id"],
        artifact_name="records.view.json",
        selection_ids=["b", "a"],
        row_indices=None,
    )
    return client, config, research, service, owner, tools, ctx, run, ref, manifest, execute


def test_message_labels_distinguish_marks_without_shipping_the_source_table(visual):
    from grammosaic.assistant.tasks.store import StartTask, TaskStore

    _, config, research, service, owner, _, _, _, ref, _, _ = visual
    store = TaskStore(service, config)
    request = StartTask(
        operation_id="ask-about-marks", expected_version=research["version"],
        question="Compare the two readings",
        references=[{**ref, "selection_ids": ["group"]}, ref],
    )
    store.command(owner, research["id"], "start", request)
    summary, = store.summaries(owner, research["id"])
    assert [r.label for r in summary.references] == [
        "Synthetic records，Two societies", "Synthetic records",
    ]
    assert [r.request for r in summary.references] == request.references
    assert "plotted_values" not in summary.model_dump_json()


def test_visual_objects_groups_and_original_csv_order(visual):
    _, _, research, service, owner, _, _, run, ref, _, _ = visual
    frozen = freeze_reference(service, owner, research["id"], CodeReference(**ref))
    from types import SimpleNamespace

    from grammosaic.assistant.tasks.object_readings import object_readings
    from grammosaic.assistant.workflows.tool_feedback import compact

    context = SimpleNamespace(owner=owner, research_id=research["id"], references=[])
    (passive,) = object_readings(service, context, ref)
    assert {m["id"]: m["sources"][0]["plotted_values"] for m in passive["selected_marks"]["items"]} == {
        "b": [["Same", "2"]],
        "a": [["Same", "1"]],
    }
    context.references = [frozen]
    assert object_readings(service, context, None) == []
    assert "y_range" not in passive and "extremes" not in passive
    assert "code" not in frozen["value"] and len(frozen["value"]["artifacts"]) == 1
    receipt = compact(
        {"tool": "workspace.reference", "result_ref": "E1", "data": {"value": frozen}}
    )
    assert [a["name"] for a in receipt["data"]["value"]["execution"]["artifacts"]] == [
        ref["artifact_name"]
    ]
    source = receipt["data"]["value"]["visual_selection"]["items"][0]["sources"][0]
    assert source["plotted_values"] == [["Same", "2"]]
    from grammosaic.research.evidence_readings import resolve
    assert resolve({"E1": {"status": "ok", "data": {"value": frozen}}}, source["records_read"]["arguments"]["result_ref"])["rows"][0][-1] == "2"
    selected = frozen["visual_selection"]
    assert selected["title"] == "Synthetic records"
    assert [item["id"] for item in selected["items"]] == ["b", "a"]
    assert [item["label"] for item in selected["items"]] == ["Same", "Same"]
    sources = [item["sources"][0] for item in selected["items"]]
    assert sources[0]["reference"] == dict(
        kind="code",
        run_id=run["id"],
        artifact_name="records.csv",
        row_indices=[1],
        selection_ids=None,
    )
    assert sources[0]["selection"] == dict(
        columns=["id", "name", "note", "value"],
        row_indices=[1],
        rows=[["b", "Same", 'comma, quote "yes"', "2"]],
    )
    assert sources[1]["selection"]["rows"] == [["a", "Same", "line one\nline two", "1"]]
    group = freeze_reference(
        service, owner, research["id"], CodeReference(**{**ref, "selection_ids": ["group"]})
    )
    assert group["visual_selection"]["items"][0]["sources"][0]["selection"]["row_indices"] == [1, 0]
    assert [
        row[0] for row in group["visual_selection"]["items"][0]["sources"][0]["selection"]["rows"]
    ] == ["b", "a"]
    artifact = next(item for item in run["artifacts"] if item["name"] == "records.view.json")
    assert artifact["view"]["title"] == "Synthetic records"
    assert "selections" not in artifact["view"]


def test_unbound_marks_resolve_to_durable_plot_rows_without_changing_declared_ids(visual):
    from grammosaic.research.code_views import SaveChart, read_view, save_chart

    _, _, research, service, owner, _, _, run, _, manifest, _ = visual
    explicit = {
        **manifest["selections"][2],
        "id": "row:2",
    }
    command = SaveChart.model_validate({
        **manifest,
        "chart": {
            **manifest["chart"],
            "category_labels": {"Other": "其他类别"},
            "group": "id",
            "group_labels": {"c": "第三组"},
        },
        "selections": [explicit],
        "operation_id": "sparse-bindings",
    })
    artifact = save_chart(service, owner, research["id"], run["id"], command)
    resolved = read_view(service, owner, research["id"], run["id"], artifact.name)
    assert [item.id for item in resolved.selections] == ["row:2", "row:row:2"]
    assert resolved.generated_selection_ids == ["row:row:2"]
    assert not resolved.derived_selections
    snapshot = freeze_reference(
        service, owner, research["id"],
        CodeReference(
            run_id=run["id"], artifact_name=artifact.name,
            selection_ids=["row:row:2", "row:2"],
        ),
    )["visual_selection"]["items"]
    assert [item["sources"][0]["selection"]["row_indices"] for item in snapshot] == [
        [2], [1, 0],
    ]
    assert snapshot[0]["unit"] == "绘图记录"
    assert snapshot[0]["label"] == "其他类别 · 第三组"
    assert snapshot[0]["sources"][0]["selection"]["rows"] == [
        ["c", "Other", "ordinary", "3"],
    ]


def test_older_view_without_bindings_selects_its_saved_plot_rows(visual):
    from grammosaic.research.code_views import read_view

    _, _, research, service, owner, _, _, _, _, manifest, execute = visual
    run = execute({**manifest, "selections": []})
    view = read_view(service, owner, research["id"], run["id"], "records.view.json")
    assert view.generated_selection_ids == ["row:0", "row:1", "row:2"]
    assert view.derived_selections
    snapshot = freeze_reference(
        service, owner, research["id"],
        CodeReference(
            run_id=run["id"], artifact_name="records.view.json", selection_ids=["row:1"],
        ),
    )["visual_selection"]["items"][0]
    assert snapshot["sources"][0]["selection"]["rows"] == [
        ["b", "Same", 'comma, quote "yes"', "2"],
    ]


@pytest.mark.parametrize(
    "patch",
    [
        dict(selection_ids=[]),
        dict(selection_ids=["b", "b"]),
        dict(selection_ids=["missing"]),
        dict(selection_ids=["a"], row_indices=[0]),
        dict(artifact_name="records.csv"),
    ],
)
def test_invalid_visual_selection_is_refused(visual, patch):
    _, _, research, service, owner, _, _, _, ref, _, _ = visual
    with pytest.raises((ValidationError, ConflictError)):
        freeze_reference(service, owner, research["id"], CodeReference(**{**ref, **patch}))


def test_visual_selection_foreign_research_and_changed_source_are_refused(visual):
    client, config, research, service, owner, _, _, run, ref, _, _ = visual
    other = create(client)
    with pytest.raises(NotFoundError):
        freeze_reference(service, owner, other["id"], CodeReference(**ref))
    path = (
        config.runtime_root
        / "code-runs"
        / run["research_id"]
        / run["id"]
        / "work/outputs/records.csv"
    )
    path.write_text("id,name,note,value\nc,Other,ordinary\nb,Same,changed\na,Same,changed\n")
    with pytest.raises(ConflictError):
        freeze_reference(service, owner, research["id"], CodeReference(**ref))


@pytest.mark.parametrize(
    "mutation", ["missing_file", "foreign_source", "foreign_replaces", "bad_row"]
)
def test_invalid_manifest_has_artifact_error_without_claiming_valid_view(visual, mutation):
    client, _, _, _, _, tools, _, _, _, manifest, execute = visual
    invalid = json.loads(json.dumps(manifest))
    if mutation == "missing_file":
        invalid["chart"]["source"]["artifact_name"] = "missing.csv"
    elif mutation == "bad_row":
        invalid["selections"][0]["sources"][0]["row_indices"] = [99]
    else:
        other = create(client)
        other_ctx = tools.begin(client.get("/api/auth/me").json()["id"], other["id"])
        foreign = execute(context=other_ctx)
        if mutation == "foreign_source":
            invalid["selections"][0]["sources"][0]["run_id"] = foreign["id"]
        else:
            invalid["replaces"] = dict(run_id=foreign["id"], artifact_name="records.view.json")
    run = execute(invalid)
    assert (run["status"], run["exit_code"], run["error"]) == ("succeeded", 0, None), run
    artifacts = {item["name"]: item for item in run["artifacts"]}
    assert not artifacts["records.csv"]["view_error"]
    assert artifacts["records.view.json"]["view"] is None
    assert artifacts["records.view.json"]["view_error"]
    assert client.get(artifacts["records.view.json"]["url"]).json() == invalid


@pytest.mark.parametrize("focused", [False, True])
def test_view_continuity_preserves_manifest(visual, focused):
    client, config, research, _, _, tools, ctx, run, ref, _, _ = visual
    if focused:
        ref = {
            **ref,
            "member_focus": dict(
                run_id=run["id"],
                artifact_name="records.csv",
                row_indices=[1],
                role="records",
                reference_rows=[1, 0],
            ),
        }
    reading = {key: value for key, value in ref.items() if key != "kind"}
    viewed = client.put(
        f"/api/researches/{research['id']}/view",
        json=op(
            expected_version=research["view_version"],
            view={**research["view"], "code_reading": reading},
        ),
    )
    assert viewed.status_code == 200, viewed.text
    assert viewed.json()["view"]["code_reading"] == reading
    refreshed = client.get(f"/api/researches/{research['id']}").json()
    assert refreshed["view"]["code_reading"] == reading
    continued = client.put(
        f"/api/researches/{research['id']}/continuity",
        json=op(
            expected_view_version=viewed.json()["view_version"],
            continuity={"reading": {**ref, "scroll": 0}},
        ),
    )
    assert continued.status_code == 200, continued.text
    assert continued.json()["value"]["reading"]["selection_ids"] == ["b", "a"]
    if focused:
        assert continued.json()["value"]["reading"]["member_focus"] == ref["member_focus"]
    path = (
        config.runtime_root
        / "code-runs"
        / run["research_id"]
        / run["id"]
        / "work/outputs/records.view.json"
    )
    original = path.read_bytes()
    assert path.read_bytes() == original


def test_visual_capture_guidance_and_replacement_keep_actual_input_identity(visual):
    client, config, research, service, owner, tools, _, original, ref, manifest, _ = visual
    store = TaskStore(service, config)
    task = store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            **op(
                expected_version=research["version"],
                question="Review these synthetic societies",
                references=[ref],
            )
        ),
    )
    row = store.get(owner, research["id"], task["id"])
    assert (
        row["references"][0]["visual_selection"]["items"][0]["sources"][0]["selection"]["rows"][0][
            0
        ]
        == "b"
    )
    with service.database.session() as session:
        stored = session.get(TaskRow, task["id"])
        stored.status = "running"
        session.commit()
    ctx = tools.begin(owner, research["id"])
    ctx.task_id, ctx.task_generation, ctx.references = (
        task["id"],
        row["generation"],
        row["references"],
    )
    saved = tools.call(
        ctx, "workspace.requirement.save", op(text="Mark these societies for review")
    )
    assert saved.status == "ok", saved
    guidance = client.get(f"/api/researches/{research['id']}").json()["requirements"][0]
    assert guidance["references"] == [ref]
    assert guidance["origin"]["task_id"] == task["id"]
    read = tools.call(ctx, "workspace.requirement.read", dict(requirement_id=guidance["id"]))
    assert read.status == "ok", read
    reference = read.result_ref + "#/data/value"
    revised = json.loads(json.dumps(manifest))
    revised["replaces"] = dict(run_id=original["id"], artifact_name="records.view.json")
    revised["chart"]["source"]["run_id"] = original["id"]
    for item in revised["selections"]:
        item["sources"][0]["run_id"] = original["id"]
    executed = tools.call(
        ctx,
        "code.execute",
        dict(
            title="Revised synthetic view",
            analysis_id=original["analysis_id"],
            language="python",
            inputs=[dict(name="manifest", value_json=json.dumps(revised))],
            input_refs=[dict(name="guidance", reference=reference)],
            files=[
                dict(
                    kind="artifact",
                    name="original",
                    run_id=original["id"],
                    artifact_name="records.csv",
                )
            ],
            code="""import json
from pathlib import Path
inputs = json.load(open('input.json'))
assert inputs['guidance']['references'][0]['selection_ids'] == ['b', 'a']
Path('outputs/records.view.json').write_text(json.dumps(inputs['manifest']))
""",
        ),
    )
    assert executed.status == "ok", executed
    derived = executed.data["value"]
    assert derived["status"] == "succeeded", derived
    # Output collection may still hold the original command with no analysis ID;
    # replacement validation reads actual registered ownership.
    from grammosaic.research.code import read_run
    from grammosaic.research.code_views import attach_views

    collecting = read_run(service, owner, research["id"], derived["id"]).model_copy(
        update={"analysis_id": None}
    )
    attach_views(service, owner, research["id"], collecting)
    inspected = tools.call(ctx, "code.read", dict(run_id=derived["id"])).data["value"]
    assert inspected["inputs"]["guidance"] == {
        **guidance,
        "record_id": f"requirement:{guidance['id']}:{guidance['version']}",
    }
    assert inspected["source_refs"][0]["guidance"]["references"] == [ref]
    assert inspected["source_refs"][0]["reference"] == reference
    updated_ref = {**ref, "run_id": derived["id"]}
    frozen = freeze_reference(service, owner, research["id"], CodeReference(**updated_ref))
    assert (
        frozen["visual_selection"]["items"][0]["sources"][0]["reference"]["run_id"]
        == original["id"]
    )
    old = tools.call(ctx, "code.read", dict(run_id=original["id"])).data["value"]
    assert old["status"] == "succeeded"
    assert (
        client.get(f"/api/researches/{research['id']}").json()["materials"] == research["materials"]
    )
    with service.database.session() as session:
        stopped = session.get(TaskRow, task["id"])
        stopped.status = "stopped"
        stopped.generation += 1
        session.commit()
    assert tools.call(ctx, "workspace.requirement.save", op(text="Late change")).status == "error"
    assert (
        tools.call(
            ctx, "code.execute", dict(title="Late view", language="python", code="print('late')")
        ).status
        == "error"
    )


def test_native_view_resolves_original_table_and_static_report(visual):
    from grammosaic.app.code_reports import collect_artifacts, render_saved_artifact
    from grammosaic.research.code_figures import render_view_svg
    from grammosaic.research.code_views import read_view
    from grammosaic.research.report_content import ReportDraft

    client, _, research, service, owner, _, _, run, _, _, _ = visual
    endpoint = f"/api/researches/{research['id']}/code-runs/{run['id']}/views/records.view.json"
    response = client.get(endpoint)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["chart"]["source"]["run_id"] == run["id"]
    assert value["rows"][1][-1] == "2"
    assert value["selections"][0]["sources"][0]["run_id"] == run["id"]
    view = read_view(service, owner, research["id"], run["id"], "records.view.json")
    assert "<rect" in render_view_svg(view)
    draft = ReportDraft.model_validate(
        dict(
            title="Report",
            blocks=[
                {
                    "kind": "paragraph",
                    "claims": [
                        dict(text="A", basis="inference", evidence_refs=[], qualification="")
                    ],
                },
                {"kind": "heading", "title": "F"},
                {
                    "kind": "paragraph",
                    "claims": [
                        dict(text="F", basis="inference", evidence_refs=[], qualification="")
                    ],
                },
                dict(kind="artifact", run_id=run["id"], name="records.view.json"),
            ],
        )
    )
    saved = collect_artifacts(service, owner, research["id"], draft)
    html = render_saved_artifact(saved[0])
    assert "image/svg+xml" in html and "iframe" not in html


@pytest.mark.parametrize("invalid", [None, "missing_column", "malformed_json", "encoding"])
def test_multiple_requested_primaries_preserve_validity_and_every_saved_view(visual, invalid):
    from grammosaic.research.code import read_artifact
    from grammosaic.research.code_views import read_view

    client, _, research, service, owner, tools, ctx, original, _, manifest, _ = visual
    value = json.loads(json.dumps(manifest))
    value["chart"]["source"]["run_id"] = original["id"]
    for item in value["selections"]:
        for source in item["sources"]:
            source["run_id"] = original["id"]
    result = tools.call(
        ctx,
        "code.execute",
        dict(
            title="Multiple valid scientific views",
            language="python",
            inputs=[
                dict(name="manifest", value_json=json.dumps(value)),
                dict(name="invalid", value_json=json.dumps(invalid)),
            ],
            code="""import json
from pathlib import Path
inputs = json.load(open('input.json'))
view = inputs['manifest']
for name in ['z.view.json', 'a.view.json', 'b.view.json']:
    output = Path('outputs', name)
    invalid = inputs['invalid'] if name == 'b.view.json' else None
    if invalid == 'missing_column':
        output.write_text(json.dumps({**view, 'chart': {**view['chart'], 'y': 'missing'}}))
    elif invalid == 'malformed_json':
        output.write_text('{')
    elif invalid == 'encoding':
        output.write_bytes(bytes([255]))
    else:
        output.write_text(json.dumps(view))
""",
        ),
    )
    assert result.status == "ok", result
    run = result.data["value"]
    assert (run["status"], run["exit_code"], run["error"]) == ("succeeded", 0, None), run
    assert len(run["artifacts"]) == 3
    invalid_artifacts = [item for item in run["artifacts"] if item["view_error"]]
    assert [item["name"] for item in invalid_artifacts] == (["b.view.json"] if invalid else [])
    if invalid:
        error = invalid_artifacts[0]["view_error"]
        assert ("Chart columns" if invalid == "missing_column" else "Invalid JSON") in error
    inventory = client.get(f"/api/researches/{research['id']}/code-runs").json()
    saved = next(item for item in inventory if item["id"] == run["id"])
    assert saved["artifacts"] == run["artifacts"]
    views = [artifact for artifact in run["artifacts"] if artifact.get("view")]
    expected_names = ["a.view.json", "b.view.json", "z.view.json"]
    if invalid:
        expected_names.remove("b.view.json")
    assert [a["name"] for a in views] == expected_names
    assert [a["view"]["primary"] for a in views] == [True] + [False] * (len(views) - 1)
    for artifact in views:
        path, _ = read_artifact(service, owner, research["id"], run["id"], artifact["name"])
        assert json.loads(path.read_text()) == value
        resolved = read_view(service, owner, research["id"], run["id"], artifact["name"])
        assert resolved.primary == artifact["view"]["primary"]
        assert resolved.chart.source.run_id == original["id"]
        assert resolved.rows[1][-1] == "2"


@pytest.mark.parametrize("kind", ["bar", "point_interval", "scatter", "line"])
def test_native_chart_kinds_share_original_values(visual, kind):
    from grammosaic.research.code_figures import render_view_svg
    from grammosaic.research.code_views import read_view

    _, _, research, service, owner, _, _, _, _, manifest, execute = visual
    value = json.loads(json.dumps(manifest))
    value["chart"].update(kind=kind, x="value" if kind in {"scatter", "line"} else "name")
    if kind == "point_interval":
        value["chart"].update(lower="value", upper="value")
    run = execute(value)
    assert run["status"] == "succeeded", run
    resolved = read_view(service, owner, research["id"], run["id"], "records.view.json")
    assert [row[-1] for row in resolved.rows] == ["1", "2", "3"]
    assert "<svg" in render_view_svg(resolved)


@pytest.mark.parametrize("mutation", ["old_html", "missing_column", "nonnumeric", "member"])
def test_native_chart_rejects_invalid_declarations(visual, mutation):
    _, _, _, _, _, _, _, _, _, manifest, execute = visual
    value = json.loads(json.dumps(manifest))
    if mutation == "old_html":
        value.pop("chart")
        value["document"] = "view.html"
    elif mutation == "missing_column":
        value["chart"]["y"] = "absent"
    elif mutation == "nonnumeric":
        value["chart"]["y"] = "note"
    else:
        value["selections"][0]["members"] = [dict(visualization_id="absent", keys=["a"])]
    run = execute(value)
    assert (run["status"], run["exit_code"], run["error"]) == ("succeeded", 0, None), run
    artifact = next(item for item in run["artifacts"] if item["name"] == "records.view.json")
    assert artifact["view"] is None and artifact["view_error"]


def test_graph_correction_continues_original_research_and_can_deliver_report(visual, monkeypatch):
    from grammosaic.storage.workspace import ResearchRecord

    client, _, research, service, owner, _, _, run, ref, _, _ = visual
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    root = f"/api/researches/{research['id']}"
    response = client.post(
        root + "/delegations",
        json=op(
            request="Inspect these records and write a report.", requested_outputs=["report"],
        ),
    )
    assert response.status_code == 200, response.text
    delegation = response.json()["delegations"][0]
    with service.database.session() as session:
        parent = session.get(TaskRow, delegation["task_id"])
        parent.status = "succeeded"
        parent.payload = {**parent.payload, "result": {"text": "Original saved analysis."}}
        session.commit()
    current = client.get(root).json()
    body = op(
        expected_version=current["version"],
        question="Correct this term and deliver the original report.",
        parent_id=parent.id,
        references=[ref],
    )
    response = client.post(root + "/tasks", json=body)
    assert response.status_code == 202, response.text
    child = response.json()
    assert child["delegation_id"] == delegation["id"] and not child["background_delivery"]
    assert child["references"][0]["visual_selection"]["items"][0]["id"] == "b"
    assert client.post(root + "/tasks", json=body).json() == child
    with service.database.session() as session:
        assert session.get(TaskRow, parent.id).payload["result"] == {
            "text": "Original saved analysis."
        }
        saved = session.get(ResearchRecord, research["id"]).payload["delegations"][0]
        assert saved["request"] == delegation["request"] and saved["task_id"] == child["id"]
        session.get(TaskRow, child["id"]).status = "running"
        session.commit()
    tools = DurableTools(runtime, child, child["generation"], lambda *_: None)
    ctx = tools.begin(owner, research["id"])
    ctx.task_id, ctx.task_generation = child["id"], child["generation"]
    observed = tools.call(ctx, "code.artifact", dict(run_id=run["id"], name="records.csv"))
    assert observed.status == "ok", observed
    closure = tools.call(
        ctx,
        "research.record.save",
        op(
            record_type="reason",
            title="Review of the saved records",
            summary="The terminology correction leaves the original records available.",
            content="The original CSV supports an answer about the saved records.",
            basis="inference",
            evidence_refs=[observed.result_ref],
            closure_review={
                "outcome": "evidence_limited",
                "answer": "The original records are still available.",
                "stop_reason": "The saved CSV answers the request about record availability.",
                "remaining_uncertainties": ["No scientific association was evaluated."],
            },
        ),
    )
    assert closure.status == "ok", closure
    report = tools.call(
        ctx,
        "workspace.report.generate",
        dict(
            report=dict(
                title="Original record report",
                blocks=[
                    {
                        "kind": "paragraph",
                        "claims": [
                            dict(
                                text=(
                                    "The saved records remain available after the "
                                    "terminology correction."
                                ),
                                basis="program_fact",
                                evidence_refs=[observed.result_ref],
                                qualification=(
                                    "Synthetic interaction check; no scientific conclusion."
                                ),
                            )
                        ],
                    }
                ],
            ),
            complete=False,
            closure_record_id=closure.data["value"]["id"],
        ),
    )
    assert report.status == "ok", report
    report_id = report.data["value"]["report_id"]
    assert tools.call(ctx, "workspace.report.read", dict(report_id=report_id)).status == "ok"
    report = tools.call(
        ctx,
        "workspace.report.generate",
        dict(report_id=report_id, complete=True, closure_record_id=closure.data["value"]["id"]),
    )
    assert report.status == "ok", report
    saved = client.get(root).json()["delegations"][0]
    assert saved["request"] == delegation["request"] and saved["status"] == "completed"


@pytest.mark.parametrize("boundary", ["new_discussion", "stopped", "completed", "old_parent"])
def test_unrelated_or_ended_conversation_does_not_inherit_research(visual, monkeypatch, boundary):
    from grammosaic.storage.workspace import ResearchRecord

    client, _, research, service, _, _, _, _, ref, _, _ = visual
    monkeypatch.setattr(client.app.state.assistant, "submit", lambda *args: None)
    root = f"/api/researches/{research['id']}"
    response = client.post(root + "/delegations", json=op(request="Original limited research."))
    assert response.status_code == 200, response.text
    delegation = response.json()["delegations"][0]
    with service.database.session() as session:
        parent = session.get(TaskRow, delegation["task_id"])
        parent.status = "succeeded"
        record = session.get(ResearchRecord, research["id"])
        value = {**delegation}
        if boundary in {"stopped", "completed"}:
            value["status"] = boundary
        if boundary == "old_parent":
            value["task_id"] = "another-current-task"
        record.payload = {**record.payload, "delegations": [value]}
        session.commit()
    current = client.get(root).json()
    response = client.post(
        root + "/tasks",
        json=op(
            expected_version=current["version"],
            question="Discuss this original graph.",
            parent_id=None if boundary == "new_discussion" else parent.id,
            references=[ref],
        ),
    )
    assert response.status_code == 202, response.text
    assert response.json()["delegation_id"] is None
    assert client.get(root).json()["delegations"][0] == value


def test_category_scatter_preserves_codes_jitter_and_exact_rows_in_report(visual):
    from base64 import b64decode
    from xml.etree import ElementTree as ET

    from grammosaic.app.code_reports import collect_artifacts
    from grammosaic.errors import InvalidInputError
    from grammosaic.research.code_figures import render_view_svg
    from grammosaic.research.code_views import SaveChart, read_view, save_chart
    from grammosaic.research.report_content import ReportDraft

    client, _, research, service, owner, _, _, run, _, _, _ = visual
    research_id = research["id"]
    chart = {
        "kind": "scatter", "x_scale": "category", "x": "name", "y": "value",
        "source": {"artifact_name": "records.csv"},
        "category_order": ["Other", "Same"],
        "category_labels": {"Other": "仅边缘格标记", "Same": "6–7 格"},
        "point_key": "id", "x_jitter": 0.2,
    }
    payload = {"chart": chart, "title": "真实类别标签", "operation_id": "category-scatter"}
    artifact = save_chart(service, owner, research_id, run["id"], SaveChart.model_validate(payload))
    view = read_view(service, owner, research_id, run["id"], artifact.name)
    assert view == read_view(service, owner, research_id, run["id"], artifact.name)
    assert view.row_indices == [0, 1, 2]
    assert view.derived_selections is True
    assert view.x_offsets[0] != view.x_offsets[1]
    assert all(-0.2 <= value <= 0.2 for value in view.x_offsets)
    endpoint = f"/api/researches/{research_id}/code-runs/{run['id']}/views/{artifact.name}"
    assert client.get(endpoint).json()["x_offsets"] == view.x_offsets
    selected = freeze_reference(
        service, owner, research_id,
        CodeReference(run_id=run["id"], artifact_name=artifact.name, selection_ids=["b"]),
    )["visual_selection"]["items"][0]
    assert selected["id"] == "b"
    assert selected["sources"][0]["selection"]["row_indices"] == [1]
    assert selected["sources"][0]["selection"]["rows"] == [
        ["b", "Same", 'comma, quote "yes"', "2"],
    ]
    ns = "{http://www.w3.org/2000/svg}"
    svg = render_view_svg(view)
    root = ET.fromstring(svg)
    assert [
        "".join(node.itertext()) for node in root.findall(f'.//{ns}text[@data-role="x-tick"]')
    ] == ["仅边缘格标记", "6–7 格"]
    marks = {node.get("data-object-key"): node for node in root.iter(ns + "g")}
    assert [marks[key].get("data-source-row") for key in ("a", "b", "c")] == ["0", "1", "2"]
    x1, x2, x3 = [float(marks[key].find(ns + "circle").get("cx")) for key in ("a", "b", "c")]
    assert x1 != x2
    assert x3 < min(x1, x2)

    claim = {
        "text": "三个原记录。", "basis": "program_fact",
        "qualification": "", "evidence_refs": [],
    }
    draft = ReportDraft(
        title="报告",
        blocks=[
            {"kind": "paragraph", "claims": [claim]},
            {"kind": "heading", "title": "已保存图"},
            {"kind": "paragraph", "claims": [claim]},
            {"kind": "artifact", "run_id": run["id"], "name": artifact.name},
        ],
    )
    frozen, = collect_artifacts(service, owner, research_id, draft)
    assert b64decode(frozen["content_base64"]).decode() == svg
    assert frozen["chart_data"]["columns"] == ["name", "value", "id"]
    assert frozen["chart_data"]["rows"][0] == ["Same", "1", "a"]
    for patch, message in (
        ({"category_order": ["Other"]}, "Missing or blank saved values"),
        ({"point_key": "name"}, "distinct nonblank original keys"),
    ):
        invalid = SaveChart.model_validate({
            **payload, "operation_id": "invalid-scatter", "chart": {**chart, **patch},
        })
        with pytest.raises(InvalidInputError, match=message):
            save_chart(service, owner, research_id, run["id"], invalid)


def test_mark_directory_binds_only_explicit_objects_to_the_original_figure(visual):
    from grammosaic.research.code_views import read_findings

    client, _, research, service, owner, _, _, run, _, _, _ = visual
    runtime = client.app.state.assistant
    task = TaskStore(service).command(owner, research["id"], "start", StartTask(**op(
        expected_version=client.get(f"/api/researches/{research['id']}").json()["version"],
        question="Compare these marks.",
    )))
    with service.database.session() as session:
        session.get(TaskRow, task["id"]).status = "running"
        session.commit()
    tools = DurableTools(runtime, task, task["generation"], lambda *_: None)
    ctx = tools.begin(owner, research["id"])
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    args = dict(run_id=run["id"], name="records.view.json")
    observed = tools.call(ctx, "code.artifact", dict(**args, mark_query="SaMe"))
    assert observed.status == "ok", observed
    marks = observed.data["value"]["marks"]
    assert marks["columns"] == ["name", "value"]
    assert [(item["id"], item["values"]) for item in marks["items"]] == [
        ("b", [["Same", "2"]]), ("a", [["Same", "1"]])
    ]
    named = tools.call(ctx, "code.artifact", dict(**args, mark_query="", json_fields=["title", "unknown"]))
    assert named.status == "ok"
    assert named.data["value"]["fields"]["title"]
    assert named.data["value"]["missing_fields"] == ["unknown"]
    assert "chart" in named.data["value"]["available_fields"]
    assert "marks" not in named.data["value"]
    conflict = tools.call(ctx, "code.artifact", dict(**args, mark_query="SaMe", json_fields=["title"]))
    assert conflict.status == "error" and "null" in conflict.error.message
    full = tools.call(ctx, "code.artifact", dict(**args, mark_query=""))
    assert {m["id"] for m in full.data["value"]["marks"]["items"]} == {"a", "b", "group", "row:2"}
    target = dict(kind="code", id=run["id"], artifact_name=args["name"])
    def save(title, **extra):
        return tools.call(ctx, "research.record.save", op(
            record_type="finding", basis="program_fact", title=title, summary=title, content=title,
            evidence_refs=[observed.result_ref], targets=[{**target, **extra}],
        ))
    marked = save("Two distinct plotted records.", selection_ids=["b", "a"])
    assert marked.status == "ok", marked
    assert save("Whole-chart finding.").status == "ok"
    assert save("Unsupported mark.", selection_ids=["not-on-this-chart"]).status == "error"
    findings = read_findings(service, owner, research["id"], run["id"], args["name"])
    assert {item.summary: item.code_targets[0].selection_ids for item in findings} == {
        "Two distinct plotted records.": ["b", "a"], "Whole-chart finding.": None
    }
    assert "selection_ids" not in next(
        item for item in findings if item.summary == "Whole-chart finding."
    ).code_targets[0].model_dump()


@pytest.mark.parametrize("kind,scale", [("line", "numeric"), ("bar", "category"), ("point_interval", "category")])
def test_explicit_x_scale_can_confirm_the_chart_kind(kind, scale):
    from grammosaic.research.code_views import ViewChart

    fields = dict(source={"artifact_name": "observed.csv"}, kind=kind, x="x", y="y")
    if kind == "point_interval":
        fields.update(lower="lower", upper="upper")
    assert ViewChart(**fields, x_scale=scale).x_scale == scale
    with pytest.raises(ValueError, match="axis"):
        ViewChart(**fields, x_scale="numeric" if scale == "category" else "category")
