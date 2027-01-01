"""Native denominators, gaps and selected originals have the same identity across readers."""

import json
from collections import Counter

import pytest
from pydantic import ValidationError

from grammosaic.assistant.workflows.bulk_feedback import bulk_feedback
from grammosaic.assistant.workflows.object_facts import common_sample_locator
from grammosaic.errors import InvalidInputError
from grammosaic.research.code_inputs import CommonSampleInput, resolve_files
from grammosaic.research.common_samples import read_sample_location
from grammosaic.research.evidence_parts import SampleReading
from grammosaic.research.sample_diagnosis import diagnose_sample
from grammosaic.research.sample_filters import AuditPosition, AuditQuery
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample, setup_study


def reader(app, columns):
    service, owner, study, ref = saved_sample(app, columns)

    def run(view="overview", **kw):
        return diagnose_sample(
            service,
            owner,
            study,
            AuditQuery(sample_ref=ref, audit=AuditPosition(**kw), view=view, limit=1000),
        )

    return run, (service, owner, study), ref


def test_one_object_with_multiple_columns_is_connected_even_when_a_value_is_missing():
    from grammosaic.research.sample_diagnosis import _check_columns

    columns = {key: {"unit": "language"} for key in ("order", "position")}
    single = AuditPosition(pattern={"connection": "single", "unavailable": ["position"]})
    with pytest.raises(InvalidInputError, match="2 columns.*one column only.*connected"):
        _check_columns(single, columns, {})
    _check_columns(single, {"position": columns["position"]}, {})
    paired = AuditPosition(pattern={"connection": "connected", "unavailable": ["position"]})
    _check_columns(paired, columns, {})
    with pytest.raises(InvalidInputError, match="one column only"):
        _check_columns(paired, {"position": columns["position"]}, {})


def test_disjoint_gaps_aggregate_to_joint_and_selection_reopens_in_code_and_dialog(
    foundation_app, tmp_path
):
    language, society = "grambank:GB051", "dplace:EA011"
    run, ctx, ref = reader(foundation_app, [language, society])
    overview = run()
    assert any(
        pat
        == {"pattern": {"connection": "language_without_society", "unavailable": []}, "units": 1576}
        for pat in overview["patterns"]
    )
    paired = run("members", base="corresponding")
    assert paired["selected"]["units"] == 802 and paired["selected"]["joint"] == 731
    assert paired["missing_by_column"] == {language: 54, society: 18}
    assert paired["missing_overlaps"] == [{"columns": [society, language], "units": 1}]
    assert {tuple(p["pattern"]["unavailable"]): p["units"] for p in paired["patterns"]} == {
        (): 731,
        (language,): 53,
        (society,): 17,
        (society, language): 1,
    }
    pattern = {"connection": "connected", "unavailable": [society, language]}
    selection = dict(base="corresponding", pattern=pattern)
    (row,) = run("records", **selection)["rows"]
    assert len(row["original"]["exclusions"]) >= 2
    rest = run("members", **selection, complement=True)
    ids = {item["id"] for item in rest["rows"]}
    assert len(ids) == 801 and row["id"] not in ids
    assert ids | {row["id"]} == {item["id"] for item in paired["rows"]}
    part = SampleReading(audit=AuditPosition(**selection))
    value = read_sample_location(*ctx, ref, part)
    located = common_sample_locator("exploration.sample", value)["diagnosis"]
    assert located["selected"]["units"] == 1 and located["base"]["units"] == 802
    opened = diagnose_sample(*ctx, AuditQuery.model_validate(located["records"]["arguments"]))
    assert opened["rows"] == [row]
    mount = CommonSampleInput.model_validate(located["code_input"])
    (file,) = resolve_files(*ctx, [mount], tmp_path / "frozen")
    assert file.rows == 1
    loaded = json.loads((tmp_path / "frozen" / mount.name).read_bytes())
    assert loaded["rows"] == [row]
    assert SampleReading.model_validate(loaded["sample_reading"]) == part
    body = {"sample_ref": ref, "audit": selection, "view": "points"}
    http = foundation_app[0].post(f"/api/researches/{ctx[2]}/samples/diagnose", json=body)
    http.raise_for_status()
    (point,) = http.json()["rows"]
    selected = run("records", site_indices=[row["site_index"]])
    assert selected["rows"] == [row]
    assert point["id"] == row["id"] and point["classification_path"] and point["positions"]
    atlas = (
        foundation_app[0]
        .post(f"/api/researches/{ctx[2]}/samples/diagnose?atlas=true", json=body)
        .json()
    )
    assert len(atlas["atlas"]["points"]) == 802
    (mark,) = [p for p in atlas["atlas"]["points"] if p["selected"]]
    assert mark["id"] == row["id"]
    assert mark["path"] == [p["id"] for p in point["classification_path"]]
    assert run(**selection, lineage=mark["path"][0])["selected"]["units"] == 1
    invalid = dict(body, audit={**selection, "members": ["another sample"]})
    assert (
        foundation_app[0]
        .post(f"/api/researches/{ctx[2]}/samples/diagnose", json=invalid)
        .status_code
        == 400
    )
    tool = bulk_feedback(
        {"tool": "exploration.diagnose", "result_ref": "r1", "data": {"value": paired}}
    )
    assert tool["data"]["value"]["rows"]["count"] == 802
    assert len(json.dumps(tool)) < len(json.dumps(paired)) // 10


