"""Consumer contracts for the geographic Area tools, using isolated source fixtures."""

import csv
import json
from decimal import Decimal
from pathlib import Path

import pytest
from research_data.cli import main
from research_data.linking import geographic_areas as geography
from research_data.tools import TOOL_DEFINITIONS, call_tool, data_read
from test_geographic_areas import synthetic as synthetic

DATABASE = "geographic-areas"


@pytest.fixture
def prepared(synthetic, tmp_path):
    root, _, areas = synthetic
    areas[:] = [{"Area": a, "Definition": a + " definition"} for a in ["West", "East", "North"]]
    return geography.prepare(root, tmp_path / "association", seed=42), root


def invoke(path, name="data_read", **arguments):
    result = call_tool(name, {"database": DATABASE, **arguments}, path=path)
    assert result["ok"], result
    assert result["source"]["database"] == DATABASE
    json.dumps(result, allow_nan=False)
    return result


def test_selected_object_read_decodes_only_requested_records(prepared, monkeypatch):
    path, _ = prepared
    rows = invoke(path, form="objects", mode="full")["rows"]
    chosen = [rows[-1]["object_id"], rows[0]["object_id"]]
    decoded = []
    original = geography._decode

    def track(data):
        row = original(data)
        decoded.append(row["object_id"])
        return row

    monkeypatch.setattr(geography, "_decode", track)
    selected = invoke(path, form="objects", mode="full", object_ids=chosen)
    assert selected["rows"] == [rows[0], rows[-1]]
    assert decoded == chosen[::-1]


def test_catalog_query_pagination_keeps_source_collection_and_query(prepared):
    path, _ = prepared
    first = invoke(
        path,
        "data_catalog",
        kind="objects",
        source="dplace",
        society_collection_id="collection",
        query="same1234",
        limit=1,
    )
    assert first["total"] == 2
    assert len(first["items"]) == 1
    continuation = first["read_again"]
    second = call_tool(continuation["tool"], continuation["arguments"], path=path)
    assert second["ok"], second
    assert second["total"] == 2 and second["read_again"] is None
    assert {r["source_id"] for r in first["items"] + second["items"]} == {"one", "two"}
    assert all(
        r["source"] == "dplace" and r["collection_id"] == "collection"
        for r in first["items"] + second["items"]
    )
    assert (
        invoke(path, "data_catalog", kind="objects", query="no such source object")["items"] == []
    )
    assert invoke(path, "data_catalog", kind="datasets")["items"]
    assert {r["Area"] for r in invoke(path, "data_catalog", kind="areas")["items"]} == {
        "West",
        "East",
        "North",
    }


def test_object_status_assignment_detail_and_selected_overview(prepared):
    path, _ = prepared
    result = invoke(path, form="objects", mode="full")
    rows = {r["source_id"]: r for r in result["rows"]}
    assert len(rows) == 12
    assert rows["retained"]["source_area"] == rows["retained"]["area"] == "West"
    assert rows["retained"]["coordinate_status"] == "missing"
    assert rows["retained"]["assignment_method"] == "source_area"
    assert rows["near-east"]["assignment_method"] == "nearest_reference_point"
    assert rows["missing"]["area"] is None
    assert rows["missing"]["coordinate_status"] == "missing"
    assert rows["invalid-lat"]["coordinate_status"] == "invalid"
    assert rows["tie-a"]["reference_id"] == rows["tie-b"]["reference_id"]
    detail = invoke(path, "data_describe", kind="object", identifier=rows["tie-a"]["object_id"])[
        "data"
    ]
    assert detail["object"] == rows["tie-a"]
    assert detail["reference_point"]["area"] == rows["tie-a"]["area"]
    assert {r["area"] for r in detail["tied_reference_points"]} == {"West", "East"}
    assert {r["distance_km"] for r in detail["tied_reference_points"]} == {rows["tie-a"]["distance_km"]}
    reference = detail["reference_point"].copy()
    assert reference.pop("distance_km") == rows["tie-a"]["distance_km"]
    assert (
        invoke(
            path,
            "data_describe",
            kind="reference",
            identifier=reference["reference_id"],
        )["data"]
        == reference
    )
    assert invoke(
        path,
        form="reference_points",
        reference_ids=[reference["reference_id"]],
        mode="full",
    )["rows"] == [reference]
    assert invoke(path, "data_describe", kind="area", identifier="West")["data"]["Area"] == "West"
    assert invoke(path, "data_describe", kind="source")["data"]
    assert invoke(path, "data_describe", kind="method")["data"]
    selected = [rows[k]["object_id"] for k in ["retained", "near-east", "missing"]]
    overview = invoke(path, form="objects", object_ids=selected)
    assert "rows" not in overview and overview["row_count"] == 3
    assert overview["summary"]["assigned_count"] == 2
    assert overview["summary"]["unassigned_count"] == 1
    assert overview["summary"]["coordinate_status_counts"] == {"missing": 2, "valid": 1}
    preview = invoke(path, form="objects", object_ids=selected, mode="preview", limit=1)
    assert len(preview["rows"]) == 1 and preview["row_count"] == 3
    assert (
        len(
            invoke(
                path,
                form="objects",
                source="dplace",
                collection_ids=["collection"],
                mode="full",
            )["rows"]
        )
        == 2
    )


