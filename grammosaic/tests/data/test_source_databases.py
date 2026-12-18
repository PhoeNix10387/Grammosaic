"""Check the installed native stores independently of the research sample."""

import sqlite3

import pytest
from research_data.access import open_database
from research_data.source_catalog import PUBLIC_SOURCES

from scripts.data.audit import audit
from tests.fixtures.data.code_foundation import make_sources


def test_source_reads_never_create_missing_database(tmp_path):
    with pytest.raises((sqlite3.OperationalError, FileNotFoundError)):
        open_database("grambank", root=tmp_path)
    assert not list(tmp_path.iterdir())


def test_source_audit_uses_original_units(tmp_path):
    foundation, _ = make_sources(tmp_path)
    checks = audit(foundation.root)
    assert set(checks) == set(PUBLIC_SOURCES)
    assert {row["integrity"] for row in checks.values()} == {"ok"}
    assert checks["glottolog"]["duplicate_ids"] == 0
    assert checks["glottolog"]["missing_ancestor_ids"] == []
    for table in ("register", "languages"):
        unit = checks["autotyp"]["units"][table]
        assert unit["distinct_lids"] >= 1
        assert unit["rows_without_lid"] == unit["repeated_lids"] == 0
        assert unit["lids_not_in_register"] == unit["lids_not_projected"] == []
    with foundation.open("grambank") as reader:
        assert checks["grambank"]["tables"]["observations"] == len(
            list(reader.table("observations"))
        )
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            reader.connection.execute("DELETE FROM observations")
