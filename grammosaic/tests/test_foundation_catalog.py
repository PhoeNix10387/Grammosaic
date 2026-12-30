"""Foundation discovery preserves source identities without a legacy card projection."""

import pytest

from grammosaic.data.sources.foundation import FoundationData
from grammosaic.data.variables.catalog import FoundationCatalog, card_sha256
from grammosaic.errors import ConflictError


def test_synthetic_descriptor_hash_and_search(tmp_path, monkeypatch):

    class Reader:
        missing = [""]
        datatype = "string"

        def schema(self, name):
            assert name == "observations"
            return {"columns": {"value_raw": {"null": self.missing, "datatype": self.datatype}}}

        def __init__(self, database):
            self.database = database
            self.path = tmp_path / (database + ".sqlite")
            if not self.path.exists():
                self.path.touch()
            self.metadata = {"source": {"snapshot_commit": "source-version"}}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def table(self, name, *, raw=False):
            if name in {"datasets", "chapters", "topics"}:
                return iter([])
            if name == "codes":
                return iter([{"variable_id": "same", "code_id": "one", "name": "present"}])
            rows = [{"variable_id": "same", "name": "Possession", "description": "Alienability"}]
            if self.database == "wals":
                rows[0]["chapter_id"] = "1"
                rows.append({"variable_id": "second", "name": "Second feature", "chapter_id": "1"})
            return iter(rows)

    class Discovery:
        def __init__(self, database):
            self.source = Reader(database)
            self.discovery_path = tmp_path / (database + ".discovery.sqlite")
            if not self.discovery_path.exists():
                self.discovery_path.touch()
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def measurements(self):
            return list(self.source.table("variables"))
        def measurement(self, variable_id):
            row = next(r for r in self.measurements() if r["variable_id"] == variable_id)
            return {**row, "source": self.source.database,
                    "measurement_id": f"{self.source.database}:variable:{variable_id}",
                    "codes": list(self.source.table("codes"))}
        def records(self, kind):
            if kind == "sections" and self.source.database == "wals":
                yield {"section_id": "wals:section:1", "text": "UniqueChapterTerminology"}

    monkeypatch.setattr(
        FoundationData, "open_discovery", lambda self, database: Discovery(database)
    )
    catalog = FoundationCatalog(tmp_path)
    other = FoundationCatalog(tmp_path)
    assert catalog.cards == other.cards
    with monkeypatch.context() as patch:
        patch.setattr(Reader, "missing", ["", "NA"])
        assert FoundationCatalog(tmp_path).cards != catalog.cards
    with monkeypatch.context() as patch:
        patch.setattr(Reader, "datatype", "integer")
        assert FoundationCatalog(tmp_path).cards != catalog.cards
    card = catalog.card("grambank:same")
    assert "parameter" not in card and "context" not in card
    assert catalog.cards[card["id"]]["sha256"] == card_sha256(card)
    card["codes"].clear()
    assert catalog.card(card["id"])["codes"]
    assert catalog.card("dplace:same")["object_kind"] == "society"
    catalog.measurements([catalog.cards["grambank:same"]])
    with pytest.raises(ConflictError):
        catalog.measurements([catalog.cards["grambank:same"]] * 2)
    measurements = list(catalog.discovery_records("measurements"))
    assert {r["id"] for r in measurements} == set(catalog.cards)
    assert measurements[0]["measurement_id"] == "grambank:variable:same"
    assert measurements[0]["sha256"] == catalog.cards["grambank:same"]["sha256"]
    assert len(list(catalog.discovery_records("sections"))) == 1
    supplement = tmp_path / "wals.discovery.sqlite"
    supplement.write_text("new section offsets")
    with pytest.raises(ConflictError):
        catalog.check()
    changed = FoundationCatalog(tmp_path)
    assert changed.fingerprint != catalog.fingerprint
    (tmp_path / "grambank.sqlite").write_text("changed")
    with pytest.raises(ConflictError):
        catalog.check()


def test_actual_foundation_definitions(public_data_root):
    root = public_data_root
    if not (root / "databases/grambank/prepared/data.sqlite").exists():
        pytest.skip("Read-only foundation fixture is unavailable")
    access = pytest.importorskip("research_data.access")

    if not hasattr(access, "open_database"):
        pytest.skip("Requires isolated research-data 0.2 PYTHONPATH")
    data = FoundationData(root)
    for identity in ("grambank:GB059", "dplace:EA066", "dplace:BirdRichness", "wals:81A"):
        details = data.source_details(identity)
        assert details["variable"]["variable_id"] == identity.split(":", 1)[1]
        assert details["source"]["version"]
        assert data.definition(identity).id == identity
    birds = data.source_details("dplace:BirdRichness")
    assert birds["dataset"]["contribution_id"] == "dplace-dataset-jenkins"
    assert "dplace-dataset-ea" in birds["society_collections"]
    assert data.source_details("wals:81A")["documents"][0]["document_id"]
    assert "text" not in data.source_details("wals:81A")["documents"][0]
    catalog = FoundationCatalog(root)
    assert catalog.card("wals:81A")["codes"]
    for database in ("autotyp", "glottolog", "edge"):
        with data.open(database) as reader:
            assert reader.metadata["source"]


def test_literal_mentions_preserve_source_identity_and_code_boundaries():
    catalogue = FoundationCatalog.__new__(FoundationCatalog)
    catalogue.cards = {i: {} for i in ("wals:81A", "grambank:GB051", "dplace:GB051",
                                        "dplace:CARNEIRO4_001", "dplace:K1")}
    text = "比较 wals:81a、gb051 和 CARNEIRO4_001，另查K1"
    assert catalogue.mentioned_ids(text) == set(catalogue.cards)
    assert catalogue.mentioned_ids("811A GB0510 xCARNEIRO4_001 K12") == set()