@pytest.mark.parametrize(
    "arguments",
    [
        {"form": "objects", "object_ids": ["missing-object"]},
        {"form": "objects", "collection_ids": ["nonexistent"]},
        {"form": "objects", "collection_ids": ["collection", "nonexistent"]},
        {"form": "reference_points", "reference_ids": ["missing-reference"]},
        {"form": "objects", "source": "edge"},
        {"form": "objects", "variable_ids": ["irrelevant"]},
        {"form": "objects", "reference_ids": ["irrelevant"]},
        {"form": "reference_points", "source": "autotyp"},
        {"form": "areas", "collection_ids": ["collection"]},
        {"form": "objects", "include_excluded": True},
    ],
)
def test_invalid_ids_and_irrelevant_filters_fail_explicitly(prepared, arguments):
    path, _ = prepared
    result = call_tool("data_read", {"database": DATABASE, **arguments}, path=path)
    assert not result["ok"], result
    assert result["error"]["code"] == "invalid_request"


def test_empty_and_projected_results_keep_schema(prepared):
    path, _ = prepared
    populated = invoke(path, form="objects", mode="full")
    empty = invoke(path, form="objects", collection_ids=[], mode="full")
    assert empty["rows"] == [] and empty["columns"] == populated["columns"]
    fields = ["object_id", "area", "latitude"]
    selected = invoke(path, form="objects", columns=fields, mode="full")
    assert [c["field"] for c in selected["columns"]] == fields
    assert all(set(row) == set(fields) for row in selected["rows"])
    assert invoke(path, form="areas", mode="full")["rows"] == [
        {"Area": a, "Definition": a + " definition"} for a in ["West", "East", "North"]
    ]


def test_object_filters_validate_before_intersection_and_projection(prepared):
    path, _ = prepared
    catalog = call_tool(
        "data_catalog",
        {"database": DATABASE, "kind": "objects", "society_collection_id": "typo"},
        path=path,
    )
    assert catalog["error"]["code"] == "invalid_request"
    with geography.open_geographic_areas(path=path) as reader:
        chosen = next(reader.objects(source="autotyp"))["object_id"]
        assert list(reader.objects(object_ids=[chosen], collection_ids=["collection"])) == []
        with pytest.raises(KeyError, match="typo"):
            next(reader.objects(object_ids=[chosen, "typo"]))
        with pytest.raises(KeyError, match="typo"):
            list(reader.objects(object_ids=[], collection_ids=["collection", "typo"]))
        ref = next(reader.reference_points())["reference_id"]
        with pytest.raises(KeyError, match="typo"):
            next(reader.reference_points([ref, "typo"]))
    for columns in ([], ["area", "area"]):
        with pytest.raises(ValueError, match="column|Column"):
            data_read(DATABASE, form="objects", object_ids=[], columns=columns, path=path)


@pytest.mark.parametrize("output_format", ["jsonl", "csv"])
def test_export_roundtrip_preserves_coordinates_and_protects_input_paths(
    prepared, tmp_path, output_format
):
    path, root = prepared
    full = invoke(path, form="objects", mode="full")
    assert any(
        Decimal(row["latitude"]) == Decimal("0")
        for row in full["rows"]
        if row["latitude"] is not None
    )
    target = tmp_path / "exports" / f"objects.{output_format}"
    exported = invoke(
        path,
        form="objects",
        mode="export",
        output_path=str(target),
        output_format=output_format,
    )
    if output_format == "jsonl":
        decoded = [json.loads(line) for line in target.read_text().splitlines()]
    else:
        with target.open(newline="", encoding="utf8") as stream:
            raw = list(csv.DictReader(stream))
        types = {c["field"]: c["datatype"] for c in full["columns"]}
        decoded = []
        for row in raw:
            decoded.append(
                {
                    key: None
                    if value == "\\N"
                    else json.loads(value)
                    if types[key] in {"integer", "number", "boolean", "array", "object"}
                    else value[1:]
                    if value.startswith("\\\\")
                    else value
                    for key, value in row.items()
                }
            )
    assert decoded == full["rows"]
    assert json.loads(Path(exported["artifact"]["metadata_path"]).read_text()) == exported
    # Metadata input paths must protect sources even when the association is outside root.
    protected = [path.parent, *(root / "databases").glob("*/prepared")]
    before = {
        p: (p.read_bytes(), p.stat().st_mtime_ns)
        for d in protected
        for p in d.iterdir()
        if p.is_file()
    }
    for directory in protected:
        forbidden = directory / "forbidden-export.jsonl"
        rejected = call_tool(
            "data_read",
            {
                "database": DATABASE,
                "form": "objects",
                "mode": "export",
                "output_path": str(forbidden),
            },
            path=path,
        )
        assert not rejected["ok"], rejected
        assert not forbidden.exists()
    assert {
        p: (p.read_bytes(), p.stat().st_mtime_ns)
        for d in protected
        for p in d.iterdir()
        if p.is_file()
    } == before


@pytest.mark.parametrize("form", ["objects", "reference_points", "areas"])
def test_cli_and_tool_schema_expose_the_same_geographic_forms(prepared, capsys, form):
    path, _ = prepared
    assert {t["name"] for t in TOOL_DEFINITIONS} == {
        "data_catalog",
        "data_describe",
        "data_read",
    }
    read = next(t for t in TOOL_DEFINITIONS if t["name"] == "data_read")
    assert form in read["parameters"]["properties"]["form"]["enum"]
    assert (
        main(
            [
                "--database",
                DATABASE,
                "--path",
                str(path),
                "read",
                "--form",
                form,
                "--mode",
                "full",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == invoke(path, form=form, mode="full")
