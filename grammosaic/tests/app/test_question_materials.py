"""Public snapshot. A question binds meanings, independently of presentation and later edits."""

from sqlalchemy import func, select

from grammosaic.app.storage import CommonSampleRow
from grammosaic.research import sample_design
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import ok, save
from tests.fixtures.workspace import op


def _uses(*columns):
    return [{"label": "eligible", "material_ids": list(columns)}]


def _question(name, *uses):
    return {"kind": "question", "text": name, "material_uses": list(uses)}


def test_two_questions_reuse_an_exact_adoption_and_can_diverge(foundation_app):
    client, service = foundation_app
    rid, root, owner, materials = setup_study(client, service, ["grambank:GB059"])
    original = materials["grambank:GB059"]
    column = original["id"]
    url = root + "/samples/form"

    def form(**kwargs):
        return ok(client.post(url, json={"mode": "freeze", "uses": _uses(column), **kwargs}))

    start = form()
    assert start["joint"]["members"] == 2031
    basis = {"adoption": original["adoption"], "purpose": "覆盖交集"}
    one = save(client, root, _question("能观察到哪些语言？", basis))
    two = save(
        client, root, _question("其中哪些记录有这种现象？", {**basis, "purpose": "现象有无"})
    )
    ok(client.delete(root + "/bag/" + column))
    assert form(question_id=one["id"])["joint"]["sample_ref"] == start["joint"]["sample_ref"]
    edited = ok(
        client.post(
            root + "/materials/categories", json=op(material_id=column, included_codes=["GB059-1"])
        )
    )["materials"][0]
    summaries = ok(
        client.post(root + "/materials/readings", json=[original["adoption"], edited["adoption"]])
    )
    assert [s["material"]["adoption"] for s in summaries] == [
        original["adoption"],
        edited["adoption"],
    ]
    assert summaries[0]["material"].get("included_codes") is None
    assert summaries[1]["material"]["included_codes"] == ["GB059-1"]
    assert not summaries[0]["included_labels"]
    assert len(summaries[1]["included_labels"]) == 1 and summaries[1]["included_labels"][0]
    assert all(s["source_declaration"] for s in summaries)
    from grammosaic.app.research.discussion_contracts import MaterialReference
    from grammosaic.app.research.discussions import freeze_reference, register_discussion_references

    attachment = freeze_reference(
        service,
        owner,
        rid,
        MaterialReference(material_id=column, adoption_digest=original["adoption"]["digest"]),
    )
    assert attachment["value"]["adoption"] == original["adoption"]
    assert attachment["value"].get("included_codes") is None
    with service.database.session() as session:
        register_discussion_references(service.owned(session, owner, rid), [attachment])
    assert all("measurement_ref" not in s and "interpretations" not in s for s in summaries)
    assert (
        client.post(
            root + "/materials/readings", json=[{**original["adoption"], "id": "not-registered"}]
        ).status_code
        == 400
    )
    retained = form(question_id=two["id"])
    assert retained["question_adoptions"] == {column: original["adoption"]}
    assert retained["joint"]["members"] == 2031
    assert form()["joint"]["members"] == 961
    selection = {"adoption": edited["adoption"], "purpose": "只看肯定类"}
    two = save(
        client,
        root,
        _question(two["content"]["text"], selection, {**basis, "role": "alternative"}),
        two,
    )
    assert form(question_id=two["id"])["joint"]["members"] == 961
    assert form(question_id=one["id"])["joint"]["members"] == 2031
    saved = ok(client.get(root + "/history/work"))["inquiry"]["items"]
    assert saved == [one, two]
    old = ok(
        client.get(
            root + f"/materials/{column}/interpretation",
            params={"adoption_digest": original["adoption"]["digest"]},
        )
    )
    assert old["material"]["adoption"] == original["adoption"]
    assert old["material"]["included_codes"] is None
    assert (
        client.get(
            root + f"/materials/{column}/interpretation", params={"adoption_digest": "0" * 64}
        ).status_code
        == 400
    )

    rename = save(client, root, {"kind": "question", "text": "可观测范围"}, one)
    assert rename["content"]["material_uses"] == one["content"]["material_uses"]
    clear = save(client, root, _question("可观测范围"), rename)
    assert not clear["content"].get("material_uses")
    assert form(question_id=one["id"])["joint"]["members"] == 961
    assert (
        ok(client.post(url, json={"mode": "read", "design_ref": retained["design_ref"]}))
        == retained
    )

    invalid = _question("conflict", basis, selection)
    assert client.post(root + "/inquiry", json=op(content=invalid)).status_code == 422
    invalid = _question("unknown", {**basis, "adoption": {"id": column, "digest": "0" * 64}})
    assert client.post(root + "/inquiry", json=op(content=invalid)).status_code == 400
    _, other, _, _ = setup_study(client, service, ["grambank:GB059"])
    assert (
        client.post(other + "/inquiry", json=op(content=_question("foreign", basis))).status_code
        == 400
    )


