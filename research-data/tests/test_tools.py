"""Agent-facing discovery, bounded inspection and lossless export contracts."""

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_dplace import make_source

from research_data import access, tools
from research_data.preprocessing.dplace import prepare


@pytest.fixture
def tool_database(tmp_path):
    source = make_source(tmp_path / "source")
    output = tmp_path / "prepared"
    prepare(source, output)
    return source, output / "data.sqlite"


def invoke(database_path, name, **arguments):
    result = tools.call_tool(name, arguments, path=database_path)
    # This is the actual transport boundary, including nested Decimals.
    json.dumps(result, allow_nan=False)
    return result


def read(path, **arguments):
    result = invoke(path, "data_read", **arguments)
    assert result["ok"], result
    assert {"row_count", "columns", "summary", "query", "source", "read_again"} <= result.keys()
    return result


def test_discovery_definitions_and_direct_functions(tool_database):
    _, path = tool_database
    definitions = {item["name"]: item for item in tools.TOOL_DEFINITIONS}
    assert set(definitions) == {"data_catalog", "data_describe", "data_read"}
    for definition in definitions.values():
        assert definition["description"]
        assert definition["parameters"]["type"] == "object"
        assert not {"root", "path"} & definition["parameters"].get("properties", {}).keys()
    for kind in ["datasets", "variables", "societies", "attachments", "tables"]:
        response = tools.data_catalog(kind=kind, path=path)
        assert response["ok"], response
        assert {"items", "total", "next_offset", "query", "source"} <= response.keys()
    for kind, identifier in [
        ("variable", "Bird"),
        ("dataset", "ea"),
        ("society", "s1"),
        ("table", "observations"),
        ("source", None),
    ]:
        result = tools.data_describe(kind=kind, identifier=identifier, path=path)
        assert result["ok"] and result["data"]
    assert tools.data_read(form="long", path=path)["ok"]


def test_catalog_pagination_and_scope(tool_database):
    _, path = tool_database
    all_items = invoke(path, "data_catalog", kind="variables", limit=100)
    items = []
    offset = 0
    while True:
        page = invoke(path, "data_catalog", kind="variables", offset=offset, limit=1)
        assert page["ok"] and page["total"] == 3
        items.extend(page["items"])
        if page["next_offset"] is None:
            break
        assert page["next_offset"] > offset
        offset = page["next_offset"]
    assert items == all_items["items"]
    scoped = invoke(
        path, "data_catalog", kind="variables", society_collection_id="ea", query="richness"
    )
    assert [item["variable_id"] for item in scoped["items"]] == ["Bird"]
    dataset = invoke(path, "data_catalog", kind="variables", dataset_id="ea")
    assert {item["variable_id"] for item in dataset["items"]} == {"V1", "Song"}


def test_overview_preview_full_and_empty_selection(tool_database):
    _, path = tool_database
    overview = read(path, form="long", collection_ids=["ea"])
    assert overview["row_count"] == 4
    assert "rows" not in overview
    full = read(path, form="long", mode="full", limit=1)
    assert len(full["rows"]) == full["row_count"] == 4
    pages = []
    offset = 0
    while True:
        page = read(path, form="long", mode="preview", offset=offset, limit=1)
        pages.extend(page["rows"])
        if page["next_offset"] is None:
            break
        offset = page["next_offset"]
    assert pages == full["rows"]
    for form in ["long", "coverage"]:
        empty = read(path, form=form, variable_ids=[], mode="full")
        assert empty["rows"] == [] and empty["row_count"] == 0
    empty_wide = read(path, form="wide", variable_ids=["Bird"], society_ids=[], mode="full")
    assert empty_wide["rows"] == []


@pytest.mark.parametrize(
    "selection,field",
    [
        ({"form": "long"}, "code_label"),
        ({"form": "wide", "variable_ids": ["Bird"]}, "Bird"),
        ({"form": "table", "table": "societies"}, "society_id"),
        ({"form": "coverage"}, "variable_id"),
    ],
)
def test_projection_requires_nonempty_unique_fields(tool_database, selection, field):
    _, path = tool_database
    for names in ([], [field, field], [""], [field, "typo"]):
        with pytest.raises(ValueError):
            tools.data_read(path=path, **selection, columns=names)
        rejected = invoke(path, "data_read", **selection, columns=names)
        assert rejected["error"]["code"] == "invalid_request"


