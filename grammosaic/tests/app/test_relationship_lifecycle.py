"""One empty synthetic research traverses the public application lifecycle; never fits."""

from types import SimpleNamespace

import pytest

from tests.fixtures.data.derived_preparation import (
    derived_preparation as derived_preparation,  # noqa: F401
)
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.modeling.additive import reader_and_spec
from tests.fixtures.research_journey import journey as journey  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


@pytest.fixture(autouse=True)
def synthetic_source_stage(journey, monkeypatch):
    """Adapt retained synthetic sources; keep adopted values and numerical stages real."""
    from grammosaic.data.exploration.measurement_reading import load_measurement

    research = journey.service.research
    monkeypatch.setattr(
        research.evidence,
        "foundation",
        SimpleNamespace(definition=lambda identity: load_measurement(journey.assets, identity)),
        raising=False,
    )
    monkeypatch.setattr(
        journey.assets, "definition", research.evidence.foundation.definition, raising=False
    )

    def decisions(source, collection):
        _, matching = journey.assets.matching_profile(source, collection)
        return {
            "profile": {"profile_id": matching.id},
            "matches": [
                {
                    "society_object_id": row.society_object_key,
                    "language_object_id": row.language_object_key,
                    "state": row.state,
                }
                for row in matching.societies
            ],
        }

    from pathlib import Path

    from grammosaic.data.sources.database import SourceDatabase

    nodes = list(
        SourceDatabase(
            Path(journey.assets.manifest["data_root"]) / "databases/prepared/glottolog"
        ).records("languoids")
    )
    connections = SimpleNamespace(
        profiles=lambda source: [{"collection_id": "sample"}],
        objects=lambda keys: [{"collection_id": "sample"} for key in keys],
        decisions=decisions,
        classification_nodes=lambda: [
            {
                "glottocode": row["ID"],
                "name": row["sections"]["core"]["name"],
                "ancestors": row.get("ancestors", []),
                "parent_id": None,
            }
            for row in nodes
        ],
        areas=lambda: [{"Area": "A"}],
    )
    research.evidence.foundation.connections = connections
    monkeypatch.setattr(journey.assets, "connections", connections, raising=False)
    monkeypatch.setattr(
        journey.assets,
        "source_details",
        lambda identity: {"society_collections": ["sample"]},
        raising=False,
    )
    monkeypatch.setattr(research, "exploration_assets", lambda: journey.assets)

    def prepare_retained_sources(assets, identifiers, *, context_directory, **kwargs):
        from grammosaic.data.samples.analysis_wide import prepare_analysis_wide

        # Carry the application's frozen adoption and saved products unchanged into
        # the retained-source reader; FoundationData preparation has separate tests.
        assert assets is journey.assets
        header, table = prepare_analysis_wide(
            assets.manifest["data_root"],
            identifiers,
            catalog=journey.catalog,
            read_assets=assets,
            **kwargs,
        )
        return header, table, journey.catalog

    monkeypatch.setattr(
        "grammosaic.data.samples.foundation_preparation.prepare_foundation_wide",
        prepare_retained_sources,
    )


