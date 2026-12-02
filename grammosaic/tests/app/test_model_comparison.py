"""Owned read and shared-start lifecycle checks use synthetic sources and manual queues."""

import json
import math
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from grammosaic.app.relationships.comparison import resume_common_sample
from grammosaic.app.storage import PreparationRow, RelationshipJobRow
from grammosaic.modeling.methods import relationship_runtime as source_binding
from grammosaic.research.objects import WorkspacePlan
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import specification
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.modeling.additive_owned import additive_owned as additive_owned  # noqa: F401
from tests.fixtures.relationships import ManualQueue
from tests.fixtures.requested_analysis import design_from_specification
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def test_pair_read_checks_both_original_owned_identities(additive_owned):
    o = additive_owned
    reference = dict(result_id="saved-result", input_id=o.input_id, content_result_id=o.result_id)
    body = dict(left=reference, right=reference)
    response = o.a.post(o.root + "/comparison", json=body)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["left"] == value["right"] == reference
    assert value["value"]["old"]["result_id"] == o.result_id
    assert value["value"]["new"]["result_id"] == o.result_id
    body["right"] = {**reference, "content_result_id": "changed"}
    assert o.a.post(o.root + "/comparison", json=body).status_code == 409
    assert (
        o.b.post(o.root + "/comparison", json=dict(left=reference, right=reference)).status_code
        == 404
    )
    assert o.service.executor.calls == []