def test_chart_group_and_column_denominator_survive_member_and_complement_reads(foundation_app):
    run, ctx, ref = reader(foundation_app, ["wals:81A", "wals:85A"])
    group = {"dimension": "wals.languages.macroarea", "key": "Australia"}
    scope = {"base": "column", "column_id": "wals:81A", "group": group}
    population = run("members", base_scope={"base": "all", "group": group})
    assert population["total"] == 183
    assert run(base_scope={"base": "any", "group": group})["base"]["units"] == 108
    chosen = [
        r["site_index"] for r in population["rows"] if r["unavailable"] == ["wals:85A"]
    ]
    assert len(chosen) == 46
    audit = AuditPosition(base_scope=scope, site_indices=chosen)
    value = read_sample_location(*ctx, ref, SampleReading(audit=audit))
    args = common_sample_locator("exploration.sample", value)["diagnosis"]["records"]["arguments"]
    query = AuditQuery.model_validate(args)
    assert query.audit == audit
    result = diagnose_sample(*ctx, query.model_copy(update={"limit": 50}), atlas=True)
    assert result["base"]["units"] == 95
    assert [r["site_index"] for r in result["rows"]] == chosen
    rest = run("members", base_scope=scope, site_indices=chosen, complement=True)
    assert rest["total"] == rest["selected"]["joint"] == 49
    assert not set(chosen).intersection(r["site_index"] for r in rest["rows"])
    with pytest.raises(InvalidInputError, match="Unknown column"):
        run(base_scope={**scope, "column_id": "not-a-column"})
    with pytest.raises(InvalidInputError, match="grouping field"):
        run(base_scope={**scope, "group": {"dimension": "absent", "key": None}})


def test_observed_proxy_disagreement_does_not_erase_attested_constructions(foundation_app):
    run, _, _ = reader(foundation_app, ["wals:144F", "wals:81A"])
    args = dict(
        condition={
            "indicator": "wals:81A",
            "target": "wals:144F",
            "supporting_codes": ["81A-2"],
            "contrary_codes": ["81A-7"],
            "basis": "Stress test dominant SVO as a proxy. SVO can occur without being dominant.",
        }
    )
    out = run(**args)
    assert out["conditions"]["unknown"] > 0 and out["conditions"]["attested"] == 52
    contradictions = run("records", **args, condition_state="conflict")
    assert {r["language_key"] for r in contradictions["rows"]} == {
        "wals:gwa",
        "wals:kis",
        "wals:miy",
        "wals:msk",
    }
    assert run(base="joint")["selected"]["units"] == 56
    assert run(**args, condition_state="not_applicable")["selected"]["units"] == 0


