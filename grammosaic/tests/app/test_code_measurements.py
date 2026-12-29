"""Code output becomes the same saved measurement used by the research and model input."""
# ruff: noqa: F401,F811

import json

import pytest

from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.code_measurement_journey import assert_frozen, freeze_input
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.research_journey import journey
from tests.fixtures.workspace import clients, create, op


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def emit(f, mutation=""):
    identities = [
        {"id": vid, "sha256": f.variables.cards[vid]["sha256"]}
        for vid in ("grambank:Y1", "dplace:X1")
    ]
    state = ok(f.a.post(f.root + "/bag", json={"variables": identities}))
    material = next(m for m in state["materials"] if m["measurement"]["id"] == "dplace:X1")
    script = """import json
from pathlib import Path
source=json.loads(Path('files.json').read_text())[0]
population=json.loads(Path(source['path']).read_text())
rows=population['observations']
values=[]
for row in rows:
    if row['variable_id'] != 'dplace:X1': continue
    missing=row['object_id']=='s3' or row['value'] is None
    values.append(dict(object_key=row['object_key'],
                       value=None if missing else float(row['value'])*2,
                       reason='synthetic exclusion' if missing else None))
declaration=dict(inputs=[dict(file='source.json',variable_ids=['dplace:X1'])],
                 anchor=dict(file='source.json',variable_id='dplace:X1'),
                 name='Twice X1',description='Synthetic saved calculation',
                 declared_type='continuous',
                 unit='synthetic units',values=values)
"""
    script += (
        mutation + "\nPath('outputs/twice.measurement.json').write_text(json.dumps(declaration))"
    )
    run = ok(
        f.a.post(
            f.root + "/code-runs",
            json=op(
                title="Synthetic measurement",
                language="python",
                code=script,
                files=[dict(kind="materials", name="source.json", material_ids=[material["id"]])],
            ),
        )
    )
    assert run["status"] == "succeeded", (run["error"], run["stderr"])
    return run, state


