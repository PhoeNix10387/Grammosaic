import sqlite3

import pytest

from grammosaic.data.sources.database import SourceDatabase
from tests.fixtures.data.legacy_store import Store


def test_source_reads_never_create_missing_database(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        SourceDatabase(tmp_path / "missing").description()
    assert not (tmp_path / "missing").exists()


def test_source_audit_uses_original_units(tmp_path):
    from scripts.data.audit import audit

    directory = tmp_path / "autotyp"
    store = Store(directory / "records.sqlite")
    store.table("Register", [{"LID": 1}], {})
    store.table("Relations", [{"LID": 1}, {"LID": 1}, {"LID": 2}, {"LID": None}], {})
    store.db.commit()
    store.db.close()
    checks = audit(tmp_path)["autotyp"]
    assert checks["integrity"] == "ok"
    assert checks["units"]["Relations"] == {
        "distinct_lids": 2,
        "rows_without_lid": 1,
        "repeated_lids": 1,
        "lids_not_in_register": ["2"],
    }
