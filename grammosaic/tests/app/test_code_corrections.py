"""Professional corrections retain original CSV identity and produce separate results."""

# ruff: noqa: F401,F811
import json

import pytest

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.actions import read_discussion
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.discussion_contracts import CodeReference
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.workspace import clients, create, op


@pytest.fixture
def table(clients):
    a, _, config = clients
    research = create(a)
    service = a.app.state.research
    owner = a.get("/api/auth/me").json()["id"]
    tools = ResearchTools(service, config)
    ctx = tools.begin(owner, research["id"])
    csv_text = (
        'id,name,note\na,Same,"line one\nline two"\n'
        'b,Same,"comma, quote ""yes"""\nc,Other,ordinary\n'
    )
    result = tools.call(
        ctx,
        "code.execute",
        dict(
            title="Synthetic original records",
            language="python",
            inputs=[dict(name="original", value_json=json.dumps(csv_text))],
            code=(
                "import json\nfrom pathlib import Path\n"
                "Path('outputs/records.csv').write_text("
                "json.load(open('input.json'))['original'])"
            ),
        ),
    )
    assert result.status == "ok", result
    run = result.data["value"]
    assert run["status"] == "succeeded", run
    ref = dict(
        kind="code",
        run_id=run["id"],
        artifact_name="records.csv",
        row_indices=[1, 0],
        selection_ids=None,
    )
    return a, config, research, service, owner, tools, ctx, run, ref, csv_text


def test_selected_csv_records_keep_order_quoted_values_and_distinct_ids(table):
    a, _, research, service, owner, tools, ctx, run, ref, _ = table
    frozen = freeze_reference(service, owner, research["id"], CodeReference(**ref))
    selection = frozen["selection"]
    assert selection == dict(
        columns=["id", "name", "note"],
        row_indices=[1, 0],
        rows=[
            ["b", "Same", 'comma, quote "yes"'],
            ["a", "Same", "line one\nline two"],
        ],
    )
    read = tools.call(
        ctx, "code.artifact", dict(run_id=run["id"], name="records.csv", row_indices=[1, 0])
    )
    assert read.status == "ok", read
    assert read.data["value"]["selection"] == selection
    reading = {key: value for key, value in ref.items() if key != "kind"}
    viewed = a.put(
        f"/api/researches/{research['id']}/view",
        json=op(
            expected_version=research["view_version"],
            view={**research["view"], "code_reading": reading},
        ),
    )
    assert viewed.status_code == 200, viewed.text
    assert viewed.json()["view"]["code_reading"] == reading
    continued = a.put(
        f"/api/researches/{research['id']}/continuity",
        json=op(
            expected_view_version=viewed.json()["view_version"],
            continuity={"reading": {**ref, "scroll": 0}},
        ),
    )
    assert continued.status_code == 200, continued.text
    assert continued.json()["value"]["reading"]["row_indices"] == [1, 0]


def test_invalid_selection_rejects_before_task_or_research_changes(table):
    a, config, research, service, owner, _, _, _, ref, _ = table
    before = a.get(f"/api/researches/{research['id']}").json()
    store = TaskStore(service, config)
    with pytest.raises(ConflictError):
        store.command(
            owner,
            research["id"],
            "start",
            StartTask(
                **op(
                    expected_version=research["version"],
                    question="Correct this row",
                    references=[{**ref, "row_indices": [3]}],
                )
            ),
        )
    assert a.get(f"/api/researches/{research['id']}").json() == before
    with service.database.session() as session:
        assert session.query(TaskRow).filter_by(research_id=research["id"]).count() == 0


def test_selection_rejects_other_research_and_changed_original_file(table):
    a, config, research, service, owner, _, _, run, ref, _ = table
    other = create(a)
    with pytest.raises(NotFoundError):
        freeze_reference(service, owner, other["id"], CodeReference(**ref))
    path = (
        config.runtime_root
        / "code-runs"
        / run["research_id"]
        / run["id"]
        / "work/outputs/records.csv"
    )
    path.write_text("id,name,note\na,Same,tampered\n")
    with pytest.raises(ConflictError):
        freeze_reference(service, owner, research["id"], CodeReference(**ref))