def test_code_save_reopen_select_and_mount_frozen_input(journey):
    f = journey
    run, _ = emit(f)
    endpoint = f.root + "/code-runs/" + run["id"] + "/measurements"
    preview = ok(f.a.get(endpoint))[0]
    assert (preview["usable_count"], preview["missing_count"]) == (3, 2), preview["error"]
    assert preview["error"] is None and preview["material_id"] is None
    state = ok(f.a.post(endpoint, json={"name": "twice.measurement.json"}))
    assert "plans" not in state
    material = next(m for m in state["materials"] if m["name"] == "Twice X1")
    derived = material["measurement"]
    assert derived["id"].startswith("derived:")
    assert not derived["id"].startswith("dplace:")
    assert material["id"] in state["bag"]
    repeated = ok(f.a.post(endpoint, json={"name": "twice.measurement.json"}))
    assert repeated["products"] == state["products"]
    assert repeated["bag"] == state["bag"]
    assert ok(f.a.get(f.root))["materials"] == state["materials"]
    preview = ok(f.a.get(endpoint))[0]
    assert preview["material_id"] == material["id"] and preview["in_bag"]
    tools = ResearchTools(f.service, f.config)
    ctx = tools.begin(f.owner, f.research["id"])
    read = tools.call(ctx, "code.measurements", {"run_id": run["id"]})
    assert read.status == "ok", read
    assert material["id"] in json.dumps(read.data)
    wrong = tools.call(
        ctx, "code.save_measurement", {"run_id": run["id"], "name": "wals49a_case_binary"}
    )
    assert wrong.status == "error"
    assert "wals49a_case_binary" in wrong.error.message
    assert "twice.measurement.json" in wrong.error.message
    assert run["id"] in wrong.error.message
    saved = tools.call(ctx, "code.save_measurement", read.data["items"][0]["save_arguments"])
    assert saved.status == "ok", saved
    assert saved.data["value"]["material"]["id"] == material["id"]
    assert ok(f.a.get(f.root))["products"] == state["products"]
    # Final delivery reads the adopted research-local identity after a partial save.
    from grammosaic.assistant.tools.types import ToolFailure
    from grammosaic.assistant.workflows.delivery import Report
    from grammosaic.assistant.workflows.runner import ResearchAgent

    assessment = {
        "concept": "Synthetic population measure",
        "unit": "synthetic units",
        "measurement": derived,
        "mapping": "direct",
        "definition_differences": [],
        "limitations": [],
        "proposed_measurements": [],
    }
    delivery = ResearchAgent(tools, ctx)
    stale = {**assessment, "measurement": {**derived, "sha256": "0" * 64}}
    with pytest.raises(ToolFailure, match=r"finish.report.measurements\[0\].measurement"):
        delivery.validate_delivery(Report(measurements=[stale]))
    outcome = delivery.validate_delivery(Report(measurements=[assessment]))
    assert outcome["measurements"][0]["measurement"] == derived
    assert ok(f.a.get(f.root))["products"] == state["products"]
    product = ok(f.a.get(f.root + "/transforms/" + derived["id"]))
    assert product["definition"]["bindings"] == []
    assert product["definition"]["research_id"] == f.research["id"]
    assert product["definition"]["object_kind"] == "society"
    adopted = ok(f.a.get(f.root + "/materials/" + material["id"] + "/interpretation"))
    assert adopted["adopted"]
    assert adopted["measurement"] == product["definition"]
    assert adopted["interpretations"] == [product["interpretation"]]
    overview = tools.call(ctx, "workspace.transform.read", {"variable_id": derived["id"]})
    assert overview.status == "ok", overview
    readback = overview.data["value"].copy()
    detail = readback.pop("details_read")
    checks = product["input_checks"]
    assert [(c["variable_id"], c["use"]) for c in checks] == [("dplace:X1", "code")]
    # Keep the input digests and any long membership lists in the full record.
    assert readback == {
        **{
            k: v
            for k, v in product.items()
            if k
            not in {
                "observations",
                "estimation_members",
                "application_members",
                "input_checks",
                "input_definitions",
                "input_interpretations",
            }
        },
        "measurement": derived,
        "estimation_object_count": None,
        "application_object_count": None,
    }
    assert tools.call(ctx, detail["tool"], detail["arguments"]).data["value"] == product
    values = {r["object_id"]: r["value"] for r in product["observations"]}
    assert values == {"s1": 25.0, "s2": None, "s3": None, "s4": 8.0, "s5": 10.0}
    assert (
        next(r for r in product["observations"] if r["object_id"] == "s3")["transform_reason"]
        == "synthetic exclusion"
    )
    exploration = ok(f.a.post(f.root + "/exploration/read", json={"variables": [material["id"]]}))
    assert exploration["total"] == 5
    assert {r["object_id"]: r["value"] for r in exploration["observations"]} == values
    assert (
        next(r for r in exploration["observations"] if r["object_id"] == "s3")["transform_reason"]
        == "synthetic exclusion"
    )
    assert f.b.get(endpoint).status_code == 404
    assert f.b.post(endpoint, json={"name": "twice.measurement.json"}).status_code == 404
    other = create(f.a)
    assert (
        f.a.get(f"/api/researches/{other['id']}/code-runs/{run['id']}/measurements").status_code
        == 404
    )

    response = next(m for m in state["materials"] if m["measurement"]["id"] == "grambank:Y1")
    rows = freeze_input(f, response, material)
    assert f.sample["columns"][material["id"]]["measurement_id"] == derived["id"]
    assert {r["society_key"].split(":")[-1]: r["values"][material["id"]] for r in rows} == {
        "s1": 25.0,
        "s4": 8.0,
        "s5": 10.0,
    }
    ok(f.a.patch(f.root + "/materials/" + material["id"], json=op(name="My renamed measure")))
    assert_frozen(f)
    ok(f.a.delete(f.root + "/bag/" + material["id"]))
    preview = ok(f.a.get(endpoint))[0]
    assert preview["name"] == "My renamed measure" and not preview["in_bag"]
    restored = ok(f.a.post(endpoint, json={"name": "twice.measurement.json"}))
    assert next(m for m in restored["materials"] if m["id"] == material["id"])["name"] == (
        "My renamed measure"
    )
    assert restored["products"] == state["products"]