@pytest.mark.parametrize("background", [False, True])
@pytest.mark.parametrize("complete", [False, True, "partial"])
@pytest.mark.parametrize("group", [False, True])
def test_shared_start_preserves_plans_through_completion_or_stop(
    frozen, monkeypatch, background, complete, group
):
    if complete == "partial" and not group:
        pytest.skip("Mixed completion requires a group with multiple alternatives")
    f = frozen
    research = f.a.app.state.actions.research
    service = f.a.app.state.relationships
    service.executor = ManualQueue()
    monkeypatch.setattr(research.evidence, "measurements", lambda *args: None)
    assets = NS(
        id="synthetic",
        definition=lambda identifier: NS(
            bindings=[NS(source=NS(source=identifier.split(":", 1)[0]))],
            object_kind="language" if identifier.startswith("grambank:") else "society",
        ),
        connections=NS(profiles=lambda source: [{"collection_id": "EA"}]),
        source_details=lambda identifier: {"society_collections": ["EA"]},
    )
    monkeypatch.setattr(research, "exploration_assets", lambda: assets)
    monkeypatch.setattr(
        research.evidence, "cards", {v: {"sha256": "synthetic"} for v in ("grambank:Y", "dplace:X")}
    )
    dispatched = []
    monkeypatch.setattr(research.preparations, "dispatch", dispatched.append)
    definition = design_from_specification(specification())
    definition.pop("scope")
    plans = [
        WorkspacePlan(
            id="comparison-" + title,
            title=title,
            version=1,
            scope={},
            question="Synthetic comparison",
            variables=[
                dict(
                    id="material:" + variable,
                    name=variable,
                    measurement={"id": variable, "sha256": "synthetic"},
                    scope={"kind": "language" if variable.startswith("grambank") else "society"},
                )
                for variable in ("grambank:Y", "dplace:X")
            ],
            definition=definition,
        ).model_dump(mode="json")
        for title in (
            ("Original", "Alternative", "Third") if group else ("Original", "Alternative")
        )
    ]
    if background:
        plans[0]["definition"].update(
            terms=[], society_collection_id=None, parameters={"phylogeny": None, "spatial": None}
        )
    else:
        plans[1]["definition"]["intercept_prior"]["sd"] *= 2
    if group:
        plans[2]["definition"]["intercept_prior"]["sd"] *= 3
    from tests.fixtures.measurements import adopt_frozen_materials

    with research.database.session() as session:
        record = research.owned(session, f.owner, f.research["id"])
        materials = deepcopy(plans[0]["variables"])
        adopt_frozen_materials(
            session,
            record,
            materials,
            {v.description.id: v.description for v in f.source.variables},
            {v.description.id: v.interpretations for v in f.source.variables},
        )
        for plan in plans:
            plan["variables"] = deepcopy(materials)
        record.payload = {**record.payload, "plans": plans, "materials": materials}
        session.commit()
    root = f"/api/researches/{f.research['id']}"
    members = [dict(plan_id=plan["id"], expected_version=plan["version"]) for plan in plans]
    body = op(plans=members)
    assert f.b.post(root + "/plans/common-sample/start", json=body).status_code == 404
    stale = op(plans=[*members[:-1], {**members[-1], "expected_version": 99}])
    assert f.a.post(root + "/plans/common-sample/start", json=stale).status_code == 409
    response = f.a.post(root + "/plans/common-sample/start", json=body)
    assert response.status_code == 200, response.text
    prep = response.json()["preparation"]
    assert response.json()["plans"] == members
    read_url = root + f"/common-sample/{prep['id']}"
    assert f.b.get(read_url).status_code == 404
    waiting = f.a.get(read_url)
    assert waiting.status_code == 200, waiting.text
    assert waiting.json()["sample_id"] is None
    assert [branch["status"] for branch in waiting.json()["branches"]] == ["pending"] * len(plans)
    assert len(dispatched) == 1
    assert f.a.post(root + "/plans/common-sample/start", json=body).json() == response.json()
    assert len(dispatched) == 1
    with research.database.session() as session:
        row = session.get(PreparationRow, prep["id"])
        original_request = deepcopy(row.binding["common_sample"])
        existing = session.get(PreparationRow, f.payload["id"])
        row.status = "ready"
        row.payload = {**existing.payload, "id": row.id, "analysis_requested": True}
        row.binding = {**row.binding, **existing.binding, "common_sample": original_request}
        session.commit()
    resume_common_sample(research.actions, prep["id"], prep["generation"])
    with research.database.session() as session:
        row = session.get(PreparationRow, prep["id"])
        assert row.payload["analysis_error"] is None, row.payload
        identities = row.payload["comparison_input_job_ids"]
        assert len(identities) == len(plans)
        jobs = [session.get(RelationshipJobRow, identity) for identity in identities]
        assert len({job.plan_id for job in jobs}) == len(plans)
        assert [job.binding["common_sample"]["member_index"] for job in jobs] == list(
            range(len(plans))
        )
        assert {job.binding["common_sample"]["sample_id"] for job in jobs} == {
            row.payload["comparison_sample_id"]
        }
        record = research.owned(session, f.owner, f.research["id"])
        assert [research.plan_from_record(record, p["id"]) for p in plans] == plans
    assert len(service.executor.calls) == len(plans)
    if complete:
        _complete_common_sample(
            f,
            monkeypatch,
            service,
            identities,
            root,
            read_url,
            plans,
            partial=complete == "partial",
        )
        return
    stopped = f.a.post(root + f"/preparations/{prep['id']}/stop", json=op(expected_generation=1))
    assert stopped.status_code == 200, stopped.text
    with research.database.session() as session:
        assert all(
            session.get(RelationshipJobRow, identity).status == "stopped" for identity in identities
        )

    resume_common_sample(research.actions, prep["id"], prep["generation"])
    assert len(service.executor.calls) == len(plans)  # Late continuation cannot enqueue again.


