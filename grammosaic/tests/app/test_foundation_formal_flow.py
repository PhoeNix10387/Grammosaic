"""New sources reach owned frozen input; numerical backend is explicitly synthetic."""

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.app.preparations.contracts import PrepareCurrentSelection, StopPreparation
from grammosaic.app.relationships.contracts import PrepareInput, SaveSpecification
from grammosaic.app.storage import PreparationRow
from grammosaic.assistant.tools.handlers.analysis import AnalysisTools, ContributionsInput
from grammosaic.data.samples.frozen_review import FrozenPreparationReader
from grammosaic.modeling.methods import additive_contracts as c
from tests.fixtures.foundation import foundation_app as foundation_app  # noqa: F401
from tests.fixtures.foundation import setup_study
from tests.fixtures.modeling.additive_saved import mock_prepare_files


def pause_background(service, monkeypatch):
    monkeypatch.setattr(service.preparations, "dispatch", lambda job: None)
    monkeypatch.setattr(service.relationships, "dispatch", lambda job: None)
    monkeypatch.setattr("grammosaic.app.research.initial_analysis.resume", lambda *args: None)
    monkeypatch.setattr(
        "grammosaic.app.relationships.comparison.resume_common_sample", lambda *args: None
    )
    monkeypatch.setattr("grammosaic.research.delegations.feedback", lambda *args, **kw: None)


def prepare(service, owner, rid, materials):
    ids = list(materials)
    command = PrepareCurrentSelection(
        operation_id=str(uuid4()),
        variables=ids,
        response_variable_id=ids[0],
        material_ids=[m["id"] for m in materials.values()],
    )
    job = service.preparations.create(owner, rid, command)
    service.preparations._execute(job["id"], job["generation"], service.evidence.foundation)
    saved = service.preparations.get(owner, rid, job["id"])
    assert saved["status"] == "ready", saved
    with service.database.session() as session:
        paths = dict(session.get(PreparationRow, job["id"]).binding)
    reader = FrozenPreparationReader.open(
        service.preparations._path(paths, "ordinary"),
        Path(paths["catalog"]),
        expected_preparation_id=saved["source_preparation_id"],
        request_intent=saved["input"]["request_intent"],
    )
    return saved, reader


def specification(reader):
    yid, xid = "grambank:GB059", "dplace:EA066"
    options = reader.options([yid, xid])
    return c.Specification(
        source_preparation_id=reader.header.id,
        y_id=yid,
        y_codes={"GB059-0": 0, "GB059-1": 1},
        society_collection_id="dplace-dataset-ea",
        terms=[
            c.IndexSpecificationTerm(
                variable_id=xid,
                kind="nominal",
                source_declared_type="categorical",
                source=reader.location("/measurements/dplace:EA066"),
                representation_reason="Test frozen source category representation",
                levels=[
                    dict(code_id=o.code_id, label=o.label, source=o.source)
                    for o in options.codes
                    if o.variable_id == xid and o.semantic == "substantive"
                ],
                prior=dict(pairwise_log_odds_sd=1.0),
            )
        ],
        intercept_prior=dict(center=0.0, sd=1.5),
        scope=dict(family_roots=None, society_areas=None),
        parameters=dict(phylogeny=dict(sigma=1.0, probability=0.05), spatial=None),
    )