def test_saved_code_measurement_exports_as_exact_adopted_material(journey):
    from copy import deepcopy

    from sqlalchemy.orm.attributes import flag_modified

    from grammosaic.storage.workspace import TransformRow

    f = journey
    run, _ = emit(f, "declaration['fixed_parameters'] = {'factor': 2, 'offset': 0}")
    state = ok(
        f.a.post(
            f.root + "/code-runs/" + run["id"] + "/measurements",
            json={"name": "twice.measurement.json"},
        )
    )
    material = next(m for m in state["materials"] if m["name"] == "Twice X1")
    exported = ok(
        f.a.post(
            f.root + "/code-runs",
            json=op(
                title="Read saved derived material",
                language="python",
                files=[dict(kind="materials", name="derived.json", material_ids=[material["id"]])],
                code="""import json
from pathlib import Path
file=json.loads(Path('files.json').read_text())[0]
population=json.loads(Path(file['path']).read_text())
values={row['object_id']: row['value'] for row in population['observations']}
assert values == {'s1': 25.0, 's2': None, 's3': None, 's4': 8.0, 's5': 10.0}
variable_id=population['variables'][0]['variable_id']
assert {row['variable_id'] for row in population['observations']} == {variable_id}
assert variable_id.startswith('derived:')
declaration=dict(inputs=[dict(file='derived.json', variable_ids=[variable_id])],
                 anchor=dict(file='derived.json', variable_id=variable_id),
                 name='Twice plus one',description='Apply one offset to saved scores',
                 declared_type='continuous',unit='synthetic units',
                 values=[dict(object_key=r['object_key'],value=r['value']+1)
                         if r['value'] is not None else
                         dict(object_key=r['object_key'],value=None,reason='No saved score')
                         for r in population['observations']])
Path('outputs/offset.measurement.json').write_text(json.dumps(declaration))
""",
            ),
        )
    )
    assert exported["status"] == "succeeded", (exported["error"], exported["stderr"])
    assert exported["resolved_files"][0]["provenance"]["reading"] == "adopted_materials"
    children = f.root + "/code-runs/" + exported["id"] + "/measurements"
    # The saved parent must match the attached definition even when Python
    # considers the two parameter values equal (0 and False).
    parent_id = material["measurement"]["id"]
    with f.service.database.session() as session:
        row = session.get(TransformRow, parent_id)
        saved = row.payload
        changed = deepcopy(saved)
        facts = changed["definition"]["derivation"]["parameters"]["science_facts"]
        facts["fixed_parameters"]["offset"] = False
        row.payload = changed
        flag_modified(row, "payload")
        session.commit()
    rejected = f.a.post(children, json={"name": "offset.measurement.json"})
    assert rejected.status_code == 409 and "测量定义不符" in rejected.text
    with f.service.database.session() as session:
        row = session.get(TransformRow, parent_id)
        row.payload = saved
        flag_modified(row, "payload")
        session.commit()
    child = ok(f.a.post(children, json={"name": "offset.measurement.json"}))
    output = next(m for m in child["materials"] if m["name"] == "Twice plus one")
    product = ok(f.a.get(f.root + "/transforms/" + output["measurement"]["id"]))
    assert product["input_variable_ids"] == [material["measurement"]["id"]]
    assert product["source_variable_ids"] == ["dplace:X1"]


@pytest.mark.parametrize(
    "mutation",
    [
        "declaration['values'][0]['object_key']='unregistered:object'",
        "declaration['values'][1].pop('reason')",
    ],
)
def test_invalid_code_output_is_previewed_and_cannot_publish(journey, mutation):
    f = journey
    run, state = emit(f, mutation)
    endpoint = f.root + "/code-runs/" + run["id"] + "/measurements"
    assert ok(f.a.get(endpoint))[0]["error"]
    assert f.a.post(endpoint, json={"name": "twice.measurement.json"}).status_code == 400
    after = ok(f.a.get(f.root))
    assert after["materials"] == state["materials"] and after["products"] == []


def test_saved_artifact_bytes_cannot_change_measurement_identity(journey):
    f = journey
    run, state = emit(f)
    artifact = (
        f.config.runtime_root
        / "code-runs"
        / run["research_id"]
        / run["id"]
        / "work/outputs/twice.measurement.json"
    )
    artifact.write_text(artifact.read_text() + " ")
    endpoint = f.root + "/code-runs/" + run["id"] + "/measurements"
    assert ok(f.a.get(endpoint))[0]["error"]
    assert f.a.post(endpoint, json={"name": "twice.measurement.json"}).status_code == 409
    assert ok(f.a.get(f.root))["materials"] == state["materials"]


