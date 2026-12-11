"""Actual sandbox upload -> code -> saved measurement -> exploration -> model input."""
# ruff: noqa: F401,F811

import json
from uuid import uuid4

import pytest

from tests.fixtures.code_measurement_journey import ok, prepare_model_input
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.data.derived_preparation import derived_preparation
from tests.fixtures.data.preparation import sources
from tests.fixtures.modeling.additive import reader_and_spec
from tests.fixtures.research_journey import native_journey as journey
from tests.fixtures.workspace import clients, op


def upload(f, body):
    return ok(
        f.a.post(
            f.root + "/files",
            params={"filename": "raw.csv", "purpose": "data", "operation_id": uuid4().hex},
            content=body,
            headers={"Content-Type": "application/octet-stream"},
        )
    )


def emit(f, file, object_kind="society", mapping=None, files=None, mutation=""):
    declaration = dict(
        inputs=[
            dict(
                file="raw.csv",
                fields=[dict(field="score", declared_type="continuous", unit="points")],
                object_key="id",
                object_kind=object_kind,
                object_mapping=mapping or {},
            )
        ],
        object_source=dict(file="raw.csv", field="score"),
        name="Uploaded score doubled",
        description="Explicit score from immutable synthetic CSV",
        declared_type="continuous",
        unit="points",
    )
    script = """import csv,json
from pathlib import Path
source=json.loads(Path('files.json').read_text())[0]
rows=list(csv.DictReader(open(source['path'])))
"""
    script += "declaration=json.loads(" + repr(json.dumps(declaration)) + ")\n"
    script += (
        "declaration['values']=[dict(object_key=r['id'],value=float(r['score'])*2) for r in rows]\n"
    )
    script += (
        mutation + "\nPath('outputs/score.measurement.json').write_text(json.dumps(declaration))"
    )
    run = ok(
        f.a.post(
            f.root + "/code-runs",
            json=op(
                title="Read frozen uploaded score",
                language="python",
                code=script,
                files=files or [dict(kind="upload", name="raw.csv", file_id=file["id"])],
            ),
        )
    )
    assert run["status"] == "succeeded", run["stderr"]
    return run, f.root + "/code-runs/" + run["id"] + "/measurements"


def test_upload_derived_missing_value_keeps_same_evidence_across_sample_reads(journey):
    from grammosaic.data.exploration.missing_records import read_missing_records
    from grammosaic.data.exploration.types import ExplorationResult

    f = journey
    objects = f.assets.connections.objects(source="dplace")
    mapping = {
        obj["source_id"]: obj["object_id"] for obj in objects if obj["source_id"] in {"s1", "s2"}
    }
    uploaded = upload(f, b"id,score,note\ns1,3.50,original-s1\ns2,4.50,original-s2\n")
    run, endpoint = emit(
        f,
        uploaded,
        mapping=mapping,
        mutation="declaration['values'][0].update(value=None, reason='withheld')",
    )
    state = ok(f.a.post(endpoint, json={"name": "score.measurement.json"}))
    material = next(m for m in state["materials"] if m["name"] == "Uploaded score doubled")
    result = ExplorationResult.model_validate(
        ok(
            f.a.post(
                f.root + "/exploration/read",
                json={"variables": [material["id"]]},
            )
        )
    )
    page = read_missing_records(result, missing_pattern={material["id"]: "transform_undefined"})
    [missing] = page.members
    [column] = missing.columns
    [derived] = column.observations
    [direct] = derived.inputs
    ledger = ok(
        f.a.post(
            f.root + "/samples/read",
            json={
                "sample_ref": result.descriptive.sample_ref,
                "view": "formation",
                "stage": "source_records",
                "column_id": material["id"],
            },
        )
    )
    [saved] = [r for r in ledger["formation_rows"] if r["society_key"] == missing.site.society_key]
    assert saved["observation_id"] == derived.observation.observation_id
    assert saved["kind"] == derived.record_kind == "derived"
    assert saved["execution_ref"] == derived.execution_ref == run["id"]
    assert saved["location"] is derived.location is None
    [original] = saved["inputs"]
    assert original["measurement_ref"] == direct.measurement_ref.model_dump()
    assert (
        original["location"]
        == direct.location.model_dump(mode="json")
        == {
            "table": "records",
            "path": ["score"],
            "ordinal": 1,
            "source": {"source": "uploaded", "version": uploaded["sha256"]},
        }
    )
    assert (
        original["uploaded_file"]
        == direct.uploaded_file
        == {
            "file": "raw.csv",
            "file_id": uploaded["id"],
            "sha256": uploaded["sha256"],
            "ordinal": 1,
        }
    )
    assert direct.observation.raw_record["record"] == {
        "id": "s1",
        "score": "3.50",
        "note": "original-s1",
    }
    assert direct.observation.object_key == original["object_key"] == mapping["s1"]


