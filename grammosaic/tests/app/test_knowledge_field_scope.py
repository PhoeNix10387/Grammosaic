"""Trace a projected measurement cell, a raw code and their row independently."""

# ruff: noqa: F401,F811
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.research.knowledge.scope import feature_addresses, sample_address
from tests.fixtures.assistant.tools import call
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.knowledge import entry, ok, read, receipt, save
from tests.fixtures.research_journey import journey


def _readings(f):
    # This miniature CLDF release has a genuine Grambank-shaped observation
    # y2 with value_raw="0" and code_id="Y1-0". Only y2 also meets WALS Y3.
    host = ResearchTools(f.service, f.config, allow_web=False)
    try:
        ctx = host.begin(f.owner, f.id)
        col = "grambank:Y1"
        coverage = call(
            host, ctx, "data.connections", kind="coverage", measurement_ids=["wals:Y3", col]
        )
        sample = coverage.data["value"]["summary"]["matched_sample"]["sample_ref"]
        formation = call(
            host, ctx, "exploration.sample", view="formation", sample_ref=sample,
            stage="source_records", column_id=col,
        )
        rows = formation.data["value"]["formation_rows"]
        i, row = next((j, r) for j, r in enumerate(rows) if r.get("observation_id") == "y2")
        feature = call(
            host, ctx, "data.connections", kind="object_features",
            object_ids=[row["object_key"]], measurement_ids=[col],
        )
        brief = call(host, ctx, "data.connections", kind="object_features",
                     object_ids=[row["object_key"]])
        projection = brief.data["value"]["items"][0]["observations"][0]
        assert projection["observation_id"] == "y2" and "raw_record" not in projection
        focus = call(
            host, ctx, "exploration.sample", view="observations", sample_ref=sample,
            object_key=row["object_key"], column_id=col,
        )
        results = (feature, brief, formation, focus)
        receipt(f, *(r.model_dump(mode="json") for r in results))
        return results, i
    finally:
        host.close()


def test_native_code_raw_value_and_row_are_different_evidence(journey):
    f = journey
    f.id = f.research["id"]
    f.base = f.root + "/knowledge"
    (feature, brief, formation, focus), i = _readings(f)
    base = "/data/value/items/0/observations/0"
    row = f"/data/value/formation_rows/{i}"
    selected = "/data/value/observation_evidence/observations/0"

    def target(result, path):
        return dict(kind="observation", id=result.result_ref, pointer=path)

    groups = {
        "code_id": [
            target(feature, base + "/raw_record/code_id"),
            target(feature, base + "/raw_code"),
            target(formation, row + "/raw_code"),
            target(brief, base + "/raw_code"),
        ],
        "value_raw": [
            target(feature, base + "/raw_record/value_raw"),
            target(feature, base + "/raw_value"),
            target(brief, base + "/raw_value"),
        ],
        "row": [
            target(feature, base + "/raw_record"), target(feature, base),
            target(formation, row), target(focus, selected),
        ],
    }
    code, value, whole = save(f, *(entry(ts[0], title=field) for field, ts in groups.items()))
    for targets, expected in zip(groups.values(), (code, value, whole), strict=True):
        for t in targets:
            found = ok(f.a.post(f.base + "/find", json=dict(source=t)))
            assert [n["id"] for n in found["items"]] == [expected["id"]]
    for t in (groups["row"][2], groups["code_id"][2]):
        related = ok(f.a.post(f.base + "/find", json=dict(source=t, related=True)))
        assert {n["id"] for n in related["items"]} == {code["id"], value["id"], whole["id"]}
    (sample_code,) = save(f, entry(groups["code_id"][2]))
    for note, field, expected in ((sample_code, "code_id", "Y1-0"), (value, "value_raw", "0")):
        origin = read(f, note)["sources"][0]
        assert origin["excerpt"] == expected
        reread = ok(f.a.get(f.base + "/editions/" + note["id"] + "/public/0"))
        assert reread["value"] == {field: expected}

    # The analysis value is "Y1-0", identical to the raw code in this case.
    # That does not make analysis, status and source record interchangeable.
    assert formation.data["value"]["formation_rows"][i]["value"] == "Y1-0"
    local = [target(feature, base + "/" + k) for k in ("value", "semantic", "physical_state")]
    local += [target(formation, row + "/value"), target(focus, selected + "/value")]
    notes = save(f, *(entry(t) for t in local))
    origins = [read(f, note)["sources"][0] for note in notes]
    assert all("local" in origin["address"] for origin in origins)
    assert len({o["key"] for o in origins}) == len(local)

    # A code reported by a projection must still agree with the native cell.
    projected = formation.data["value"]
    projected["formation_rows"][i]["raw_code"] = "Y1-1"
    assert sample_address(projected, row + "/raw_code", service=f.service) is None
    projected["formation_rows"][i]["raw_code"] = "Y1-0"
    projected["formation_rows"][i]["location"]["source"]["version"] = "other-release"
    assert sample_address(projected, row + "/raw_code", service=f.service) is None


def test_feature_aliases_require_a_matching_native_cell():
    loc = dict(
        source=dict(source="grambank", version="v1"),
        table="observations", ordinal=1, path=["value_raw"],
    )
    obs = dict(
        source_location=loc, raw_record=dict(code_id="a", value_raw=0),
        raw_code="b", raw_value=False,
    )
    value = dict(items=[dict(observations=[obs])])
    prefix = "/data/value/items/0/observations/0"
    for key in ("raw_value", "raw_code"):
        (related,) = feature_addresses(value, prefix + "/" + key, service=None)
        assert related["pointer"] == prefix and "field" not in related
    for key in ("raw_record/missing", "raw_record/code_id/nested"):
        path = prefix + "/" + key
        assert list(feature_addresses(value, path, service=None)) == [None]

    # No database handle is needed when listing a page of projected rows.
    obs.pop("raw_record")
    value = dict(items=[dict(observations=[obs] * 25)])
    rows = list(feature_addresses(value, "/data/value/items", service=None))
    assert len(rows) == 25 and all(r and "field" not in r for r in rows)