def test_catalog_checks_dataset_and_society_collection_independently(tool_database):
    _, path = tool_database
    for kind, field in [
        ("variables", "society_collection_id"), ("societies", "society_collection_id"),
        ("datasets", "dataset_id"), ("variables", "dataset_id"),
    ]:
        rejected = invoke(path, "data_catalog", kind=kind, **{field: "typo"})
        assert rejected["error"]["code"] == "invalid_request"
    with access.open_database("dplace", path=path) as db:
        with pytest.raises(KeyError, match="typo"):
            list(db.societies(collection_ids=["ea", "typo"]))
        with pytest.raises(KeyError, match="typo"):
            list(db.societies(collection_ids=[], society_ids=["s1", "typo"]))
        assert list(db.table("societies", filters={"society_id": "typo"})) == []


@pytest.mark.parametrize("fmt", ["csv", "jsonl"])
def test_mismatched_record_cannot_publish_partial_export(tool_database, tmp_path, monkeypatch, fmt):
    _, path = tool_database
    target = tmp_path / "work" / f"data.{fmt}"
    original = tools.source_rows

    def malformed(data, query):
        rows, fields, details = original(data, query)
        return [next(rows), {"other": "unexpected"}], fields, details

    monkeypatch.setattr(tools, "source_rows", malformed)
    response = invoke(
        path, "data_read", form="long", columns=["value_raw"], mode="export",
        output_path=str(target), output_format=fmt,
    )
    assert response["error"]["code"] == "invalid_request"
    assert "Row fields" in response["error"]["message"]
    assert not list(target.parent.iterdir())


def test_projection_filters_source_precision_and_raw(tool_database):
    _, path = tool_database
    selected = read(
        path,
        form="long",
        variable_ids=["Bird"],
        society_ids=["s1"],
        columns=["value_raw"],
        mode="full",
    )
    row = selected["rows"][0]
    assert row["value_raw"] == "0001.2300"
    assert row == {"value_raw": "0001.2300"}
    assert selected["query"]["variable_ids"] == ["Bird"]
    assert selected["query"]["society_ids"] == ["s1"]
    filtered = read(
        path, form="table", table="observations", filters={"observation_id": ["o1"]}, mode="full"
    )
    assert filtered["row_count"] == 1
    assert filtered["rows"][0]["code_id"] == "V1-NA"
    assert filtered["rows"][0]["source_missing"] == 1
    raw = read(
        path,
        form="table",
        table="observations",
        raw=True,
        filters={"observation_id": "o1"},
        mode="full",
    )
    assert raw["rows"][0]["value_raw"] == ""
    assert raw["rows"][0]["comment"] == "  preserve\nexactly  "
    society = read(path, form="table", table="societies", mode="full")
    assert society["rows"][0]["latitude"] == "1.2300"
    assert "decimal" in json.dumps(society["encoding"]).lower()


def test_wide_summary_tracks_projected_raw_values(tool_database):
    _, path = tool_database
    args = {
        "form": "wide",
        "variable_ids": ["V1", "Bird"],
        "society_ids": ["s1"],
        "mode": "full",
    }
    raw = read(path, **args, representation="raw", columns=["Bird", "V1"])
    assert raw["rows"] == [{"Bird": "0001.2300", "V1": None}]
    assert raw["summary"]["raw_fields"] == ["Bird", "V1"]
    assert raw["summary"]["raw_cells"] is True
    projected = read(path, **args, representation={"Bird": "raw"}, columns=["V1"])
    assert projected["summary"]["raw_fields"] == []
    assert projected["summary"]["raw_cells"] is False


