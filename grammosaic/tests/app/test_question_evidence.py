"""A manual observation can be kept as evidence without a model turn or an analysis."""

import pytest
from pydantic import ValidationError

from grammosaic.research.objects import RecordTarget
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import ok, save
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def manual_observation(foundation_app):
    client, service = foundation_app
    _, root, _, materials = setup_study(client, service, ["wals:81A"])
    material = materials["wals:81A"]
    data = ok(client.post(
        root + "/exploration/read", json={"variables": [material["id"]], "limit": 10}
    ))
    row = next(item for item in data["observations"] if item["status"] == "usable")
    source = {key: row[key] for key in ("object_key", "observation_id", "ordinal")}
    source["column_id"] = row.get("column_id") or row["variable_id"]
    target = dict(kind="observation", id=data["descriptive"]["sample_ref"], source_record=source)
    return client, root, row, target


def test_trace_manual_source_in_both_directions_and_detach(foundation_app, monkeypatch):
    client, root, row, target = manual_observation(foundation_app)
    trace = root + "/evidence/trace"
    use = dict(target=target, role="challenge", purpose="核对是否存在另一种语序")
    question = dict(kind="question", text="这里都是主宾动吗？")
    saved = save(client, root, dict(question, evidence_uses=[use]))
    assert saved["content"]["uses"] == []
    ref = saved["content"]["evidence_uses"][0]
    assert (row["name"] or row["object_id"]) in ref["title"]
    original = ok(client.post(trace, json=target))
    single, = original["original"]["value"]["observations"]
    assert (single["value"], single["raw_code"]) == (row["value"], row["raw_code"])
    assert single["observation_id"] == row["observation_id"]
    assert original["inputs"][0]["target"]["id"] == target["id"]
    back, = [u for u in original["uses"] if u["target"]["kind"] == "inquiry"]
    assert back["target"]["id"] == saved["id"]
    assert back["label"] == use["purpose"]
    previous = back["target"]

    with monkeypatch.context() as patch:
        def no_read(*args, **kwargs):
            pytest.fail("an unchanged original should not need re-reading")
        patch.setattr("grammosaic.research.evidence_trace.read_original", no_read)
        kept = save(client, root, {**question, "text": "哪些语言有其他语序？"}, saved)
        assert kept["content"]["evidence_uses"] == [ref]
        updated = save(client, root, dict(question, evidence_uses=[dict(ref, role="limit")]), kept)
        save(client, root, dict(question, evidence_uses=[]), updated)
    after = ok(client.post(trace, json=target))
    assert after["original"] == original["original"]
    assert not [u for u in after["uses"] if u["target"]["kind"] == "inquiry"]
    old = ok(client.post(trace, json=previous))
    assert any(i["target"] == ref["target"] for i in old["inputs"])


def test_source_record_requires_exact_research_column_and_observation(foundation_app):
    client, root, _, target = manual_observation(foundation_app)
    study = ok(client.post("/api/researches", json=op()))
    other = "/api/researches/" + study["id"]
    source = target["source_record"]
    altered = [
        {**target, "source_record": dict(source, **change)}
        for change in [dict(ordinal=999999), dict(column_id="wals:87A"), dict(object_key="another")]
    ]
    for dest, item in [(other, target), *((root, t) for t in altered)]:
        q = dict(kind="question", text="原件", evidence_uses=[dict(target=item, purpose="核查")])
        assert client.post(dest + "/inquiry", json=op(content=q)).status_code == 404
        assert client.post(dest + "/evidence/trace", json=item).status_code == 404
    original = RecordTarget.model_validate(target)
    assert not any(original.overlaps(RecordTarget.model_validate(item)) for item in altered)
    with pytest.raises(ValidationError):
        empty = dict(source, ordinal=None, observation_id=None)
        RecordTarget.model_validate(dict(target, source_record=empty))
    with pytest.raises(ValidationError):
        RecordTarget.model_validate(dict(target, pointer="/data/value"))
    ok(client.post(root + "/evidence/trace", json=target))


def test_reading_identity_ignores_display_order_but_preserves_the_actual_denominator():
    original = RecordTarget(
        kind="code", id="run", artifact_name="positions.view.json",
        selection_ids=["second", "first"],
        member_focus=dict(
            run_id="run", artifact_name="values.csv", role="numerator",
            row_indices=[2, 0], reference_rows=[2, 1, 0],
        ),
    )
    reordered = original.model_copy(deep=True)
    reordered.selection_ids.reverse()
    reordered.member_focus.row_indices.reverse()
    reordered.member_focus.reference_rows.reverse()
    assert reordered.location_key() == original.location_key()
    assert original.member_focus.row_indices == [2, 0]
    assert original.selection_ids == ["second", "first"]
    reordered.member_focus.reference_rows.remove(1)
    assert reordered.location_key() != original.location_key()


def test_changing_upload_row_order_does_not_detach_or_multiply_evidence(clients):
    client, _, _ = clients
    root = "/api/researches/" + create(client)["id"]
    uploaded = ok(client.post(
        root + "/files", params=op(filename="grammar.csv", purpose="data"),
        content=b"id,form\nA,OV\nB,VO\n", headers={"Content-Type": "application/octet-stream"},
    ))
    original = dict(kind="upload", id=uploaded["id"], version=uploaded["sha256"])
    use = dict(target=dict(original, row_indices=[1, 0]), role="challenge", purpose="核查语序")
    reverse = dict(use, target=dict(original, row_indices=[0, 1]))
    question = dict(kind="question", text="所有语言的宾语都在动词之前吗？")
    first = save(client, root, dict(question, evidence_uses=[use]))
    previous = ok(client.get(root + "/history/turns"))["turns"]
    updated = save(client, root, dict(question, evidence_uses=[reverse]), first)
    assert updated["content"]["evidence_uses"][0]["target"]["row_indices"] == [0, 1]
    latest = ok(client.get(root + "/history/turns"))["turns"]
    assert len(latest) == len(previous)
    response = client.post(root + "/inquiry", json=op(
        content=dict(question, evidence_uses=[use, reverse]),
    ))
    assert response.status_code == 400 and "相同用途" in response.text


def test_trace_keeps_one_link_for_a_direct_use_also_cited_through_its_analysis(saved_csv):
    client, _, _, rid, run, _ = saved_csv
    root = "/api/researches/" + rid
    target = dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[1, 0])
    analysis = ok(client.post(root + "/analyses", json=op(title="对比", code_run_ids=[run.id])))
    purpose = dict(role="challenge", purpose="核查例外")
    table = dict(run_id=run.id, artifact_name="data.csv", row_indices=[0, 1])
    item = save(client, root, dict(
        kind="question", text="例外有哪些？",
        evidence_uses=[dict(purpose, target=target)],
        uses=[dict(purpose, table=table, analysis_id=analysis["id"])],
    ))
    location = dict(kind="inquiry", id=item["id"], version="1")
    inputs = ok(client.post(root + "/evidence/trace", json=location))["inputs"]
    assert [link["label"] for link in inputs] == ["核查例外"]
    uses = ok(client.post(root + "/evidence/trace", json=target))["uses"]
    assert [link["label"] for link in uses if link["target"]["kind"] == "inquiry"] == ["核查例外"]
