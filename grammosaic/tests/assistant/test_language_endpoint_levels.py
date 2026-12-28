"""A Grambank object need not represent one language, even on a joint sample."""

import json
from collections import Counter

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.code_inputs import CommonSampleInput, resolve_files
from grammosaic.research.common_samples import formation_rows, materialize
from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.objects import RecordTarget
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools


def test_frozen_grambank_levels_follow_the_source_through_diagnosis_and_mount(tools, tmp_path):
    ctx = begin(tools)
    study = tools.service, ctx.owner, ctx.research_id
    columns = ["grambank:GB020", "grambank:GB021"]
    result = call(tools, ctx, "data.connections", kind="coverage", measurement_ids=columns)
    ref = result.data["value"]["summary"]["matched_sample"]["sample_ref"]
    sample = materialize(*study, ref)
    with tools.service.evidence.foundation.open("grambank") as source:
        levels = {
            "grambank:" + row["language_id"]: row["level"]
            for row in source.table("languages", columns=["language_id", "level"])
        }
    expected = Counter(levels[row["language_key"]] for row in sample["members"])
    trace = read_trace(*study, RecordTarget(kind="common_sample", id=ref))
    assert trace.original["language_object_levels"] == expected
    assert set(expected) == {"language", "dialect", "family"}

    family = "grambank:poly1242"
    # Grambank still records nuuu1241 as a language despite its Glottolog family node.
    language = "grambank:nuuu1241"
    frozen = {}
    for stage in sample["formation"]["stages"]:
        name, column = stage["stage"], stage.get("column_id")
        keys = set()
        for row in formation_rows(tools.service, ctx.research_id, sample, name, column):
            keys.add(row["language_key"])
            if (
                name == "enumerated_population"
                and column == columns[0]
                and row["object_key"] in {family, language}
            ):
                frozen[row["object_key"]] = row
        assert stage["language_object_levels"] == Counter(levels[key] for key in keys)
    assert frozen[family]["records"][0]["raw_code"] == "GB020-1"
    assert frozen[family]["source_groups"]["grambank.languages.level"] == "family"
    assert frozen[language]["source_groups"]["grambank.languages.level"] == "language"

    for key in (family, language):
        receipt = call(
            tools, ctx, "exploration.sample", sample_ref=ref, view="observations", object_key=key
        )
        evidence = compact(receipt.model_dump())["data"]["value"]["observation_evidence"]
        observations = evidence["observations"]
        assert {row["column_id"] for row in observations} == set(columns)
        assert all(
            row["source_groups"]["grambank.languages.level"] == levels[key] for row in observations
        )

    audit = {"base": "joint", "by": ["language_key"], "group": [family]}
    receipt = call(tools, ctx, "exploration.diagnose", sample_ref=ref, audit=audit, view="members")
    view = compact(receipt.model_dump())["data"]["value"]
    mount = CommonSampleInput(
        kind="common_sample", name="selection.json", sample_ref=ref, audit=audit
    )
    folder = tmp_path / "diagnostic"
    (item,) = resolve_files(*study, [mount], folder, seal=False)
    mounted = json.loads((folder / item.name).read_text())
    for reading in (view, mounted):
        assert Counter(reading["base"]["language_object_levels"]) == expected
        assert Counter(reading["selected"]["language_object_levels"]) == Counter(family=1)
        (row,) = reading["rows"]
        assert row["language_key"] == family
        assert row["language_object_level"] == "family"


def test_pairing_counts_each_language_object_once_and_retains_unpaired_family(tools):
    ctx = begin(tools)
    coverage = call(
        tools,
        ctx,
        "data.connections",
        kind="coverage",
        measurement_ids=["grambank:GB020", "dplace:EA066"],
    )
    ref = coverage.data["value"]["summary"]["matched_sample"]["sample_ref"]

    def select(key):
        receipt = call(
            tools,
            ctx,
            "exploration.diagnose",
            sample_ref=ref,
            audit={"base": "candidates", "by": ["language_key"], "group": [key]},
        )
        result = compact(receipt.model_dump())["data"]["value"]
        assert result["matching"]["language_source"] == "grambank"
        return result["selected"]

    family = select("grambank:poly1242")
    assert family["language_object_levels"] == {"family": 1}
    assert family["societies"] == family["joint"] == 0

    shoshoni = select("grambank:shos1248")
    assert shoshoni["units"] == shoshoni["societies"] > 1
    assert shoshoni["language_object_levels"] == {"language": 1}

    # Withhold one of several complete links. The original object still contributes.
    sample = materialize(tools.service, ctx.owner, ctx.research_id, ref)
    links = [
        r["society_key"] for r in sample["members"] if r["language_key"] == "grambank:shos1248"
    ]
    assert len(links) > 1
    comparison = call(
        tools,
        ctx,
        "exploration.pairing_compare",
        sample_ref=ref,
        changes=[dict(society_key=links[0], language_key=None, basis="Test a shared endpoint")],
    )
    value = compact(comparison.model_dump())["data"]["value"]
    before, after = value["baseline"], value["scenario"]
    assert after["count"] == before["count"] - 1
    assert after["language_count"] == before["language_count"] < after["count"]
    assert after["language_object_levels"] == before["language_object_levels"]
    assert sum(after["language_object_levels"].values()) == after["language_count"]