def test_named_populations_bind_anchor_subset_and_frozen_inputs(journey):
    f = journey
    state = ok(
        f.a.post(
            f.root + "/bag",
            json={
                "variables": [
                    {"id": "dplace:X1", "sha256": f.variables.cards["dplace:X1"]["sha256"]}
                ]
            },
        )
    )
    original = state["materials"][0]
    run = ok(
        f.a.post(
            f.root + "/code-runs",
            json=op(
                title="Score the original societies",
                language="python",
                files=[
                    dict(
                        kind="observations", name="language.json", measurement_ids=["grambank:Y1"]
                    ),
                    dict(kind="materials", name="society.json", material_ids=[original["id"]]),
                ],
                code="""import json
from pathlib import Path
files={f['name']:f['path'] for f in json.loads(Path('files.json').read_text())}
def rows(name):
    return json.loads(Path(files[name]).read_text())['observations']
values=[dict(object_key=r['object_key'],
             value=len(rows('language.json')) if r['object_id']=='s1' else None,
             reason=None if r['object_id']=='s1' else 'explicit null')
        for r in rows('society.json') if r['object_id'] in {'s1','s2'}]
declaration=dict(inputs=[dict(file='language.json',variable_ids=['grambank:Y1']),
                         dict(file='society.json',variable_ids=['dplace:X1'])],
    anchor=dict(file='society.json',variable_id='dplace:X1'), coverage='subset',
    name='Subset score',description='Synthetic cross-source measurement',declared_type='continuous',
    values=values)
Path('outputs/score.measurement.json').write_text(json.dumps(declaration))
""",
            ),
        )
    )
    assert run["status"] == "succeeded", (run["error"], run["stderr"])
    endpoint = f.root + "/code-runs/" + run["id"] + "/measurements"
    preview = ok(f.a.get(endpoint))[0]
    assert (preview["coverage"], preview["usable_count"], preview["missing_count"]) == (
        "subset",
        1,
        1,
    )
    named_file = (
        f.config.runtime_root / "code-runs" / run["research_id"] / run["id"] / "files/language.json"
    )
    frozen = named_file.read_bytes()
    permissions = named_file.stat().st_mode
    named_file.chmod(0o600)
    named_file.write_bytes(frozen + b" ")
    request = {"name": "score.measurement.json"}
    assert "language.json" in ok(f.a.get(endpoint))[0]["error"]
    assert f.a.post(endpoint, json=request).status_code == 409
    assert ok(f.a.get(f.root))["products"] == []
    named_file.write_bytes(frozen)
    named_file.chmod(permissions)

    saved = ok(f.a.post(endpoint, json=request))
    assert ok(f.a.post(endpoint, json=request))["products"] == saved["products"]
    assert len(saved["materials"]) == 2 and original in saved["materials"]
    material = next(m for m in saved["materials"] if m["name"] == "Subset score")
    product = ok(f.a.get(f.root + "/transforms/" + material["measurement"]["id"]))
    method = product["command"]["method"]
    assert method["anchor"] == {"file": "society.json", "variable_id": "dplace:X1"}
    assert {item["file"]: item["sha256"] for item in method["inputs"]} == {
        item["name"]: item["sha256"] for item in run["resolved_files"]
    }
    assert product["source_variable_ids"] == ["dplace:X1", "grambank:Y1"]
    assert [row["object_id"] for row in product["observations"]] == ["s1", "s2"]
    assert product["observations"][0]["raw_record"]["inputs"]["grambank:Y1"] == []

    reread = ok(f.a.post(f.root + "/exploration/read", json={"variables": [material["id"]]}))
    by_id = {row["object_id"]: row for row in reread["observations"]}
    assert by_id["s1"]["value"] == 4
    assert by_id["s2"]["transform_reason"] == "explicit null"
    assert all(
        by_id[key]["transform_reason"] == "outside_saved_measurement_scope"
        and by_id[key]["unit_observation_count"] == 0
        for key in ("s3", "s4", "s5")
    )


def test_valid_measurement_can_be_saved_with_a_malformed_view(journey):
    f = journey
    run, _ = emit(f, "Path('outputs/bad.view.json').write_text('{')")
    artifact = next(item for item in run["artifacts"] if item["name"] == "bad.view.json")
    assert "Invalid JSON" in artifact["view_error"]
    endpoint = f.root + "/code-runs/" + run["id"] + "/measurements"
    preview = ok(f.a.get(endpoint))[0]
    assert preview["name"] == "Twice X1" and preview["error"] is None
    state = ok(f.a.post(endpoint, json={"name": "twice.measurement.json"}))
    assert any(item["name"] == "Twice X1" for item in state["materials"])


def test_stopped_assistant_cannot_adopt_finished_code_output(journey):
    from uuid import uuid4

    from grammosaic.errors import ConflictError
    from grammosaic.research import code_measurements
    from grammosaic.storage.workspace import TaskRow

    f = journey
    run, state = emit(f)
    task_id = uuid4().hex
    with f.service.database.session() as session:
        session.add(
            TaskRow(
                id=task_id,
                research_id=f.research["id"],
                kind="research",
                status="stopped",
                version=1,
                generation=1,
                payload={},
            )
        )
        session.commit()
    with pytest.raises(ConflictError):
        code_measurements.save(
            f.service,
            f.owner,
            f.research["id"],
            run["id"],
            "twice.measurement.json",
            task_context={"task_id": task_id, "generation": 1},
        )
    current = ok(f.a.get(f.root))
    assert current["materials"] == state["materials"] and current["products"] == []