def bag_materials(study):
    materials = {material["id"]: material for material in study["materials"]}
    return [materials[identity] for identity in study["bag"]]


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("decomposition", [False, True])
def test_empty_study_transform_save_select_prepare_compile_run_report(journey, decomposition):
    f = journey
    assert f.research["bag"] == [] and f.research["plans"] == []
    variables = [
        {"id": identity, "sha256": f.variables.cards[identity]["sha256"]}
        for identity in ("grambank:Y1", "dplace:X1")
    ]
    study = ok(f.a.post(f.root + "/bag", json={"variables": variables}))
    assert [item["measurement"] for item in bag_materials(study)] == variables
    exploration = ok(f.a.post(f.root + "/exploration/read", json={"variables": study["bag"]}))
    assert exploration["total"] > 0
    language, society = bag_materials(study)
    transformed = ok(
        f.a.post(
            f.root + "/materials/transform",
            json=op(
                input_variable_ids=[society["id"]],
                method={"kind": "numeric", "function": "ln"},
            ),
        )
    )
    product = transformed["product"]
    derived = product["measurement"]
    assert ok(f.a.get(f.root))["plans"] == []
    saved = ok(f.a.get(f.root + "/transforms/" + derived["id"]))
    assert saved["observations"]
    import pytest

    from grammosaic.app.research.discussion_contracts import VariableReference
    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.errors import ConflictError

    reference = VariableReference(measurement=derived)
    frozen = freeze_reference(f.service.research, f.owner, f.research["id"], reference)
    assert frozen["value"] == derived
    current = ok(f.a.get(f.root))
    view = {**current["view"], "card": derived}
    viewed = ok(
        f.a.put(f.root + "/view", json=op(expected_version=current["view_version"], view=view))
    )
    assert viewed["view"]["card"] == derived
    another = ok(f.a.post("/api/researches", json=op(title="Other synthetic study")))
    with pytest.raises(ConflictError):
        freeze_reference(f.service.research, f.owner, another["id"], reference)
    _, template = reader_and_spec(["continuous"])
    definition = dict(
        y_id="grambank:Y1",
        y_codes={"Y1-0": 0, "Y1-1": 1},
        intercept_prior=template.intercept_prior.model_dump(mode="json"),
        parameters=template.parameters.model_dump(mode="json"),
        terms=[
            dict(
                variable_id=derived["id"],
                kind="continuous",
                representation_reason="Synthetic ln scale",
                unit=saved["definition"]["value_domain"]["unit"],
                scale={"kind": "language_weighted_sd"},
                prior={"center": 0.0, "sd": 1.0},
            )
        ],
    )
    if decomposition:
        definition["family_decomposition"] = dict(
            focal_variable_id=derived["id"], between_prior={"center": 0.0, "sd": 1.0}
        )
    plan = ok(
        f.a.post(
            f.root + "/plans",
            json=op(
                title="Synthetic adopted ln",
                variables=bag_materials(study)[:1],
                definition={
                    **definition,
                    "terms": [],
                    "family_decomposition": None,
                },
            ),
        )
    )
    scoped_y = ok(
        f.a.post(
            f.root + "/materials/scope",
            json=op(
                material_ids=[language["id"]],
                scope={
                    "kind": "language",
                    "family_roots": ["lang0001", "lang0002", "lang0003"],
                    "excluded_family_roots": [],
                },
            ),
        )
    )["materials"][0]
    refreshed = ok(f.a.get(f.root))["plans"]
    assert refreshed == [
        {
            **plan,
            "variables": [scoped_y],
            "scope": {
                **plan["scope"],
                "family_roots": scoped_y["scope"]["family_roots"],
                "excluded_family_roots": scoped_y["scope"]["excluded_family_roots"],
            },
            "version": plan["version"] + 1,
            "preparation_job_id": None,
            "analysis_plan_id": None,
        }
    ]
    plan = refreshed[0]
    adopted = ok(
        f.a.patch(
            f.root + "/plans/" + plan["id"],
            json=op(
                expected_version=plan["version"],
                variables=[scoped_y, transformed["material"]],
                definition=definition,
            ),
        )
    )
    path = f.root + "/plans/" + plan["id"]
    prepared = ok(f.a.post(path + "/prepare", json=op(expected_version=adopted["version"])))
    assert prepared["input"]["variables"] == ["grambank:Y1", derived["id"]]
    assert adopted["definition"]["terms"][0]["variable_id"] == derived["id"]
    preparations = f.service.research.preparations
    preparations._execute(prepared["id"], 1, f.assets)
    ready = ok(f.a.get(f.root + "/preparations/" + prepared["id"]))
    assert ready["status"] == "ready", ready
    preparation_delivery = ok(f.a.get(f.root))["delegations"][0]
    assert preparation_delivery["origin"] == "user_action"
    assert preparation_delivery["deliverable"] == "preparation_overview"
    assert preparation_delivery["status"] == "delivering"
    assert preparation_delivery["waiting"] is None
    assert preparation_delivery["preparation_job_id"] == prepared["id"]
    assert preparation_delivery["plan"]["id"] == adopted["id"]
    queued_delivery = [
        args[-1]
        for args in f.queued
        if isinstance(args, tuple)
        and isinstance(args[-1], dict)
        and args[-1].get("background_delivery")
    ]
    assert len(queued_delivery) == 1
    assert queued_delivery[0]["id"] == preparation_delivery["task_id"]
    assert queued_delivery[0]["delegation_id"] == preparation_delivery["id"]
    compiled = ok(
        f.a.post(path + "/compile", json=op(expected_version=ok(f.a.get(path))["version"]))
    )
    assert compiled["specification"]["terms"][0]["variable_id"] == derived["id"]
    relationships = f.root + "/relationships"
    started = ok(
        f.a.post(
            relationships + "/plans/" + compiled["id"] + "/start",
            json=op(expected_revision=compiled["revision"]),
        )
    )
    job = started["job"]
    f.service.work(job["id"], 1)
    job = ok(f.a.get(relationships + "/jobs/" + job["id"]))
    assert job["status"] == "ready", job
    measurement = ok(
        f.a.get(
            relationships + "/inputs/" + job["id"] + "/measurement",
            params={"input_id": job["input_id"], "variable_id": derived["id"]},
        )
    )
    assert measurement["variable"]["id"] == derived["id"]
    assert measurement["derivation"]["input_variable_ids"] == ["dplace:X1"]
    assert measurement["derivation"]["command"]["method"] == {"kind": "numeric", "function": "ln"}
    contributions = ok(
        f.a.post(
            relationships + "/inputs/" + job["id"] + "/contributions",
            json={"input_id": job["input_id"]},
        )
    )
    import math

    expected = {"s1": math.log(12.5), "s3": math.log(3), "s4": math.log(4)}
    assert {row["original_society_id"] for row in contributions["rows"]} == set(expected)
    for row in contributions["rows"]:
        assert row["values"][derived["id"]] == pytest.approx(expected[row["original_society_id"]])
    f.service.work(job["run_job_id"], 1)
    run = ok(f.a.get(relationships + "/jobs/" + job["run_job_id"]))
    assert run["status"] == "succeeded", run
    state = ok(f.a.get(f.root))
    result_delivery = next(
        item for item in state["delegations"] if item["deliverable"] == "analysis_result"
    )
    assert result_delivery["origin"] == "user_action"
    assert result_delivery["status"] == "delivering"
    assert result_delivery["waiting"] is None
    assert result_delivery["plan"]["id"] == adopted["id"]
    assert result_delivery["result"] == {
        "kind": "result",
        "result_handle": run["result_handle"],
        "input_id": run["input_id"],
        "content_result_id": run["content_result_id"],
        "contrast_index": None,
        "family_comparison": None,
        "category_difference_selection": None,
    }
    queued_delivery = [
        args[-1]
        for args in f.queued
        if isinstance(args, tuple)
        and isinstance(args[-1], dict)
        and args[-1].get("background_delivery")
    ]
    assert len(queued_delivery) == 2
    assert queued_delivery[-1]["id"] == result_delivery["task_id"]
    assert queued_delivery[-1]["delegation_id"] == result_delivery["id"]
    result = ok(
        f.a.get(
            relationships + "/results/" + run["result_handle"],
            params={"input_id": run["input_id"], "content_result_id": run["content_result_id"]},
        )
    )
    assert result["value"]["input"]["specification"]["terms"][0]["variable_id"] == derived["id"]
    assert result["value"]["input"]["sample"]["languages"] == 3
    if decomposition:
        assert result["value"]["family_decomposition"]["focal_variable_id"] == derived["id"]
        assert {
            row["estimand"] for row in result["value"]["family_decomposition"]["contrasts"]
        } == {"within_family", "between_family", "between_minus_within"}
    assert f.a.get(f.root + "/transforms/" + derived["id"]).json() == saved
    report = ok(f.a.post(f.root + "/report", json={"plan_id": plan["id"]}))
    from grammosaic.app.reports import read_report

    stored = read_report(f.service.research, f.owner, f.research["id"], report["id"])
    assert any(
        job.input_id == run["input_id"] and job.content_result_id == run["content_result_id"]
        for analysis in stored.materials.analyses
        for job in analysis.jobs
    )


