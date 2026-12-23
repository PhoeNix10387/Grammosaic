"""The same projected coding can flow in either direction through a shelf material."""

# ruff: noqa: F401,F811
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.knowledge import ok, save
from tests.fixtures.research_journey import journey
from tests.fixtures.workspace import op


def test_current_adopted_reading_survives_coding_and_code_measurement(journey):
    f = journey
    f.base = f.root + "/knowledge"
    identities = [
        {"id": key, "sha256": f.variables.cards[key]["sha256"]} for key in ("grambank:Y1",)
    ]
    state = ok(f.a.post(f.root + "/bag", json={"variables": identities}))
    (material,) = state["materials"]
    (edition,) = save(
        f,
        dict(
            kind="coding",
            title="语言的二值观察",
            statement="以实际采用的材料为准",
            table=dict(
                origin=dict(kind="material", material_id=material["id"]),
                unit="语言",
                key=["object_key"],
                fields={"object_key": "对象", "value": "原值", "status": "状态"},
            ),
        ),
    )
    reading = ok(f.a.get(f.base + "/editions/" + edition["id"]))
    assert reading["sources"][0]["target"]["kind"] == "measurement"
    rows = ok(f.a.post(f.base + "/rows", json={"id": edition["id"]}))["records"]
    assert len(rows) >= 3
    usable = sum(r["values"]["status"] == "usable" for r in rows)
    assert usable > 1
    run = ok(
        f.a.post(
            f.root + "/code-runs",
            json=op(
                title="读取编码结果",
                language="python",
                files=[{**reading["table"]["complete_file"], "name": "coded.csv"}],
                code=SCRIPT,
            ),
        )
    )
    assert run["status"] == "succeeded", (run["error"], run["stderr"])
    endpoint = f.root + "/code-runs/" + run["id"] + "/measurements"
    (preview,) = ok(f.a.get(endpoint))
    assert preview["error"] is None, preview
    assert preview["usable_count"] == usable
    new = ok(f.a.post(endpoint, json={"name": "copy.measurement.json"}))
    assert any(m["name"] == "按编码复用" for m in new["materials"])


SCRIPT = """import csv, json
from pathlib import Path

records = list(csv.DictReader(open("files/coded.csv")))
declaration = dict(
    inputs=[
        dict(
            file="coded.csv",
            fields=[dict(field="value")],
            object_key="object_key",
            object_kind="language",
        )
    ],
    object_source=dict(file="coded.csv", field="value"),
    name="按编码复用",
    description="Reading an exact version",
    declared_type="continuous",
    unit="index",
    values=[
        dict(
            object_key=r["object_key"],
            value=float(r["value"].endswith("1")) if r["status"] == "usable" else None,
            reason=None if r["status"] == "usable" else r["status"],
        )
        for r in records
    ],
)
Path("outputs/copy.measurement.json").write_text(json.dumps(declaration))
"""