@pytest.mark.parametrize("object_kind", ["society", "language"])
@pytest.mark.parametrize("canonical_keys", [False, True])
def test_uploaded_score_keeps_file_and_mapping_through_explore_prepare_and_input(
    journey, object_kind, canonical_keys
):
    f = journey
    objects = f.assets.connections.objects(
        source="dplace" if object_kind == "society" else "grambank"
    )
    mapping = {obj["source_id"]: obj["object_id"] for obj in objects if obj["source_id"] != "s6"}
    expected = {key: float(i) * 2 + 1 for i, key in enumerate(sorted(mapping), 1)}
    body = (
        "id,score,note\n"
        + "".join(
            f"{mapping[key] if canonical_keys else key},{i}.50,original-{i}\n"
            for i, key in enumerate(sorted(mapping), 1)
        )
    ).encode()
    original = upload(f, body)
    expected_mapping = {key: key for key in mapping.values()} if canonical_keys else mapping
    mutation = (
        "declaration['inputs'][0]['file']='/work/files/raw.csv'\n"
        "declaration['object_source']['file']='/work/files/raw.csv'"
        if canonical_keys
        else ""
    )
    run, endpoint = emit(
        f,
        original,
        object_kind=object_kind,
        mapping=None if canonical_keys else mapping,
        mutation=mutation,
    )
    preview = ok(f.a.get(endpoint))[0]
    assert preview["error"] is None, preview
    state = ok(f.a.post(endpoint, json={"name": "score.measurement.json"}))
    material = next(m for m in state["materials"] if m["name"] == "Uploaded score doubled")
    vid = material["measurement"]["id"]
    product = ok(f.a.get(f.root + "/transforms/" + vid))
    leaf = product["input_variable_ids"][0]
    assert leaf.startswith("uploaded:")
    method = product["command"]["method"]
    assert method["inputs"][0]["sha256"] == original["sha256"]
    assert method["inputs"][0]["file_provenance"]["upload"]["id"] == original["id"]
    assert method["inputs"][0]["object_mapping"] == expected_mapping
    saved_summary = next(p for p in state["products"] if p["measurement"]["id"] == vid)
    assert saved_summary["method"]["inputs"][0]["object_mapping_count"] == len(mapping)
    assert "object_mapping" not in saved_summary["method"]["inputs"][0]
    from grammosaic.research.transforms import read_overview

    overview = read_overview(f.service.research, f.owner, f.research["id"], vid)
    assert overview["command"]["method"]["inputs"][0]["object_mapping_count"] == len(mapping)
    assert "object_mapping" not in overview["command"]["method"]["inputs"][0]
    assert "object_mapping" not in overview["operation_chain"][0]["method"]["inputs"][0]
    from grammosaic.research.reading import research_overview

    context = research_overview(f.service.research, f.owner, f.research["id"], state)
    context_product = next(p for p in context["products"] if p["measurement"]["id"] == vid)
    assert context_product["inputs"][0]["name"] == product["input_definitions"][0]["name"]
    assert "object_mapping" not in context_product["method"]["inputs"][0]
    for row in product["observations"]:
        raw = row["raw_record"]["inputs"][leaf][0]
        assert raw["raw_record"]["record"]["score"].endswith(".50")
        assert raw["raw_record"]["record"]["note"].startswith("original-")
        assert raw["object_key"] == mapping[row["object_id"]]
    exploration = ok(f.a.post(f.root + "/exploration/read", json={"variables": [material["id"]]}))
    assert {r["object_id"]: r["value"] for r in exploration["observations"]} == expected
    # A new upload with the same human filename cannot replace the frozen input.
    replacement = upload(f, b"id,score\ns1,999\n")
    assert replacement["id"] != original["id"]
    assert ok(f.a.get(endpoint))[0]["error"] is None
    assert (
        ok(f.a.post(endpoint, json={"name": "score.measurement.json"}))["products"]
        == state["products"]
    )

    identities = [{"id": "grambank:Y1", "sha256": f.variables.cards["grambank:Y1"]["sha256"]}]
    state = ok(f.a.post(f.root + "/bag", json={"variables": identities}))
    response = next(m for m in state["materials"] if m["measurement"]["id"] == "grambank:Y1")
    _, template = reader_and_spec(["continuous"])
    if object_kind == "language":
        template.parameters.spatial = None
    plan = ok(
        f.a.post(
            f.root + "/plans",
            json=op(
                title="Uploaded measurement input",
                variables=[response, material],
                definition=dict(
                    y_id="grambank:Y1",
                    y_codes={"Y1-0": 0, "Y1-1": 1},
                    intercept_prior=template.intercept_prior.model_dump(mode="json"),
                    parameters=template.parameters.model_dump(mode="json"),
                    terms=[
                        dict(
                            variable_id=vid,
                            kind="continuous",
                            representation_reason="Uploaded explicit score",
                            unit="points",
                            scale={"kind": "language_weighted_sd"},
                            prior={"center": 0.0, "sd": 1.0},
                        )
                    ],
                ),
            ),
        )
    )
    job = prepare_model_input(f, plan)
    measurement = ok(
        f.a.get(
            f.root + "/relationships/inputs/" + job["id"] + "/measurement",
            params={"input_id": job["input_id"], "variable_id": vid},
        )
    )
    assert measurement["variable"] == product["definition"]
    contributions = ok(
        f.a.post(
            f.root + "/relationships/inputs/" + job["id"] + "/contributions",
            json={"input_id": job["input_id"]},
        )
    )["rows"]
    assert contributions and all(r["values"][vid] in [3, 5, 7, 9, 11] for r in contributions)

    # Continue from the actual saved upload measurement through the ordinary path.
    script = """import json
from pathlib import Path
source=json.loads(Path('files.json').read_text())[0]
population=json.loads(Path(source['path']).read_text())
vid=population['variables'][0]['variable_id']
declaration=dict(inputs=[dict(file='saved.json',variable_ids=[vid])],
    anchor=dict(file='saved.json',variable_id=vid),
    name='Uploaded score plus one',description='Continuation of saved uploaded calculation',
    declared_type='continuous',unit='points',fixed_parameters=dict(offset=1),
    values=[dict(object_key=r['object_key'],value=r['value']+1)
            for r in population['observations']])
Path('outputs/continued.measurement.json').write_text(json.dumps(declaration))
"""
    continued = ok(
        f.a.post(
            f.root + "/code-runs",
            json=op(
                title="Continue uploaded measurement",
                language="python",
                code=script,
                files=[dict(kind="materials", name="saved.json", material_ids=[material["id"]])],
            ),
        )
    )
    assert continued["status"] == "succeeded", continued["stderr"]
    continuation_endpoint = f.root + "/code-runs/" + continued["id"] + "/measurements"
    assert ok(f.a.get(continuation_endpoint))[0]["error"] is None
    result = ok(f.a.post(continuation_endpoint, json={"name": "continued.measurement.json"}))
    next_material = next(m for m in result["materials"] if m["name"] == "Uploaded score plus one")
    next_product = ok(f.a.get(f.root + "/transforms/" + next_material["measurement"]["id"]))
    assert next_product["input_variable_ids"] == [vid]
    assert next_product["fixed_parameters"] == {"offset": 1}
    assert next_product["source_variable_ids"] == [leaf]
    result = ok(f.a.post(f.root + "/exploration/read", json={"variables": [next_material["id"]]}))
    assert {r["object_id"]: r["value"] for r in result["observations"]} == {
        key: value + 1 for key, value in expected.items()
    }
    assert ok(f.a.get(f.root + "/transforms/" + vid)) == product
    processed = ok(
        f.a.post(
            f.root + "/materials/transform",
            json=op(
                input_variable_ids=[material["id"]],
                method={"kind": "numeric", "function": "ln"},
            ),
        )
    )
    assert processed["material"]["id"] in ok(f.a.get(f.root))["bag"]
    reread = ok(
        f.a.post(f.root + "/exploration/read", json={"variables": [processed["material"]["id"]]})
    )
    from math import log

    assert {r["object_id"]: r["value"] for r in reread["observations"]} == {
        key: pytest.approx(log(value)) for key, value in expected.items()
    }
    scope = (
        {"kind": "language", "family_roots": [product["observations"][0]["family_root"]]}
        if object_kind == "language"
        else {"kind": "society", "society_areas": [product["observations"][0]["society_area"]]}
    )
    assert None not in next(value for value in scope.values() if isinstance(value, list))
    scoped = ok(
        f.a.post(
            f.root + "/materials/scope",
            json=op(
                material_ids=[material["id"], processed["material"]["id"]],
                scope=scope,
            ),
        )
    )
    assert len(scoped["materials"]) == 2
    assert all(m["scope"] == scoped["materials"][0]["scope"] for m in scoped["materials"])
    assert ok(
        f.a.post(
            f.root + "/exploration/read", json={"variables": [m["id"] for m in scoped["materials"]]}
        )
    )["variables"]
    assert f.input_path.read_bytes() == f.input_bytes