def test_python_parity_wide_coverage_and_duplicate_recovery(tool_database):
    _, path = tool_database
    with access.open_database("dplace", path=path) as database:
        wide = read(
            path, form="wide", variable_ids=["V1", "Bird"], collection_ids=["ea"], mode="full"
        )
        assert wide["rows"] == database.wide(["V1", "Bird"], collection_ids=["ea"])["rows"]
        coverage = read(
            path, form="coverage", variable_ids=["V1", "Bird"], collection_ids=["ea"], mode="full"
        )
        assert coverage["rows"] == database.coverage(["V1", "Bird"], collection_ids=["ea"])
    conflict = invoke(path, "data_read", form="wide", variable_ids=["Song"], collection_ids=["ea"])
    assert not conflict["ok"] and conflict["error"]["code"] == "duplicate_observations"
    error = conflict["error"]
    assert error["conflicts"][0]["observation_ids"] == ["o3", "o4"]
    again = conflict["read_again"]
    assert again["arguments"]["form"] == "long"
    assert again["arguments"]["variable_ids"] == ["Song"]
    assert again["arguments"]["collection_ids"] == ["ea"]
    recovered = invoke(path, again["tool"], **{**again["arguments"], "mode": "full"})
    assert {row["observation_id"] for row in recovered["rows"]} == {"o3", "o4"}
    raw = read(path, form="table", table="observations", filters={"variable_id": "Song"})
    assert raw["row_count"] == 2
    info = invoke(path, "data_describe", kind="table", identifier="observations")["data"]
    assert raw["summary"]["population"] == info["population"]
    assert "(society_id, variable_id)" in info["population"]
    societies = read(path, form="table", table="societies")
    assert "glottocode" in societies["summary"]["population"]


@pytest.mark.parametrize(
    "name,arguments",
    [
        ("missing_tool", {}),
        ("data_catalog", {"kind": "missing"}),
        ("data_catalog", {"kind": "variables", "limit": -1}),
        ("data_read", {"form": "long", "mode": "missing"}),
        ("data_read", {"form": "table", "table": "missing"}),
        ("data_read", {"form": "long", "columns": ["missing"]}),
        ("data_read", {"form": "table", "table": "observations", "filters": {"missing": "x"}}),
        ("data_read", {"form": "wide", "variable_ids": ["missing"]}),
        ("data_read", {"form": "long", "path": "/host-only"}),
    ],
)
def test_invalid_requests_have_stable_error_code(tool_database, name, arguments):
    _, path = tool_database
    response = invoke(path, name, **arguments)
    assert response["ok"] is False
    assert response["error"]["code"] == "invalid_request"
    assert response["error"]["message"]


def test_missing_prepared_store_is_unavailable(tmp_path):
    result = invoke(tmp_path / "absent.sqlite", "data_catalog", kind="variables")
    assert result["ok"] is False
    assert result["error"]["code"] == "unavailable"


def test_export_in_a_host_project_uses_the_source_manifest(tool_database, tmp_path):
    source, path = tool_database
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "analysis"\n')
    consumer = tmp_path / "consumer"
    target = consumer / "selection.jsonl"
    args = {"form": "table", "table": "observations", "mode": "export"}
    result = read(path, **args, output_path=str(target))
    assert len(target.read_text().splitlines()) == result["row_count"] == 4
    assert json.loads(Path(result["artifact"]["metadata_path"]).read_text()) == result

    # The host mounts the original elsewhere after preparation.
    mounted = source.parent.rename(tmp_path / "external")
    source.parent.symlink_to(mounted, target_is_directory=True)
    (mounted / "out").symlink_to(consumer, target_is_directory=True)
    (consumer / "in").symlink_to(mounted, target_is_directory=True)
    for parent in (mounted, source.parent / "out", consumer / "in"):
        forbidden = parent / "denied.jsonl"
        response = invoke(path, "data_read", **args, output_path=str(forbidden))
        assert response["error"]["code"] == "invalid_request"
        assert not forbidden.exists() and not Path(str(forbidden) + ".metadata.json").exists()

    sidecar = consumer / "new.jsonl.metadata.json"
    sidecar.symlink_to(mounted / "new.metadata.json")
    refused = invoke(path, "data_read", **args, output_path=str(consumer / "new.jsonl"))
    assert refused["error"]["code"] == "invalid_request"
    assert sidecar.is_symlink() and not sidecar.exists()
    assert not (consumer / "new.jsonl").exists()


