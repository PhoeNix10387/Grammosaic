"""Synthetic independent-exploration assets shared by focused tests."""

import json
import sqlite3

import pytest

from grammosaic.data.sources.database import SourceDatabase
from grammosaic.data.sources.read_assets import ReadAssets
from tests.fixtures.data.legacy_read_assets import build_read_assets
from grammosaic.data.variables.catalog import VariableCatalog
from tests.fixtures.data.preparation import auxiliary, entity, node, observation, society
from tests.fixtures.data.preparation import sources as sources


@pytest.fixture
def exploration(sources, tmp_path):
    root, write = sources
    write(
        "grambank",
        ["Y1", "Y2"],
        [
            observation("zero", "Y1", "l1", "0", code="Y1-0", Comment="original"),
            observation("null", "Y1", "l2", None),
            observation("repeated", "Y1", "l4", "0", code="Y1-0"),
            observation("repeated", "Y1", "l4", "1", code="Y1-1"),
            observation("missing", "Y1", "l5", "9", code="Y1-9"),
            observation("unknown", "Y2", "l1", "9", code="Y2-9"),
            observation("empty", "Y2", "l2", ""),
        ],
        [
            entity("l1", "lang0001", Name="Language one", Latitude=10, Longitude=20),
            entity("l2", "lang0002"),
            entity("l3", "lang0003"),
            entity("l4", "lang0001"),
            entity("l5", None),
        ],
        codes=[
            {"ID": "Y1-0", "measure": "Y1", "Name": "Absent"},
            {"ID": "Y1-1", "measure": "Y1", "Name": "Present"},
            {"ID": "Y1-9", "measure": "Y1", "Name": "Missing data"},
            {"ID": "Y2-9", "measure": "Y2", "Name": "Unknown"},
        ],
    )
    write(
        "wals",
        ["Y3"],
        [observation("w1", "Y3", "w1", "yes", code="Y3-1")],
        [entity("w1", "lang0002")],
        codes=[{"ID": "Y3-1", "measure": "Y3", "Name": "Present"}],
    )
    write(
        "dplace",
        ["X1", "X2", "X3", "E1", "E2"],
        [
            observation("x1", "X1", "s1", "12.5", Year="1900"),
            observation("x2", "X2", "s2", "0"),
            observation("x3", "X3", "s4", "3"),
            observation("e1a", "E1", "s1", "10"),
            observation("e1b", "E1", "s4", "20"),
            observation("e2a", "E2", "s1", "100"),
            observation("e2b", "E2", "s4", "200"),
        ],
        [
            society("s1", "lang0001", Name="Society one", Latitude=11, Longitude=21),
            society("s2", "lang0001"),
            society("s3", "lang0002"),
            society("s4", "lang0003", collection="other"),
        ],
        parameter_extra={
            "X1": {"type": "continuous", "Contribution_ID": "sample"},
            "X2": {"type": "continuous", "Contribution_ID": "sample"},
            "X3": {"type": "continuous"},
            "E1": {"type": "continuous", "Contribution_ID": "jenkins"},
            "E2": {"type": "continuous", "Contribution_ID": "kreft"},
        },
    )
    auxiliary(
        root,
        [
            node("fami0001", "family", name="Family one"),
            node("lang0001", "language", ["fami0001"]),
            node("bran0001", "family", ["fami0001"], name="Original branch"),
            node("lang0002", "language", ["fami0001", "bran0001"]),
            node("unused01", "language", name="Outside population"),
            node("lang0003", "language", name="Isolate"),
        ],
    )
    # Populate the installed source-local catalog just as source preprocessing does.
    for database in ("grambank", "wals", "dplace"):
        source = SourceDatabase(root / "databases/prepared" / database)
        with source.connect() as connection:
            ids = [
                database + ":" + json.loads(payload)["ID"]
                for (payload,) in connection.execute(
                    "SELECT payload FROM records WHERE table_name='parameters.csv'"
                )
            ]
        cards = source.variables(ids)
        with sqlite3.connect(source.path) as connection:
            connection.executemany(
                "INSERT INTO cards VALUES (?,?)",
                [(card.id, json.dumps(card.source_metadata)) for card in cards],
            )
    output = tmp_path / "synthetic-read-assets"
    build_read_assets(root, output)
    return ReadAssets(output), VariableCatalog(root / "databases/prepared")