def test_code_categories_define_binary_response_and_model_event_mapping(journey):
    f = journey
    identities = [
        {"id": vid, "sha256": f.variables.cards[vid]["sha256"]}
        for vid in ("grambank:Y1", "dplace:X1")
    ]
    state = ok(f.a.post(f.root + "/bag", json={"variables": identities}))
    original = next(m for m in state["materials"] if m["measurement"]["id"] == "grambank:Y1")
    run = ok(
        f.a.post(
            f.root + "/code-runs",
            json=op(
                title="Recode binary response",
                language="python",
                files=[dict(kind="materials", name="source.json", material_ids=[original["id"]])],
                code="""import json
from pathlib import Path
source=json.loads(Path('files.json').read_text())[0]
rows=json.loads(Path(source['path']).read_text())['observations']
values=[dict(object_key=r['object_key'], value='present' if r['raw_code']=='Y1-1' else 'absent')
        for r in rows]
declaration=dict(inputs=[dict(file='source.json',variable_ids=['grambank:Y1'])],
                 anchor=dict(file='source.json',variable_id='grambank:Y1'),
    name='Recoded response',description='Synthetic category identities',declared_type='nominal',
    categories=[dict(code='absent',label='Absent event'),
                dict(code='present',label='Present event')],
    values=values)
Path('outputs/response.measurement.json').write_text(json.dumps(declaration))
""",
            ),
        )
    )
    assert run["status"] == "succeeded", (run["error"], run["stderr"])
    state = ok(
        f.a.post(
            f.root + "/code-runs/" + run["id"] + "/measurements",
            json={"name": "response.measurement.json"},
        )
    )
    response = next(m for m in state["materials"] if m["name"] == "Recoded response")
    vid = response["measurement"]["id"]
    exploration = ok(f.a.post(f.root + "/exploration/read", json={"variables": [response["id"]]}))
    assert {r["object_id"]: r["value"] for r in exploration["observations"]} == {
        "l1": "present",
        "l2": "absent",
        "l3": "present",
        "l4": "absent",
    }
    predictor = next(m for m in state["materials"] if m["measurement"]["id"] == "dplace:X1")
    # Reverse the intuitive event ordering to detect any inherited original source-code mapping.
    mapping = {"absent": 1, "present": 0}
    rows = freeze_input(f, response, predictor)
    measurement = ok(f.a.get(f.root + "/materials/" + response["id"] + "/interpretation"))
    product = ok(f.a.get(f.root + "/transforms/" + vid))
    assert measurement["measurement"] == product["definition"]
    assert measurement["interpretations"] == [product["interpretation"]]
    assert {c["code"] for c in measurement["measurement"]["value_domain"]["categories"]} == {
        "absent",
        "present",
    }
    events = {r["society_key"].split(":")[-1]: r["values"][response["id"]] for r in rows}
    assert events == {
        "s1": "present",
        "s3": "absent",
        "s4": "present",
        "s5": "absent",
    }

    assert {key: mapping[event] for key, event in events.items()} == {
        "s1": 0,
        "s3": 1,
        "s4": 0,
        "s5": 1,
    }

    ok(f.a.patch(f.root + "/materials/" + response["id"], json=op(name="Renamed response")))
    url = f.root + "/materials/" + response["id"] + "/interpretation"
    previous = ok(f.a.get(url))
    changed = ok(
        f.a.put(
            url,
            json={
                "measurement": previous["measurement_ref"],
                "expected_interpretations": previous["interpretation_refs"],
                "statement": "Exclude absent events in the current material",
                "basis": "Synthetic expert revision after freezing",
                "category_rules": [
                    {
                        "code": "absent",
                        "semantic": "unknown",
                        "support": "project_interpreted",
                        "basis": "Synthetic revision",
                    }
                ],
            },
        )
    )
    assert changed["interpretation_refs"] != previous["interpretation_refs"]
    current = ok(f.a.post(f.root + "/exploration/read", json={"variables": [response["id"]]}))
    assert {r["object_id"]: r["value"] for r in current["observations"]} == {
        "l1": "present",
        "l2": None,
        "l3": "present",
        "l4": None,
    }
    assert_frozen(f)