@pytest.mark.parametrize("selection", ["root", "path", "environment"])
def test_direct_and_mounted_installations_protect_the_entire_root(
    tool_database, tmp_path, monkeypatch, selection
):
    _, external = tool_database
    install = tmp_path / "installation"
    path = install / "databases" / "dplace" / "prepared" / "data.sqlite"
    path.parent.mkdir(parents=True)
    path.symlink_to(external)
    kwargs = {}
    if selection == "environment":
        monkeypatch.setenv("RESEARCH_DATA_ROOT", str(install))
    else:
        kwargs[selection] = path if selection == "path" else install
    args = {"form": "table", "table": "observations", "mode": "export"}
    for parent in (install / "databases" / "wals", external.parent, path.parent):
        target = parent / "denied.jsonl"
        result = tools.call_tool("data_read", dict(args, output_path=str(target)), **kwargs)
        assert result["error"]["code"] == "invalid_request"
        assert not target.exists()
    assert not (install / "databases" / "wals").exists()
    result = tools.call_tool(
        "data_read", dict(args, output_path=str(tmp_path / "consumer" / "ok.jsonl")), **kwargs
    )
    assert result["ok"], result


def test_export_cannot_cross_source_boundary_using_a_symlink(tool_database, tmp_path):
    _, path = tool_database
    outside = tmp_path / "work"
    outside.mkdir()
    (path.parent / "linked").symlink_to(outside, target_is_directory=True)
    (outside / "incoming").symlink_to(path.parent, target_is_directory=True)
    for directory in (path.parent / "linked", outside / "incoming"):
        target = directory / "selection.jsonl"
        response = invoke(
            path, "data_read", form="table", table="observations",
            mode="export", output_path=str(target), output_format="jsonl",
        )
        assert not response["ok"]
        assert not target.exists()
        assert not target.with_name(target.name + ".metadata.json").exists()


@pytest.mark.parametrize("output_format", ["jsonl", "csv"])
def test_complete_exports_sidecars_and_readonly(tool_database, tmp_path, output_format):
    source, path = tool_database
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    target = tmp_path / f"selection.{output_format}"
    arguments = {
        "form": "table",
        "table": "observations",
        "mode": "export",
        "limit": 1,
        "output_path": str(target),
        "output_format": output_format,
    }
    result = read(path, **arguments)
    assert result["row_count"] == 4
    artifact = result["artifact"]
    assert Path(artifact["path"]) == target and artifact["format"] == output_format
    metadata = json.loads(Path(artifact["metadata_path"]).read_text())
    assert metadata["columns"] and metadata["source"] and metadata["query"]
    if output_format == "jsonl":
        rows = [json.loads(line) for line in target.read_text().splitlines()]
        assert rows == read(path, form="table", table="observations", mode="full")["rows"]
    else:
        with target.open(newline="", encoding="utf8") as stream:
            rows = list(csv.DictReader(stream))
        assert rows[0]["value_raw"] == "\\N"
        assert "\\N" in json.dumps(metadata)
        assert json.loads(rows[0]["source"]) == ["ref[1]", "other[2]"]
    assert len(rows) == 4
    original = target.read_bytes()
    denied = invoke(path, "data_read", **arguments)
    assert not denied["ok"] and target.read_bytes() == original
    for protected in [
        source.parent / "forbidden.jsonl",
        path.parent / "forbidden.jsonl",
        Path(tools.__file__).parent / "forbidden.jsonl",
    ]:
        denied = invoke(
            path,
            "data_read",
            **{**arguments, "output_path": str(protected), "output_format": "jsonl"},
        )
        assert not denied["ok"] and not protected.exists()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_real_discovery_and_export_can_be_reanalysed(real_prepared, tmp_path):
    source, output = real_prepared
    path = output / "data.sqlite"
    collection = "dplace-dataset-ea"
    discovered = invoke(
        path,
        "data_catalog",
        kind="variables",
        query="Bird",
        society_collection_id=collection,
        limit=100,
    )
    assert "BirdRichness" in {row["variable_id"] for row in discovered["items"]}
    exported = read(
        path,
        form="wide",
        variable_ids=["EA066", "BirdRichness"],
        collection_ids=[collection],
        mode="export",
        output_path=str(tmp_path / "ea-birds.jsonl"),
        output_format="jsonl",
    )
    rows = [
        json.loads(line) for line in Path(exported["artifact"]["path"]).read_text().splitlines()
    ]
    assert exported["row_count"] == len(rows) == 1291
    joint = {
        row["society_id"]
        for row in rows
        if row["EA066"] is not None and row["BirdRichness"] is not None
    }
    assert len(joint) == 1049
    nonempty = {"EA066": set(), "BirdRichness": set()}
    societies = {row["society_id"] for row in rows}
    with (source.parent / "data.csv").open(newline="", encoding="utf8") as stream:
        for row in csv.DictReader(stream):
            if row["Var_ID"] in nonempty and row["Soc_ID"] in societies and row["Value"]:
                nonempty[row["Var_ID"]].add(row["Soc_ID"])
    assert joint == nonempty["EA066"] & nonempty["BirdRichness"]
    with access.open_database("dplace", path=path) as database:
        assert rows == database.wide(["EA066", "BirdRichness"], collection_ids=[collection])["rows"]