def test_canonical_output_table_reuses_frozen_axis_and_absolute_manifest_paths(journey):
    """Replay the actual Sol declaration shape, not a hand-corrected API payload."""
    f = journey
    vid = "dplace:X1"
    state = ok(
        f.a.post(
            f.root + "/bag",
            json={"variables": [{"id": vid, "sha256": f.variables.cards[vid]["sha256"]}]},
        )
    )
    axis = next(m for m in state["materials"] if m["measurement"]["id"] == vid)
    producer = ok(
        f.a.post(
            f.root + "/code-runs",
            json=op(
                title="Canonical original objects with new values",
                language="python",
                files=[dict(kind="materials", name="axis", material_ids=[axis["id"]])],
                code="""import json,csv
from pathlib import Path
p=json.load(open('/work/files/axis'))
with open('outputs/values.csv','w',newline='') as f:
 w=csv.DictWriter(f,fieldnames=['object_key','score']);w.writeheader()
 for i,r in enumerate(p['observations'],1):w.writerow(dict(object_key=r['object_key'],score=i))
""",
            ),
        )
    )
    assert producer["status"] == "succeeded", producer["stderr"]
    run = ok(
        f.a.post(
            f.root + "/code-runs",
            json=op(
                title="Save canonical derived table",
                language="python",
                files=[
                    dict(
                        kind="artifact",
                        name="scores",
                        run_id=producer["id"],
                        artifact_name="values.csv",
                    ),
                    dict(kind="materials", name="axis", material_ids=[axis["id"]]),
                ],
                code="""import json,csv
from pathlib import Path
p=json.load(open('/work/files/axis'));vid=p['variables'][0]['variable_id']
rows=list(csv.DictReader(open('/work/files/scores')))
d=dict(inputs=[dict(file='/work/files/scores',fields=[dict(field='score',declared_type='continuous')],
                   object_key='object_key',object_kind='external'),
               dict(file='/work/files/axis',variable_ids=[vid])],
       anchor=dict(file='/work/files/axis',variable_id=vid),coverage='full',
       name='Canonical external score',description='New score on the exact frozen object axis',
       declared_type='continuous',
       values=[dict(object_key=r['object_key'],value=float(r['score'])) for r in rows])
Path('outputs/score.measurement.json').write_text(json.dumps(d))
""",
            ),
        )
    )
    assert run["status"] == "succeeded", run["stderr"]
    endpoint = f.root + "/code-runs/" + run["id"] + "/measurements"
    preview = ok(f.a.get(endpoint))[0]
    assert preview["error"] is None, preview
    saved = ok(f.a.post(endpoint, json={"name": "score.measurement.json"}))
    material = next(m for m in saved["materials"] if m["name"] == "Canonical external score")
    assert material["id"] in saved["bag"]
    product = ok(f.a.get(f.root + "/transforms/" + material["measurement"]["id"]))
    assert product["definition"]["object_kind"] == "society"
    assert product["command"]["method"]["anchor"]["file"] == "axis"
    uploaded = next(s for s in product["command"]["method"]["inputs"] if s["file"] == "scores")
    assert uploaded["object_kind"] == "society"
    assert all(key == value for key, value in uploaded["object_mapping"].items())
    assert uploaded["file_provenance"]["run_id"] == producer["id"]
    observed = ok(f.a.post(f.root + "/exploration/read", json={"variables": [material["id"]]}))
    assert {r["object_key"]: r["value"] for r in observed["observations"]} == {
        r["object_key"]: r["value"] for r in product["observations"]
    }


