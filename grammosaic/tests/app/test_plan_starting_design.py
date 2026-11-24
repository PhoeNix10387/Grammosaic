"""Adoption prepares one executable design without fitting or model calls."""

from types import SimpleNamespace

from grammosaic.app.relationships.defaults import design_defaults
from grammosaic.data.measurements.models import Category
from grammosaic.data.measurements.semantics import default_interpretation
from grammosaic.data.measurements.store import content_reference
from grammosaic.research.measurement_interpretations import SourceMeasurementReading
from grammosaic.research.objects import PlanDefinition, method_readiness
from grammosaic.research.plan_defaults import adopt_starting_design
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.measurements import definition as synthetic_definition
from tests.fixtures.measurements import install_definitions
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op, plan_content, publish_trial, seed_trial


def card(identity, codes, *, numeric=False):
    measurement = synthetic_definition(
        identity, kind="language" if identity.startswith(("grambank:", "wals:")) else "society"
    )
    measurement.value_domain.categories = [
        Category(code=code["ID"], label=code.get("Name", code["ID"])) for code in codes
    ]
    if numeric:
        measurement.value_domain.declared_scale = "continuous"
        measurement.value_domain.unit = "years"
    interpretation = default_interpretation(measurement)
    for rule in interpretation.category_rules:
        rule.semantic = "substantive"
    return SourceMeasurementReading(
        measurement=measurement,
        measurement_ref=content_reference(measurement),
        interpretations=[interpretation],
        interpretation_refs=[content_reference(interpretation)],
    )


def test_adoption_keeps_explicit_empty_x_and_disabled_blocks():
    cards = [
        card("grambank:Y", [{"ID": "Y-0", "Name": "0"}, {"ID": "Y-1", "Name": "1"}]),
        card("dplace:original", [{"ID": "a"}, {"ID": "b"}]),
        card("dplace:derived_saved", [], numeric=True),
    ]
    definition = adopt_starting_design(
        PlanDefinition(y_id="grambank:Y", society_collection_id="EA"),
        [c.measurement.id for c in cards],
        lambda identities: [c for c in cards if c.measurement.id in identities],
    )
    assert definition.y_codes == {"Y-0": 0, "Y-1": 1}
    assert definition.parameters.model_dump() == {"phylogeny": None, "spatial": None}
    assert definition.terms == []
    assert method_readiness(definition)["complete"]
    assert (
        adopt_starting_design(
            definition, [c.measurement.id for c in cards], lambda _: []
        ).model_dump()
        == definition.model_dump()
    )


def test_multicategory_y_requires_researchers_event_and_keeps_user_parameters():
    y = card(
        "wals:Y",
        [{"ID": "one", "Name": "1"}, {"ID": "two", "Name": "2"}, {"ID": "zero", "Name": "0"}],
    )
    definition = adopt_starting_design(
        PlanDefinition(
            y_id=y.measurement.id,
            parameters={"phylogeny": {"sigma": 2, "probability": 0.05}},
            intercept_prior={"center": -0.4},
        ),
        [y.measurement.id],
        lambda _: [y],
    )
    assert definition.y_codes == {}
    assert definition.parameters.phylogeny.sigma == 2
    assert definition.intercept_prior.center == -0.4
    assert definition.intercept_prior.sd == 1.5
    assert not method_readiness(definition)["complete"]


def test_explicit_representation_event_order_and_priors_remain_adopted():
    definition = PlanDefinition(
        y_id="grambank:Y",
        y_codes={"Y-0": 1, "Y-1": 0},
        terms=[
            dict(
                variable_id="dplace:X",
                kind="ordinal",
                code_ids=["a", "b"],
                ordered_code_ids=["b", "a"],
                prior={"pairwise_log_odds_sd": 0.7},
            )
        ],
    )
    adopted = adopt_starting_design(definition, ["grambank:Y", "dplace:X"], lambda _: [])
    assert adopted.terms == definition.terms
    assert adopted.y_codes == definition.y_codes