def test_group_support_counts_and_native_wals_keys_survive_cross_references(foundation_app):
    run, _, _ = reader(foundation_app, ["wals:13A", "wals:12A"])
    out = run(
        "groups",
        base="joint",
        by=["wals_family", "wals_macroarea"],
        outcome="wals:12A",
        contrast={"column_id": "wals:13A", "codes": ["13A-2", "13A-3"]},
    )
    assert out["base"]["units"] == 196 and out["group_count"] == 56
    assert out["within_group"]["groups_by_support"] == {
        "both": 4,
        "singleton_side": 7,
        "one_side": 45,
    }
    assert out["within_group"]["two_sided_units"] == 131
    assert out["within_group"]["both_at_least_two_units"] == 97
    assert {"single_observation", "constant_observed", "observed_difference"} <= {
        r["variation"] for r in out["rows"]
    }
    from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
    from grammosaic.assistant.workflows.reply_links import sample_links

    run, (service, owner, study), ref = reader(foundation_app, ["wals:81A", "wals:85A"])
    handles = EvidenceHandles()
    alias = handles.encode({"sample_ref": ref})["sample_ref"]
    target = sample_links(service, study, f"Open `{alias}`", handles)[alias]
    table = read_sample_location(
        service, owner, study, ref, SampleReading(**target["sample_reading"])
    )
    assert table["count"] == 1028 and table["table"]["axes"] == ["wals:81A", "wals:85A"]
    for code, num, den in (("81A-1", 374, 408), ("81A-6", 3, 3)):
        base = dict(base="joint", base_codes=[{"column_id": "wals:81A", "codes": [code]}])
        selected = run(**base, codes=[{"column_id": "wals:85A", "codes": ["85A-1"]}])
        assert (selected["selected"]["units"], selected["base"]["units"]) == (num, den)
        points = run("members", **base)["rows"]
        assert len({r["language_key"] for r in points}) == den
        if den == 408:
            codes = Counter(r["glottocode"] for r in points)
            assert codes.pop(None) == 3 and len(codes) == 403


def test_zero_occurrences_keep_reference_groups_but_never_add_support(foundation_app):
    run, context, ref = reader(foundation_app, ["wals:13A", "wals:12A"])
    scope = dict(
        base="joint",
        by=["wals_family", "wals_macroarea"],
        outcome="wals:12A",
        contrast={"column_id": "wals:13A", "codes": ["13A-2", "13A-3"]},
    )
    first = run("members", **scope)["rows"][0]["id"]
    one = run("groups", **scope, members=[first])
    assert one["group_count"] == 1
    assert one["base_group_count"] == one["total"] == 56
    assert sum(row["base_units"] for row in one["rows"]) == one["base"]["units"] == 196
    assert one["within_group"]["groups_by_support"] == {"one_side": 1}
    assert one["within_group"]["observed_contrasts"]["groups"] == 0
    assert one["rows"][0]["units"] == 1
    for row in one["rows"][1:]:
        assert row["base_units"] > 0 and row["units"] == row["observed"] == 0
        assert row["arms"] == [0, 0] and row["support"] == "empty_selection"
        assert not row["observations"]["supported"]

    rest = run("groups", **scope, members=[first], complement=True)
    counts = {tuple(r["group"]): r["units"] for r in rest["rows"]}
    assert all(r["units"] + counts[tuple(r["group"])] == r["base_units"] for r in one["rows"])
    empty = run("groups", **scope, site_indices=[])
    assert empty["total"] == 56 and empty["group_count"] == 0
    assert empty["within_group"]["groups_by_support"] == {}
    assert empty["within_group"]["observed_contrasts"]["groups"] == 0

    group = one["rows"][0]["group"]
    assert run("groups", **scope, group=group)["total"] == 1
    assert run("groups", **scope, group=group, complement=True)["total"] == 55
    page = diagnose_sample(
        *context,
        AuditQuery(
            sample_ref=ref, audit={**scope, "members": [first]}, view="groups", offset=1, limit=2
        ),
        atlas=True,
    )
    assert page["rows"] == one["rows"][1:3] and page["total"] == 56
    assert page["within_group"] == one["within_group"]
    assert sum(item["units"] for item in page["base_patterns"]) == 196
    assert sum(point["selected"] for point in page["atlas"]["points"]) == 1


