from research_data.observation_context import observation_context, society_context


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