def test_excluded_measurement_cannot_enter_new_sample_by_id_or_implicit_coverage(foundation_app):
    client, service = foundation_app
    g, s = "grambank:GB059", "dplace:EA066"
    study, root, _, materials = setup_study(client, service, [g, s])
    a, b = [materials[v]["id"] for v in (g, s)]
    url = root + "/samples/form"
    use = _uses(a, b)
    ordinary = ok(client.post(url, json={"mode": "freeze", "uses": use}))
    ref = ordinary["joint"]["sample_ref"]
    assert ordinary["joint"]["members"] == 611
    ok(client.post(root + "/exclusions", json=op(kind="measurement", id=g, reason="范围不符")))
    for mode in ("preview", "freeze"):
        assert client.post(url, json={"uses": _uses(a), "mode": mode}).status_code == 409
    assert client.post(root + "/exploration/read", json={"variables": [a]}).status_code == 409
    assert (
        client.post(
            root + "/exploration/read",
            json={
                "variables": [a],
                "input_materials": [materials[g]],
            },
        ).status_code
        == 409
    )
    coverage = ok(
        client.post(
            root + "/data-connections/read",
            json={
                "kind": "coverage",
                "measurement_ids": [g, s],
            },
        )
    )["summary"]["matched_sample"]
    assert "sample_ref" not in coverage and coverage["not_frozen"] == "excluded_measurement"
    with service.database.session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(CommonSampleRow)
                .where(CommonSampleRow.research_id == study)
            )
            == 1
        )

    def read(sample_ref):
        return ok(client.post(root + "/samples/read", json={"sample_ref": sample_ref}))

    assert read(ref)["count"] == 611
    assert (
        ok(client.post(url, json={"mode": "read", "design_ref": ordinary["design_ref"]}))
        == ordinary
    )
    trial = {"material_ids": [a], "reason": "仅核查这项排除造成的差异"}
    for wrong in ([b], [a, b], [a, a]):
        assert (
            client.post(
                url,
                json={
                    "uses": use,
                    "counterfactual": {
                        **trial,
                        "material_ids": wrong,
                    },
                },
            ).status_code
            == 400
        )
    separate = ok(client.post(url, json={"uses": use, "mode": "freeze", "counterfactual": trial}))
    alternative = read(separate["joint"]["sample_ref"])
    assert alternative["sample_ref"] != ref and alternative["count"] == 611
    assert alternative["counterfactual"] == separate["counterfactual"]
    assert alternative["counterfactual"]["excluded"][a][0]["reason"] == "范围不符"
    assert client.post(url, json={"uses": use, "mode": "freeze"}).status_code == 409
    ok(client.request("DELETE", root + "/exclusions/measurement/" + g, json=op()))
    assert ok(client.post(url, json={"uses": use, "mode": "freeze"})) == ordinary


def test_exclusion_during_formation_rechecks_only_the_involved_material(
    foundation_app, monkeypatch
):
    client, service = foundation_app
    study, root, _, materials = setup_study(client, service, ["grambank:GB059"])
    original = materials["grambank:GB059"]
    identity = original["id"]
    other = ok(
        client.post(
            root + "/materials/scope",
            json=op(material_ids=[identity], scope=original["scope"], save_as_new=True),
        )
    )["materials"][0]["id"]
    prepare = sample_design.prepared_sample

    def changed(*args, **kwargs):
        value = prepare(*args, **kwargs)
        ok(client.post(root + "/exclusions", json=op(kind="material", id=identity)))
        monkeypatch.setattr(sample_design, "prepared_sample", prepare)
        return value

    monkeypatch.setattr(sample_design, "prepared_sample", changed)
    url = root + "/samples/form"
    assert client.post(url, json={"uses": _uses(identity), "mode": "freeze"}).status_code == 409
    with service.database.session() as session:
        assert not session.scalar(
            select(CommonSampleRow.ref).where(CommonSampleRow.research_id == study)
        )
    assert ok(client.post(url, json={"uses": _uses(other)}))["joint"]["members"] == 2031
