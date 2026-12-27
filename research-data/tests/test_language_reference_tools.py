"""Independent consumer contracts for the prepared language-reference association."""

import csv
import json
from decimal import Decimal
from pathlib import Path

import pytest
from research_data.cli import main
from research_data.linking.language_references import open_language_references
from research_data.tools import TOOL_DEFINITIONS, call_tool, json_safe
from snapshot_paths import DATA_ROOT as ROOT

PATH = ROOT / "associations/language-references/prepared/data.sqlite"
DATABASE = "language-references"


@pytest.fixture(scope="module")
def reference_path():
    if not PATH.exists():
        pytest.skip("Prepared language-reference association is unavailable")
    return PATH


def invoke(path, name="data_read", **arguments):
    result = call_tool(name, {"database": DATABASE, **arguments}, path=path)
    assert result["ok"], result
    assert result["source"]["database"] == DATABASE
    json.dumps(result, allow_nan=False)
    return result


def test_objects_preserve_primary_identity_and_explicit_exclusions(reference_path):
    with open_language_references(path=reference_path) as db:
        expected = list(db.objects(source="dplace"))
        excluded = next(
            r
            for r in db.objects(source="autotyp", include_excluded=True)
            if not r["eligible"]
        )
    actual = invoke(reference_path, form="objects", source="dplace", mode="full")
    assert actual["rows"] == json_safe(expected)
    assert len(actual["rows"]) == 2598
    assert sum(len(r["language_level_glottocodes"]) > 1 for r in actual["rows"]) == 55
    selected = expected[0]
    assert invoke(
        reference_path, form="objects", object_ids=[selected["object_id"]], mode="full"
    )["rows"] == [json_safe(selected)]
    assert (
        invoke(
            reference_path,
            form="objects",
            object_ids=[excluded["object_id"]],
            mode="full",
        )["rows"]
        == []
    )
    assert invoke(
        reference_path,
        form="objects",
        object_ids=[excluded["object_id"]],
        include_excluded=True,
        mode="full",
    )["rows"] == [json_safe(excluded)]
    catalog = invoke(
        reference_path,
        "data_catalog",
        kind="objects",
        source="dplace",
        society_collection_id="dplace-dataset-sccs",
        limit=2,
    )
    assert catalog["total"] > 2
    assert all(r["collection_id"] == "dplace-dataset-sccs" for r in catalog["items"])


def test_graft_candidates_and_lineage_match_core_exactly(reference_path):
    with open_language_references(path=reference_path) as db:
        graft = next(
            r
            for r in db.references()
            if r["kind"] == "grafted_leaf" and r["candidate_count"] > 1
        )
        candidates = db.related_tips(graft["glottocode"])
        lineage = db.lineage("nama1265")
    rows = invoke(
        reference_path, form="related_tips", node_id=graft["glottocode"], mode="full"
    )["rows"]
    assert rows == json_safe(candidates)
    assert (
        sum(Decimal(r["distance_to_attachment"]) for r in rows) / len(rows)
        == graft["branch_length"]
    )
    assert invoke(
        reference_path,
        form="references",
        reference_ids=[graft["reference_id"]],
        mode="full",
    )["rows"] == [json_safe(graft)]
    assert invoke(reference_path, form="lineage", node_id="nama1265", mode="full")[
        "rows"
    ] == json_safe(lineage)
    assert (
        invoke(reference_path, form="edge_matches", node_id="nama1265", mode="full")[
            "rows"
        ]
        == []
    )
    overview = invoke(reference_path, form="related_tips", node_id=graft["glottocode"])
    assert "rows" not in overview
    assert overview["row_count"] == len(rows)
    assert not any(isinstance(v, list) and v == rows for v in overview.values())
    assert (
        invoke(
            reference_path,
            form="related_tips",
            node_id=graft["glottocode"],
            mode="preview",
            limit=1,
        )["rows"]
        == rows[:1]
    )


