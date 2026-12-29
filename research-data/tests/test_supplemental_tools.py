"""Supplemental source catalogs and explicit tree/table transport contracts."""

import json

import pytest

from research_data.access import open_database
from research_data.cli import main
from research_data.preprocessing.autotyp import prepare as prepare_autotyp
from research_data.preprocessing.edge import prepare as prepare_edge
from research_data.preprocessing.glottolog import prepare as prepare_glottolog
from research_data.tools import call_tool


@pytest.fixture(params=["autotyp", "glottolog", "edge"])
def source_database(request, tmp_path):
    database = request.param
    source, prepared = tmp_path / "source", tmp_path / "prepared"
    source.mkdir()
    (source / "README.md").write_text("Original source documentation\n")
    if database == "autotyp":
        for directory in ["data/csv/Definitions", "metadata/Definitions"]:
            (source / directory).mkdir(parents=True)
        (source / "data/csv/Register.csv").write_text(
            "LID,Language,Glottocode,ISO639_3,Latitude,Longitude,Area,Stock,Continent,Macrocontinent\n1,A,abcd1234,,0,0,X,,,\n2,B,abcd1234,,,,X,,,\n"
        )
        (source / "data/csv/Definitions/Areas.csv").write_text(
            "Area,Definition\nX,Original definition\n"
        )
        for stem in ["Register", "Definitions/Areas"]:
            (source / "metadata" / (stem + ".yaml")).write_text(
                "description: Original metadata\n"
            )
        prepare_autotyp(source, prepared)
    elif database == "glottolog":
        for relative, level in [
            ("root1234", "family"),
            ("root1234/chil1234", "language"),
            ("root1234/chil1234/dial1234", "dialect"),
        ]:
            path = source / "languoids/tree" / relative / "md.ini"
            path.parent.mkdir(parents=True)
            path.write_text(
                f"[core]\nname = Example\nlevel = {level}\n[extra]\nunknown = Preserve me\n"
            )
        prepare_glottolog(source, prepared)
    else:
        (source / "summary.tree").write_text(
            "#NEXUS\nBegin trees;\nTranslate\n1 abcd1234_Language_Family,\n2 efgh5678_Other_Family\n;tree source = ((1:1.000000000000000000001)Unary:2,2:3)Root:0;End;\n"
        )
        prepare_edge(source, prepared)
    return database, source, prepared / "data.sqlite"


def invoke(fixture, name, **arguments):
    database, _, path = fixture
    result = call_tool(name, {"database": database, **arguments}, path=path)
    assert result["ok"], result
    assert result["source"]["database"] == database
    json.dumps(result, allow_nan=False)
    return result


