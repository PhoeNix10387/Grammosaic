"""A question can cite an earlier declaration without adopting a new measurement."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.assistant.tools.types import Invocation, ToolFailure
from grammosaic.assistant.workflows.delivery import Report, ResearchDelivery, TaskRequirements
from grammosaic.data.measurements.semantics import same_declaration
from grammosaic.data.measurements.store import content_reference
from grammosaic.research.material_versions import store_for
from grammosaic.storage.workspace import ArtifactRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import call, clients, start  # noqa: F401
from tests.fixtures.measurements import definition
from tests.fixtures.workspace import create, op


@pytest.fixture
def edition(action_lab, monkeypatch):
    lab = action_lab
    identity = "grambank:GB059"
    catalog = lab.service.evidence
    card = catalog.cards[identity]
    lab.card = {"id": identity, "sha256": card["sha256"]}
    lab.ref = {"kind": "variable", "measurement": lab.card, "concept": "研究问题"}
    original = catalog.foundation.definition(identity)
    lab.original = content_reference(original).model_dump()
    lab.lookup = lab.root + "/references/variable"
    lab.read = lab.root + "/references/read"

    def switch(change=None):
        updated = original.model_copy(deep=True)
        updated.bindings[0].source.version = "fresh"
        for loc in updated.evidence:
            loc.source.version = "fresh"
            loc.ordinal += 3
        for category in updated.value_domain.categories:
            for loc in category.evidence:
                loc.source.version = "fresh"
        if change:
            change(updated)
        current = {"id": identity, "sha256": "f" * 64}
        monkeypatch.setitem(catalog.cards, identity, {**card, **current})
        monkeypatch.setattr(catalog.foundation, "definition", lambda key: updated)
        return current

    lab.switch = switch
    return lab


def test_exact_attachment_survives_metadata_change_and_two_edits_without_tool_reads(edition):
    lab = edition
    app, scope = lab.a, (lab.owner, lab.research["id"])
    store = lab.runtime.store
    exact = app.post(lab.lookup, json={"measurement": lab.card}).raise_for_status().json()
    assert exact["status"] == "exact"
    assert exact["current_measurement"] == lab.card
    with lab.service.database.session() as session, pytest.raises(KeyError):
        store_for(session).definition(
            content_reference(lab.service.evidence.foundation.definition(lab.card["id"]))
        )
    initial = start(lab, "这项指标怎么理解？", references=[lab.ref])
    assert initial["references"][0]["original_definition"] == lab.original
    current = lab.switch()
    for i in range(2):
        verdict = app.post(lab.lookup, json={"measurement": lab.card}).raise_for_status().json()
        assert verdict["status"] == "equivalent"
        assert verdict["original"]["measurement_ref"] == lab.original
        assert verdict["current"]["measurement_ref"] != lab.original
        assert verdict["current_measurement"] == current
        (task,) = store.summaries(*scope)
        reply = app.post(
            lab.root + "/messages/replace",
            json=op(
                event_id=task.editable_message.event_id,
                text=f"请解释原定义 {i}",
                references=[lab.ref],
            ),
        )
        assert reply.status_code == 202, reply.text
        (ref,) = reply.json()["references"]
        assert ref == {
            "request": lab.ref,
            "kind": "variable",
            "value": current,
            "original_definition": lab.original,
        }
    assert app.post(lab.read, json=lab.ref).status_code == 200
    assert app.get(lab.root).json()["materials"] == []


def test_same_card_can_only_use_an_authentic_receipt_from_this_research(edition):
    lab = edition
    task = start(lab)
    result = call(lab, task, "variables.read", ids=[lab.card["id"]])
    assert result.status == "ok", result.error
    current = lab.switch()
    other = "/api/researches/" + create(lab.a)["id"]
    assert lab.b.post(lab.lookup, json={"measurement": lab.card}).status_code == 404
    missing = lab.a.post(other + "/references/variable", json={"measurement": lab.card})
    assert missing.json()["status"] == "unverified" and missing.json()["original"] is None
    assert lab.a.post(other + "/references/read", json=lab.ref).status_code == 409
    resolved = lab.a.post(lab.read, json=lab.ref).raise_for_status().json()
    assert resolved["request"] == lab.ref and resolved["value"] == current
    assert resolved["original_definition"] == lab.original
    with lab.service.database.session() as session:
        row = session.get(ArtifactRow, (task["id"], result.result_ref))
        assert row is not None
        payload = deepcopy(row.payload)
        payload["data"]["items"][0]["definition"]["name"] = "Tampered"
        row.payload = payload
        session.commit()
    assert lab.a.post(lab.read, json=lab.ref).status_code == 409


def test_changed_meaning_can_be_read_but_cannot_be_substituted(edition):
    lab = edition
    old = start(lab, references=[lab.ref])
    current = lab.switch(lambda x: setattr(x.value_domain.categories[0], "label", "Other"))
    reply = lab.a.post(lab.lookup, json={"measurement": lab.card}).raise_for_status().json()
    assert reply["status"] == "changed"
    assert reply["original"]["measurement_ref"] == lab.original
    assert reply["current_measurement"] == current
    assert lab.a.post(lab.read, json=lab.ref).status_code == 409
    response = lab.a.post(
        lab.root + "/tasks",
        json=op(
            expected_version=lab.research["version"],
            question="What does it mean?",
            references=[lab.ref],
        ),
    )
    assert response.status_code == 409 and not lab.submitted
    assert lab.a.post(lab.read, json={**lab.ref, "measurement": current}).status_code == 200
    assert lab.a.get(lab.root + "/tasks/" + old["id"]).json()["references"] == old["references"]
    assert not lab.a.get(lab.root).json()["materials"]


def test_missing_source_keeps_the_saved_definition_without_using_another_card(edition, monkeypatch):
    lab = edition
    start(lab, references=[lab.ref])
    monkeypatch.delitem(lab.service.evidence.cards, lab.card["id"])
    result = lab.a.post(lab.lookup, json={"measurement": lab.card}).raise_for_status().json()
    assert result["status"] == "unverified" and result["current"] is None
    assert result["original"]["measurement_ref"] == lab.original
    assert lab.a.post(lab.read, json=lab.ref).status_code == 409


def test_adoption_pins_the_original_not_a_definition_from_another_study(edition):
    lab = edition
    bag = lab.a.post(lab.root + "/bag", json={"variables": [lab.card]}).raise_for_status()
    material = bag.json()["materials"][0]
    lab.switch()
    linked = {"measurement": lab.card, "adoption": material["adoption"], "definition": lab.original}
    value = lab.a.post(lab.lookup, json=linked).raise_for_status().json()
    assert value["status"] == "equivalent"
    assert value["original"]["measurement_ref"] == lab.original
    assert value["original"]["interpretations"]
    other = "/api/researches/" + create(lab.a)["id"] + "/references/variable"
    assert lab.a.post(other, json=linked).json()["original"] is None
    assert lab.a.post(other, json={**linked, "adoption": None}).json()["original"] is None
    invalid = {**linked, "definition": {**lab.original, "id": "dplace:X1"}}
    assert lab.a.post(lab.lookup, json=invalid).status_code == 400
    assert lab.a.get(lab.root).json()["materials"] == [material]


def test_assessment_can_cite_saved_definition_but_proposals_require_current_card(edition):
    lab = edition
    lab.a.post(lab.root + "/bag", json={"variables": [lab.card]}).raise_for_status()
    current = lab.switch(lambda x: setattr(x.value_domain.categories[0], "label", "Other"))
    driver = ResearchDelivery()
    driver.tools = SimpleNamespace(service=lab.service)
    driver.ctx = Invocation(lab.owner, lab.research["id"], {})
    driver.requirements = TaskRequirements()
    driver.published_questions = lambda: []

    def assess(card, proposal):
        driver.validate_delivery(
            Report(
                measurements=[
                    dict(
                        concept="Possession",
                        unit="language",
                        measurement=card,
                        mapping="unresolved",
                        definition_differences=[],
                        limitations=[],
                        proposed_measurements=[proposal],
                    )
                ]
            )
        )

    assess(lab.card, current)
    with pytest.raises(ToolFailure, match="proposed_measurements"):
        assess(lab.card, lab.card)
    with pytest.raises(ToolFailure, match="invalid"):
        assess({**lab.card, "sha256": "c" * 64}, current)
    assert lab.a.post(lab.read, json=lab.ref).status_code == 409


def test_equivalence_includes_both_typed_codebook_and_observation_binding():
    source = definition()
    category = source.value_domain.categories[0]
    category.code = 1
    for change in (
        lambda x: setattr(x.value_domain.categories[0], "code", True),
        lambda x: setattr(x.value_domain, "missing_markers", ["NA"]),
        lambda x: setattr(x.value_domain, "category_order", ["b", 1]),
        lambda x: setattr(x.value_domain, "unit", "year"),
        lambda x: setattr(x, "observation_unit", "dialect"),
        lambda x: setattr(x.bindings[0], "value_path", ["Code"]),
        lambda x: setattr(x.bindings[0].source, "source", "other"),
    ):
        updated = source.model_copy(deep=True)
        change(updated)
        assert not same_declaration(source, updated)
