"""Shared synthetic fixtures; no scientific recomputation."""

from types import SimpleNamespace

import pytest

from grammosaic.research.records import SaveResearchRecord, read, save
from tests.fixtures.measurements import definition, install_definitions
from tests.fixtures.workspace import create, op


@pytest.fixture
def lab(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.relationships.research
    source = definition("synthetic:impact", kind="society")
    install_definitions(service, monkeypatch, {source.id: source})
    monkeypatch.setattr(service, "exploration_assets", lambda: None)
    monkeypatch.setattr("grammosaic.research.material_scope._areas", lambda _: {"A", "B"})
    research_id = create(client)["id"]
    root = "/api/researches/" + research_id
    response = client.post(
        root + "/bag", json={"variables": [{"id": source.id, "sha256": "source"}]}
    )
    assert response.status_code == 200, response.text
    return SimpleNamespace(
        client=client,
        service=service,
        research_id=research_id,
        root=root,
        owner=client.get("/api/auth/me").json()["id"],
        material=response.json()["materials"][0],
    )


def record(lab, **changes):
    return save(
        lab.service,
        lab.owner,
        lab.research_id,
        SaveResearchRecord(
            **op(
                **{
                    "record_type": "reason",
                    "title": "Synthetic judgment",
                    "summary": "Synthetic limited finding",
                    "content": "Explicit synthetic scientific basis.",
                    "basis": "inference",
                    **changes,
                }
            )
        ),
    )


def finding(lab, material=None, aspects=None, **changes):
    material = material or lab.material
    basis = record(lab)
    return record(
        lab,
        record_type="finding",
        related_record_ids=[basis.id],
        material_dependencies=[
            dict(
                adoption=material["adoption"],
                aspects=aspects or ["interpretations", "scope"],
                reason="Validity depends on this exact adopted reading.",
            )
        ],
        **changes,
    )


def current(lab, item):
    return read(lab.service, lab.owner, lab.research_id, item.id)


def triggers(lab, item):
    return {impact.trigger_record_id for impact in current(lab, item).pending_impacts}


def change_interpretation(lab, semantic="source_missing"):
    url = lab.root + "/materials/" + lab.material["id"] + "/interpretation"
    before = lab.client.get(url).json()
    response = lab.client.put(
        url,
        json=dict(
            measurement=before["measurement_ref"],
            expected_interpretations=before["interpretation_refs"],
            statement="Unknown category is " + semantic,
            basis="Synthetic source audit",
            category_rules=[
                dict(
                    code="b",
                    semantic=semantic,
                    support="project_interpreted",
                    basis="Explicit synthetic source audit",
                )
            ],
        ),
    )
    assert response.status_code == 200, response.text
    return response.json()


def change_scope(lab, area="A", **changes):
    response = lab.client.post(
        lab.root + "/materials/scope",
        json=op(
            material_ids=[lab.material["id"]],
            scope={"kind": "society", **({"society_areas": [area]} if area else {})},
            **changes,
        ),
    )
    assert response.status_code == 200, response.text
    return response.json()["materials"]


def retain(lab, judgment, trigger):
    support = record(lab)
    return record(
        lab,
        related_record_ids=[support.id],
        judgment_review=dict(
            reviewed_record_id=judgment.id,
            trigger_record_ids=[trigger],
            outcome="retain",
            reason="The changed category was outside the original scientific comparison.",
        ),
    )


def change_categories(lab, codes, **changes):
    response = lab.client.post(
        lab.root + "/materials/categories",
        json=op(material_id=lab.material["id"], included_codes=codes, **changes),
    )
    assert response.status_code == 200, response.text
    return response.json()["materials"][0]