@pytest.mark.parametrize("variant", ["scope", "interpretation"])
def test_code_product_uuid_material_reopens_and_repeated_save_reuses_identity(
    clients, monkeypatch, variant
):
    """Exercise actual publication storage without legacy source/model fixtures."""
    from types import SimpleNamespace as NS
    from uuid import UUID

    from grammosaic.data.exploration.types import TransformProduct
    from grammosaic.data.measurements.models import Derivation, ValueDomain
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.data.measurements.store import content_reference
    from grammosaic.research import code_measurements
    from tests.fixtures.measurements import definition

    client, _, _ = clients
    service = client.app.state.research
    study = create(client)
    research_id = study["id"]
    owner = client.get("/api/auth/me").json()["id"]
    root = "/api/researches/" + research_id
    source = definition("synthetic:source", kind="society")
    derived = source.model_copy(deep=True)
    derived.id = "derived:isolated-code-output"
    derived.name = "Saved code output"
    derived.research_id = research_id
    derived.bindings = []
    derived.value_domain = ValueDomain(datatype="number", declared_scale="continuous")
    derived.derivation = Derivation(
        inputs=[content_reference(source)], execution_ref="code-run", operation="code"
    )
    product = TransformProduct(
        variable_id=derived.id,
        source_variable_ids=[source.id],
        input_variable_ids=[source.id],
        read_assets_id="synthetic-only",
        definition=derived,
        interpretation=default_interpretation(derived),
        input_definitions=[source],
        command={
            "input_variable_ids": [source.id],
            "output_variable_id": derived.id,
            "scope": {"variables": [source.id]},
            "method": {
                "kind": "code",
                "run_id": "code-run",
                "artifact_name": "result.measurement.json",
                "artifact_sha256": "a" * 64,
                "input_file": "source.json",
            },
        },
        fixed_parameters={},
        estimation_members=[],
        operation_chain=[],
        counts={},
        observations=[],
    )
    declaration = NS(
        description="Synthetic artifact",
        declared_type="continuous",
        unit=None,
        coverage="full",
        values=[],
    )
    run = NS(
        id="code-run",
        status="succeeded",
        artifacts=[NS(name="result.measurement.json")],
        resolved_operation_basis=None,
    )
    monkeypatch.setattr(code_measurements.code, "read_run", lambda *args: run)
    monkeypatch.setattr(
        code_measurements.code, "_row", lambda *args: NS(payload={"status": "succeeded"})
    )
    monkeypatch.setattr(code_measurements, "_prepare", lambda *args: (declaration, product, []))

    assert (
        code_measurements.list_measurements(service, owner, research_id, run.id)[0].material_id
        is None
    )
    first = code_measurements.save(service, owner, research_id, run.id, "result.measurement.json")
    material = first["materials"][0]
    assert material["id"].startswith("material:")
    assert UUID(material["id"].removeprefix("material:")).version == 4
    assert material["adoption"]["id"] == material["id"]
    reopened = ok(client.get(root))
    assert reopened["materials"] == [material]
    assert ok(client.get(root + "/transforms/" + derived.id))["definition"] == derived.model_dump(
        mode="json"
    )
    preview = code_measurements.list_measurements(service, owner, research_id, run.id)[0]
    assert preview.material_id == material["id"] and preview.in_bag
    repeated = code_measurements.save(
        service, owner, research_id, run.id, "result.measurement.json"
    )
    assert repeated["materials"] == first["materials"]
    assert repeated["products"] == first["products"]
    assert repeated["bag"] == first["bag"]
    ok(client.patch(root + "/materials/" + material["id"], json=op(name="Renamed result")))
    ok(client.delete(root + "/bag/" + material["id"]))
    preview = code_measurements.list_measurements(service, owner, research_id, run.id)[0]
    assert preview.material_id == material["id"] and not preview.in_bag
    assert preview.name == "Renamed result"
    restored = code_measurements.save(
        service, owner, research_id, run.id, "result.measurement.json"
    )
    assert len(restored["materials"]) == 1
    assert restored["materials"][0]["id"] == material["id"]
    assert restored["materials"][0]["name"] == "Renamed result"
    assert restored["materials"][0]["adoption"] == material["adoption"]
    assert restored["bag"] == [material["id"]]

    # The first published material can become a different research use while a
    # second material still adopts the code output's original reading and scope.
    monkeypatch.setattr(service, "exploration_assets", lambda: None)
    monkeypatch.setattr("grammosaic.research.material_scope._areas", lambda _: {"A"})
    other = ok(
        client.post(
            root + "/materials/scope",
            json=op(material_ids=[material["id"]], scope=material["scope"], save_as_new=True),
        )
    )["materials"][0]
    ok(client.patch(root + "/materials/" + other["id"], json=op(name="Original output")))

    def change_adoption(identity):
        if variant == "scope":
            ok(
                client.post(
                    root + "/materials/scope",
                    json=op(
                        material_ids=[identity],
                        scope={"kind": "society", "society_areas": ["A"]},
                    ),
                )
            )
        else:
            url = root + "/materials/" + identity + "/interpretation"
            reading = ok(client.get(url))
            ok(
                client.put(
                    url,
                    json={
                        "measurement": reading["measurement_ref"],
                        "expected_interpretations": reading["interpretation_refs"],
                        "statement": "Use this as a restricted research proxy",
                        "basis": "Expert interpretation for this research",
                    },
                )
            )

    change_adoption(material["id"])
    ok(client.delete(root + "/bag/" + other["id"]))
    endpoint = root + "/code-runs/" + run.id + "/measurements"
    # Use the same HTTP response path as CodeRunsPanel.
    preview = ok(client.get(endpoint))[0]
    assert preview["material_id"] == other["id"] and not preview["in_bag"]
    assert preview["name"] == "Original output"
    before = ok(client.get(root))
    restored = code_measurements.save(
        service, owner, research_id, run.id, "result.measurement.json"
    )
    assert restored["materials"] == before["materials"]
    assert other["id"] in restored["bag"]

    # Once every saved use differs, the original output is unsaved. Saving it
    # again must preserve both variants and publish one original adoption.
    change_adoption(other["id"])
    before = ok(client.get(root))
    preview = ok(client.get(endpoint))[0]
    assert preview["material_id"] is None and not preview["in_bag"]
    assert preview["name"] == derived.name
    saved_original = code_measurements.save(
        service, owner, research_id, run.id, "result.measurement.json"
    )
    assert saved_original["materials"][:2] == before["materials"]
    assert len(saved_original["materials"]) == 3
    original = saved_original["materials"][2]
    reading = ok(client.get(root + "/materials/" + original["id"] + "/interpretation"))
    assert reading["interpretations"] == [product.interpretation.model_dump(mode="json")]
    assert original["scope"] == material["scope"]
    repeated = code_measurements.save(
        service, owner, research_id, run.id, "result.measurement.json"
    )
    assert repeated["materials"] == saved_original["materials"]
    assert repeated["bag"] == saved_original["bag"]


