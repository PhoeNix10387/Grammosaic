import pytest

from grammosaic.data.samples.preparation_types import SourceIdentity
from grammosaic.data.samples.readable_utils import object_key
from grammosaic.data.sources.domain_files import read_source_table
from tests.fixtures.data.legacy_store import Store, dump
from grammosaic.data.sources.read_assets import ReadAssets
from tests.fixtures.data.legacy_read_assets import build_read_assets
from tests.fixtures.data.preparation import entity, minimal_glottolog, observation
from tests.fixtures.data.preparation import sources as sources


@pytest.fixture
def source_assets(sources, tmp_path):
    root, write = sources
    write(
        "grambank",
        ["Y"],
        [
            observation(None, "Y", None, None),
            observation("same", "Y", "l1", "0", notes=["original", None]),
            observation("other", "Y", "l1", 0),
            observation("same", "Y", "l1", None),
        ],
        [entity("l1", "lang0001")],
    )
    minimal_glottolog(root, ["lang0001"])
    store = Store(root / "databases/prepared/autotyp/records.sqlite")
    store.table("Register", [{"LID": 7}], {"metadata": {"fields": {"LID": {}}}})
    store.table(
        "Categories/Relations",
        [{"LID": 7, "Parts": [{"role": "original", "value": None}]}, {"LID": 7}, {"LID": 8}],
        {"metadata": {"fields": {"LID": {}, "Parts": {}}}},
    )
    store.db.execute(
        "INSERT INTO metadata VALUES ('preparation',?)",
        (dump({"database": "autotyp", "source": "public/autotyp/fixed"}),),
    )
    store.db.commit()
    store.db.close()
    directory = tmp_path / "reads"
    build_read_assets(root, directory)
    return root, ReadAssets(directory)


def test_source_directory_and_original_row_projection(source_assets):
    root, assets = source_assets
    directory = read_source_table(assets, "grambank")
    assert directory["read_assets_id"] == assets.id
    assert directory["source_database_sha256"] == assets.dependency_digest(
        root / "databases/prepared/grambank/records.sqlite"
    )
    tables = {item["table"]: item for item in directory["tables"]}
    observation_table = tables["observations.csv"]
    assert observation_table["row_count"] == 4
    assert observation_table["object_reference"] == {"table": "objects.csv", "column": "object"}
    assert observation_table["columns"] == ["ID", "measure", "object", "answer", "code"]
    assert tables["parameters.csv"]["object_reference"] is None

    result = read_source_table(
        assets, "grambank", table="observations.csv", columns=["answer"], record_ids=["same"]
    )
    key = object_key(
        "grambank", SourceIdentity.model_validate(directory["source_identity"]), "objects.csv", "l1"
    )
    assert result["rows"] == [
        {"ordinal": 2, "source_id": "same", "object_key": key, "values": {"answer": "0"}},
        {"ordinal": 4, "source_id": "same", "object_key": key, "values": {"answer": None}},
    ]
    assert result["row_count"] == 2
    assert result["columns"] == ["answer"]
    assert result["schema"] == observation_table["schema"]

    original = read_source_table(assets, "grambank", table="observations.csv")["rows"]
    assert original[0]["source_id"] is None and original[0]["object_key"] is None
    assert original[1]["values"]["notes"] == ["original", None]
    assert original[2]["values"]["answer"] == 0
    language = read_source_table(assets, "grambank", table="objects.csv", record_ids=["l1"])
    assert language["rows"][0]["object_key"] == key


def test_auxiliary_schema_and_native_ids_preserve_nested_or_missing_fields(source_assets):
    _, assets = source_assets
    result = read_source_table(
        assets, "autotyp", table="Categories/Relations", columns=["Parts"], record_ids=["7"]
    )
    assert [row["values"] for row in result["rows"]] == [
        {"Parts": [{"role": "original", "value": None}]},
        {},
    ]
    register = read_source_table(assets, "autotyp", table="Register", record_ids=["7"])
    assert register["rows"][0]["values"]["LID"] == 7
    assert {row["object_key"] for row in result["rows"]} == {register["rows"][0]["object_key"]}
    dangling = read_source_table(assets, "autotyp", table="Categories/Relations", record_ids=["8"])
    assert dangling["rows"] == [
        {"ordinal": 3, "source_id": "8", "object_key": None, "values": {"LID": 8}}
    ]

    glottolog = read_source_table(
        assets, "glottolog", table="languoids", columns=["sections"], record_ids=["lang0001"]
    )
    assert glottolog["rows"][0]["values"]["sections"]["core"]["level"] == "language"
    assert glottolog["rows"][0]["object_key"]


def test_unknown_sources_tables_fields_ids_and_revoked_dependencies_are_explicit(source_assets):
    root, assets = source_assets
    for source, selection, message in (
        ("../wals", {}, "Unknown public source"),
        ("wals", {}, "absent from the retained assets"),
        ("grambank", {"table": "../observations.csv"}, "Unknown public source table"),
        ("grambank", {"table": "observations.csv", "columns": ["missing"]}, "Unknown fields"),
        (
            "grambank",
            {"table": "observations.csv", "record_ids": ["same", "missing"]},
            "Unknown record IDs",
        ),
    ):
        with pytest.raises(KeyError, match=message):
            read_source_table(assets, source, **selection)
    with pytest.raises(ValueError, match="requires a table"):
        read_source_table(assets, "grambank", columns=["answer"])
    with (root / "databases/prepared/grambank/records.sqlite").open("ab") as handle:
        handle.write(b"changed")
    with pytest.raises(ValueError, match="revoked"):
        read_source_table(assets, "grambank", table="observations.csv")