def test_saved_trial_materials_independently_populate_the_same_plan(frozen, monkeypatch):
    f = frozen
    service = f.a.app.state.relationships.research
    monkeypatch.setattr(service.evidence, "measurements", lambda values: None)
    monkeypatch.setattr(
        service.evidence, "card", lambda identity: {"parameter": {"Name": identity}, "codes": []}
    )
    descriptions = {v.description.id: v.description for v in f.source.variables}
    install_definitions(service, monkeypatch, descriptions)
    monkeypatch.setattr(
        service.preparations.assets,
        "ready",
        lambda: SimpleNamespace(
            variables=lambda identities: [descriptions[identity] for identity in identities],
        ),
    )
    root = f"/api/researches/{f.research['id']}"
    response = f.a.post(root + "/plans", json=op(title="Common plan"))
    assert response.status_code == 200, response.text
    plan = response.json()
    variables = [{"id": identity, "sha256": "synthetic-original"} for identity in descriptions]
    selected = f.a.post(root + "/bag", json={"variables": variables})
    assert selected.status_code == 200, selected.text
    trial = seed_trial(
        f.a,
        root,
        variables=[
            {**value, "source_material_id": value["id"]} for value in selected.json()["materials"]
        ],
    )
    published = publish_trial(f.a, root, trial)
    assert published["plans"] == [plan]
    response = f.a.patch(
        root + "/plans/" + plan["id"],
        json=op(
            expected_version=plan["version"],
            **plan_content(
                plan,
                variables=published["materials"],
                definition={**plan["definition"], "y_id": "grambank:Y"},
            ),
        ),
    )
    assert response.status_code == 200, response.text
    adopted = f.a.get(root + "/plans/" + plan["id"]).json()
    assert adopted["id"] == plan["id"]
    assert [t["variable_id"] for t in adopted["definition"]["terms"]] == ["dplace:X"]
    assert adopted["definition"]["parameters"] == {"phylogeny": None, "spatial": None}
    assert (
        adopted["definition"]["intercept_prior"] == design_defaults().intercept_prior.model_dump()
    )
    assert f.a.get(root).json()["trial"] == trial
    # A saved removal followed by reopening/re-adding the same shelf material
    # adopts the authoritative starting representation again.
    retained = [v for v in adopted["variables"] if v["measurement"]["id"] != "dplace:X"]
    removed_response = f.a.patch(
        root + "/plans/" + plan["id"],
        json=op(expected_version=adopted["version"], **plan_content(adopted, variables=retained)),
    )
    assert removed_response.status_code == 200, removed_response.text
    removed = f.a.get(root + "/plans/" + plan["id"]).json()
    assert removed["definition"]["terms"] == []
    restored_response = f.a.patch(
        root + "/plans/" + plan["id"],
        json=op(
            expected_version=removed["version"],
            **plan_content(removed, variables=adopted["variables"]),
        ),
    )
    assert restored_response.status_code == 200, restored_response.text
    assert restored_response.json()["definition"]["terms"] == adopted["definition"]["terms"]


def test_only_newly_added_x_materials_receive_a_starting_term():
    x = card("dplace:X", [{"ID": "a"}, {"ID": "b"}])
    initial = PlanDefinition()
    adopted = adopt_starting_design(
        initial, [x.measurement.id], lambda _: [x], newly_added=[x.measurement.id]
    )
    assert adopted.terms[0].variable_id == x.measurement.id
    adopted.terms = []
    saved = adopt_starting_design(adopted, [x.measurement.id], lambda _: [])
    assert saved.terms == []


def test_starting_categories_honor_selected_two_of_three():
    y = card(
        "grambank:Y",
        [{"ID": "zero", "Name": "0"}, {"ID": "one", "Name": "1"}, {"ID": "other", "Name": "2"}],
    )
    x = card("dplace:X", [{"ID": "a"}, {"ID": "b"}, {"ID": "c"}])
    readings = [y, x]
    initial = PlanDefinition(y_id=y.measurement.id)
    unchanged = adopt_starting_design(
        initial,
        [v.measurement.id for v in readings],
        lambda _: readings,
        newly_added=[x.measurement.id],
    )
    assert unchanged.y_codes == {}
    assert unchanged.terms[0].code_ids == ["a", "b", "c"]
    selected = adopt_starting_design(
        initial,
        [v.measurement.id for v in readings],
        lambda _: readings,
        newly_added=[x.measurement.id],
        category_selections={y.measurement.id: ["zero", "one"], x.measurement.id: ["a", "c"]},
    )
    assert selected.y_codes == {"zero": 0, "one": 1}
    assert selected.terms[0].code_ids == ["a", "c"]