@pytest.mark.parametrize("from_save", [False, True])
def test_task_selection_guidance_and_new_product_preserve_actual_sources(table, from_save):
    a, config, research, service, owner, tools, _, original, ref, csv_text = table
    store = TaskStore(service, config)
    task = store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            **op(
                expected_version=research["version"],
                question="Mark the selected synthetic records for review",
                references=[ref],
            )
        ),
    )
    row = store.get(owner, research["id"], task["id"])
    with service.database.session() as session:
        stored = session.get(TaskRow, task["id"])
        stored.status = "running"
        session.commit()
    ctx = tools.begin(owner, research["id"])
    ctx.task_id = task["id"]
    ctx.task_generation = row["generation"]
    ctx.references = row["references"]
    discussion = next(
        item for item in read_discussion(tools, ctx) if item["tool"] == "workspace.reference"
    )
    projection = compact(discussion)
    assert projection["data"]["value"]["selection"] == row["references"][0]["selection"]
    saved = tools.call(
        ctx, "workspace.requirement.save", op(text="Mark selected records for review")
    )
    assert saved.status == "ok", saved
    current = a.get(f"/api/researches/{research['id']}").json()
    guidance = current["requirements"][0]
    assert guidance["references"] == [ref]
    assert guidance["origin"]["task_id"] == task["id"]
    assert guidance["origin"]["actor"] == "assistant"
    if from_save:
        receipt = compact(saved.model_dump())
        saved_record = receipt["data"]["value"]["requirements"][0]
        assert saved_record["references"] == [ref]
        reference = receipt["guidance_input_refs"][saved_record["record_id"]]
    else:
        read = tools.call(ctx, "workspace.requirement.read", dict(requirement_id=guidance["id"]))
        assert read.status == "ok", read
        reference = read.result_ref + "#/data/value"
    executed = tools.call(
        ctx,
        "code.execute",
        dict(
            title="Reviewed synthetic table",
            language="python",
            files=[
                dict(
                    kind="artifact",
                    name="original",
                    run_id=original["id"],
                    artifact_name="records.csv",
                )
            ],
            input_refs=[dict(name="guidance", reference=reference)],
            code="""import csv, json
from pathlib import Path
source = json.load(open('files.json'))[0]
guidance = json.load(open('input.json'))['guidance']
selected = set(guidance['references'][0]['row_indices'])
with open(source['path'], newline='') as stream:
    reader = csv.DictReader(stream)
    rows = list(reader)
with open('outputs/reviewed.csv', 'w', newline='') as stream:
    writer = csv.DictWriter(stream, fieldnames=[*reader.fieldnames, 'review'])
    writer.writeheader()
    for index, row in enumerate(rows):
        writer.writerow({**row, 'review': str(index in selected)})
""",
        ),
    )
    assert executed.status == "ok", executed
    derived = executed.data["value"]
    assert derived["status"] == "succeeded", derived
    inspected = tools.call(ctx, "code.read", dict(run_id=derived["id"])).data["value"]
    assert inspected["inputs"]["guidance"] == (saved_record if from_save else {
        **guidance,
        "record_id": f"requirement:{guidance['id']}:{guidance['version']}",
    })
    assert inspected["source_refs"] == [
        dict(
            name="guidance",
            reference=reference,
            tool="workspace.requirement.save" if from_save else "workspace.requirement.read",
            guidance={key: guidance[key] for key in ("id", "version", "text", "references")},
        )
    ]
    assert inspected["resolved_files"][0]["sha256"] == original["artifacts"][0]["sha256"]
    product = tools.call(
        ctx, "code.artifact", dict(run_id=derived["id"], name="reviewed.csv", row_indices=[0, 1, 2])
    )
    assert [row[-1] for row in product.data["value"]["selection"]["rows"]] == [
        "True",
        "True",
        "False",
    ]
    original_read = tools.call(ctx, "code.read", dict(run_id=original["id"])).data["value"]
    assert original_read["inputs"] == {"original": csv_text}
    assert a.get(original["artifacts"][0]["url"]).text == csv_text
    assert a.get(f"/api/researches/{research['id']}").json()["materials"] == research["materials"]
    # A direct later wording edit keeps the original target identity and revision.
    edited = a.post(
        f"/api/researches/{research['id']}/requirements",
        json=op(
            requirement_id=guidance["id"],
            expected_version=guidance["version"],
            text="Review these selected synthetic records",
        ),
    )
    assert edited.status_code == 200, edited.text
    updated = edited.json()["requirements"][0]
    assert updated["references"] == updated["history"][0]["references"] == [ref]


def test_stopped_task_cannot_save_selected_guidance_or_generate_new_product(table):
    a, config, research, service, owner, tools, ctx, _, ref, _ = table
    store = TaskStore(service, config)
    task = store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            **op(
                expected_version=research["version"],
                question="Correct selected records",
                references=[ref],
            )
        ),
    )
    row = store.get(owner, research["id"], task["id"])
    ctx.task_id = task["id"]
    ctx.task_generation = row["generation"]
    ctx.references = row["references"]
    with service.database.session() as session:
        stopped = session.get(TaskRow, task["id"])
        stopped.status = "stopped"
        stopped.generation += 1
        session.commit()
    saved = tools.call(ctx, "workspace.requirement.save", op(text="Late correction"))
    assert saved.status == "error"
    executed = tools.call(
        ctx,
        "code.execute",
        dict(
            title="Late correction",
            language="python",
            code="print('late')",
        ),
    )
    assert executed.status == "error"
    assert a.get(f"/api/researches/{research['id']}").json()["requirements"] == []
    runs = tools.call(tools.begin(owner, research["id"]), "code.list", {})
    assert len(runs.data["items"]) == 1