@pytest.mark.parametrize("codes", [["low"], [], None], ids=["subset", "empty", "discussion"])
def test_code_output_does_not_reuse_a_category_selection_or_a_discussion_copy(journey, codes):
    from grammosaic.app.research.discussions import check_discussion_references, freeze_reference
    from grammosaic.research.discussion_contracts import ProcessingDraftReference

    f = journey
    run, _ = emit(
        f,
        """
declaration.update(declared_type='nominal', unit=None,
                   categories=[dict(code='low',label='Low'),dict(code='high',label='High')])
for row in values:
    if row['value'] is not None:
        row['value']='low' if row['value'] < 11 else 'high'
""",
    )
    endpoint = f.root + "/code-runs/" + run["id"] + "/measurements"
    body = {"name": "twice.measurement.json"}
    saved = ok(f.a.post(endpoint, json=body))
    original = saved["materials"][-1]
    mid = original["id"]
    if codes is None:
        # Retain the original reading in a discussion, then revise the registered material.
        snapshot = freeze_reference(
            f.service,
            f.owner,
            f.research["id"],
            ProcessingDraftReference(
                draft={"variables": [original], "focus": {"variable_ids": [mid]}}
            ),
        )
        with f.service.database.session() as session:
            record = f.service.owned(session, f.owner, f.research["id"])
            check_discussion_references(record, [snapshot])
            session.commit()
        url = f.root + "/materials/" + mid + "/interpretation"
        reading = ok(f.a.get(url))
        ok(
            f.a.put(
                url,
                json={
                    "measurement": reading["measurement_ref"],
                    "expected_interpretations": reading["interpretation_refs"],
                    "statement": "Use this as a restricted proxy",
                    "basis": "Synthetic revision after a discussion",
                },
            )
        )
    else:
        ok(
            f.a.post(
                f.root + "/materials/categories", json=op(material_id=mid, included_codes=codes)
            )
        )
    before = ok(f.a.get(f.root))["materials"]
    if codes is None:
        assert len(before) == len(saved["materials"])
        assert before[-1]["adoption"] != original["adoption"]
        assert snapshot["read_query"]["input_materials"][0]["adoption"] == original["adoption"]
    preview = ok(f.a.get(endpoint))[0]
    assert preview["material_id"] is None and not preview["in_bag"], preview
    after = ok(f.a.post(endpoint, json=body))
    assert after["materials"][:-1] == before
    full = after["materials"][-1]
    assert full["included_codes"] is None and full["measurement"] == original["measurement"]
    assert full["id"] in after["bag"] and full["id"] != mid
    assert ok(f.a.get(endpoint))[0]["material_id"] == full["id"]
    prior = ok(
        f.a.get(
            f.root + "/materials/" + mid + "/interpretation",
            params={"adoption_digest": original["adoption"]["digest"]},
        )
    )
    assert prior["material"] == original
    tools = ResearchTools(f.service, f.config)
    ctx = tools.begin(f.owner, f.research["id"])
    receipt = tools.call(
        ctx, "code.save_measurement", {"run_id": run["id"], "artifact_name": body["name"]}
    )
    assert receipt.status == "ok", receipt
    assert receipt.data["value"]["material"] == full
    assert receipt.data["value"]["in_bag"]


@pytest.mark.parametrize("kind", ["material", "measurement"])
def test_code_output_exclusion_is_distinct_from_unpinning(journey, kind):
    f = journey
    run, _ = emit(f)
    endpoint = f.root + "/code-runs/" + run["id"] + "/measurements"
    body = {"name": "twice.measurement.json"}
    saved = ok(f.a.post(endpoint, json=body))
    material = saved["materials"][-1]
    identity = material["id"] if kind == "material" else material["measurement"]["id"]
    ok(f.a.post(f.root + "/exclusions", json=op(kind=kind, id=identity)))
    preview = ok(f.a.get(endpoint))[0]
    assert preview["material_id"] is None and not preview["in_bag"], preview
    assert f.a.post(endpoint, json=body).status_code == 409
    assert ok(f.a.get(f.root))["materials"] == saved["materials"]
    ok(f.a.request("DELETE", f.root + f"/exclusions/{kind}/{identity}", json=op()))
    preview = ok(f.a.get(endpoint))[0]
    assert preview["material_id"] == material["id"] and not preview["in_bag"]


def test_code_preview_and_publish_choose_the_same_available_copy(journey):
    f = journey
    run, _ = emit(f)
    endpoint = f.root + "/code-runs/" + run["id"] + "/measurements"
    body = {"name": "twice.measurement.json"}
    first = ok(f.a.post(endpoint, json=body))["materials"][-1]
    second = ok(
        f.a.post(
            f.root + "/materials/scope",
            json=op(material_ids=[first["id"]], scope=first["scope"], save_as_new=True),
        )
    )["materials"][0]
    ok(f.a.delete(f.root + "/bag/" + first["id"]))
    for exclude in (False, True):
        if exclude:
            ok(f.a.post(f.root + "/exclusions", json=op(kind="material", id=first["id"])))
        before = ok(f.a.get(f.root))
        preview = ok(f.a.get(endpoint))[0]
        assert preview["material_id"] == second["id"] and preview["in_bag"], preview
        after = ok(f.a.post(endpoint, json=body))
        assert after["materials"] == before["materials"]
        assert after["bag"] == before["bag"]
        assert after["exclusions"] == before["exclusions"]