def _complete_common_sample(f, monkeypatch, service, identities, root, read_url, plans, *, partial):
    """Run real host/domain persistence with synthetic numerical executor outputs."""
    from research_methods import execution as storage

    from grammosaic.modeling.methods import category_probabilities
    from grammosaic.research.delegations import feedback
    from tests.fixtures.modeling.additive_saved import fake_bm, mock_fit_files, mock_prepare_files

    deliveries = []
    monkeypatch.setattr(
        service.research.actions.runtime, "submit", lambda *args: deliveries.append(args)
    )
    monkeypatch.setattr(source_binding, "build_phylogeny", lambda *a, **k: (fake_bm(f.reader), {}))
    monkeypatch.setitem(
        f.reader.catalog.header["source_table_content_ids"],
        "glottolog",
        {"languoids": "synthetic-classification-not-research-evidence"},
    )
    fitted = []

    def execute(action, source, output, **kwargs):
        assert not kwargs["stop_requested"]()
        if action == "prepare":
            mock_prepare_files(output)
            return
        assert action == "fit", "No real numerical/model calls in host lifecycle checks"
        authorization = json.loads((output / "authorization.json").read_text())
        assert authorization["note"] == (
            "用户明确请求在共同样本上拟合两个方案"
            if len(plans) == 2
            else "用户明确请求在同一冻结样本上拟合整组方案"
        )
        mock_fit_files(source, output)
        raw = json.loads((output / "result.json").read_text())
        fitted.append(raw["input_id"])
        alternative = len(fitted) == 2
        if raw["specification"]["parameters"]["phylogeny"] is None:
            raw["phylogeny_sigma"] = None
        if raw["specification"]["parameters"]["spatial"] is None:
            raw["spatial"] = None
        rows = json.loads((source / "contributions.json").read_text())
        outcomes = dict(sorted((r["language_object_key"], r["y"]) for r in rows))
        points = [
            dict(
                language_object_key=key,
                y=y,
                elpd_loo=-1.0 + (i / 10 if alternative else 0),
                looic=2.0 - (i / 5 if alternative else 0),
                p_loo=0.1,
                pareto_k=0.9 if alternative and i == 0 else 0.2,
                psis_ess=100,
            )
            for i, (key, y) in enumerate(outcomes.items())
        ]
        raw["loo"] = dict(
            **{name: sum(p[name] for p in points) for name in ("elpd_loo", "looic", "p_loo")},
            observations=len(points),
            draws=2000,
            seed=20261021,
            pareto_k_threshold=min(1 - 1 / math.log10(2000), 0.7),
            bad_pareto_k_count=int(alternative),
            nonfinite_pareto_k_count=0,
            reliable=not alternative,
            mcse_elpd_loo=0.1,
            posterior_approximation="INLA_joint_configuration_posterior",
            loo_version="synthetic",
            pointwise=points,
        )
        storage.save(output / "result.json", raw)

    def joint(meta, rows, request):
        keys = sorted({r["language_object_key"] for r in rows})
        return dict(
            input_id=meta["input_id"],
            result_id=request["expected_result_id"],
            seed=request["seed"],
            complete_joint=True,
            language_keys=keys,
            language_linear_predictors=[[v] * len(keys) for v in (-1, 0, 1)],
            category_coefficients={
                item["parameter"]: [-1, 0, 1]
                for term in meta["terms"]
                for item in term["index_variable_mapping"]
            },
            continuous_coefficients={},
            sampling={"method": "synthetic_only"},
        )

    producer = category_probabilities.produce_category_probabilities
    monkeypatch.setattr(storage, "run_r", execute)
    monkeypatch.setattr(
        category_probabilities,
        "produce_category_probabilities",
        lambda *a, **k: producer(*a, **k, draws=3, joint_draw_provider=joint),
    )
    monkeypatch.setattr(service, "calculate_ess", lambda *a: None)
    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_for_run", lambda *a: None
    )

    references = []
    observed_stages = []

    def observe_loo(*args, **kwargs):
        response = f.a.get(read_url)
        assert response.status_code == 200, response.text
        branches = response.json()["branches"]
        published = [branch for branch in branches if branch["result"] is not None]
        assert len(published) == len(references) + 1
        awaiting_score = published[-1]
        assert awaiting_score["status"] == "pending"
        assert awaiting_score["comparison"] is None
        assert awaiting_score["loo"] is None
        observed_stages.append(kwargs["expected_result_id"])

    monkeypatch.setattr("grammosaic.modeling.methods.loo.calculate_loo", observe_loo)
    for index, identity in enumerate(identities):
        if partial and index == len(identities) - 1:
            assert not deliveries  # Earlier results stay available while one member is pending.
            waiting = f.a.get(read_url)
            assert waiting.status_code == 200, waiting.text
            members = waiting.json()["branches"]
            assert [member["status"] for member in members] == ["ready", "ready", "pending"]
            assert members[1]["result"]["result_handle"] == references[1]["result_id"]
            assert members[1]["comparison"]["elpd_new_minus_old"] == pytest.approx(2.8)
            with service.database.session() as session:
                row = session.get(RelationshipJobRow, identity)
                service._update(row, "failed", error="Synthetic third branch failure")
                session.commit()
            feedback(service.research, "input", identity, 1)
            continue
        service.work(identity, 1)
        ready = f.a.get(root + f"/relationships/jobs/{identity}").json()
        assert ready["status"] == "ready", ready
        service.work(ready["run_job_id"], 1)
        run = f.a.get(root + f"/relationships/jobs/{ready['run_job_id']}").json()
        assert run["status"] == "succeeded", run
        reference = dict(
            result_id=run["result_handle"],
            input_id=run["input_id"],
            content_result_id=run["content_result_id"],
        )
        response = f.a.get(
            root + f"/relationships/results/{reference['result_id']}",
            params={k: v for k, v in reference.items() if k != "result_id"},
        )
        assert response.status_code == 200, response.text
        value = response.json()["value"]
        assert value["loo"]["status"] == "complete"
        if value["input"]["terms"]:
            assert value["category_probabilities"]["status"] == "complete"
        else:
            assert value["category_probabilities"]["status"] == "not_computed"
            with service.database.session() as session:
                row = session.get(RelationshipJobRow, run["id"])
                assert not (
                    service._path(row.binding["directory"]) / "category-probabilities"
                ).exists()
        references.append(reference)
    assert references[0] != references[1]
    assert observed_stages == [reference["content_result_id"] for reference in references]
    response = f.a.post(
        root + "/relationships/comparison",
        json=dict(zip(("left", "right"), references[:2], strict=True)),
    )
    assert response.status_code == 200, response.text
    comparison = response.json()["value"]
    assert comparison["comparable"], comparison["reasons"]
    assert comparison["elpd_new_minus_old"] == pytest.approx(2.8)
    assert comparison["paired_se"] == pytest.approx(math.sqrt(0.48))
    assert comparison["new"]["loo"]["result"]["reliable"] is False
    assert comparison["pointwise"][0]["new_pareto_k"] == 0.9
    assert comparison["differences"]
    assert len(comparison["pointwise"]) == comparison["old"]["loo"]["result"]["observations"]
    grouping = f.a.get(read_url)
    assert grouping.status_code == 200, grouping.text
    group_read = grouping.json()
    assert group_read["sample_id"]
    assert group_read["languages"] == len(comparison["pointwise"])
    assert group_read["contributions"] == comparison["new"]["input"]["sample"]["contributions"]
    first, second = group_read["branches"][:2]
    assert first["role"] == "baseline"
    assert first["loo"]["reliable"] is True
    assert first["comparison"] is None
    assert second["role"] == "alternative"
    assert second["loo"]["reliable"] is False
    assert second["comparison"]["paired_se"] == comparison["paired_se"]
    assert second["comparison"]["elpd_new_minus_old"] == comparison["elpd_new_minus_old"]
    assert second["comparison"]["new_loo"]["bad_pareto_k_count"] == 1
    assert "pointwise" not in second["comparison"]
    if partial:
        failed = group_read["branches"][-1]
        assert failed["status"] == "failed"
        assert failed["reason"] == "Synthetic third branch failure"
        assert failed["result"] is None
    with service.database.session() as session:
        record = service.research.owned(session, f.owner, f.research["id"])
        assert [service.research.plan_from_record(record, p["id"]) for p in plans] == plans
        delegation = record.payload["delegations"][-1]
        assert delegation["status"] == "delivering", delegation
        assert [r["result_handle"] for r in delegation["comparison_results"]] == [
            r["result_id"] for r in references
        ]
        if partial:
            from grammosaic.app.storage import TaskRow

            child = session.get(TaskRow, delegation["task_id"])
            branches = child.payload["comparison_delivery"]["branches"]
            assert [b["status"] for b in branches] == ["ready", "ready", "failed"]
            assert branches[-1]["reason"] == "Synthetic third branch failure"
    assert len(deliveries) == 1
    feedback(service.research, "run", run["id"], 1)
    assert len(deliveries) == 1  # Late result feedback cannot duplicate the delivery.