def test_selected_losses_retain_other_links_in_the_same_reference(foundation_app):
    run, ctx, ref = reader(foundation_app, ["grambank:GB051", "dplace:EA011"])
    with pytest.raises(InvalidInputError, match="base=corresponding"):
        run(base_scope={"base": "any"})
    all_rows = run("members", base="corresponding")["rows"]
    losses = [row for row in all_rows if not row["usable"]]
    akan = next(row for row in losses if row["language_key"] == "grambank:akan1250")
    selected = AuditPosition(
        base="corresponding",
        pattern={"connection": "connected", "unavailable": []},
        complement=True,
    )
    page = diagnose_sample(
        *ctx, AuditQuery(sample_ref=ref, view="records", audit=selected,
                         offset=losses.index(akan), limit=1), atlas=True,
    )
    context = page["pairing_context"]
    assert (context["lost"], context["retained"]) == (63, 3)
    assert set(context["lost_sites"]).isdisjoint(context["retained_sites"])
    assert sorted(context["lost_sites"] + context["retained_sites"]) == [
        row["site_index"] for row in losses
    ]
    retained = run("members", base="corresponding", site_indices=context["retained_sites"])
    assert retained["selected"]["languages"] == 3 and retained["selected"]["joint"] == 0
    assert set(context["repeated"]) == {"grambank:akan1250"}
    entry = context["repeated"]["grambank:akan1250"]
    assert len(entry["members"]) == 3 and entry["joint"] == 2
    linked = run("members", base="corresponding", members=entry["members"])
    assert {r["label"] for r in linked["rows"]} == {
        "Akan → Akyem", "Akan → Ashanti", "Akan → Fante",
    }
    assert linked["selected"]["joint"] == 2
    # A restriction on the reference changes how many other links remain eligible.
    restricted = AuditPosition(
        base="corresponding", base_codes=[{"column_id": "dplace:EA011", "codes": ["EA011-1"]}]
    )
    page = diagnose_sample(
        *ctx, AuditQuery(sample_ref=ref, view="records", audit=restricted, limit=1000), atlas=True
    )
    entry = page["pairing_context"]["repeated"]["grambank:akan1250"]
    assert akan["id"] not in entry["members"] and len(entry["members"]) == 2


def test_external_assignments_remain_in_originals_without_adding_languages(foundation_app):
    client, service = foundation_app
    language, society = "wals:81A", "dplace:EA066"
    study, root, owner, materials = setup_study(client, service, [language, society])
    english = {**materials[language], "scope": {"kind": "language", "family_roots": ["stan1293"]}}
    inputs = [english, materials[society]]
    response = client.post(
        root + "/exploration/read",
        json={"variables": [m["id"] for m in inputs], "input_materials": inputs, "limit": 1},
    )
    response.raise_for_status()
    desc = response.json()["descriptive"]
    audit = {"by": ["language_key"], "group": [None]}
    out = diagnose_sample(
        service,
        owner,
        study,
        AuditQuery(sample_ref=desc["sample_ref"], audit=audit),
        mount=True,
        atlas=True,
    )
    assert out["base"]["languages"] == desc["pair_coverage"]["paired_languages"] == 1
    assert out["base"]["repeated_languages"] == 1
    assert out["base"]["largest_language_contribution"] == desc["pair_coverage"]["pairs"] == 2
    assert out["base"]["unknown_family"] == 0
    assert out["selected"]["languages"] == 0
    assert out["connections"] == {"society_without_language": 1289}
    assert sum(point["selected"] for point in out["atlas"]["points"]) == 1289
    external = [row for row in out["rows"] if row["original"]["language_key"]]
    assert len(external) == out["reasons"]["fixed_language_outside_scope"] == 932
    assert all(
        r["language_key"] is None and not r["original"]["materials"][english["id"]]["object_keys"]
        for r in external
    )


def test_a_diagnostic_selection_cannot_mix_contribution_weights_or_cell_indices():
    with pytest.raises(ValidationError):
        SampleReading(audit=AuditPosition(), member_index=0)
    with pytest.raises(ValidationError):
        CommonSampleInput(
            kind="common_sample",
            name="cells",
            sample_ref="s",
            audit=AuditPosition(),
            weighting="equal_language",
        )


