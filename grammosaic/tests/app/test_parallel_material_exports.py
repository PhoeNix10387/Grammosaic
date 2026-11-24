"""Material files and comparison retain independent reading columns."""
# ruff: noqa: F401,F811

import json

from grammosaic.research.code_inputs import MaterialsInput, ObservationsInput, resolve_files
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.data.derived_preparation import derived_preparation
from tests.fixtures.data.preparation import sources
from tests.fixtures.material_exports import export  # noqa: F401
from tests.fixtures.parallel_materials import (
    adopt,
    duplicate,
    ok,
    scope,
    unknown_present,
)
from tests.fixtures.research_journey import native_journey as journey
from tests.fixtures.workspace import clients, create, op


def test_exports_keep_readings_and_deduplicate_original_context(journey, tmp_path, monkeypatch):
    f = journey
    original = adopt(f, "grambank:Y1")
    other = duplicate(f, original)
    unknown_present(f, other)
    import grammosaic.research.material_description as reader

    original_read = reader.read_material_population
    calls = []

    def counted(*args, **kwargs):
        calls.append(True)
        return original_read(*args, **kwargs)

    monkeypatch.setattr(reader, "read_material_population", counted)
    payload, manifests = export(f, tmp_path / "files", [original, other])
    assert len(calls) == 1
    columns = [original["id"], other["id"]]
    materials = payload["materials"]
    assert [v["column_id"] for v in materials["variables"]] == columns
    assert [v["variable_id"] for v in materials["variables"]] == ["grambank:Y1"] * 2
    assert len(materials["observations"]) == 8
    assert len(payload["context"]["objects"]) == 4
    assert payload["sample"]["sample_column_ids"] == columns
    assert payload["sample"]["sample_variables"] == ["grambank:Y1"] * 2
    assert payload["sample"]["counts"]["common_units"] == 2
    assert all(set(s["availability"]) == set(columns) for s in payload["sample"]["candidates"])
    assert all(set(s["values"]) == set(columns) for s in payload["sample"]["members"])
    assert manifests[0].provenance["variables"] == materials["variables"]
    source_dir = tmp_path / "source"
    resolve_files(
        f.service.research,
        f.owner,
        f.research["id"],
        [ObservationsInput(name="source", kind="observations", measurement_ids=["grambank:Y1"])],
        source_dir,
    )
    public = json.loads((source_dir / "source").read_text())
    assert len(public["observations"]) == 4
    assert sum(o["unit_usable"] for o in public["observations"]) == 4
    assert {o["column_id"] for o in public["observations"]} == {"grambank:Y1"}


def test_sample_duplicate_readings_preserve_mixed_weights(journey, tmp_path):
    f = journey
    y = adopt(f, "grambank:Y1")
    x = adopt(f, "dplace:X1")
    other = duplicate(f, x)
    baseline, _ = export(f, tmp_path / "baseline", [y, x])
    parallel, _ = export(f, tmp_path / "parallel", [y, x, other])
    assert parallel["sample"]["counts"] == baseline["sample"]["counts"]
    assert parallel["sample"]["counts"]["total_weight"] == 4
    assert [s["weight"] for s in parallel["sample"]["sample_sites"]] == [
        s["weight"] for s in baseline["sample"]["sample_sites"]
    ]


def test_comparison_retains_distinct_interpretations_and_scopes(journey):
    f = journey
    original = adopt(f, "grambank:Y1")
    other = duplicate(f, original)
    unknown_present(f, other)
    other = scope(f, other, {"kind": "language", "family_roots": ["lang0001", "lang0002"]})
    result = ok(
        f.a.post(
            f.root + "/exploration/compare",
            json={
                "left": {"variables": [original["id"]]},
                "right": {"variables": [other["id"]]},
            },
        )
    )
    assert result["left"]["sample_column_ids"] == [original["id"]]
    assert result["right"]["sample_column_ids"] == [other["id"]]
    for side, material in [("left", original), ("right", other)]:
        column = result[side]["columns"][0]
        assert column["column_id"] == material["id"]
        assert column["adoption"] == material["adoption"]
        assert column["scope"] == material["scope"]
    assert result["counts"]["left"] == 4
    assert result["counts"]["right"] == 1
    assert any(other["id"] in r["right_reasons"] for r in result["left_only"])