def test_ordered_formula_product_reaches_formal_model_input(journey):
    """The shared draft and exact direct dependencies survive formal preparation."""
    import pytest

    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.tools.types import Invocation
    from grammosaic.research.objects import TransformMaterials

    f = journey
    originals = [
        {"id": identity, "sha256": f.variables.cards[identity]["sha256"]}
        for identity in ("grambank:Y1", "dplace:X1")
    ]
    study = ok(f.a.post(f.root + "/bag", json={"variables": originals}))
    language, society = bag_materials(study)
    first = ok(
        f.a.post(
            f.root + "/materials/transform",
            json=op(
                input_variable_ids=[society["id"]],
                method={"kind": "affine", "multiplier": 2, "offset": 1, "unit": "score"},
            ),
        )
    )
    affine = first["product"]["measurement"]
    draft = {
        "input_variable_ids": [society["id"], first["material"]["id"]],
        "method": {"kind": "formula", "expression": "x2 - x1", "unit": "score"},
    }
    # The assistant uses the same exact ordered materials as the workbench.
    tools = ResearchTools(f.service.research, f.config)
    from tests.fixtures.assistant.actions import start

    f.runtime = f.a.app.state.assistant
    task = start(f, "Execute the ordered formula; do not fit")
    f.runtime.store.write(task["id"], task["generation"], "progress", {}, status="running")
    ctx = Invocation(
        f.owner,
        f.research["id"],
        task["input"],
        task_id=task["id"],
        task_generation=task["generation"],
    )
    transformed = tools.material_transform(ctx, TransformMaterials(**op(**draft)))["value"]
    formula = transformed["product"]["measurement"]
    saved = ok(f.a.get(f.root + "/transforms/" + formula["id"]))
    assert saved["input_variable_ids"] == ["dplace:X1", affine["id"]]
    assert saved["source_variable_ids"] == ["dplace:X1"]
    assert [step["method"]["kind"] for step in saved["operation_chain"]] == ["formula"]
    upstream = ok(f.a.get(f.root + "/transforms/" + affine["id"]))
    assert [step["method"]["kind"] for step in upstream["operation_chain"]] == ["affine"]
    usable = next(row for row in saved["observations"] if row["status"] == "usable")
    inputs = usable["raw_record"]["inputs"]
    assert list(inputs) == ["dplace:X1", affine["id"]]
    affine_input = inputs[affine["id"]][0]
    assert "raw_record" not in affine_input
    upstream_row = next(
        row
        for row in upstream["observations"]
        if row["object_id"] == usable["object_id"] and row["status"] == "usable"
    )
    assert list(upstream_row["raw_record"]["inputs"]) == ["dplace:X1"]
    assert affine_input["value"] == upstream_row["value"]
    assert usable["value"] == pytest.approx(
        float(affine_input["value"]) - float(inputs["dplace:X1"][0]["value"])
    )
    _, template = reader_and_spec(["continuous"])
    plan = ok(
        f.a.post(
            f.root + "/plans",
            json=op(
                title="Ordered formula only",
                variables=bag_materials(study)[:1],
                definition={
                    "y_id": "grambank:Y1",
                    "y_codes": {"Y1-0": 0, "Y1-1": 1},
                    "intercept_prior": template.intercept_prior.model_dump(mode="json"),
                    "parameters": template.parameters.model_dump(mode="json"),
                },
            ),
        )
    )
    scoped_y = ok(
        f.a.post(
            f.root + "/materials/scope",
            json=op(
                material_ids=[language["id"]],
                scope={
                    "kind": "language",
                    "family_roots": ["lang0001", "lang0002", "lang0003"],
                    "excluded_family_roots": [],
                },
            ),
        )
    )["materials"][0]
    refreshed = ok(f.a.get(f.root))["plans"]
    assert refreshed == [
        {
            **plan,
            "variables": [scoped_y],
            "scope": {
                **plan["scope"],
                "family_roots": scoped_y["scope"]["family_roots"],
                "excluded_family_roots": scoped_y["scope"]["excluded_family_roots"],
            },
            "version": plan["version"] + 1,
            "preparation_job_id": None,
            "analysis_plan_id": None,
        }
    ]
    plan = refreshed[0]
    representation = {
        "kind": "continuous",
        "variable_id": formula["id"],
        "representation_reason": "Synthetic ordered formula",
        "unit": "score",
        "scale": {"kind": "language_weighted_sd"},
        "prior": {"center": 0, "sd": 1},
    }
    adopted = ok(
        f.a.patch(
            f.root + "/plans/" + plan["id"],
            json=op(
                expected_version=plan["version"],
                variables=[scoped_y, transformed["material"]],
                definition={**plan["definition"], "terms": [representation]},
            ),
        )
    )
    assert [v["variable_id"] for v in adopted["definition"]["terms"]] == [formula["id"]]
    path = f.root + "/plans/" + plan["id"]
    prepared = ok(f.a.post(path + "/prepare", json=op(expected_version=adopted["version"])))
    assert prepared["input"]["variables"] == ["grambank:Y1", formula["id"]]
    f.service.research.preparations._execute(prepared["id"], 1, f.assets)
    assert ok(f.a.get(f.root + "/preparations/" + prepared["id"]))["status"] == "ready"
    compiled = ok(
        f.a.post(path + "/compile", json=op(expected_version=ok(f.a.get(path))["version"]))
    )
    relationships = f.root + "/relationships"
    started = ok(
        f.a.post(
            relationships + "/plans/" + compiled["id"] + "/start",
            json=op(expected_revision=compiled["revision"]),
        )
    )
    f.service.work(started["job"]["id"], 1)
    job = ok(f.a.get(relationships + "/jobs/" + started["job"]["id"]))
    assert job["status"] == "ready", job
    contributions = ok(
        f.a.post(
            relationships + "/inputs/" + job["id"] + "/contributions",
            json={"input_id": job["input_id"]},
        )
    )
    assert {
        row["original_society_id"]: row["values"][formula["id"]] for row in contributions["rows"]
    } == pytest.approx({"s1": 13.5, "s3": 4, "s4": 5})
    assert ok(f.a.get(f.root + "/transforms/" + formula["id"])) == saved


