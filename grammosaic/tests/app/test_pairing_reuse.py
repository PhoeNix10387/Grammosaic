"""Reapply the correspondence table before evaluating a different set of values."""

from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study


def test_reuse_fixed_and_alternative_correspondences_without_response_chasing(foundation_app):
    client, service = foundation_app
    ids = ["grambank:GB059", "wals:81A", "dplace:EA066", "grambank:GB043"]
    _, root, _, materials = setup_study(client, service, ids)
    a, b, c, d = [materials[m]["id"] for m in ids]

    def post(path, **query):
        response = client.post(root + "/samples/" + path, json=query)
        assert response.is_success, response.text[:560]
        return response.json()

    def freeze(values, **options):
        uses = [{"label": "三列", "material_ids": values}]
        return post("form", mode="freeze", uses=uses, **options)["joint"]

    def awuna(sample):
        page = post("pairing/read", view="quality", search="Awuna", sample_ref=sample["sample_ref"])
        assert page["total"] == 1
        return page["matching"], page["rows"][0]

    left = freeze([a, b, c], matching_language_source="grambank")
    right = freeze([a, b, c], matching_language_source="wals")
    p, upper = awuna(left)
    q, local = awuna(right)
    directory = client.get(root+"/materials/tables")
    assert directory.is_success, directory.text[:260]
    tables = {s["sample_ref"]:s for s in directory.json()["samples"]}
    saved = tables[left["sample_ref"]]
    assert saved["count"] == 311 and saved["matching"]["table_ref"] == p["table_ref"]
    assert {c["material"]["id"] for c in saved["columns"]} == {a,b,c}
    assert "categories" not in directory.text and "candidate_pairs" not in directory.text
    assert left["members"] == 311 and right["members"] == 310
    assert p["table_ref"] != q["table_ref"]
    assert upper["language_key"] == "grambank:ewee1241" and upper["common_usable"]
    assert local["language_key"] == "wals:ewa" and not local["common_usable"]
    for original, row, wals, status in (
        (left, upper, "wals:ewe", "usable"),
        (right, local, "wals:ewa", "no_observation"),
    ):
        evidence = post(
            "pairing/read", view="evidence", sample_ref=original["sample_ref"],
            society_key=row["society_key"], offset=100,
        )
        assert evidence["chosen_language"]["object_id"] == row["language_key"]
        assert evidence["society_record"]["_source_row"] > 0
        operand = evidence["measurement_evidence"]["materials"][b]
        assert operand["object_keys"] == [wals]
        assert operand["status"] == status
    for original, expected in ((left, 350), (right, 349)):
        origin = {"sample_ref": original["sample_ref"]}
        result = freeze([d, c, b], pairing_from=origin)
        assert result["members"] == expected
        binding, link = awuna(result)
        assert binding["selection"] == "frozen"
        assert binding["table_ref"] == awuna(original)[0]["table_ref"]
        assert binding["outside_table"] == 0 and binding["retained_decisions"] > expected
        assert link["language_key"] == awuna(original)[1]["language_key"]
        # Replacing the measure never fills the gap on WALS 81A from WALS Ewe.
        assert link["common_usable"] == awuna(original)[1]["common_usable"]
    ref = left["sample_ref"]
    saved = post(
        "pairing/compare",
        sample_ref=ref,
        changes=[
            {
                "society_key": upper["society_key"],
                "language_key": None,
                "basis": "不以整门语言代表这里的社群",
            }
        ],
    )
    source = {"sample_ref": ref, "scenario_ref": saved["scenario_ref"]}
    alt = freeze([b, c, d], pairing_from=source)
    r, omitted = awuna(alt)
    # A decision on the parent never silently changes its denominator. A newly frozen
    # sample that uses that decision can identify the precise table it *did* apply.
    for target, binding in [(left, p), (alt, r)]:
        diagnostic = post("diagnose", sample_ref=target["sample_ref"])
        assert diagnostic["matching"] == binding
    assert alt["members"] == 349
    assert omitted["language_key"] is None
    evidence = post(
        "pairing/read", view="evidence", sample_ref=alt["sample_ref"],
        society_key=omitted["society_key"],
    )
    assert evidence["chosen_language"] is None
    assert evidence["selected_language"]["object_id"] == upper["language_key"]
    assert omitted["fixed_match"]["basis"] == "不以整门语言代表这里的社群"
    assert r["table_ref"] != p["table_ref"]
    assert awuna(left) == (p, upper)
    for invalid in (
        {"pairing_from": {**source, "sample_ref": right["sample_ref"]}},
        {"pairing_from": source, "matching_language_source": "wals"},
        {"pairing_from": {"sample_ref": "unknown"}},
    ):
        result = client.post(
            root + "/samples/form",
            json={"uses": [{"label": "比较", "material_ids": [a, c, b]}], **invalid},
        )
        assert result.status_code in (400, 404, 409)


def test_expanding_the_society_scope_cannot_restore_a_default_for_an_unreviewed_society():
    from types import SimpleNamespace

    from grammosaic.data.exploration.pairing import decision_table
    from grammosaic.data.exploration.types import ResolvedPairing

    reuse = ResolvedPairing(
        origin={"sample_ref": "sample:original"},
        language_source="wals",
        society_collection_id="dplace-dataset-ea",
        profile_id="p",
        read_assets_id="a",
        decisions={
            "S": {"language_key": "a", "state": "matched"},
            "T": {"language_key": None, "state": "withheld_assignment"},
        },
    )
    def use(keys):
        return decision_table(
            SimpleNamespace(id="a"), "wals", "dplace-dataset-ea", dict.fromkeys(keys),
            None, reuse,
        )

    one, rows, assigned = use("STU")
    other, *_ = use("UTS")
    assert one.table_ref == other.table_ref
    assert one.outside_table == 1 and one.retained_decisions == 2
    assert rows["U"]["state"] == "outside_reused_pairing"
    assert rows["T"]["state"] == "withheld_assignment"
    assert rows["U"]["language_key"] is None and assigned == {"a"}
    assert rows["S"]["language_key"] == "a"
