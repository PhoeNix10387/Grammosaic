"""Current wide/inclusion bridge fixture; no retired eight-table preparation pipeline."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.preparations.contracts import PreparationOut
from grammosaic.app.relationships.contracts import JobOut, PlanOut
from grammosaic.app.storage import (
    PreparationRow,
    RelationshipJobRow,
    RelationshipPlanRow,
    RelationshipRevisionRow,
)
from grammosaic.data.samples.frozen_review import FrozenPreparationReader
from grammosaic.modeling.methods import relationship_runtime as numeric_store
from tests.fixtures.data.preparation import sources as sources
from tests.fixtures.modeling.additive import reader_and_spec
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


@pytest.fixture
def frozen(clients, monkeypatch):
    a, b, config = clients
    research = a.post("/api/researches", json=op()).json()
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.data.samples.analysis_wide import write_analysis_wide
    from tests.fixtures.modeling.additive import fixture, slim

    source, catalog, _, _ = fixture(("nominal",))
    for variable, name in zip(source.variables, ("grambank:Y", "dplace:X"), strict=True):
        variable.description.id = name
        variable.source_reference.id = name
        if name == "dplace:X":
            codes = {"first": "a", "second": "b", "NA": "NA"}
            for category in variable.description.value_domain.categories:
                category.code = codes[category.code]
            for record in variable.records:
                record.code = codes[record.code]
        variable.interpretations = [default_interpretation(variable.description)]
    source.response_variable_id = "grambank:Y"
    reader = slim(source, catalog, research_id=research["id"], execution_id="saved-preparation")
    catalog.directory = config.runtime_root / "synthetic-catalog"
    catalog.id = reader.header.catalog_context_id
    paths = {"ordinary": "synthetic-wide", "catalog": str(catalog.directory)}
    write_analysis_wide(reader.header, reader.table, config.runtime_root / paths["ordinary"])
    binding = reader.binding()
    monkeypatch.setattr(FrozenPreparationReader, "open", lambda *args, **kwargs: reader)
    monkeypatch.setattr(a.app.state.frozen_reviews, "_open", lambda *args: reader)
    owner = a.get("/api/auth/me").json()["id"]
    payload = PreparationOut(
        id="saved-preparation",
        research_id=research["id"],
        status="ready",
        phase="Ready",
        generation=1,
        created_at="synthetic",
        updated_at="synthetic",
        ordinary_version="analysis-wide-preparation-v1",
        source_preparation_id=reader.header.id,
        preparation_id=reader.header.id,
        catalog_context_id=catalog.id,
        frozen_binding=binding,
        frozen_binding_state=binding.state,
        input=dict(
            execution_input=reader.source.execution_input,
            research_version=research["version"],
            question=research["question"],
            measurements=[],
            variables=["grambank:Y", "dplace:X"],
            response_variable_id="grambank:Y",
            society_collection_id="EA",
            catalog_context_id=catalog.id,
        ),
    ).model_dump(mode="json")
    with a.app.state.database.session() as session:
        session.add(
            PreparationRow(
                id=payload["id"],
                owner_id=owner,
                research_id=research["id"],
                status="ready",
                generation=1,
                payload=payload,
                binding=paths,
            )
        )
        session.commit()
    return SimpleNamespace(
        a=a,
        b=b,
        config=config,
        owner=owner,
        research=research,
        payload=payload,
        source=reader.source,
        reader=reader,
        catalog=catalog,
        paths=paths,
        ref=dict(
            source_preparation_id=reader.header.id,
            preparation_id=reader.header.id,
            expected_generation=1,
        ),
        base=f"/api/researches/{research['id']}/preparations/{payload['id']}",
        service=a.app.state.frozen_reviews,
    )


def bind_specification(f, specification):
    from grammosaic.modeling.methods.relationship_sources import _codes as source_codes

    specification = deepcopy(specification)
    specification["source_preparation_id"] = f.source.id
    for term in specification["terms"]:
        index, variable = next(
            (i, v)
            for i, v in enumerate(f.source.variables)
            if v.description.id == term["variable_id"]
        )
        term["source_declared_type"] = variable.description.value_domain.declared_scale
        term["source"] = f.reader.location(f"/measurements/{term['variable_id']}").model_dump(
            mode="json"
        )
        labels = {c["code_id"]: c["label"] for c in source_codes(variable)}
        positions = {c.code: i for i, c in enumerate(variable.description.value_domain.categories)}
        for level in term.get("levels", []):
            level["label"] = labels[level["code_id"]]
            level["source"] = f.reader.location(
                f"/measurements/{term['variable_id']}/value_domain/categories/{positions[level['code_id']]}"
            ).model_dump(mode="json")
    return specification


def save_plan(f, specification, revision=1):
    specification = bind_specification(f, specification)
    plan = PlanOut(
        id="saved-plan",
        research_id=f.research["id"],
        revision=revision,
        research_version=f.research["version"],
        preparation=dict(
            preparation_job_id=f.payload["id"],
            preparation_id=f.payload["preparation_id"],
            source_preparation_id=f.source.id,
            catalog_context_id=f.catalog.id,
        ),
        specification=specification,
        created_at="synthetic",
        updated_at="synthetic",
        reason="Synthetic saved choice",
    ).model_dump(mode="json")
    with f.a.app.state.database.session() as session:
        row = session.get(RelationshipPlanRow, plan["id"])
        if row:
            row.revision, row.payload = revision, plan
        else:
            session.add(
                RelationshipPlanRow(
                    id=plan["id"], research_id=f.research["id"], revision=revision, payload=plan
                )
            )
            session.flush()
        session.add(RelationshipRevisionRow(plan_id=plan["id"], revision=revision, payload=plan))
        session.commit()
    return plan


def specification(source_id="ordinary-content"):
    _, original = reader_and_spec(("nominal",))
    spec = original.model_dump(mode="json")
    spec.update(source_preparation_id=source_id, y_id="grambank:Y", society_collection_id="EA")
    term = spec["terms"][0]
    term.update(variable_id="dplace:X", label="X")
    term["source"]["source_preparation_id"] = source_id
    for level, code in zip(term["levels"], ("a", "b"), strict=True):
        level["code_id"] = code
        level["source"]["source_preparation_id"] = source_id
    return spec


def ready_input(f, saved):
    from unittest.mock import patch

    from grammosaic.modeling.methods import additive_service
    from tests.fixtures.modeling.additive_saved import mock_prepare_files

    input_dir, _, _, _ = saved
    input_dir = input_dir.parent / "review-input"
    spec = bind_specification(f, specification(f.source.id))

    def prepare(action, source, target, **kwargs):
        assert action == "prepare"
        mock_prepare_files(target)

    def phylogeny(*args, **kwargs):
        path = input_dir.parent / "review-types.ini"
        path.write_text("synthetic fixture")
        keys = sorted({row["language_object_key"] for row in f.source.rows})
        return (
            dict(
                shape=[len(keys), len(keys)],
                entries=[(i, i, 1.0) for i in range(len(keys))],
                method="synthetic",
            ),
            {},
            path,
        )

    with (
        patch.object(FrozenPreparationReader, "open", return_value=f.reader),
        patch.object(numeric_store, "_run_r", prepare),
        patch.object(numeric_store, "build_phylogeny", phylogeny),
        patch.dict(
            f.reader.catalog.header["source_table_content_ids"],
            {"glottolog": {"languoids": "synthetic-classification-not-research-evidence"}},
        ),
    ):
        value = additive_service.prepare_saved(
            f.config.runtime_root / f.paths["ordinary"],
            f.catalog.directory,
            spec,
            input_dir,
            resources=None,
        )
    input_id = value.input_id
    metadata = {"specification": spec}
    plan = save_plan(f, metadata["specification"])
    job = JobOut(
        id="saved-input-job",
        research_id=f.research["id"],
        plan_id=plan["id"],
        kind="input",
        revision=1,
        generation=1,
        status="ready",
        input_id=input_id,
        created_at="synthetic",
        updated_at="synthetic",
    ).model_dump(mode="json")
    with f.a.app.state.database.session() as session:
        session.add(
            RelationshipJobRow(
                id=job["id"],
                research_id=f.research["id"],
                plan_id=plan["id"],
                kind="input",
                status="ready",
                generation=1,
                payload=job,
                binding={
                    "plan": plan,
                    "directory": str(input_dir.relative_to(f.config.runtime_root)),
                },
            )
        )
        session.commit()
    return plan, job


def finish(runtime, child, *, concerns=None, status="succeeded"):
    output = dict(
        summary="Evidence checked.",
        actual_read_scope=["Original definition"],
        findings=["The measure concerns norms."],
        contrary_evidence=[],
        limitations=[],
        evidence_refs=[],
        requests=[],
        review_concerns=concerns or [],
    )
    runtime.store.write(
        child["id"],
        child["generation"],
        "result",
        {
            "worker_output": output,
            "disposition": "answer",
            "status": "answered",
        },
        status=status,
    )
