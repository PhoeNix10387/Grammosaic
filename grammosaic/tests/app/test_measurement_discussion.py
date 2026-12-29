"""A saved interpretation can be corrected without rewriting a prior message."""

import pytest

from grammosaic.app.research.discussions import check_discussion_references, freeze_reference
from grammosaic.errors import ConflictError
from grammosaic.research.discussion_contracts import MaterialReference, ProcessingDraftReference
from grammosaic.research.exploration_inputs import exploration_inputs
from grammosaic.research.objects import ExplorationReference, ResearchExplorationQuery
from tests.fixtures.measurements import adopt_materials
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


@pytest.mark.parametrize("kind", ["exploration", "processing_draft", "material"])
def test_attachment_keeps_the_expert_reading_after_a_correction(clients, monkeypatch, kind):
    client, _, _ = clients
    study = create(client)["id"]
    service = client.app.state.research
    owner = client.get("/api/auth/me").json()["id"]
    root = "/api/researches/" + study
    measurement = {"id": "grambank:synthetic", "sha256": "same"}
    (source,) = adopt_materials(client, root, monkeypatch, [measurement])
    mid = source["id"]
    url = root + "/materials/" + mid + "/interpretation"

    def interpret(semantic):
        current = client.get(url).json()
        response = client.put(
            url,
            json={
                "measurement": current["measurement_ref"],
                "expected_interpretations": current["interpretation_refs"],
                "statement": "Explicit local interpretation",
                "basis": "Source evidence",
                "category_rules": [
                    {"code": "a", "semantic": semantic, "support": "project_interpreted",
                     "basis": "Expert judgment"}
                ],
            },
        )
        response.raise_for_status()
        return client.get(root).json()["materials"][0]

    def request(item):
        if kind == "processing_draft":
            return ProcessingDraftReference(
                draft={"variables": [item], "focus": {"variable_ids": [mid]}}
            )
        if kind == "material":
            return MaterialReference(material_id=mid)
        return ExplorationReference(query={"variables": [mid]})

    def reading(snapshot):
        if kind == "material":
            return snapshot["measurement_reading"], snapshot["value"]
        return snapshot["measurement_readings"][mid], snapshot["read_query"]["input_materials"][0]

    original = interpret("substantive")
    snapshot = freeze_reference(service, owner, study, request(original))
    old_reading, pinned = reading(snapshot)
    assert pinned == original
    with service.database.session() as session:
        record = service.owned(session, owner, study)
        check_discussion_references(record, [snapshot])
        session.commit()

    current = interpret("unknown")
    assert current["id"] == original["id"]
    assert current["adoption"] != original["adoption"]
    changed = freeze_reference(service, owner, study, request(current))
    new_reading, next_input = reading(changed)
    assert next_input == current
    assert new_reading["measurement"] == old_reading["measurement"]
    assert new_reading["interpretations"] != old_reading["interpretations"]
    if kind == "processing_draft":
        assert freeze_reference(service, owner, study, request(original)) == snapshot

    with service.database.session() as session:
        record = service.owned(session, owner, study)
        assert record.payload["materials"] == [current]
        for material, expected in ((pinned, "substantive"), (current, "unknown")):
            (_, selected), = exploration_inputs(
                session, study, record.payload,
                ResearchExplorationQuery(variables=[mid], input_materials=[material]),
            )
            assert selected.measurement.id == measurement["id"]
            assert selected.interpretations[-1].category_rules[0].semantic == expected
        # A draft cites a specific version. Implicit current selections must be
        # checked again between preview and send.
        if kind == "processing_draft":
            check_discussion_references(record, [snapshot])
            inconsistent = {**snapshot, "request": changed["request"]}
        else:
            inconsistent = snapshot
        with pytest.raises(ConflictError):
            check_discussion_references(record, [inconsistent])
