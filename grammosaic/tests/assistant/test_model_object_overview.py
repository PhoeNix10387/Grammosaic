"""Model directories preserve scientific distinctions independently of UI layout."""

from copy import deepcopy

from grammosaic.assistant.tasks.context import model_object_overview


def plan(identity, *, material="material", scope=None, categories=None, adoption=None):
    return {
        "id": identity,
        "variables": [
            {
                "id": "measurement",
                "material_id": material,
                "measurement": {"id": "measurement", "sha256": "frozen"},
                "scope": scope,
                "adoption": adoption,
                "role": "x",
                "categories": categories or [{"label": "present", "event": 1}],
            }
        ],
        "scope": scope,
        "model": {"parameters": {"spatial": {"range_km": 1000}}},
        "choice_reasons": [{"reason": "Scientific choice", "evidence_refs": ["saved-reading"]}],
        "read": {
            "definition": {
                "tool": "workspace.plan.read",
                "arguments": {
                    "plan_id": identity,
                    "part": "definition",
                },
            }
        },
    }


def test_equal_meanings_shared_but_ranges_adoptions_and_frozen_content_remain_distinct():
    first = plan("first")
    repeated = plan("second")
    repeated["variables"][0]["role"] = "y"
    different_content = plan("frozen")
    different_content["variables"][0]["measurement"]["sha256"] = "different"
    different_codes = plan("codes")
    different_codes["variables"][0]["included_codes"] = ["different-code"]
    state = {
        "plans": [
            first,
            repeated,
            plan("range", scope={"family_roots": ["family"]}),
            plan("material", material="another"),
            plan("adoption", adoption={"interpretations": ["corrected"]}),
            different_content,
            different_codes,
            plan("event", categories=[{"label": "present", "event": 0}]),
        ]
    }
    original = deepcopy(state)
    result = model_object_overview(state)
    assert len(result["plans"]) == 8
    assert (
        result["plans"][1]["variables"][0]["categories_ref"] == "#/plans/0/variables/0/categories"
    )
    assert result["plans"][1]["variables"][0]["role"] == "y"
    for item in result["plans"][2:]:
        assert "categories" in item["variables"][0]
    assert result["plans"][1]["model_ref"] == "#/plans/0/model"
    assert result["plans"][0]["choice_reasons_read"] == first["read"]["definition"]
    assert state == original


def test_product_meaning_missingness_and_scope_survive_manifest_projection():
    product = {
        "measurement": {"id": "derived:one", "sha256": "exact"},
        "name": "Derived",
        "input_variable_ids": ["source"],
        "method": {
            "kind": "code",
            "run_id": "run",
            "artifact_sha256": "artifact",
            "coverage": "full",
            "anchor": {"file": "csv", "variable_id": "source"},
            "inputs": [
                {
                    "file": "csv",
                    "sha256": "bytes",
                    "variable_ids": ["source"],
                    "material_ids": ["material"],
                    "query": {"family_roots": ["family"]},
                }
            ],
        },
        "read": {"tool": "workspace.transform.read", "arguments": {"variable_id": "derived:one"}},
    }
    saved = {
        "definition": {
            "definition": "Union when either source is present; null stays unknown",
            "object_kind": "language",
            "observation_unit": "language",
            "value_domain": {"missing_markers": [None], "categories": [{"code": 1}]},
            "derivation": {
                "inputs": [{"id": "source", "digest": "exact-source"}],
                "input_interpretations": {"source": [{"id": "reading", "digest": "adopted"}]},
                "parameters": {"science_facts": {"basis": "code_author_declaration"}},
            },
        },
        "command": {"scope": {"excluded_family_roots": ["excluded"]}},
        "interpretation": {"statement": "Missing inputs do not establish absence"},
        "fixed_parameters": {"missing": "retain"},
        "estimation_status": "not_applicable",
        "estimation_object_count": None,
        "application_object_count": 12,
        "counts": {"usable": 10, "missing": 2},
    }
    state = {
        "plans": [],
        "products": [
            product,
            {**deepcopy(product), "measurement": {"id": "derived:two", "sha256": "different"}},
        ],
    }
    original = deepcopy(state)
    result = model_object_overview(state, {"derived:one": saved})
    projected = result["products"][0]
    assert projected["method"] == {
        "kind": "code",
        "coverage": "full",
        "anchor_variable_id": "source",
    }
    assert projected["input_scopes"][0]["query"] == {"family_roots": ["family"]}
    assert projected["meaning"]["definition"] == saved["definition"]["definition"]
    assert projected["meaning"]["fixed_parameters"] == {"missing": "retain"}
    assert projected["meaning"]["input_measurements"][0]["digest"] == "exact-source"
    assert projected["meaning"]["application_object_count"] == 12
    assert projected["meaning"]["membership_read"]["arguments"]["reading"] == "product"
    assert result["products"][1]["read"] == product["read"]
    assert "meaning" not in result["products"][1]
    assert state == original


