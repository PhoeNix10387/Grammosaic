"""A coverage check, shelf exploration and code can each reopen frozen membership."""

import json
from collections import Counter
from uuid import uuid4

from grammosaic.research.code_inputs import CommonSampleInput, resolve_files
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study

COLUMNS = ["grambank:GB079", "dplace:SCCS787"]


def test_saved_members_supply_table_code_and_exact_scope(foundation_app, tmp_path):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, COLUMNS)
    result = client.post(
        root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": COLUMNS}
    )
    result.raise_for_status()
    summary = result.json()["summary"]
    assert summary["columns"][1]["usable_objects"] == 87
    joint = summary["matched_sample"]
    assert joint["common_units"] == 74
    ref = joint["sample_ref"]

    def read(**args):
        response = client.post(root + "/samples/read", json={"sample_ref": ref, **args})
        response.raise_for_status()
        return response.json()

    table = read(view="table", column_ids=COLUMNS)
    rows = read(view="members", limit=1000)["members"]
    counts = Counter(tuple(str(r["values"][c]) for c in COLUMNS) for r in rows)
    assert counts == {
        (f"GB079-{prefix}", f"SCCS787-{contact}"): n
        for prefix, frequencies in [(1, [29, 17, 11]), (0, [5, 10, 2])]
        for contact, n in enumerate(frequencies, 1)
    }
    assert {(c["row"], c["column"]): c["members"] for c in table["table"]["cells"]} == dict(counts)
    exact = read(view="members", exact_only=True, limit=1000)
    assert exact["sample_ref"] != ref and exact["count"] == 62
    assert exact["members"] == [r for r in rows if r["qualification"] == "exact_glottocode"]
    assert (
        read(view="members", sample_ref=exact["sample_ref"], limit=1000)["members"]
        == exact["members"]
    )
    assert read(view="table", column_ids=COLUMNS) == table

    # Two display pages address the same adopted population and complete rows.
    ids = [materials[c]["id"] for c in COLUMNS]

    def explore(offset):
        r = client.post(
            root + "/exploration/read", json={"variables": ids, "offset": offset, "limit": 1}
        )
        r.raise_for_status()
        return r.json()["descriptive"]["sample_ref"]

    adopted = explore(0)
    assert explore(1) == adopted
    adopted_members = read(view="members", sample_ref=adopted, limit=1000)["members"]
    assert [
        (r["language_key"], r["society_key"], list(r["values"][m] for m in ids))
        for r in adopted_members
    ] == [
        (r["language_key"], r["society_key"], list(r["values"][c] for c in COLUMNS)) for r in rows
    ]
    file = CommonSampleInput(kind="common_sample", name="sample.json", sample_ref=ref)
    (mount,) = resolve_files(service, owner, study, [file], tmp_path / "files")
    assert mount.rows == 74 and mount.provenance["sample_ref"] == ref
    assert json.loads((tmp_path / "files/sample.json").read_text())["members"] == rows
    weighted = read(view="members", weighting="equal_language", limit=1000)
    assert weighted["sample_ref"] == ref and weighted["count"] == 74
    assert abs(sum(r["weight"] for r in weighted["members"]) - weighted["language_count"]) < 1e-9
    attached = client.post(
        root + "/references/read", json={"kind": "common_sample", "sample_ref": ref}
    )
    attached.raise_for_status()
    assert (
        attached.json()["value"]["sample_ref"] == ref
        and attached.json()["value"]["members"] is None
    )

    response = client.post(
        root + "/materials/categories",
        json={
            "operation_id": str(uuid4()),
            "material_id": ids[0],
            "included_codes": ["GB079-0"],
        },
    )
    response.raise_for_status()
    changed = explore(0)
    assert changed != adopted and read(sample_ref=changed)["count"] == 17
    assert read(sample_ref=adopted, view="members", limit=1000)["members"] == adopted_members

    # A new computation mounts the old membership even after the shelf changes.
    run = client.post(
        root + "/code-runs",
        json={
            "operation_id": str(uuid4()),
            "title": "Count frozen pairs",
            "language": "python",
            "files": [file.model_dump()],
            "code": "import json\nfrom collections import Counter\n"
            "sample = json.load(open('files/sample.json'))\n"
            "print(json.dumps(Counter('|'.join(r['values'][k] for k in "
            "['grambank:GB079','dplace:SCCS787']) for r in sample['members'])))",
        },
    )
    run.raise_for_status()
    result = run.json()
    assert result["status"] == "succeeded", result.get("error")
    assert json.loads(result["stdout"]) == {"|".join(key): n for key, n in counts.items()}
    assert result["resolved_files"][0]["provenance"]["sample_ref"] == ref
    other = client.post("/api/researches", json={"operation_id": str(uuid4())}).json()["id"]
    assert (
        client.post(f"/api/researches/{other}/samples/read", json={"sample_ref": ref}).status_code
        == 404
    )


def test_weights_on_real_repeated_languages_do_not_change_membership(foundation_app):
    client, service = foundation_app
    columns = ["grambank:GB035", "dplace:B013"]
    _, root, _, _ = setup_study(client, service, columns)
    response = client.post(
        root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": columns}
    )
    response.raise_for_status()
    ref = response.json()["summary"]["matched_sample"]["sample_ref"]

    def members(weighting):
        response = client.post(
            root + "/samples/read",
            json={"sample_ref": ref, "view": "members", "weighting": weighting, "limit": 1000},
        )
        response.raise_for_status()
        return response.json()

    unweighted, weighted = members("members"), members("equal_language")
    assert unweighted["count"] == weighted["count"] == 143
    assert unweighted["language_count"] == weighted["language_count"] == 110

    def keys(value):
        return [(r["language_key"], r["society_key"]) for r in value["members"]]

    assert keys(unweighted) == keys(weighted)
    assert sum(r["weight"] for r in unweighted["members"]) == 143
    totals = Counter()
    for row in weighted["members"]:
        totals[row["language_key"]] += row["weight"]
    assert all(abs(w - 1) < 1e-12 for w in totals.values())

    stages = unweighted["formation"]["stages"]
    joint = next(s for s in stages if s["stage"] == "joint_usable")
    assert (joint["count"], joint["language_count"], joint["total_weight"]) == (143, 110, 110)
    def formation(**args):
        page = client.post(root + "/samples/read", json={
            "sample_ref": ref, "view": "formation", "stage": "joint_usable", **args,
        })
        page.raise_for_status()
        return page.json()["formation_rows"]

    # Cross an internal storage page boundary and compare weights by endpoint.
    first = formation(limit=127)
    last = formation(offset=127, limit=20)
    assert first[-1:] + last == formation(offset=126, limit=20)
    assert {(r["language_key"], r["society_key"]): r["weight"] for r in first + last} == {
        (r["language_key"], r["society_key"]): r["weight"] for r in weighted["members"]
    }
    records = formation(stage="source_records", column_id=columns[0], limit=1)
    assert records[0]["observation_id"] and records[0]["location"]["table"]
    other = client.post(root + "/data-connections/read", json={
        "kind": "coverage", "measurement_ids": columns[::-1],
    })
    other.raise_for_status()
    assert other.json()["summary"]["matched_sample"]["sample_ref"] == ref