def test_delivery_labels_distinguish_a_visualization_from_its_specific_missing_pattern():
    from grammosaic.research.delivery import visualization_delivery

    ref = {"kind": "visualization", "visualization_id": "domain", "reading": "missing"}
    record = {"reference": ref, "title": "核对分布"}
    receipt = {
        "tool": "workspace.visualize",
        "status": "ok",
        "result_ref": "r",
        "data": {"value": record},
    }
    assert visualization_delivery(receipt)["label"] == "缺失｜核对分布"
    ref["missing_pattern"] = {"v": "unknown"}
    located = visualization_delivery(receipt)
    assert located["label"] == "缺失｜所选缺失组合｜核对分布"
    assert located["target"]["visualization_reading"]["missing_pattern"] == {"v": "unknown"}


def test_measurement_inputs_do_not_conflate_anchors_with_calculation_sources():
    from grammosaic.research.sample_diagnosis import _dependencies

    columns = {k: {"measurement_id": k} for k in ["direct", "computed", "only_anchor"]}

    def shared(role):
        inputs = [{"measurement_id": "direct", "roles": [role]}]
        return {"records": [{"inputs": inputs}]}

    row = {
        "original": {
            "materials": {
                "direct": {"records": []},
                "computed": shared("calculation"),
                "only_anchor": shared("anchor"),
            }
        }
    }
    assert _dependencies([row], columns) == [
        {"columns": ["computed", "direct"], "shared_measurement_ids": ["direct"]}
    ]


def test_direct_contrasts_distinguish_observations_from_sharing_a_grammar(foundation_app):
    run, _, _ = reader(foundation_app, ["wals:63A", "wals:64A"])
    scope = dict(
        base="joint",
        by=["family_root", "language_area"],
        outcome="wals:64A",
        contrast={"column_id": "wals:63A", "codes": ["63A-1", "63A-2"]},
    )
    result = run("groups", **scope)
    detail = result["within_group"]
    assert result["base"]["units"] == 91
    assert detail["observed_contrasts"]["groups"] == 5
    assert detail["observed_contrasts"]["rows"] == 18
    groups = [r for r in result["rows"] if r["observations"]["supported"]]
    assert sorted(g["units"] for g in groups) == [2, 3, 3, 3, 7]
    names = {k["label"] for g in groups for k in run("members", group=g["group"], **scope)["rows"]}
    assert len(names) == 18 and {"Amele", "Usan"} <= names
    concentration = detail["concentration"]
    assert concentration["row_concentration"]["family"]["largest_share"] == pytest.approx(11 / 91)
    assert concentration["row_concentration"]["family"]["unknown_rows"] == 1
    assert concentration["works"]["observations"] == 91
    works = run("works", **scope)
    assert works["total"] == concentration["works"]["works"] > 0
    cited = works["rows"][0]
    records = run("records", members=cited["members"], **scope)["rows"]
    assert len(records) == cited["observations"]
    for r in records:
        assert any(
            cited["work"]["key"] in record.get("source_works", [])
            for reading in r["original"]["materials"].values()
            for record in reading["records"]
        )


def test_one_outcome_reused_across_societies_is_still_a_single_observation(foundation_app):
    language, society = "grambank:GB043", "dplace:EA076"
    run, _, _ = reader(foundation_app, [language, society])
    scope = dict(base="joint", by=["language_key"])
    grouped = run("groups", outcome=language, **scope)
    assert grouped["outcome"] == {
        "observed_rows": 530,
        "observed": 447,
        "different_values": 2,
        "variation": "observed_difference",
    }
    repeated = [g for g in grouped["rows"] if g["units"] > 1]
    assert len(repeated) == 42
    assert all(g["observed"] == 1 and g["variation"] == "single_observation" for g in repeated)
    most = max(repeated, key=lambda g: g["units"])
    assert most["observed_rows"] == most["societies"] == 15
    reverse = run("records", outcome=society, group=most["group"], **scope)
    assert reverse["outcome"]["observed"] == reverse["outcome"]["observed_rows"] == 15
    assert reverse["outcome"]["variation"] == "constant_observed"
    for column, count in ((language, 1), (society, 15)):
        ids = {row["original"]["materials"][column]["records"][0]["id"] for row in reverse["rows"]}
        assert len(ids) == count

    limited = run(
        "groups",
        outcome=language,
        contrast={"column_id": society, "codes": ["EA076-7", "EA076-1"]},
        **scope,
    )
    observed = limited["within_group"]["observed_contrasts"]
    assert observed["not_supported_among_two_sided"] == 4 and observed["groups"] == 0
    assert all(g["observed"] == g["observations"]["distinct"] == 1 for g in limited["rows"])


