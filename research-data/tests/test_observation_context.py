import pytest
from snapshot_paths import DATA_ROOT

from research_data.access import open_database
from research_data.citations import citation_strings, cited_works
from research_data.observation_context import (
    observation_context,
    snapshot_observation,
    society_context,
)


def test_cldf_bibliographic_key_is_independent_of_the_locator():
    cell = " work[1-3] ; other ; work[12, 21] ; work "
    assert citation_strings(cell) == ["work[1-3]", "other", "work[12, 21]", "work"]
    assert cited_works(cell) == cited_works(citation_strings(cell)) == ["other", "work"]
    assert cited_works(None) == cited_works("  ;  ") == []
    assert cited_works(["a-b", "A-B[35]"]) == ["A-B", "a-b"]


def test_period_range_unknowns_and_page_references():
    raw = {"sub_case": "Village A", "source": ["work[1]", "work[3]"], "year": "1900-02"}
    result = observation_context("dplace", raw)
    assert result["source_works"] == ["work"]
    assert result["source_citations"] == raw["source"]
    assert result["observation_time"]["year"] is None
    assert result["source_notes"] == {"sub_case": "Village A"}
    assert observation_context("wals", {"source": ""}) == {"source_works": []}
    assert "observation_time" not in observation_context("grambank", raw)
    assert society_context(None)["status"] == "source_unavailable"
    assert society_context({"glottocode_comment": None})["status"] == "retrieved"


def installed_version(source):
    if not (DATA_ROOT / "databases" / source / "prepared" / "data.sqlite").is_file():
        pytest.skip("Requires the prepared source snapshot")
    with open_database(source, root=DATA_ROOT) as reader:
        return reader.metadata["source"]["snapshot_commit"]


def test_wals_snapshot_locators_and_example_order():
    version = installed_version("wals")
    args = (DATA_ROOT, "wals", version, "39A-abi")
    with pytest.raises(ValueError):
        snapshot_observation(*args, ordinal=[104, 105])
    assert snapshot_observation(*args, ordinal=105) is None
    assert snapshot_observation(DATA_ROOT, "wals", "other", "39A-abi") is None
    data = snapshot_observation(*args, ordinal=104)
    assert data["observation"]["value_raw"] == "3"
    assert data["code"]["code_id"] == "39A-3"
    assert data["source_citations"] == ["Najlis-1966[53-56]"]
    assert data["chapter"]["contributor"] == "Michael Cysouw"
    assert [
        (r["example_id"], r["_source_row"], r["primary_text"]) for r in data["examples"]
    ] == [("igt-3399", 3382, "aim"), ("igt-3400", 3383, "akəm")]
    other = snapshot_observation(DATA_ROOT, "wals", version, "61A-ame")
    assert other["source_works"] == ["Roberts-1987"]
    assert other["source_citations"] == ["Roberts-1987[155 (b) (i), 738]"]


def test_grambank_dialect_and_coding_instructions():
    version = installed_version("grambank")
    data = snapshot_observation(DATA_ROOT, "grambank", version, "GB020-akla1241")
    assert data["language"]["level"] == "dialect"
    assert data["language"]["language_level_id"] == "akla1240"
    assert data["coders"][0]["name"] == "Rebekah Hayes"
    assert data["source_notes"]["source_comment"] == "Chai (1971:68, 217-218)"
    assert "## Procedure" in data["variable"]["description"]
    unknown = snapshot_observation(DATA_ROOT, "grambank", version, "GB020-abad1241")
    assert unknown["code"] is None and unknown["observation"]["value_raw"] == "?"


def test_dplace_estimate_specific_notes_and_subgroup():
    version = installed_version("dplace")
    data = snapshot_observation(DATA_ROOT, "dplace", version, "binford-3165")
    assert data["society"]["society_id"] == "B204"
    assert data["dataset"]["contributor"] == "Binford, Lewis R."
    assert data["observation_time"]["year"] == 1860
    assert data["observation"]["value_raw"] == "9.6"
    assert (
        data["source_notes"]["sub_case"]
        == "Special reference to Kaibab Southern Paiute"
    )
    assert "two estimates" in data["source_notes"]["admin_comment"]
    assert data["source_citations"] == ["eulerandfowler1966[35]"]
