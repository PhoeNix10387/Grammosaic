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


def test_record_kinds_survive_raw_column_projection_and_input_reuse(assets, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from grammosaic.assistant.workflows.code_feedback import code_run_feedback
    from grammosaic.research import code
    from grammosaic.research.code_inputs import FrozenRunInput, SourceTableInput, resolve_files

    described = source_schema(assets, "wals", "languages")["tables"][0]
    directory = source_schema(assets, "wals")["tables"]
    schema = next(item for item in directory if item["table"] == "languages")
    kind = schema["record_kind"]
    assert described["record_kind"] == kind
    assert kind["path"] == "rows[].record_kind"
    assert "record_kind=language" in kind["language_rows"]
    assert "genus-" in kind["derived_from"]
    assert "record_kind" not in described["field_definitions"]
    assert "record_kind" not in source_schema(assets, "grambank", "languages")["tables"][0]

    query = {"table": "languages", "columns": ["name"]}
    result = read_source_table(assets, "wals", **query)
    assert result["record_kind"] == {**kind, "counts": {"language": 1}}
    assert result["rows"] == [
        {"ordinal": 1, "source_id": "w1", "values": {"name": "Language one"},
         "record_kind": "language"}
    ]
    filtered = read_source_table(
        assets, "wals", **query, record_ids=["w1"], filters=[("record_kind", ["genus"])]
    )
    assert filtered["rows"] == [] and filtered["record_kind"]["counts"] == {}
    with pytest.raises(KeyError, match=r"outside native columns"):
        read_source_table(assets, "wals", table="languages", columns=["record_kind"])
    with pytest.raises(KeyError, match="record_kind"):
        read_source_table(assets, "grambank", **query, filters=[("record_kind", ["language"])])
    with pytest.raises(KeyError, match="local_path"):
        read_source_table(assets, "wals", table="media", filters=[("local_path", ["x"])])

    service = SimpleNamespace(
        exploration_assets=lambda: assets, config=SimpleNamespace(runtime_root=tmp_path)
    )
    request = SourceTableInput(name="names", kind="source_table", source="wals", **query)
    saved = code._root(service, "study", "run")
    saved.mkdir(parents=True)
    (file,) = resolve_files(service, "owner", "study", [request], saved / "files")
    original = {"resolved_files": [file.model_dump(mode="json")]}
    monkeypatch.setattr(code, "read_run_fields", lambda *args: original)
    request = FrozenRunInput(name="again", kind="run_input", run_id="run", input_name="names")
    (again,) = resolve_files(service, "owner", "study", [request], tmp_path / "second")
    assert (tmp_path / "second" / "again").read_bytes() == (saved / "files" / "names").read_bytes()
    assert again.sha256 == file.sha256
    value = {
        "id": "second", "status": "succeeded", "resolved_files": [again.model_dump(mode="json")]
    }
    feedback = code_run_feedback({"result_ref": "E3"}, "code.execute", {"value": value}, value)
    attached = feedback["data"]["value"]["resolved_files"][0]
    assert attached["source_table"]["record_kind"] == result["record_kind"]
    run = SimpleNamespace(id="run", research_id="study", resolved_files=[file])
    preview = code.read_bound_input(service, run, file.name)
    assert preview["source_table"] == attached["source_table"]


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


def test_ordinal_selectors_preserve_mount_strings_and_require_exact_positive_rows(assets):
    query = {"table": "nodes", "columns": ["_source_row", "glottocode"]}
    selected = read_source_table(
        assets, "glottolog", **query, record_ids=["1", "2"],
        filters=[("_source_row", ["2", "3"]), ("_source_row", [2])],
    )
    (row,) = selected["rows"]
    assert row["ordinal"] == row["values"]["_source_row"] == 2
    assert row["source_id"] == "2"
    assert list(row["values"]) == query["columns"]
    for invalid in (True, False, 1.0, "01", "1.0", "+1", " 1", "0", "١", str(2**63)):
        with pytest.raises(ValueError, match="_source_row"):
            read_source_table(assets, "glottolog", **query, filters=[("_source_row", [1, invalid])])
    with pytest.raises(KeyError, match="Unknown record"):
        read_source_table(assets, "glottolog", **query, record_ids=["02"])
    with pytest.raises(KeyError, match="99999"):
        read_source_table(
            assets, "glottolog", **query, record_ids=["2", "99999"],
            filters=[("_source_row", ["2"])],
        )


def test_mount_checks_declared_ids_without_requiring_a_matching_filter(assets):
    query = {"table": "observations", "filters": [("language_id", ["not-present"])]}
    empty = read_source_table(assets, "grambank", **query, record_ids=["zero"])
    assert empty["rows"] == []
    with pytest.raises(KeyError, match="unknown-id"):
        read_source_table(assets, "grambank", **query, record_ids=["zero", "unknown-id"])
    for fields in ([], ["value_raw", "value_raw"]):
        with pytest.raises(ValueError, match="column|Column"):
            read_source_table(assets, "grambank", **query, columns=fields)


def test_ordinal_mount_and_public_knowledge_reread_share_the_same_row(assets, tmp_path):
    from types import SimpleNamespace

    from grammosaic.errors import ConflictError
    from grammosaic.research.code_inputs import SourceTableInput, resolve_files
    from grammosaic.research.knowledge.scope import public_record, reread

    service = SimpleNamespace(exploration_assets=lambda: assets)
    request = SourceTableInput(
        name="nodes.json",
        kind="source_table",
        source="glottolog",
        table="nodes",
        record_ids=["1", "2"],
        filters=[{"column": "_source_row", "values": ["2"]}],
        columns=["glottocode"],
    )
    directory = tmp_path / "files"
    (file,) = resolve_files(service, "owner", "study", [request], directory)
    assert file.rows == 1
    raw = (directory / file.name).read_bytes()
    record = public_record(file, raw, "/rows/0/values/glottocode")
    address = record["source_address"]
    assert address["ordinal"] == 2 and address["record"] == "2"
    assert reread(service, address)["value"] == {"glottocode": record["value"]}
    with pytest.raises(ConflictError):
        reread(service, {**address, "ordinal": True, "record": "1"})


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
