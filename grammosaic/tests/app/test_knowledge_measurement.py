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
                fields={
                    "object_key": "对象",
                    "record_key": "记录键",
                    "record_kind": "记录种类",
                    "raw_code": "原码",
                    "raw_value": "原取值",
                    "observation_id": "编号",
                    "ordinal": "原行",
                    "physical_state": "记录状态",
                    "value": "研究取值",
                    "status": "采用状态",
                },
            ),
        ),
    )
    reading = ok(f.a.get(f.base + "/editions/" + edition["id"]))
    assert reading["sources"][0]["target"]["kind"] == "measurement"
    rows = ok(f.a.post(f.base + "/rows", json={"id": edition["id"]}))["records"]
    assert len(rows) >= 3
    usable = sum(r["values"]["status"] == "usable" for r in rows)
    assert usable > 1
    cells = [r["values"] for r in rows]
    assert len({c["record_key"] for c in cells}) == len(cells)
    assert any(c["record_kind"] == "original" for c in cells)
    assert "raw_code" in reading["table"]["source_fields"]
    assert "value" not in reading["table"]["source_fields"]

    def revision(base, field):
        adjustment = dict(key=[cells[0]["object_key"]], values={field: "?"}, reason="例证存疑")
        table = dict(
            origin=dict(kind="edition", id=base["id"], adjustments=[adjustment]),
            fields=reading["table"]["fields"],
            unit="语言",
            key=["object_key"],
        )
        return f.a.post(f.base, json=op(entries=[
            dict(kind="coding", title="修订", statement="待核原例", table=table)
        ]))

    (revised,) = ok(revision(edition, "value"))
    new_rows = ok(f.a.post(f.base + "/rows", json={"id": revised["id"]}))["records"]
    assert new_rows[0]["values"] == dict(cells[0], value="?")
    denied = revision(revised, "raw_code")
    assert denied.status_code in (400, 422) and "原码" in denied.text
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