def test_freeze_distinct_outcomes_returns_owned_run_ready_inputs(frozen, monkeypatch):
    from grammosaic.app.relationships.comparison import FreezeObservations
    from grammosaic.app.relationships.contracts import AuthorizeRun
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.data.samples.analysis_wide import write_analysis_wide
    from grammosaic.data.samples.frozen_review import FrozenPreparationReader
    from grammosaic.errors import InvalidInputError, NotFoundError
    from grammosaic.modeling.methods import additive_service
    from tests.fixtures.measurements import adopt_frozen_materials
    from tests.fixtures.modeling.additive import fixture, slim

    f = frozen
    research = f.a.app.state.actions.research
    relationships = f.a.app.state.relationships
    relationships.executor = ManualQueue()
    dispatched = []
    monkeypatch.setattr(research.preparations, "dispatch", dispatched.append)
    monkeypatch.setattr(research.evidence, "measurements", lambda *args: None)
    monkeypatch.setattr(
        research,
        "exploration_assets",
        lambda: NS(
            id="synthetic",
            definition=lambda identifier: NS(
                bindings=[NS(source=NS(source=identifier.split(":", 1)[0]))],
                object_kind="language" if identifier.startswith("grambank:") else "society",
            ),
            connections=NS(profiles=lambda source: [{"collection_id": "EA"}]),
            source_details=lambda identifier: {"society_collections": ["EA"]},
        ),
    )
    source, catalog, _, _ = fixture(("nominal",))
    source.variables.insert(1, deepcopy(source.variables[0]))
    variables = ("grambank:Y", "grambank:second", "dplace:X")
    for variable, identity in zip(source.variables, variables, strict=True):
        variable.description.id = identity
        variable.source_reference.id = identity
        if identity == "dplace:X":
            codes = {"first": "a", "second": "b", "NA": "NA"}
            for category in variable.description.value_domain.categories:
                category.code = codes[category.code]
            for record in variable.records:
                record.code = codes[record.code]
        variable.interpretations = [default_interpretation(variable.description)]
    source.variables[1].records.pop(0)
    source.variables[1].records[0].code = "one"
    source.variables[1].records[0].value = "1"
    reader = slim(source, catalog, research_id=f.research["id"], execution_id="test-fixed")
    catalog.directory = f.catalog.directory
    catalog.id = reader.header.catalog_context_id
    ordinary = "fixed-source"
    write_analysis_wide(reader.header, reader.table, f.config.runtime_root / ordinary)
    monkeypatch.setattr(FrozenPreparationReader, "open", lambda *args, **kwargs: reader)
    monkeypatch.setattr(f.service, "_open", lambda *args: reader)
    monkeypatch.setattr(
        research.evidence, "cards", {identity: {"sha256": "synthetic"} for identity in variables}
    )
    materials = [
        dict(
            id="material:" + identity,
            name=identity,
            measurement={"id": identity, "sha256": "synthetic"},
            scope={"kind": "language" if identity.startswith("grambank:") else "society"},
        )
        for identity in variables
    ]
    with research.database.session() as session:
        record = research.owned(session, f.owner, f.research["id"])
        adopt_frozen_materials(
            session,
            record,
            materials,
            {variable.description.id: variable.description for variable in source.variables},
            {variable.description.id: variable.interpretations for variable in source.variables},
        )
        plans = []
        for index in range(2):
            definition = design_from_specification(specification())
            definition.pop("scope")
            definition.update(
                y_id=variables[index], parameters={"phylogeny": None, "spatial": None}
            )
            plans.append(
                WorkspacePlan(
                    id=f"fixed-{index}",
                    title=f"Outcome {index}",
                    version=1,
                    scope={},
                    variables=[materials[index], materials[-1]],
                    definition=definition,
                ).model_dump(mode="json")
            )
        for index, plan in enumerate(plans):
            plan["variables"] = deepcopy([materials[index], materials[-1]])
        record.payload = {**record.payload, "plans": plans, "materials": materials}
        session.commit()

    research_id = f.research["id"]
    with pytest.raises(InvalidInputError, match=f"data.wide_schema.*{f.payload['id']}"):
        research.frozen_plan_observations(f.owner, research_id, f.payload["id"])
    with pytest.raises(NotFoundError):
        research.frozen_plan_observations("other owner", research_id, f.payload["id"])
    with pytest.raises(NotFoundError):
        research.frozen_plan_observations(f.owner, research_id, "unknown-preparation")

    references = [{"plan_id": plan["id"], "expected_version": 1} for plan in plans]
    original_compare = f.a.post(
        f"/api/researches/{research_id}/plans/common-sample/start", json=op(plans=references)
    )
    assert original_compare.status_code == 409
    cmd = FreezeObservations(**op(plans=references))
    value = research.freeze_plan_observations(f.owner, research_id, cmd)
    assert research.freeze_plan_observations(f.owner, research_id, cmd) == value
    assert len(dispatched) == 1
    identity = value["preparation"]["id"]
    assert research.frozen_plan_observations(f.owner, research_id, identity)["sample_id"] is None
    with research.database.session() as session:
        row = session.get(PreparationRow, identity)
        row.status = "ready"
        row.payload = {
            **row.payload,
            "status": "ready",
            "source_preparation_id": reader.header.id,
            "preparation_id": reader.header.id,
            "catalog_context_id": catalog.id,
            "frozen_binding": reader.binding().model_dump(mode="json"),
        }
        row.binding = {**row.binding, "ordinary": ordinary, "catalog": str(catalog.directory)}
        session.commit()

    resume_common_sample(research.actions, identity, 1)
    read = research.frozen_plan_observations(f.owner, research_id, identity)
    assert read["error"] is None, read
    assert read["contributions"] == 14
    assert read["languages"] == 7
    assert [member["y_id"] for member in read["members"]] == list(variables[:2])
    assert len(relationships.executor.calls) == 2
    for member in read["members"]:
        job = member["input_job"]
        assert job["status"] == "queued"
        assert not job["run_requested"]
        relationships.work(job["id"], job["generation"])
    ready = research.frozen_plan_observations(f.owner, research_id, identity)
    for member in ready["members"]:
        job = member["input_job"]
        assert job["status"] == "ready", job
        routed = relationships.read_run_input(f.owner, research_id, job["id"], job["input_id"])
        assert routed.value["specification"]["y_id"] == member["y_id"]
        directory = relationships._path(routed.directory)
        meta = additive_service.read_input(directory, expected_input_id=job["input_id"])
        assert meta["fixed_observation_sample_id"] == read["sample_id"]
        with research.database.session() as session:
            queued, created = relationships.enqueue_in_session(
                session,
                f.owner,
                research_id,
                job["plan_id"],
                AuthorizeRun(
                    **op(
                        expected_revision=job["revision"],
                        input_job_id=job["id"],
                        input_id=job["input_id"],
                        authorized=True,
                    )
                ),
                kind="run",
                prepared_input=routed,
            )
            assert created and queued["input_id"] == job["input_id"]
            session.rollback()
    assert len(relationships.executor.calls) == 2
    with pytest.raises(NotFoundError):
        research.frozen_plan_observations("other owner", research_id, identity)

    with research.database.session() as session:
        original = session.get(PreparationRow, identity)
        session.add(
            PreparationRow(
                id="interrupted-fixed-group",
                owner_id=f.owner,
                research_id=research_id,
                status="ready",
                generation=1,
                payload={
                    **original.payload,
                    "analysis_input_job_id": None,
                    "comparison_input_job_ids": [],
                },
                binding={
                    "common_sample": {
                        name: value
                        for name, value in original.binding["common_sample"].items()
                        if name != "sample"
                    }
                },
            )
        )
        session.commit()
    research.preparations.recover()
    recovered = research.frozen_plan_observations(f.owner, research_id, "interrupted-fixed-group")
    assert recovered["error"] == "服务重启中断共同观察冻结，请重新提交方案。"
    assert research.frozen_plan_observations(f.owner, research_id, identity)["error"] is None
