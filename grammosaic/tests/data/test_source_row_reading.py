import json
import sqlite3

import pytest

from grammosaic.data.sources.database import SourceDatabase
from tests.fixtures.data.legacy_store import Store


@pytest.fixture
def source(tmp_path):
    store = Store(tmp_path / "records.sqlite")
    store.table(
        "observations",
        [
            {"ID": "same", "value": 0},
            {"ID": "same", "value": None},
            {"value": {"nested": [1, "0"]}},
            {"ID": "", "value": False},
        ],
        {},
    )
    store.table("other", [{"ID": "same", "value": 99}], {})
    store.db.execute(
        "INSERT INTO metadata VALUES ('preparation',?)",
        (json.dumps({"database": "synthetic", "release": {"tag": "test"}}),),
    )
    store.db.commit()
    store.db.close()
    return SourceDatabase(tmp_path)


def test_original_ordinals_disambiguate_missing_and_repeated_ids(source):
    rows = list(source.read_rows("observations"))
    assert [(r["ordinal"], r["source_id"]) for r in rows] == [
        (1, "same"),
        (2, "same"),
        (3, None),
        (4, ""),
    ]
    assert list(source.read_rows("observations", source_id="same")) == rows[:2]
    assert list(source.read_rows("observations", ordinal=3)) == rows[2:3]
    assert list(source.read_rows("observations", ordinal=2, source_id="same")) == rows[1:2]
    assert list(source.read_rows("observations", source_id="")) == rows[3:]
    assert rows[2]["payload"] == {"value": {"nested": [1, "0"]}}
    assert list(source.records("observations")) == [r["payload"] for r in rows]
    assert list(source.records("observations", source_id="same")) == [
        r["payload"] for r in rows[:2]
    ]
    assert source.description() == {"database": "synthetic", "release": {"tag": "test"}}


def test_exact_selectors_do_not_fall_back_or_cross_tables(source):
    assert list(source.read_rows("observations", ordinal=99)) == []
    assert list(source.read_rows("observations", ordinal=3, source_id="same")) == []
    assert list(source.read_rows("observations", source_id="absent")) == []
    assert list(source.read_rows("other", ordinal=1))[0]["payload"]["value"] == 99
    with pytest.raises(KeyError):
        list(source.read_rows("observations' OR 1=1 --"))


@pytest.mark.parametrize("ordinal", [0, -1, True, 1.0, "1"])
def test_invalid_ordinal_is_rejected(source, ordinal):
    with pytest.raises(ValueError, match="positive integer"):
        list(source.read_rows("observations", ordinal=ordinal))


@pytest.mark.parametrize("selection", [{"table": ""}, {"table": None}, {"source_id": 1}])
def test_invalid_selectors_are_rejected(source, selection):
    with pytest.raises(ValueError):
        list(source.read_rows(**{"table": "observations", **selection}))


def test_read_connection_cannot_write_or_create_database(source, tmp_path):
    with source.connect() as db, pytest.raises(sqlite3.OperationalError, match="readonly"):
        db.execute("DELETE FROM records")
    missing = tmp_path / "missing"
    with pytest.raises(sqlite3.OperationalError):
        list(SourceDatabase(missing).read_rows("observations"))
    assert not missing.exists()


def test_corrupt_payload_is_not_hidden(source):
    with sqlite3.connect(source.path) as db:
        db.execute("UPDATE records SET payload='[]' WHERE table_name='other'")
    with pytest.raises(ValueError, match="payload must be an object"):
        list(source.read_rows("other"))
