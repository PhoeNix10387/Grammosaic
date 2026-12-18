"""Model directories preserve scientific distinctions independently of UI layout."""

from copy import deepcopy

from grammosaic.assistant.tasks.context import model_object_overview


def product(identity, *, material="material", scope=None, digest="original"):
    return {
        "measurement": {"id": identity, "sha256": identity + "-hash"},
        "method": {"kind": "code", "inputs": [{"material_ids": [material], "query": scope}]},
        "input_variable_ids": ["x"],
    }, {
        "command": {"scope": scope},
        "definition": {
            "derivation": {
                "inputs": [{"id": "x", "digest": digest}],
                "input_interpretations": {"x": [{"sha256": "original"}]},
            },
            "value_domain": {"codes": ["one", "two"]},
        },
    }


def overview(inputs):
    products, meanings = zip(*inputs, strict=True)
    return model_object_overview(
        {"products": list(products)}, {p["measurement"]["id"]: m for p, m in inputs}
    )


def test_directory_shares_equal_fields_but_not_versions_scope_or_adoptions():
    inputs = [
        product("a"),
        product("b"),
        product("c", material="another"),
        product("d", scope={"areas": ["A"]}),
        product("e", digest="changed"),
        product("f"),
        product("g"),
    ]
    inputs[5][1]["definition"]["derivation"]["input_interpretations"]["x"][0]["sha256"] = (
        "corrected"
    )
    inputs[6][1]["definition"]["value_domain"]["codes"].reverse()
    original = deepcopy(inputs)
    a, b, c, d, e, f, g = overview(inputs)["products"]
    assert a["measurement"] != b["measurement"]
    assert b["input_scopes_ref"] == "#/products/0/input_scopes"
    assert "input_scopes" in c and "input_scopes" in d
    assert b["meaning"]["input_measurements_ref"] == "#/products/0/meaning/input_measurements"
    assert e["meaning"]["input_measurements"][0]["digest"] == "changed"
    assert f["meaning"]["input_interpretations"]["x"][0]["sha256"] == "corrected"
    assert g["meaning"]["value_domain"]["codes"] == ["two", "one"]
    assert inputs == original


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
    inputs = [product(k) for k in "abc"]
    for items in (inputs, inputs[::-1], inputs[1:]):
        values = overview(items)["products"]
        assert values[0]["measurement"] == items[0][0]["measurement"]
        assert values[0]["meaning"]["value_domain"]
        for value in values[1:]:
            assert value["meaning"]["value_domain_ref"] == "#/products/0/meaning/value_domain"


def test_context_delta_preserves_expert_change_and_rebuilds_shared_references():
    from types import SimpleNamespace

    from grammosaic.assistant.tasks.session import SessionPrompt
    from tests.fixtures.assistant.native import current_frame

    original = [product(k) for k in "abc"]
    initial = overview(original)
    surface = SessionPrompt({"research_state": initial}, [], SimpleNamespace(catalogue=lambda: []))
    opening = surface.messages("", [], [])
    revised = deepcopy(original[::-1])
    revised[0][1]["command"]["scope"] = {"excluded_family_roots": ["corrected"]}
    expected = overview(revised)
    surface.frame["research_state"] = expected
    continued = surface.messages("", [], [])
    assert continued[: len(opening)] == opening
    actual = current_frame(continued)["research_state"]
    assert actual == expected
    assert actual["products"][0]["meaning"]["estimation_scope"] == {
        "excluded_family_roots": ["corrected"]
    }
    assert original[0][0]["measurement"]["id"] == "a"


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
