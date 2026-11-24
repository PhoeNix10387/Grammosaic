"""Compact-wide example with a synthetic classification source store."""

import pytest

from grammosaic.data.samples.preparation_types import SourceIdentity
from grammosaic.data.samples.readable_utils import key
from tests.fixtures.data.legacy_store import Store, dump
from tests.fixtures.data.preparation import node
from tests.fixtures.modeling.additive import fixture, slim


@pytest.fixture
def example(tmp_path):
    source, catalog, _, context = fixture(["nominal"])
    records = [
        node("fami0001", "family"),
        node("lang0001", "language", ["fami0001"], name="First language"),
        node("dial0001", "dialect", ["fami0001", "lang0001"]),
        node("lang0002", "language", ["fami0001"]),
        node("isol0001", "language"),
        node("part0001", "language", ["fami0001", "lost0001"]),
    ]
    root = tmp_path / "data"
    store = Store(root / "databases/prepared/glottolog/records.sqlite")
    store.table("languoids", records, {})
    store.db.execute(
        "INSERT INTO metadata VALUES ('preparation',?)",
        (
            dump(
                {
                    "database": "glottolog",
                    "source": "fixed",
                    "provenance": {"version": "fixed"},
                    "tables": {"languoids": len(records)},
                }
            ),
        ),
    )
    store.db.commit()
    store.db.close()
    source.sources["glottolog"] = SourceIdentity(snapshot="fixed", version="fixed")
    catalog.header["source_table_content_ids"]["glottolog"] = {
        "languoids": key("languoids", records)
    }
    codes = [
        "lang0001",
        "lang0001",
        "dial0001",
        "isol0001",
        None,
        "absent01",
        "part0001",
        "lang0002",
    ]
    by_code = {r["ID"]: r for r in records}
    for language, code in zip(source.population.languages, codes, strict=True):
        obj = context[language.object_key]
        obj["glottocode"] = code
        obj["classification_path"] = (
            [*by_code.get(code, {}).get("ancestors", []), code] if code else []
        )
        obj["classification"]["language_classification_root_code"] = (
            "fami0001"
            if code in {"lang0001", "dial0001", "lang0002"}
            else "isol0001"
            if code == "isol0001"
            else None
        )
    return slim(source, catalog), root, records
