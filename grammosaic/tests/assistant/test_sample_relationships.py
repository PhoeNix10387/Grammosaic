import json
from collections import Counter
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.code_inputs import PhylogenyInput, resolve_files
from grammosaic.research.common_samples import materialize
from grammosaic.research.relationship_inputs import sample_relationships
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools


def _file(tools, ctx, path, request):
    mount = PhylogenyInput(**request)
    (item,) = resolve_files(tools.service, ctx.owner, ctx.research_id, [mount], path, seal=False)
    payload = json.loads((path / item.name).read_text())
    assert item.rows == len(payload["members"])
    assert item.provenance["summary"] == payload["summary"]
    return payload


def test_match_tree_and_site_on_the_same_frozen_members(tools, tmp_path):
    ctx = begin(tools)
    result = call(
        tools, ctx, "data.connections", kind="coverage", measurement_ids=["wals:63A", "wals:64A"]
    )
    ref = result.data["value"]["summary"]["matched_sample"]["sample_ref"]
    receipt = call(
        tools,
        ctx,
        "exploration.sample",
        sample_ref=ref,
        view="relationships",
        object_key="wals:abk",
    )
    value = compact(receipt.model_dump())["data"]["value"]["relationships"]
    s = value["summary"]
    assert s["language_match_kinds"] == dict(
        exact_leaf=81,
        grafted_leaf=4,
        parent_language_reference=3,
        group=1,
        independent=1,
        unavailable=1,
    )
    assert s["exact_with_coordinates"] == 81
    assert s["languages"]["objects"] == 91
    assert s["languages"]["missing_coordinates"] == 0
    assert value["object"]["language_reference"]["reference_id"] == "edge:STATE_0:11251"
    inputs = _file(tools, ctx, tmp_path / "tree", value["mount"])
    assert inputs["objects"]["wals:abk"] == value["object"]
    facts = value["object"]["evidence"]
    assert facts["edge_matches"][0]["node_id"] == facts["reference"]["node_id"]
    assert facts["lineage"][-1]["glottocode"] == value["object"]["glottocode"]
    for obj in inputs["objects"].values():
        ref_info = obj["language_reference"]
        evidence = obj["evidence"]
        if ref_info["match_kind"] == "parent_language_reference":
            assert not evidence["edge_matches"]
            assert ref_info["inherited_from"] in {n["glottocode"] for n in evidence["lineage"]}
            assert evidence["reference"]["reference_id"] == ref_info["reference_id"]
        elif ref_info["match_kind"] == "grafted_leaf":
            assert evidence["reference"]["kind"] == "grafted_leaf"
            assert not evidence["edge_matches"]
        elif not ref_info["eligible"]:
            assert evidence["reference"] is None
    members = materialize(tools.service, ctx.owner, ctx.research_id, ref)["members"]
    assert inputs["summary"] == s
    rows = inputs["members"]
    assert [r["language_key"] for r in rows] == [r["language_key"] for r in members]
    assert all(
        r["language_object"] == m["object_keys"]["wals:63A"]
        for r, m in zip(rows, members, strict=True)
    )
    tips = {t["reference_id"] for t in inputs["phylogeny"]["leaves"] if not t["synthetic"]}
    assert {r["reference_id"] for r in rows if r["match_kind"] == "exact_leaf"} <= tips
    assert sum(r["reference_id"] is None for r in rows) == 1
    assert inputs["objects"]["wals:ace"]["geography"]["latitude"] is not None


def test_site_of_society_does_not_overwrite_repeated_language(tools, tmp_path):
    ctx = begin(tools)
    result = call(
        tools,
        ctx,
        "data.connections",
        kind="coverage",
        measurement_ids=["grambank:GB415", "dplace:EA031", "dplace:EA030"],
    )
    ref = result.data["value"]["summary"]["matched_sample"]["sample_ref"]
    keys = dict(name="r.json", kind="phylogeny")
    inputs = _file(tools, ctx, tmp_path / "all", dict(**keys, sample_ref=ref))
    assert inputs["summary"]["languages"]["objects"] == 268
    assert inputs["summary"]["societies"]["objects"] == 317
    language, n = Counter(r["language_key"] for r in inputs["members"]).most_common(1)[0]
    assert n == 15
    assert len({r["reference_id"] for r in inputs["members"] if r["language_key"] == language}) == 1
    exact = call(tools, ctx, "exploration.pairing_compare", sample_ref=ref, exact_only=True).data[
        "value"
    ]
    request = dict(**keys, scenario_ref=exact["scenario_ref"])
    subset = _file(tools, ctx, tmp_path / "subset", request)
    assert subset["summary"]["members"] == exact["scenario"]["count"] > 0
    assert subset["sample_ref"] == ref
    assert subset["scenario_ref"] == exact["scenario_ref"]
    assert {r["society_key"] for r in subset["members"]} <= {
        r["society_key"] for r in inputs["members"]
    }
    assert subset["summary"]["members"] == subset["summary"]["societies"]["objects"]


def test_reject_mixed_versions_and_ambiguous_sites():
    kwargs = dict(name="r.json", kind="phylogeny", sample_ref="s")
    with pytest.raises(ValidationError):
        PhylogenyInput(**kwargs, reference_ids=["arbitrary"])
    mixed = dict(
        language_key="glottocode", society_key=None, object_keys={"x": "wals:x", "y": "grambank:y"}
    )
    frozen = {"read_assets_id": "old", "columns": {"x": {"unit": "original_language_record"}}}
    with pytest.raises(InvalidInputError, match="column_id"):
        sample_relationships(None, frozen, [mixed], None)
    with pytest.raises(ConflictError, match="release"):
        sample_relationships(SimpleNamespace(id="other"), frozen, [mixed], "x")
