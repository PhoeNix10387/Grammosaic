"""Native scalar and composite identity, read-only access and exact source recovery."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from grammosaic.data.measurements.foundation import FoundationMeasurementSource
from grammosaic.data.sources.domain_files import read_source_table, source_schema
from grammosaic.data.sources.foundation import FoundationData
from grammosaic.data.sources.frozen import FrozenAssetChangedError
from grammosaic.errors import InvalidInputError
from tests.fixtures.data.code_foundation import make_sources


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    return make_sources(tmp_path_factory.mktemp("source-reading"), ambiguous=True)[0]


def test_source_directory_and_original_row_projection(assets):
    directory = source_schema(assets, "grambank")
    exported = read_source_table(assets, "grambank")
    assert exported["read_assets_id"] == assets.id
    assert [e["table"] for e in directory["tables"]] == [e["table"] for e in exported["tables"]]
    fields = source_schema(assets, "grambank", "observations")["tables"][0]
    assert fields["record_id_column"] == "observation_id"
    assert fields["columns"] == [*fields["field_definitions"], "_source_row"]
    result = read_source_table(
        assets,
        "grambank",
        table="observations",
        columns=["value_raw", "comment"],
        record_ids=["zero"],
    )
    assert result["rows"] == [
        {
            "ordinal": 1,
            "source_id": "zero",
            "values": {"value_raw": "0", "comment": "original"},
        }
    ]
    assert list(result["rows"][0]["values"]) == result["columns"]
    empty = read_source_table(assets, "grambank", table="observations", record_ids=[])
    assert empty["row_count"] == 0


def test_unkeyed_tables_select_by_original_ordinal_and_keep_source_fields(assets):
    selection = read_source_table(
        assets,
        "glottolog",
        table="nodes",
        columns=["glottocode", "sections"],
        record_ids=["2"],
    )
    assert selection["record_id_column"] == "_source_row"
    (row,) = selection["rows"]
    assert (row["source_id"], row["ordinal"]) == ("2", 2)
    with assets.open("glottolog") as reader:
        raw = list(reader.table("nodes", raw=True))[1]
        assert row["values"] == {key: raw[key] for key in ("glottocode", "sections")}
    register = read_source_table(
        assets,
        "autotyp",
        table="register",
        record_ids=["1"],
        columns=["LID", "Stock"],
    )
    assert register["rows"][0]["values"] == {"LID": "a", "Stock": ""}


@pytest.mark.parametrize(
    ("database", "variable"),
    [
        ("grambank", "Y1"),
        ("wals", "Y3"),
        ("dplace", "X1"),
    ],
)
def test_exact_observations_are_recoverable_without_replacing_raw_nulls(assets, database, variable):
    with assets.open(database) as reader:
        source = FoundationMeasurementSource(reader)
        definition = source.definition(variable)
        records = list(source.observation_records(definition))
        physical = list(reader.table("observations", filters={"variable_id": variable}, raw=True))
        assert physical and [raw for obs, raw in records] == physical
        for obs, raw in records:
            assert obs.location.ordinal == raw["_source_row"]
            assert source.read_location(obs.location) == raw["value_raw"]
            original = obs.location.model_copy(update={"path": []})
            assert source.read_location(original) == raw
            assert obs.conditions["object_id"].startswith(database + ":")
        location = records[0][0].location
        with pytest.raises(ValueError, match="version"):
            source.read_location(
                location.model_copy(
                    update={"source": source.identity.model_copy(update={"version": "different"})}
                )
            )
        with pytest.raises(KeyError, match="absent"):
            source.read_location(location.model_copy(update={"ordinal": len(physical) + 1000}))


def test_projection_does_not_change_identity_or_add_unrequested_rows(assets):
    def read(_):
        return read_source_table(
            assets,
            "grambank",
            table="observations",
            columns=["value_raw"],
            filters=[("language_id", ["l2", "l1"]), ("language_id", ["l1"])],
        )

    expected = read(None)
    with ThreadPoolExecutor(max_workers=5) as pool:
        readings = list(pool.map(read, range(10)))
    assert all(item == expected for item in readings)
    with assets.open("grambank") as reader:
        raw = [row for row in reader.table("observations", raw=True) if row["language_id"] == "l1"]
    assert [row["ordinal"] for row in expected["rows"]] == [row["_source_row"] for row in raw]
    assert expected["row_count"] > 0
    readings[0]["rows"].clear()
    assert expected == read(None)


def test_unknown_sources_tables_fields_and_ids_are_explicit(assets):
    for source, selection, error, message in (
        ("../wals", {}, KeyError, "Unknown public source"),
        ("grambank", {"table": "../observations"}, InvalidInputError, "Unknown table"),
        ("grambank", {"table": "observations", "columns": ["unknown"]}, KeyError, "Unknown raw"),
        (
            "grambank",
            {"table": "observations", "record_ids": ["zero", "not-present"]},
            KeyError,
            "Unknown record",
        ),
        ("grambank", {"columns": ["value_raw"]}, ValueError, "requires a table"),
    ):
        with pytest.raises(error, match=message):
            read_source_table(assets, source, **selection)
    for ids in (["zero", "zero"], [""], [False], "zero"):
        with pytest.raises(ValueError, match="unique nonempty"):
            read_source_table(assets, "grambank", table="observations", record_ids=ids)


def test_schema_does_not_hash_all_rows_but_still_pins_the_installation(tmp_path, monkeypatch):
    from research_data import snapshot

    assets, _ = make_sources(tmp_path)
    active = FoundationData(assets.root)
    pending = FoundationData(assets.root)
    calls = []
    digest = snapshot.prepared_digest

    def observe(path):
        calls.append(path)
        return digest(path)

    monkeypatch.setattr(snapshot, "prepared_digest", observe)
    for reader in (active, pending):
        assert source_schema(reader, "grambank")["tables"]
    assert not calls
    assert read_source_table(active, "grambank")["read_assets_id"] == assets.id
    assert calls
    path = assets.root / "databases" / "grambank" / "prepared" / "data.sqlite"
    with path.open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(FrozenAssetChangedError):
        _ = pending.id
    with pytest.raises(FrozenAssetChangedError):
        active.check()


@pytest.mark.parametrize("when", ["before", "during"])
def test_dependency_modification_invalidates_live_reader(tmp_path, monkeypatch, when):
    assets, _ = make_sources(tmp_path)
    pinned = FoundationData(assets.root)
    assert pinned.id == assets.id
    path = assets.root / "databases" / "grambank" / "prepared" / "data.sqlite"

    def change():
        with path.open("ab") as stream:
            stream.write(b"modified")

    if when == "before":
        change()
    else:
        with assets.open("grambank") as reader:
            cls = type(reader)
            original = cls.table

        def modified(self, *args, **kwargs):
            yield from original(self, *args, **kwargs)
            change()

        monkeypatch.setattr(cls, "table", modified)
    with pytest.raises(FrozenAssetChangedError, match="changed"):
        read_source_table(assets, "grambank", table="observations")
    with pytest.raises(FrozenAssetChangedError, match="changed"):
        pinned.check()


def test_schema_and_mount_agree_on_unique_table_spelling_and_preserve_case_of_fields(assets):
    from grammosaic.data.sources.domain_files import _installed_table

    description = source_schema(assets, "autotyp", "Register")
    assert description == source_schema(assets, "autotyp", "register")
    assert description["tables"][0]["table"] == "register"
    got = read_source_table(assets, "autotyp", table="REGISTER", columns=["LID"])
    assert got == read_source_table(assets, "autotyp", table="register", columns=["LID"])
    assert got["table"] == "register"
    with pytest.raises(KeyError, match="Unknown raw fields"):
        read_source_table(assets, "autotyp", table="Register", columns=["lid"])
    assert _installed_table(["abc", "ABC"], "public", "abc") == "abc"
    with pytest.raises(InvalidInputError, match="Ambiguous table"):
        _installed_table(["abc", "ABC"], "public", "Abc")


def test_assistant_recovers_from_unknown_table_instead_of_host_failure(assets):
    from types import SimpleNamespace

    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.tools.types import Invocation
    from grammosaic.config import ResourceConfig

    service = SimpleNamespace(evidence=None, exploration_assets=lambda: assets)
    worker = ResearchTools(service, ResourceConfig())
    worker.resource_versions = lambda: {}
    ctx = Invocation("owner", "study", {"evidence": None, "view": {}})
    for args in [{"table": "Register"}, {"source": "autotyp", "table": "absent"}]:
        reply = worker.call(ctx, "data.source_schema", args)
        assert reply.status == "error" and reply.error.code == "invalid_input"
        if "source" in args:
            assert "register" in reply.error.message
    good = worker.call(ctx, "data.source_schema", {"source": "autotyp", "table": "Register"})
    assert good.status == "ok", good.error
    assert good.data["value"]["tables"][0]["table"] == "register"
