"""A research decision to inspect or freeze support is independent of estimation."""

import json
from uuid import uuid4

from sqlalchemy import func, select

from grammosaic.app import storage
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.reply_links import sample_links
from grammosaic.research.code_inputs import CommonSampleInput, resolve_files
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study


def _counts(service, study):
    with service.database.session() as session:
        return tuple(
            session.scalar(select(func.count()).select_from(t).where(t.research_id == study))
            for t in (
                storage.CommonSampleRow,
                storage.SampleDesignRow,
                storage.CodeRunRow,
            )
        )


def test_support_is_independent_of_fit_and_survives_a_new_reading(foundation_app, tmp_path):
    client, service = foundation_app
    variables = ["grambank:GB079", "dplace:SCCS787", "wals:144F"]
    study, root, owner, materials = setup_study(client, service, variables)
    a, b, _ = [materials[m]["id"] for m in variables]
    uses = [
        {"label": "baseline", "material_ids": [a], "outcome_id": a},
        {"label": "contact", "material_ids": [a, b], "outcome_id": a},
        {"label": "reverse", "material_ids": [b, a], "outcome_id": b},
        {"label": "description", "material_ids": [b, a]},
    ]

    def form(**options):
        response = client.post(root + "/samples/form", json={"uses": uses, **options})
        response.raise_for_status()
        return response.json()

    preview = form(weighting="equal_language")
    assert preview["joint"]["members"] == 74
    assert "sample_ref" not in preview["joint"]
    assert _counts(service, study) == (0, 0, 0)
    uses[1]["material_ids"].reverse()
    options = dict(mode="freeze", preview_id=preview["preview_id"], weighting="equal_language")
    frozen = form(**options)
    assert form(**options) == frozen
    assert _counts(service, study) == (2, 1, 0)
    baseline, first, second, description = frozen["uses"]
    assert baseline["relative_to_joint"]["comparison"] == "different_unit_or_anchor"
    assert first["sample_ref"] == second["sample_ref"] == description["sample_ref"]
    assert first["outcome_id"] != second["outcome_id"] and description["outcome_id"] is None
    assert len({u["mount"]["name"] for u in frozen["uses"]}) == 4
    joint = frozen["joint"]
    other = form(mode="freeze")
    assert other["design_ref"] != frozen["design_ref"]
    assert other["joint"]["sample_ref"] == joint["sample_ref"]
    assert other["joint"]["total_weight"] == 74
    assert joint["total_weight"] == joint["languages"]
    response = client.post(
        root + "/materials/categories",
        json={
            "operation_id": str(uuid4()),
            "material_id": a,
            "included_codes": ["GB079-0"],
        },
    )
    response.raise_for_status()
    stale = client.post(root + "/samples/form", json={"uses": uses, **options})
    assert stale.status_code == 409
    assert _counts(service, study) == (2, 2, 0)
    assert form()["joint"]["members"] == 17
    read = {"mode": "read", "design_ref": frozen["design_ref"]}
    assert client.post(root + "/samples/form", json=read).json() == frozen
    file = CommonSampleInput(**joint["mount"])
    (mounted,) = resolve_files(service, owner, study, [file], tmp_path / "frozen")
    assert mounted.rows == 74
    data = json.loads((tmp_path / "frozen" / file.name).read_bytes())
    assert len(data["members"]) == 74 and data["weighting"] == "equal_language"
    response = client.post(root + "/samples/read", json={"sample_ref": joint["sample_ref"]})
    assert set(response.json()["design_refs"]) == {other["design_ref"], frozen["design_ref"]}

    handles = EvidenceHandles()
    aliases = handles.encode(frozen)
    assert handles.decode(aliases) == frozen
    alias = aliases["design_ref"]
    target = sample_links(service, study, f"查看 `{alias}`", handles)[alias]
    assert target["id"] == joint["sample_ref"]
    assert target["sample_reading"] == {"weighting": "equal_language"}
    new, other_root, *_ = setup_study(client, service, variables[:1])
    assert client.post(other_root + "/samples/form", json=read).status_code == 404
    assert not sample_links(service, new, f"`{alias}`", handles)