def test_association_cli_and_three_tool_schema(reference_path, capsys):
    assert {t["name"] for t in TOOL_DEFINITIONS} == {
        "data_catalog",
        "data_describe",
        "data_read",
    }
    assert (
        main(
            [
                "--database",
                DATABASE,
                "--path",
                str(reference_path),
                "read",
                "--form",
                "lineage",
                "--node-id",
                "nama1265",
                "--mode",
                "full",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == invoke(
        reference_path, form="lineage", node_id="nama1265", mode="full"
    )


@pytest.mark.parametrize(
    "arguments",
    [
        {"form": "objects", "object_ids": ["missing-object"]},
        {"form": "objects", "collection_ids": ["typo"]},
        {"form": "references", "collection_ids": ["dplace-dataset-ea", "typo"]},
        {"form": "phylogeny", "collection_ids": ["typo"], "object_ids": []},
        {"form": "references", "reference_ids": ["missing-reference"]},
        {"form": "lineage", "node_id": "missing-code"},
        {"form": "objects", "source": "edge"},
        {"form": "lineage", "node_id": "nama1265", "source": "wals"},
        {"form": "objects", "variable_ids": ["x"]},
    ],
)
def test_invalid_identifiers_and_wrong_filters_fail(reference_path, arguments):
    result = call_tool(
        "data_read", {"database": DATABASE, **arguments}, path=reference_path
    )
    assert not result["ok"], result


@pytest.mark.parametrize("output_format", ["jsonl", "csv"])
def test_exports_are_lossless_and_keep_source_directories_read_only(
    reference_path, tmp_path, output_format
):
    with open_language_references(path=reference_path) as db:
        selected = next(
            r
            for r in db.objects(source="dplace")
            if len(r["language_level_glottocodes"]) > 1
        )
        protected = [
            reference_path.parent,
            *(
                ROOT / "databases" / name / "prepared"
                for name in [
                    "dplace",
                    "grambank",
                    "wals",
                    "autotyp",
                    "glottolog",
                    "edge",
                ]
            ),
        ]
    before = {
        str(p): (p.stat().st_size, p.stat().st_mtime_ns)
        for directory in protected
        for p in directory.iterdir()
        if p.is_file()
    }
    target = tmp_path / "consumer" / f"objects.{output_format}"
    result = invoke(
        reference_path,
        form="objects",
        object_ids=[selected["object_id"]],
        mode="export",
        output_path=str(target),
        output_format=output_format,
    )
    expected = json_safe(selected)
    if output_format == "jsonl":
        assert [json.loads(line) for line in target.read_text().splitlines()] == [
            expected
        ]
    else:
        with target.open(newline="", encoding="utf8") as stream:
            row = next(csv.DictReader(stream))
        decoded = {}
        for key, value in expected.items():
            cell = row[key]
            if cell == "\\N":
                decoded[key] = None
            elif isinstance(value, (list, dict, bool, int, float)):
                decoded[key] = json.loads(cell)
            else:
                decoded[key] = cell[1:] if cell.startswith("\\\\") else cell
        assert decoded == expected
    metadata = json.loads(Path(result["artifact"]["metadata_path"]).read_text())
    assert metadata == result
    assert metadata["columns"] and metadata["encoding"]["csv_nested"]
    for directory in protected:
        forbidden = directory / "consumer-test-export.jsonl"
        rejected = call_tool(
            "data_read",
            {
                "database": DATABASE,
                "form": "objects",
                "object_ids": [selected["object_id"]],
                "mode": "export",
                "output_path": str(forbidden),
            },
            path=reference_path,
        )
        assert not rejected["ok"], rejected
        assert not forbidden.exists()
    after = {
        str(p): (p.stat().st_size, p.stat().st_mtime_ns)
        for directory in protected
        for p in directory.iterdir()
        if p.is_file()
    }
    assert after == before


def test_phylogeny_retains_paths_lengths_and_unattached_references(
    reference_path, tmp_path
):
    with open_language_references(path=reference_path) as db:
        refs = list(db.references())
        selected = [
            next(r for r in refs if r["kind"] == kind)["reference_id"]
            for kind in ["grafted_leaf", "group", "independent", "exact_leaf"]
        ]
        expected = db.phylogeny(selected)
        selected_refs = list(db.references(selected))
    result = invoke(
        reference_path, form="phylogeny", reference_ids=selected, mode="full"
    )
    nodes = [r["record"] for r in result["rows"] if r["record_type"] == "node"]
    refs = [r["record"] for r in result["rows"] if r["record_type"] == "reference"]
    assert nodes == json_safe(
        [{**n, "synthetic": n.get("synthetic", False)} for n in expected["nodes"]]
    )
    assert refs == json_safe(selected_refs)
    by_id = {n["node_id"]: n for n in nodes}
    for node in nodes:
        if node["parent_id"] is not None:
            assert node["parent_id"] in by_id
        if node["branch_length"] is not None:
            assert isinstance(node["branch_length"], str)
            Decimal(node["branch_length"])
    overview = invoke(reference_path, form="phylogeny", reference_ids=selected)
    assert "rows" not in overview
    assert overview["summary"]["root_id"] == expected["tree"]["root_id"]
    assert "nodes" not in json.dumps(overview["summary"])
    assert (
        invoke(
            reference_path,
            form="phylogeny",
            reference_ids=selected,
            mode="preview",
            limit=1,
        )["rows"]
        == result["rows"][:1]
    )
    for output_format in ["jsonl", "csv"]:
        target = tmp_path / f"graph.{output_format}"
        exported = invoke(
            reference_path,
            form="phylogeny",
            reference_ids=selected,
            mode="export",
            output_path=str(target),
            output_format=output_format,
        )
        if output_format == "jsonl":
            rows = [json.loads(line) for line in target.read_text().splitlines()]
        else:
            with target.open(newline="", encoding="utf8") as stream:
                rows = [
                    {
                        "record_type": row["record_type"],
                        "record": json.loads(row["record"]),
                    }
                    for row in csv.DictReader(stream)
                ]
        assert rows == result["rows"]
        assert (
            json.loads(Path(exported["artifact"]["metadata_path"]).read_text())
            == exported
        )
    method = invoke(reference_path, "data_describe", kind="method")["data"]
    rules = json.dumps(method).lower()
    assert "dialect" in rules and "graft" in rules and "mean" in rules


def test_mixed_flat_references_csv_has_nullable_typed_fields(reference_path, tmp_path):
    with open_language_references(path=reference_path) as db:
        all_refs = list(db.references())
        selected = [
            next(r for r in all_refs if r["kind"] == kind)["reference_id"]
            for kind in ["exact_leaf", "grafted_leaf", "group", "independent"]
        ]
    full = invoke(
        reference_path, form="references", reference_ids=selected, mode="full"
    )
    definitions = {column["field"]: column["datatype"] for column in full["columns"]}
    assert all(list(row) == list(definitions) for row in full["rows"])
    assert full["summary"]["null_cells"]["candidate_count"] == 3
    assert definitions["candidate_count"] == "integer"
    assert definitions["branch_length"] == "decimal"
    target = tmp_path / "mixed-references.csv"
    exported = invoke(
        reference_path,
        form="references",
        reference_ids=selected,
        mode="export",
        output_format="csv",
        output_path=str(target),
    )
    with target.open(newline="", encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 4
    for row, reference in zip(rows, full["rows"], strict=True):
        for field in definitions:
            value = reference.get(field)
            assert row[field] == ("\\N" if value is None else str(value))
        if reference["kind"] != "grafted_leaf":
            assert (
                row["method"]
                == row["attachment_rule"]
                == row["candidate_count"]
                == "\\N"
            )
        else:
            assert int(row["candidate_count"]) == reference["candidate_count"]
    metadata = json.loads(Path(exported["artifact"]["metadata_path"]).read_text())
    assert metadata["columns"] == full["columns"]

    names = ["candidate_count", "kind"]
    projected = invoke(
        reference_path, form="references", reference_ids=selected, mode="full", columns=names
    )
    assert [col["field"] for col in projected["columns"]] == names
    assert projected["rows"] == [{k: row[k] for k in names} for row in full["rows"]]
    empty = invoke(reference_path, form="references", reference_ids=[], mode="full", columns=names)
    assert empty["columns"] == projected["columns"] and empty["rows"] == []


def test_empty_direct_matches_keep_schema_and_validate_glottocode(reference_path):
    empty = invoke(reference_path, form="edge_matches", node_id="nama1265", mode="full")
    assert empty["rows"] == []
    assert {column["field"] for column in empty["columns"]} >= {
        "tree_id",
        "node_id",
        "language_id",
        "glottocode",
    }
    unknown = call_tool(
        "data_read",
        {
            "database": DATABASE,
            "form": "edge_matches",
            "node_id": "missing-code",
            "mode": "full",
        },
        path=reference_path,
    )
    assert not unknown["ok"]
    assert unknown["error"]["code"] == "invalid_request"


def test_description_exposes_path_and_distinguishes_inherited_original(reference_path):
    with open_language_references(path=reference_path) as db:
        inherited = next(r for r in db.objects() if r["inherited_from"])
    detail = invoke(
        reference_path, "data_describe", kind="object", identifier=inherited["object_id"]
    )["data"]
    assert detail["lineage"][-1]["glottocode"] == inherited["glottocode"]
    assert detail["edge_matches"] == []
    assert detail["reference"]["reference_id"] == inherited["reference_id"]
