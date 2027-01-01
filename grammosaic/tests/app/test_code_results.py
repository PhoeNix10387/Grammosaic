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


def _reading(members, *, seed=1, level=0.95):
    sources = code_results._Sources(None, None, None, SimpleNamespace(id="run"))
    name = "estimate.science.json"
    sources.objects["run", "fit.json"] = dict(
        point=1,
        calculation=dict(
            statistic={"name": "mean"},
            interval={"level": level},
            randomness={"seed": seed},
            members=members,
        ),
    )
    sources.digests["run", "fit.json"] = "digest"
    relations = []
    if members is not None:
        relations.append(
            dict(role="calculation", source=dict(file="fit.json", pointer="/calculation"))
        )
    sources.objects["run", name] = dict(
        title="Mean",
        items=[
            dict(
                key="mean",
                kind="estimate",
                label="Mean",
                source=dict(file="fit.json"),
                fields=dict(point="point"),
                relations=relations,
            )
        ],
    )
    return code_results._read(sources, name)


def test_compare_script_evidence_by_member_and_weight_independently_of_point_or_order():
    a, b, c = (dict(unit_key=key, weight=1, value=1) for key in "abc")
    first = _reading([a, b])
    summary = code_results.assistant_reading(first, detailed=True)["items"][0]["calculation"]
    assert summary["origin"] == "script"
    assert summary["member_count"] == 2 and "members" not in summary
    assert summary["source"]["arguments"]["pointer"] == "/calculation"
    assert summary["sha256"] == "digest"

    def changes(other):
        pair = code_results.difference(first, other)["shared"][0]
        assert pair["values_changed"] == {}
        return pair["calculation_changed"]

    assert changes(_reading([b, a], level=0.9)) == dict(
        members=False,
        weights=False,
        contributions=False,
        statistic=False,
        interval=True,
        randomness=False,
    )
    assert changes(_reading([a, c]))["members"]
    reweighted = changes(_reading([a, b | {"weight": 3}]))
    assert not reweighted["members"] and reweighted["weights"] and reweighted["contributions"]
    assert changes(_reading([a, b], seed=2))["randomness"]
    assert changes(_reading(None)) is None
    invalid = _reading([a, a])
    assert invalid.items[0].restricted and changes(invalid) is None