@pytest.mark.parametrize("kind", ["nominal", "ordinal"])
def test_category_decomposition_materials_to_result_and_report(journey, kind):
    """Real public state transitions; original synthetic categories, no numerical fit."""
    f = journey
    variables = [
        {"id": identity, "sha256": f.variables.cards[identity]["sha256"]}
        for identity in ("grambank:Y1", "dplace:Xcat")
    ]
    study = ok(f.a.post(f.root + "/bag", json={"variables": variables}))
    exploration = ok(f.a.post(f.root + "/exploration/read", json={"variables": study["bag"][:1]}))
    assert exploration["total"] > 0
    term = dict(
        variable_id="dplace:Xcat",
        kind=kind,
        code_ids=["cat-0", "cat-1", "cat-2"],
        prior={"pairwise_log_odds_sd": 0.8},
        representation_reason="Synthetic published categories; explicit order only for ordinal",
    )
    if kind == "ordinal":
        term["ordered_code_ids"] = ["cat-2", "cat-0", "cat-1"]
    definition = dict(
        y_id="grambank:Y1",
        y_codes={"Y1-0": 0, "Y1-1": 1},
        society_collection_id="sample",
        terms=[term],
        parameters=reader_and_spec(["nominal"])[1].parameters.model_dump(mode="json"),
        family_decomposition={
            "focal_variable_id": "dplace:Xcat",
            "between_prior": {"pairwise_log_odds_sd": 1.2},
        },
    )
    plan = ok(
        f.a.post(
            f.root + "/plans",
            json=op(
                title="Synthetic category decomposition",
                variables=bag_materials(study),
                definition=definition,
            ),
        )
    )
    path = f.root + "/plans/" + plan["id"]
    prep = ok(f.a.post(path + "/prepare", json=op(expected_version=plan["version"])))
    f.service.research.preparations._execute(prep["id"], 1, f.assets)
    assert ok(f.a.get(f.root + "/preparations/" + prep["id"]))["status"] == "ready"
    compiled = ok(
        f.a.post(path + "/compile", json=op(expected_version=ok(f.a.get(path))["version"]))
    )
    assert (
        compiled["specification"]["family_decomposition"]
        == plan["definition"]["family_decomposition"]
    )
    relationships = f.root + "/relationships"
    started = ok(
        f.a.post(
            relationships + "/plans/" + compiled["id"] + "/start",
            json=op(expected_revision=compiled["revision"]),
        )
    )
    f.service.work(started["job"]["id"], 1)
    job = ok(f.a.get(relationships + "/jobs/" + started["job"]["id"]))
    assert job["status"] == "ready", job
    f.service.work(job["run_job_id"], 1)
    run = ok(f.a.get(relationships + "/jobs/" + job["run_job_id"]))
    assert run["status"] == "succeeded", run
    value = ok(
        f.a.get(
            relationships + "/results/" + run["result_handle"],
            params={"input_id": run["input_id"], "content_result_id": run["content_result_id"]},
        )
    )["value"]
    decomposition = value["family_decomposition"]
    assert decomposition["kind"] == kind
    assert len(decomposition["contrasts"]) == 18  # Six directions × three estimands.
    assert not value["contrasts"]  # No misleading undecomposed relationship.
    assert len([p for p in value["parameters"] if p["code_id"]]) == 6
    assert len(decomposition["reference_language_keys"]) == 4
    state = ok(f.a.get(f.root))
    delivery = next(d for d in state["delegations"] if d["deliverable"] == "analysis_result")
    assert delivery["result"]["content_result_id"] == run["content_result_id"]
    assert delivery["status"] == "delivering"
    report = ok(f.a.post(f.root + "/report", json={"plan_id": plan["id"]}))
    assert "组间减组内" in report["html"] and "原始系数" in report["html"]
    from grammosaic.app.reports import read_report

    stored = read_report(f.service.research, f.owner, f.research["id"], report["id"])
    assert any(
        job.input_id == run["input_id"] and job.content_result_id == run["content_result_id"]
        for analysis in stored.materials.analyses
        for job in analysis.jobs
    )
