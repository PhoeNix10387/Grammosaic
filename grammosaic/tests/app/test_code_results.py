from types import SimpleNamespace

from grammosaic.research import code_results


def test_partial_reading_preserves_field_names_and_diagnostic_evidence():
    sources = code_results._Sources(None, None, None, SimpleNamespace(id="run"))
    name = "estimate.science.json"
    item = dict(
        key="x",
        kind="estimate",
        label="Mean",
        source={"file": "data.csv", "rows": [0]},
        fields={"point": " mean"},
    )
    document = {
        "title": "Estimates",
        "items": [item],
        "unassigned": [
            {"message": "No affected aspect"},
            {
                "affects": "unknown",
                "message": "Check rows",
                "source": {
                    "file": "data.csv",
                    "rows": [1, 0],
                },
            },
        ],
    }
    sources.objects["run", name] = document
    sources.tables["run", "data.csv"] = (["mean", " mean"], [["9", "1"], ["8", "2"]])
    sources.digests["run", "data.csv"] = "digest"

    reading = code_results._read(sources, name)
    assert len(reading.unreadable) == 1
    result = code_results.assistant_reading(reading, detailed=True)
    (issue,) = result["unassigned_run_diagnostics"]
    for action in ("read", "mount"):
        link = issue["evidence"][action]
        pointer = link.get("arguments", link)["source_pointer"]
        assert code_results.at_pointer(document, pointer) == {"file": "data.csv", "rows": [1, 0]}
    assert result["items"][0]["values"] == {"point": "1"}
