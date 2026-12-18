"""Read the installed real sources; build only temporary discovery supplements."""

import hashlib
import os
from pathlib import Path

import pytest
from research_data.access import open_database
from research_data.discovery import DiscoveryReader
from research_data.preprocessing.discovery import prepare
from snapshot_paths import DATA_ROOT

ROOT = Path(os.environ.get("RESEARCH_DATA_DISCOVERY_ROOT", DATA_ROOT))


@pytest.mark.parametrize("database", ["dplace", "grambank", "wals"])
def test_real_definitions_codes_and_sections_are_lossless(database, tmp_path):
    source_path = ROOT / "databases" / database / "prepared" / "data.sqlite"
    if not source_path.exists():
        pytest.skip(
            "Installed prepared sources are needed for the discovery source check"
        )
    before = source_path.stat()
    supplement = prepare(database, root=ROOT, output=tmp_path / "discovery.sqlite")
    with (
        open_database(database, root=ROOT) as source,
        DiscoveryReader(database, root=ROOT, discovery_path=supplement) as discovery,
    ):
        variables = list(source.table("variables"))
        actual = {r["variable_id"]: r for r in discovery.measurements()}
        assert set(actual) == {r["variable_id"] for r in variables}
        for row in variables:
            assert {k: actual[row["variable_id"]][k] for k in row} == row
        expected_codes = list(source.table("codes"))
        actual_codes = list(discovery.records("codes"))
        assert len(actual_codes) == len(expected_codes)
        for expected, observed in zip(expected_codes, actual_codes, strict=True):
            assert {k: observed[k] for k in expected} == expected
        documents = discovery.documents()
        assert len({d["document_id"] for d in documents}) == len(documents)
        for metadata in documents:
            doc = discovery.document(metadata["document_id"])
            loc = doc["source_locator"]
            original = next(
                source.table(loc["table"], filters={loc["key"]: loc["value"]})
            )
            assert doc["text"] == original[loc["field"]]
            pieces = discovery.sections(document_id=doc["document_id"])
            complete = []
            end = 0
            for piece in pieces:
                assert piece["start_offset"] == end
                full = discovery.section(piece["section_id"])
                text = full["text"]
                assert text == doc["text"][piece["start_offset"] : piece["end_offset"]]
                assert (
                    hashlib.sha256(text.encode()).hexdigest() == piece["content_sha256"]
                )
                complete.append(text)
                end = piece["end_offset"]
            assert "".join(complete) == doc["text"]
        if database == "wals":
            chapters = [
                d for d in documents if d["source_locator"]["table"] == "chapter_texts"
            ]
            assert len(chapters) == len(list(source.table("chapter_texts"))) == 152
            shared = [d for d in chapters if d["source_locator"]["value"] == "144"]
            assert len(shared) == 1
            links = [
                r
                for r in discovery.links()
                if r["document_id"] == shared[0]["document_id"]
            ]
            assert len({r["variable_id"] for r in links}) == 25
            assert {r["relation"] for r in links} == {"shared_context"}
            # Explicit Map headings narrow membership; source bodies stay stored once.
            assert {r["scope"] for r in links} == {"measurement", "chapter"}
            selected = discovery.sections(
                variable_id="144F", document_id=shared[0]["document_id"]
            )
            assert selected
            assert not any("Map 144G:" in " ".join(r["heading_path"]) for r in selected)
            assert any(
                r["content_role"] == "coding"
                for r in discovery.sections(variable_id="30A")
            )
            assert all(
                r["scope"] == "measurement"
                for r in discovery.links("58A")
                if r["scope_basis"]["kind"] == "values_caption"
            )
        elif database == "dplace":
            assert len(discovery.measurement("EcoRegion")["codes"]) == 828
            assert (
                "excluding purely political and religious statuses"
                in discovery.measurement("EA066")["description"]
            )
            assert (
                discovery.measurement("BirdRichness")["dataset_id"]
                == "dplace-dataset-jenkins"
            )
        else:
            headings = [
                r["heading_path"] for r in discovery.sections(variable_id="GB059")
            ]
            assert any(path and path[-1] == "Procedure" for path in headings)
            assert any(path and path[-1] == "Examples" for path in headings)
    after = source_path.stat()
    assert (before.st_size, before.st_mtime_ns, before.st_ino) == (
        after.st_size,
        after.st_mtime_ns,
        after.st_ino,
    )
