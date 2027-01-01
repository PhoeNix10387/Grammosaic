"""A record, a book, the community and a comparable observation are not interchangeable."""

# ruff: noqa: F401,F811
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.knowledge import entry, new_study, ok, read, receipt, run, save, study, upload
from tests.fixtures.research_journey import journey
from tests.fixtures.workspace import op


def test_example_and_observation_have_distinct_native_positions_and_revisable_scope(study):
    f = study
    ref = "r:derbyshire"
    detail = {
        "kind": "observation",
        "source_location": {
            "source": {"source": "wals", "version": "pinned"},
            "table": "observations", "ordinal": 60,
        },
        "observation": {"observation_id": "81A-hix", "_source_row": 60, "value_raw": "5"},
        "examples": [{"example_id": "igt-1033", "_source_row": 17, "gloss": "jaguar"}],
        "source_works": ["Derbyshire-1979"],
    }
    receipt(f, dict(
        tool="data.connections", input={}, status="ok", result_ref=ref,
        research_id=f.id, data={"value": detail},
    ))

    def target(pointer):
        return dict(kind="observation", id=ref, pointer="/data/value/" + pointer)

    obs, example = target("observation"), target("examples/0")
    anchors = [dict(target=obs), dict(target=example)]
    link = dict(left=0, right=1, relation="unresolved", basis="取值引第 40 页，例句引第 87 页")
    (note, cell) = save(
        f, entry(obs, sources=anchors, relations=[link]), entry(target("observation/value_raw"))
    )
    row = read(f, note)
    a, b = row["sources"]
    assert row["relations"] == [link]
    assert a["address"]["table"] == "observations" and a["address"]["ordinal"] == 60
    assert b["address"]["table"] == "examples" and b["address"]["ordinal"] == 17
    assert b["address"]["record"] == "igt-1033" and not b["address"].get("works")
    comparison = ok(f.a.post(f.base + "/compare", json={"left": note["id"], "right": cell["id"]}))
    assert comparison["left"]["relations"] == [link]
    assert comparison["sources"]["independence"] == "not_inferred"
    assert "native_row" in {item["by"] for item in comparison["sources"]["overlap"]}
    assert "location" not in {item["by"] for item in comparison["sources"]["overlap"]}
    (only,) = ok(
        f.a.post(f.base + "/retain", json=op(entries=[dict(id=note["id"], include="locations")]))
    )
    assert not read(f, only).get("relations")
    carried = ok(f.a.post(f.base + "/edit", json=op(
        id=note["id"], title="章节与取值", statement="仍未核定例句来源", keep_relations=True
    )))
    changed = ok(f.a.post(f.base + "/edit", json=op(
        id=carried["id"], title="仅看例句", statement="这句话具有 OVS 语序"
    )))
    assert not read(f, changed).get("relations")
    assert read(f, carried)["relations"] == read(f, note)["relations"] == [link]
    assert read(f, changed)["sources"] == row["sources"]
    for wrong in (0, 2, -1):
        draft = entry(obs, sources=anchors, relations=[dict(link, right=wrong)])
        assert f.a.post(f.base, json=op(entries=[draft])).status_code == 422


def test_source_row_matches_projection_and_scope_receipt(journey):
    f = journey
    f.base = f.root + "/knowledge"
    f.id = f.research["id"]

    def address(ids, pos):
        mount = dict(
            name="source.json",
            kind="source_table",
            source="grambank",
            table="observations",
            record_ids=ids,
            columns=["value_raw"],
        )
        r = run(f, "print('read')", [mount])
        assert r.status == "succeeded", (r.error, r.stderr)
        return dict(
            kind="input",
            id=r.id,
            artifact_name="source.json",
            pointer=f"/rows/{pos}/values/value_raw",
        )

    target = address(["y1", "y2"], 1)
    other = address(["y2"], 0)
    (chosen,) = save(f, entry(target))
    key = read(f, chosen)["sources"][0]
    assert key["address"]["ordinal"] == 2 and key["address"]["record"] == "y2"
    assert key["excerpt"] == "0"
    result = ok(f.a.post(f.base + "/find", json={"source": other}))
    assert result["total"] == 1
    address = key["address"]
    ref = "r:information"
    original = dict(
        source={k: address[k] for k in ("source", "version")},
        table=address["table"],
        ordinal=2,
        path=["value_raw"],
    )
    observation = dict(location=original, observation_id="y2", value="0", object_key="ignored")
    receipt(
        f,
        dict(
            tool="exploration.sample",
            input={},
            status="ok",
            result_ref=ref,
            research_id=f.id,
            data={
                "value": {
                    "sample_ref": "sample",
                    "observation_evidence": {"observations": [observation]},
                }
            },
        ),
    )
    # The projected value can equal the raw cell by coincidence. Only the
    # observation itself denotes the same native row across both readings.
    loc = dict(
        kind="observation", id=ref, pointer="/data/value/observation_evidence/observations/0"
    )
    value = dict(loc, pointer=loc["pointer"] + "/value")
    assert ok(f.a.post(f.base + "/find", json={"source": value}))["total"] == 0
    assert ok(f.a.post(f.base + "/find", json={"source": loc}))["total"] == 0
    (whole,) = save(f, entry(dict(target, pointer="/rows/1")))
    exact = ok(f.a.post(f.base + "/find", json={"source": loc}))
    assert [item["id"] for item in exact["items"]] == [whole["id"]]
    related = ok(f.a.post(f.base + "/find", json={"source": loc, "related": True}))
    assert {item["id"] for item in related["items"]} == {chosen["id"], whole["id"]}
    (only,) = ok(
        f.a.post(f.base + "/retain", json=op(entries=[dict(id=chosen["id"], include="locations")]))
    )
    new = new_study(f)
    assert "excerpt" not in read(new, only)["sources"][0]
    reopened = ok(new.a.get(new.base + "/editions/" + only["id"] + "/public/0"))
    assert reopened["value"] == {"value_raw": "0"}


def test_different_field_observations_and_chains_of_citation(study):
    f = study
    raw = upload(f, "variety,code\\nHolder,1\\nNeighbor,1\\n".replace("\\n", "\n"))

    def note(i, issue, article, role):
        ctx = dict(
            language="common",
            community=("Holder", "Neighbor")[i],
            time=str(1930 + i),
            observation=issue,
            works=[article],
        )
        target = dict(kind="upload", id=raw["id"], row_indices=[i])
        return entry(target, sources=[dict(target=target, role=role, context=ctx)])

    first, second, third = save(
        f,
        note(0, "survey no.1", "doi:10.1000/XYZ", "original"),
        note(1, "survey no.2", "https://doi.org/10.1000/xyz", "original"),
        note(0, "survey no.1", "other", "reported"),
    )

    def scopes(a, b):
        return ok(f.a.post(f.base + "/compare", json={"left": a["id"], "right": b["id"]}))[
            "sources"
        ]

    pair = scopes(first, second)
    assert [e["by"] for e in pair["overlap"]] == ["work"] and pair["independence"] == "not_inferred"
    assert pair["left"][0]["scope"]["community"] != pair["right"][0]["scope"]["community"]
    assert {x["by"] for x in scopes(first, third)["overlap"]} == {
        "location",
        "identified_observation",
    }
    (only,) = ok(
        f.a.post(f.base + "/retain", json=op(entries=[dict(id=first["id"], include="locations")]))
    )
    assert "context" not in read(f, only)["sources"][0]
    assert ok(f.a.post(f.base + "/find", json={"query": "Holder"}))["total"] == 2