def test_delegation_shelf_uses_exact_derivation_and_expert_revision(journey):
    from grammosaic.errors import InvalidInputError
    from grammosaic.research.autoresearch import finalize
    from grammosaic.research.delegations import find
    from grammosaic.research.user_messages import record_user_message
    from grammosaic.storage.workspace import ResearchRecord, TaskRow

    f = journey
    run, state = emit(f)
    service = f.service
    research_id = f.research["id"]
    task_id = "shelf-delivery-task"
    request = "Carry out this study through delivery. Save Twice X1 for reuse."
    with service.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        task = TaskRow(
            id=task_id,
            research_id=research_id,
            kind="assistant",
            status="running",
            version=1,
            generation=1,
            payload={"input": {"evidence": None}},
        )
        session.add(task)
        session.flush()
        record_user_message(session, record, task, operation_id="request-shelf-work", text=request)
        session.commit()

    tools = ResearchTools(service, f.config)
    ctx = tools.begin(f.owner, research_id)
    ctx.task_id, ctx.task_generation = task_id, 1
    started = tools.call(
        ctx, "workspace.delegation.start",
        op(
            authorization_excerpt="Carry out this study through delivery.",
            shelf_materials=[{
                "label": "Twice X1", "material_kind": "derived",
                "excerpt": "Save Twice X1 for reuse.",
            }],
        ),
    )
    assert started.status == "ok", started
    delegation = started.data["value"]["delegations"][0]
    item = delegation["shelf_delivery"][0]
    assert service.get(f.owner, research_id)["pending_shelf_item_ids"] == [item["id"]]
    item_ref = {"item_id": item["id"], "expected_version": 1}
    source = next(m for m in state["materials"] if m["measurement"]["id"] == "dplace:X1")
    from grammosaic.research.objects import RenameMaterial

    service.rename_material(
        f.owner, research_id, source["id"], RenameMaterial(**op(name="Twice X1"))
    )
    rejected = tools.call(ctx, "workspace.delegation.materials", {"changes": [{
        "action": "select", **item_ref, "material_id": source["id"],
        "measurement": source["measurement"],
    }]})
    assert rejected.status == "error" and "saved derivation" in rejected.error.message

    saved = tools.call(ctx, "code.save_measurement", {
        "run_id": run["id"], "name": "twice.measurement.json", "shelf_item": item_ref,
    })
    assert saved.status == "ok", saved
    output = saved.data["value"]
    assert output["in_bag"]
    assert output["shelf_delivery"]["reading"]["material_id"] == output["material"]["id"]
    assert output["material"]["id"] != source["id"]

    with service.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        task = session.get(TaskRow, task_id)
        finalize(record, task)
        assert find(record, delegation["id"])["status"] == "completed"
        session.rollback()

    service.remove_variable(f.owner, research_id, output["material"]["id"])
    assert not service.get(f.owner, research_id)["pending_shelf_item_ids"]
    with service.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        task = session.get(TaskRow, task_id)
        finalize(record, task)
        assert find(record, delegation["id"])["status"] == "completed"
        session.rollback()

    # A missing original, a changed version or an explicit exclusion is substantive.
    for change in ("removed", "changed", "excluded"):
        with (
            service.database.session() as session,
            pytest.raises(InvalidInputError, match="Twice X1"),
        ):
            record = session.get(ResearchRecord, research_id)
            identity = output["material"]["id"]
            if change == "removed":
                record.payload["materials"] = [
                    m for m in record.payload["materials"] if m["id"] != identity
                ]
            elif change == "changed":
                selected = next(m for m in record.payload["materials"] if m["id"] == identity)
                selected["adoption"] = source["adoption"]
            else:
                record.payload["exclusions"] = [{"kind": "material", "id": identity}]
            finalize(record, session.get(TaskRow, task_id))

    update = "Use the corrected range for Twice X1."
    with service.database.session() as session:
        record = session.get(ResearchRecord, research_id)
        task = session.get(TaskRow, task_id)
        task.generation += 1
        message = record_user_message(
            session, record, task, operation_id="correct-shelf-work", text=update
        )
        session.commit()
    ctx.task_generation = 2
    revised = tools.call(ctx, "workspace.delegation.materials", {"changes": [{
        "action": "revise", **item_ref, "label": "Twice X1 at the corrected range",
        "material_kind": "derived", "excerpt": update,
    }]})
    assert revised.status == "ok", revised
    current = revised.data["value"]["items"][0]
    assert current["source_message_event_id"] == message.event_id
    assert current["version"] == 2 and current["material"] is None