def test_external_objects_and_saved_artifact_fields_register_without_domain_ids(journey):
    f = journey
    original = upload(f, b"id,score\nmy-object,1.50\n")
    run, endpoint = emit(f, original, object_kind="external")
    assert "须明确语言或社会对象" in ok(f.a.get(endpoint))[0]["error"]
    assert f.a.post(endpoint, json={"name": "score.measurement.json"}).status_code == 400
    assert ok(f.a.get(f.root))["products"] == []
    producer = ok(
        f.a.post(
            f.root + "/code-runs",
            json=op(
                title="Synthetic saved CSV",
                language="python",
                code=(
                    "from pathlib import Path\n"
                    "Path('outputs/raw.csv').write_text('id,score\\nmy-object,2.50\\n')"
                ),
                files=[],
            ),
        )
    )
    assert producer["status"] == "succeeded"
    target = f.assets.connections.objects(source="dplace")[0]["object_id"]
    _, artifact_endpoint = emit(
        f,
        None,
        object_kind="society",
        mapping={"my-object": target},
        files=[
            dict(kind="artifact", name="raw.csv", run_id=producer["id"], artifact_name="raw.csv")
        ],
    )
    assert ok(f.a.get(artifact_endpoint))[0]["error"] is None
    result = ok(f.a.post(artifact_endpoint, json={"name": "score.measurement.json"}))
    assert len(result["products"]) == 1