def test_source_catalog_and_raw_table(source_database, capsys):
    database, _source, path = source_database
    for kind in ["datasets", "tables", "attachments"]:
        assert invoke(source_database, "data_catalog", kind=kind)["total"] >= 1
    with open_database(database, path=path) as data:
        table = next(iter(data.metadata["tables"]))
        expected = list(data.table(table, raw=True))
    result = invoke(
        source_database, "data_read", form="table", table=table, raw=True, mode="full"
    )
    assert result["rows"] == expected
    schema = invoke(source_database, "data_describe", kind="table", identifier=table)
    assert schema["data"]["columns"]
    assert invoke(source_database, "data_describe", kind="source")["data"][
        "metadata_path"
    ]
    rejected = call_tool("data_read", {"database": database}, path=path)
    assert not rejected["ok"] and "measurement" in rejected["error"]["message"]
    assert (
        main(
            ["--path", str(path), "--database", database, "catalog", "--kind", "tables"]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["source"]["database"] == database


def test_source_specific_node_identity_under_projection(source_database):
    database, _, _ = source_database
    table = "languages" if database == "autotyp" else "nodes"
    field = "language_id" if database == "autotyp" else "parent_id"
    catalog = invoke(source_database, "data_catalog", kind="tables")
    entry = next(item for item in catalog["items"] if item["table"] == table)
    description = invoke(source_database, "data_describe", kind="table", identifier=table)["data"]
    result = invoke(
        source_database, "data_read", form="table", table=table, columns=[field], mode="full"
    )
    assert all(list(row) == [field] for row in result["rows"])
    for metadata in (entry, description, result["summary"]):
        assert "record_kind" not in metadata
        if database == "autotyp":
            assert "population" not in metadata
        else:
            assert metadata["population"] == entry["population"]
            assert "parent_id" in metadata["population"]
            key = "(tree_id, node_id)" if database == "edge" else "glottocode"
            assert key in metadata["population"]


def test_export_and_protected_paths(source_database, tmp_path):
    database, source, path = source_database
    table = {"autotyp": "register", "glottolog": "nodes", "edge": "nodes"}[database]
    target = tmp_path / "consumer" / "data.jsonl"
    result = invoke(
        source_database,
        "data_read",
        form="table",
        table=table,
        mode="export",
        output_path=str(target),
    )
    assert len(target.read_text().splitlines()) == result["row_count"]
    assert target.with_name(target.name + ".metadata.json").exists()
    for forbidden in [source / "bad.jsonl", path.parent / "bad.jsonl"]:
        result = call_tool(
            "data_read",
            {
                "database": database,
                "form": "table",
                "table": table,
                "mode": "export",
                "output_path": str(forbidden),
            },
            path=path,
        )
        assert not result["ok"] and "outside source" in result["error"]["message"]
        assert not forbidden.exists()


def test_source_ids_checked_before_filters_even_on_empty_paths(source_database):
    database, _, path = source_database
    with open_database(database, path=path) as data:
        if database == "glottolog":
            with pytest.raises(KeyError, match="typo"):
                list(data.nodes(glottocodes=["root1234", "typo"], level="dialect"))
            with pytest.raises(ValueError, match="unique"):
                data.ancestors("root1234", columns=["name", "name"])
            assert list(data.nodes(glottocodes=[])) == []
        else:
            with pytest.raises(KeyError, match="typo"):
                list(data.languages(language_ids=["1", "typo"]))
            with pytest.raises(ValueError):
                list(data.languages(language_ids=[True]))
            assert list(data.languages(language_ids=[])) == []


def test_source_specific_directories_and_trees(source_database):
    database, _, _path = source_database
    kinds = {
        "autotyp": ["languages", "areas"],
        "glottolog": ["nodes", "roots"],
        "edge": ["trees", "taxa"],
    }[database]
    for kind in kinds:
        result = invoke(source_database, "data_catalog", kind=kind)
        assert result["total"] >= 1
        assert all(
            "source_text" not in row and "sections" not in row
            for row in result["items"]
        )
    if database == "autotyp":
        assert (
            invoke(source_database, "data_describe", kind="area", identifier="X")[
                "data"
            ]["Definition"]
            == "Original definition"
        )
        assert (
            invoke(source_database, "data_describe", kind="language", identifier="1")[
                "data"
            ]["language_id"]
            == "1"
        )
    elif database == "glottolog":
        assert (
            "Preserve me"
            in invoke(
                source_database, "data_describe", kind="node", identifier="chil1234"
            )["data"]["source_text"]
        )
        overview = invoke(
            source_database, "data_read", form="subtree", node_id="chil1234"
        )
        assert "rows" not in overview and overview["row_count"] == 3
        subtree = invoke(
            source_database,
            "data_read",
            form="subtree",
            node_id="chil1234",
            include_ancestors=False,
            mode="full",
        )
        assert len(subtree["rows"]) == 2
        assert all("source_text" not in row for row in subtree["rows"])
        ancestor = invoke(
            source_database,
            "data_read",
            form="ancestry",
            node_id="dial1234",
            mode="full",
        )
        assert [r["glottocode"] for r in ancestor["rows"]] == ["root1234", "chil1234"]
    else:
        metadata = invoke(
            source_database, "data_describe", kind="tree", identifier="source"
        )["data"]
        assert "nodes" not in metadata
        selected = invoke(
            source_database,
            "data_read",
            form="tree",
            tree_id="source",
            language_ids=["1"],
            mode="full",
        )
        assert selected["row_count"] == 3
        assert selected["rows"][0]["node_id"] == selected["summary"]["tree"]["root_id"]
        assert selected["rows"][1]["source_name"] == "Unary"
        assert selected["rows"][2]["branch_length"] == "1.000000000000000000001"


def test_node_paths_project_stored_rows_in_order(source_database):
    database, _, _ = source_database
    if database == "autotyp":
        # AUTOTYP has source rows but no tree views.
        register = invoke(
            source_database,
            "data_read",
            form="table",
            table="register",
            mode="full",
            columns=["_source_row"],
        )
        assert len({r["_source_row"] for r in register["rows"]}) == 2
        return
    direct = invoke(
        source_database,
        "data_read",
        form="table",
        table="nodes",
        columns=["_source_row", "glottocode" if database == "glottolog" else "node_id"],
        mode="full",
    )["rows"]
    if database == "glottolog":
        # The source order of descendant md.ini paths differs from ancestry order.
        by_code = {r["glottocode"]: r for r in direct}
        descendants = [r for r in direct if r["glottocode"] != "root1234"]
        cases = [
            (
                {"form": "ancestry", "node_id": "dial1234"},
                [by_code["root1234"], by_code["chil1234"]],
            ),
            (
                {"form": "subtree", "node_id": "chil1234"},
                [by_code["root1234"], *descendants],
            ),
            (
                {"form": "subtree", "node_id": "chil1234", "include_ancestors": False},
                descendants,
            ),
        ]
    else:
        cases = [
            (
                {"form": "tree", "tree_id": "source", "language_ids": ["1", "1"]},
                direct[:3],
            ),
            (
                {"form": "tree", "tree_id": "source", "language_ids": ["2"]},
                [direct[0], direct[3]],
            ),
            ({"form": "tree", "tree_id": "source"}, direct),
        ]
    for query, expected in cases:
        result = invoke(
            source_database,
            "data_read",
            **query,
            mode="full",
            columns=["_source_row"],
        )
        assert result["rows"] == [{"_source_row": r["_source_row"]} for r in expected]
        assert result["columns"] == [{"field": "_source_row", "datatype": "integer"}]
        complete = invoke(
            source_database,
            "data_read",
            **query,
            mode="full",
            columns=list(direct[0]),
        )
        assert complete["rows"] == expected