def test_owned_preparation_and_frozen_input_share_native_sources(foundation_app, monkeypatch):
    client, service = foundation_app
    pause_background(service, monkeypatch)
    rid, root, owner, materials = setup_study(client, service, ["grambank:GB059", "dplace:EA066"])
    job, reader = prepare(service, owner, rid, materials)
    assert job["input"]["request_intent"]["mode"] == "automatic"
    assert job["frozen_binding"]["actual_society_collection_id"] == "dplace-dataset-ea"
    assert reader.header.language_count == 2029
    assert reader.availability().known_eligible_languages == 507
    assert sum(p.contribution_eligible is True for p in reader.availability().pairs) == 611
    query = dict(expected_generation=1, source_preparation_id=reader.header.id)
    page = client.post(root + f"/preparations/{job['id']}/wide/page", json={**query, "limit": 2})
    page.raise_for_status()
    assert len(page.json()["value"]["rows"]) == 2
    topology = client.post(root + f"/preparations/{job['id']}/wide/classification", json=query)
    topology.raise_for_status()
    assert topology.json()["value"]["nodes"]

    # No R, mesh generation, posterior draw or fit. Real frozen branch-factor construction runs.
    def synthetic_backend(stage, source, output, **kwargs):
        assert stage == "prepare"
        mock_prepare_files(output)

    monkeypatch.setattr(
        "research_methods.execution.run_r", synthetic_backend
    )
    plan = service.relationships.save(
        owner,
        rid,
        SaveSpecification(
            operation_id=str(uuid4()),
            preparation=dict(
                preparation_job_id=job["id"],
                preparation_id=job["preparation_id"],
                source_preparation_id=job["source_preparation_id"],
                catalog_context_id=job["catalog_context_id"],
            ),
            specification=specification(reader),
        ),
    )
    input_job = service.relationships.enqueue(
        owner,
        rid,
        plan["id"],
        PrepareInput(operation_id=str(uuid4()), expected_revision=1),
        kind="input",
    )
    service.relationships.work(input_job["id"], input_job["generation"])
    ready = service.relationships.job(owner, rid, input_job["id"])
    assert ready["status"] == "ready", ready
    response = client.get(
        root + f"/relationships/inputs/{ready['id']}", params={"input_id": ready["input_id"]}
    )
    response.raise_for_status()
    http = response.json()
    tools = AnalysisTools()
    tools.service = service
    assistant = tools.analysis_input(
        SimpleNamespace(owner=owner, research_id=rid), SimpleNamespace(input_job_id=ready["id"])
    )
    assert assistant["value"] == http
    assert http["value"]["sample"]["languages"] == 507

    exploration = client.post(
        root + "/exploration/read",
        json={
            "variables": [material["id"] for material in materials.values()],
            "limit": 1,
        },
    )
    exploration.raise_for_status()
    sample_ref = exploration.json()["descriptive"]["sample_ref"]
    common = client.post(
        root + "/samples/read",
        json={
            "sample_ref": sample_ref,
            "view": "formation",
            "stage": "joint_usable",
            "limit": 1000,
        },
    )
    common.raise_for_status()
    common_pairs = {
        (r["language_key"], r["society_key"]): r["weight"] for r in common.json()["formation_rows"]
    }
    pages = {}
    ctx = SimpleNamespace(owner=owner, research_id=rid)
    for offset in range(0, 611, 200):
        args = ContributionsInput(
            input_job_id=ready["id"], stage="included", offset=offset, limit=200
        )
        observed = tools.analysis_contributions(ctx, args)["value"]
        member_page = client.get(
            root + f"/relationships/inputs/{ready['id']}/sample-membership",
            params={
                "input_id": ready["input_id"],
                "offset": offset,
                "limit": 200,
                "stage": "included",
            },
        )
        member_page.raise_for_status()
        assert observed == member_page.json()
        assert observed["denominator"]["count"] == 611
        for row in observed["rows"]:
            assert row["origin_rows"] and row["cell_origins"]["grambank:GB059"]
            pages[row["language_object_key"], row["society_object_key"]] = row["weight"]
    assert len(pages) == 611 and pages == common_pairs

    # Neither current material interpretations nor source access may replace the frozen read.
    material = materials["grambank:GB059"]
    endpoint = root + f"/materials/{material['id']}/interpretation"
    reading = client.get(endpoint).json()
    changed = client.put(
        endpoint,
        json=dict(
            measurement=reading["measurement_ref"],
            expected_interpretations=reading["interpretation_refs"],
            statement="Expert excludes category 1 in a subsequent question",
            basis="Synthetic correction",
            category_rules=[
                dict(
                    code="GB059-1",
                    semantic="not_applicable",
                    support="project_interpreted",
                    basis="Test",
                )
            ],
        ),
    )
    changed.raise_for_status()
    monkeypatch.setattr(
        type(service.evidence.foundation), "open", lambda *args: pytest.fail("Live source reread")
    )
    assert (
        client.get(
            root + f"/relationships/inputs/{ready['id']}", params={"input_id": ready["input_id"]}
        ).json()
        == http
    )
    assert (
        client.post(
            root + f"/preparations/{job['id']}/wide/page", json={**query, "limit": 2}
        ).json()
        == page.json()
    )
    assert (
        client.post(
            root + f"/preparations/{job['id']}/wide/page", json={**query, "expected_generation": 2}
        ).status_code
        == 409
    )


def test_stopped_foundation_preparation_rejects_late_completion(foundation_app, monkeypatch):
    client, service = foundation_app
    pause_background(service, monkeypatch)
    rid, _, owner, materials = setup_study(client, service, ["grambank:GB059"])
    job = service.preparations.create(
        owner,
        rid,
        PrepareCurrentSelection(
            operation_id=str(uuid4()),
            variables=["grambank:GB059"],
            response_variable_id="grambank:GB059",
            material_ids=[materials["grambank:GB059"]["id"]],
        ),
    )
    stopped = service.preparations.stop(
        owner,
        rid,
        job["id"],
        StopPreparation(operation_id=str(uuid4()), expected_generation=job["generation"]),
    )
    service.preparations._execute(job["id"], job["generation"], service.evidence.foundation)
    assert service.preparations.get(owner, rid, job["id"]) == stopped
    assert not service.preparations._phase(job["id"], job["generation"], "Ready", status="ready")


def test_automatic_collection_uses_shared_population_across_measurement_datasets(
    foundation_app, monkeypatch
):
    client, service = foundation_app
    pause_background(service, monkeypatch)
    ids = ["grambank:GB059", "dplace:EA066", "dplace:BirdRichness"]
    rid, _, owner, materials = setup_study(client, service, ids)
    job = service.preparations.create(
        owner,
        rid,
        PrepareCurrentSelection(
            operation_id=str(uuid4()),
            variables=ids,
            response_variable_id=ids[0],
            material_ids=[m["id"] for m in materials.values()],
        ),
    )
    assert job["status"] == "queued"
    assert job["input"]["society_collection_id"] == "dplace-dataset-ea"