def test_restricted_joint_sample_retains_original_positions_and_mounts(foundation_app, tmp_path):
    from grammosaic.errors import InvalidInputError
    from grammosaic.research.common_samples import materialize

    language, society = "grambank:GB028", "dplace:EA015"
    run, ctx, ref = reader(foundation_app, [language, society])
    selection = ref + "/exact_glottocode"
    exact = materialize(*ctx, selection)
    assert "formation" not in exact
    criteria = dict(
        base="joint",
        codes=[{"column_id": society, "codes": ["EA015-1", "EA015-4", "EA015-5"]}],
        by=["family_root", "language_area"],
        outcome=language,
    )
    all_rows = run("records", **criteria)
    assert all_rows["total"] == 129
    expected = [
        row
        for row in all_rows["rows"]
        if row["original"]["fixed_match"]["qualification"] == "exact_glottocode"
    ]
    assert len(expected) == 100
    part = SampleReading(audit=AuditPosition(**criteria))
    value = read_sample_location(*ctx, selection, part)
    located = common_sample_locator("exploration.sample", value)["diagnosis"]
    assert located["base"]["units"] == len(exact["members"]) == 530
    query = AuditQuery.model_validate(located["records"]["arguments"])
    assert query.sample_ref == selection
    rows = diagnose_sample(*ctx, query.model_copy(update={"limit": 1000}))
    assert rows["match_filter"] == "exact_glottocode"
    assert rows["rows"] == expected
    mount = CommonSampleInput.model_validate(located["code_input"])
    (file,) = resolve_files(*ctx, [mount], tmp_path / "frozen")
    assert file.rows == 100
    assert file.provenance["sample_ref"] == selection
    assert "complete" in file.provenance["row_meaning"]
    assert json.loads((tmp_path / "frozen" / mount.name).read_bytes())["rows"] == expected
    excluded = next(row for row in all_rows["rows"] if row not in expected)
    with pytest.raises(InvalidInputError, match="outside this frozen frame"):
        diagnose_sample(
            *ctx,
            AuditQuery(
                sample_ref=selection,
                audit=AuditPosition(base="joint", site_indices=[excluded["site_index"]]),
            ),
        )
    with pytest.raises(InvalidInputError, match=f"sample_ref={ref} "):
        diagnose_sample(*ctx, AuditQuery(sample_ref=selection))


def test_inline_diagnostic_citation_returns_the_audit_not_the_last_table(foundation_app):
    from grammosaic.research.cited_objects import cited_objects
    from grammosaic.research.evidence_trace import read_trace

    run, ctx,ref=reader(foundation_app,["dplace:EA074","dplace:EA043"])
    data=run()
    original={"tool":"exploration.diagnose","result_ref":"result:diagnosis","data":{"value":data}}
    for pointer in ("","/data/value","/data/value/missing_by_column/dplace:EA074"):
        target,=cited_objects(original,pointer)
        assert target.kind=="common_sample" and target.id==ref
        assert target.sample_reading.audit is not None
        audit=read_trace(*ctx,target).original["diagnosis"]
        assert audit["missing_by_column"]=={"dplace:EA074":435,"dplace:EA043":17}
        assert audit["missing_overlaps"][0]["units"]==8
    # A single raw row must not be silently rebound to a whole audit.
    row={**original, "data":{"value":run("records")}}
    position,=cited_objects(row,"/data/value/rows/1")
    assert position.kind=="observation" and position.pointer=="/data/value/rows/1"