def test_cli_matches_tool_payloads(tool_database):
    _, path = tool_database

    def run(*arguments):
        result = subprocess.run(
            [sys.executable, "-m", "research_data.cli", "--path", str(path), *arguments],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    schemas = run("schemas")
    assert schemas == {"ok": True, "tools": tools.TOOL_DEFINITIONS}
    catalog = run("catalog", "--kind", "variables", "--query", "richness")
    assert catalog == invoke(path, "data_catalog", kind="variables", query="richness")
    selected = run(
        "read", "--form", "long", "--variables", "Bird", "--collections", "ea", "--mode", "full"
    )
    assert selected == read(
        path, form="long", variable_ids=["Bird"], collection_ids=["ea"], mode="full"
    )


def test_unexpected_runtime_failure_is_not_disguised(tool_database, monkeypatch):
    _, path = tool_database

    def broken_open(*args, **kwargs):
        raise RuntimeError("unexpected reader failure")

    monkeypatch.setattr(tools, "open_database", broken_open)
    with pytest.raises(RuntimeError, match="unexpected reader failure"):
        tools.call_tool("data_catalog", {"kind": "variables"}, path=path)


def test_csv_empty_null_and_leading_backslash_are_distinct(tmp_path):
    source = make_source(tmp_path / "source")
    with (source.parent / "data.csv").open("a", newline="", encoding="utf8") as stream:
        csv.writer(stream).writerow(["slash", "s1", "Bird", "", "", "\\N", ""])
    output = tmp_path / "prepared"
    prepare(source, output)
    path = output / "data.sqlite"
    for raw in [False, True]:
        result = read(
            path,
            form="table",
            table="observations",
            columns=["observation_id", "value_raw", "comment"],
            raw=raw,
            mode="export",
            output_path=str(tmp_path / f"escape-{raw}.csv"),
            output_format="csv",
        )
        with Path(result["artifact"]["path"]).open(newline="", encoding="utf8") as stream:
            rows = {row["observation_id"]: row for row in csv.DictReader(stream)}
        assert rows["slash"]["comment"] == "\\\\N"
        assert rows["slash"]["value_raw"] == ("" if raw else "\\N")
        assert rows["o2"]["comment"] == ("" if raw else "\\N")
        metadata = json.loads(Path(result["artifact"]["metadata_path"]).read_text())
        assert metadata["encoding"]["csv_null"] == "\\N"
        assert "backslash" in metadata["encoding"]["csv_string"]


def test_typed_filters_and_argument_validation(tool_database):
    _, path = tool_database
    absent = read(
        path, form="table", table="observations", filters={"number_error": None}, mode="full"
    )
    assert absent["row_count"] == 4
    missing = read(
        path, form="table", table="observations", filters={"source_missing": True}, mode="full"
    )
    assert [row["observation_id"] for row in missing["rows"]] == ["o1"]
    trees = read(path, form="table", table="trees", filters={"tree_is_rooted": True}, mode="full")
    assert trees["row_count"] == 1
    for arguments in (
        {"variable_ids": 42},
        {"raw": "false"},
        {"filters": {"value_raw": {"nested": 1}}},
    ):
        failure = invoke(path, "data_read", **arguments)
        assert failure["error"]["code"] == "invalid_request"
    page = read(path, mode="preview", limit=100)
    assert page["read_again"] is None and page["next_offset"] is None
    assert read(path, mode="full")["read_again"] is None