def test_reordering_rebuilds_local_references_without_a_stale_target():
    state = {"plans": [plan("a"), plan("b"), plan("c")]}
    for plans in (state["plans"], state["plans"][::-1], state["plans"][1:]):
        result = model_object_overview({"plans": plans})
        assert result["plans"][0]["variables"][0]["categories"]
        for value in result["plans"][1:]:
            assert value["variables"][0]["categories_ref"] == "#/plans/0/variables/0/categories"
        assert result["plans"][0]["id"] == plans[0]["id"]


def test_context_delta_preserves_expert_change_and_rebuilds_shared_references():
    from types import SimpleNamespace

    from grammosaic.assistant.tasks.session import SessionPrompt
    from tests.fixtures.assistant.native import current_frame

    original = {"plans": [plan("a"), plan("b"), plan("c")]}
    initial = model_object_overview(original)
    surface = SessionPrompt({"research_state": initial}, [], SimpleNamespace(catalogue=lambda: []))
    opening = surface.messages("", [], [])
    revised = deepcopy(original)
    revised["plans"] = revised["plans"][::-1]
    revised["plans"][0]["variables"][0]["scope"] = {"excluded_family_roots": ["corrected"]}
    expected = model_object_overview(revised)
    surface.frame["research_state"] = expected
    continued = surface.messages("", [], [])
    assert continued[: len(opening)] == opening
    actual = current_frame(continued)["research_state"]
    assert actual == expected
    assert actual["plans"][0]["variables"][0]["scope"] == {"excluded_family_roots": ["corrected"]}
    assert original["plans"][0]["id"] == "a"


def test_product_meanings_queries_scientific_columns_once_and_keeps_null_members():
    import json
    from types import SimpleNamespace

    from sqlalchemy import create_engine, event, text
    from sqlalchemy.orm import Session

    from grammosaic.research.reading import product_meanings

    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE workspace_transforms "
                "(variable_id TEXT, research_id TEXT, payload JSON)"
            )
        )
        for identity, members in (("one", None), ("two", [])):
            connection.execute(
                text("INSERT INTO workspace_transforms VALUES (:id, 'study', :payload)"),
                {
                    "id": identity,
                    "payload": json.dumps(
                        {
                            "definition": {"definition": "Scientific meaning"},
                            "interpretation": {"statement": "Missing stays unknown"},
                            "command": {
                                "scope": {"family_roots": ["family"]},
                                "method": {"inputs": ["manifest"]},
                            },
                            "estimation_status": "not_applicable",
                            "fixed_parameters": {"missing": "retain"},
                            "counts": {"usable": 1},
                            "estimation_members": members,
                            "application_members": ["object"],
                            "observations": ["never selected"],
                        }
                    ),
                },
            )
    queries = []
    event.listen(
        engine,
        "before_cursor_execute",
        lambda conn, cursor, statement, parameters, context, many: queries.append(statement),
    )
    service = SimpleNamespace(database=SimpleNamespace(session=lambda: Session(engine)))
    result = product_meanings(service, "study", ["one", "two"])
    assert len(queries) == 1
    assert "$.observations" not in queries[0]
    assert "$.command.method" not in queries[0]
    assert result["one"]["estimation_object_count"] is None
    assert result["two"]["estimation_object_count"] == 0
    assert result["one"]["application_object_count"] == 1
    assert result["one"]["command"] == {"scope": {"family_roots": ["family"]}}
    assert result["one"]["fixed_parameters"] == {"missing": "retain"}
    engine.dispose()
