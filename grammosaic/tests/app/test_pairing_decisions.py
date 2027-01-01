"""Changes of correspondence apply to how a result is used under one question."""

from uuid import uuid4

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research import code
from grammosaic.research.pairing_scenarios import evaluate_scenario
from grammosaic.research.records import read
from grammosaic.research.report_judgments import ReportCitation, check_current, judgment_updates
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import answers, decide, ok, save, seed


def test_different_uses_of_a_single_computation_follow_local_decisions(foundation_app):
    client, service = foundation_app
    columns = ["grambank:GB020", "dplace:SCCS1"]
    study, root, owner, _ = setup_study(client, service, columns)
    ref = ok(
        client.post(
            root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": columns}
        )
    )["summary"]["matched_sample"]["sample_ref"]
    society = "dplace:dplace-dataset-sccs:SCCS83"

    def make_trial(language):
        return evaluate_scenario(
            service,
            owner,
            study,
            dict(
                sample_ref=ref,
                changes=[
                    dict(
                        society_key=society,
                        language_key=language,
                        basis="Compare the dialect or leave this case open.",
                    )
                ],
            ),
        )

    trial = make_trial("grambank:cire1240")
    withheld = make_trial(None)
    language = trial["scenario_ref"]
    exclude = withheld["scenario_ref"]
    a, b = [
        save(client, root, dict(kind="question", text=text))["id"]
        for text in ["按记录的变体取值", "按原调查语言取值"]
    ]
    run = code.execute(
        service,
        owner,
        study,
        code.CodeCommand(
            operation_id=uuid4().hex,
            title="一套脚本比较两种对应",
            language="python",
            files=[
                dict(kind="common_sample", name="original", sample_ref=ref),
                trial["mount"],
                dict(
                    kind="prediction_frame",
                    name="eligible",
                    population="eligible",
                    sample_ref=ref,
                    target_column=columns[1],
                    predictor_columns=columns[:1],
                ),
                dict(kind="phylogeny", name="tree", sample_ref=ref),
                dict(
                    kind="common_sample",
                    name="audit",
                    sample_ref=ref,
                    audit=dict(by=["language_key"], group=["grambank:java1254"]),
                ),
                dict(
                    kind="common_sample",
                    name="complement",
                    sample_ref=ref,
                    audit=dict(by=["language_key"], group=["grambank:java1254"], complement=True),
                ),
                dict(
                    kind="prediction_frame",
                    name="alternatives",
                    population="eligible",
                    scenario_ref=language,
                    target_column=columns[1],
                    predictor_columns=columns[:1],
                ),
            ],
            science_choices=dict(
                estimand="Number with GB020 coded 1",
                sample_selection="Joint observations under each assignment",
                method="Recount for each reading",
                weighting="Each society once",
                calculation_inputs=[
                    dict(name="original", output="original.csv"),
                    dict(name="alternative", pairing_side="baseline", output="before.csv"),
                    dict(name="alternative", pairing_side="scenario", output="after.csv"),
                    dict(name="alternative", pairing_side="both", output="difference.csv"),
                    dict(name="alternative", output="unsure.csv"),
                    dict(name="alternatives", output="eligible.csv"),
                ],
            ),
            code=r"""
from pathlib import Path
import json
base=json.load(open('files/original'))['members']
trial=json.load(open('files/alternative'))['members']
eligible=json.load(open('files/alternatives'))['rows']
def count(rows):
    return sum(r['values']['grambank:GB020']=='GB020-1' for r in rows)
def side(which):
    return count(r[which]['member'] for r in trial if r[which] and r[which]['member'])
def save(key,n):
    Path('outputs/'+key+'.csv').write_text(f'n\n{n}\n')
before,after=side('baseline'),side('scenario')
assert count(base)==before==after+1
save('original',count(base))
save('before',before)
save('after',after)
save('difference',after-before)
save('unsure',after)
save('eligible',sum(r.get('grambank:GB020')=='GB020-1' for r in eligible))
save('control',7)
""",
        ),
    )
    assert run.status == "succeeded", (run.error, run.stderr)
    overview = ok(
        client.post(
            root + "/samples/pairing/read", json=dict(view="impacts", scenario_ref=language)
        )
    )
    assert overview["run_count"] == 1
    mounts = {m["name"]: m for m in overview["runs"][0]["mounts"]}
    assert set(mounts) == {"original", "alternative", "eligible", "alternatives", "tree", "audit"}
    for name in ("audit", "eligible", "tree"):
        assert mounts[name]["pair_changes"][0]["society_key"] == society
        assert mounts[name]["declared_outputs"] == []
    assert mounts["eligible"]["status"] == "changed_links_mounted"
    assert mounts["alternatives"]["declared_outputs"] == ["eligible.csv"]
    assert mounts["alternatives"]["status"] == "scenario_mounted"

    def use(key, question=a):
        if question == a:
            seed(
                service,
                study,
                key,
                [dict(kind="code", id=run.id, artifact_name=key + ".csv")],
                scope_basis="current",
            )
        decide(client, root, "apply", question_id=question, record_id=key)

    for key in ("before", "original", "control", "difference", "unsure"):
        use(key)
    use("original", b)

    def payload(action, selected, previous):
        return dict(
            kind="pairing",
            question_id=a,
            expected_question_version=1,
            sample_ref=ref,
            scenario_ref=selected,
            disposition=action,
            previous_id=previous,
        )

    def choose(action, selected, previous=None):
        return ok(
            client.post(
                root + "/samples/pairing/decision",
                json=dict(
                    operation_id=str(uuid4()),
                    reason="原记录支持的对应",
                    decision=payload(action, selected, previous),
                ),
            )
        )["id"]

    def pending(question=a):
        return {k for k, u in answers(client, root, question).items() if u["status"] == "pending"}

    # One derived use depends indirectly on a current input, the other
    # explicitly restricts that same reading to the historical version.
    for link, derived in [("bridge", "linked"), ("bounded", "past")]:
        seed(
            service,
            study,
            link,
            [dict(kind="code", id=run.id, artifact_name="original.csv")],
            scope_basis="current",
        )
        if link == "bounded":
            decide(client, root, "apply", question_id=a, record_id=link, scope_basis="frozen")
        seed(service, study, derived, [], parents=[link], scope_basis="current")
        decide(client, root, "apply", question_id=a, record_id=derived)

    first = ReportCitation(claim_path="p_0000000000000001", record_id="original", question_id=a)
    second = ReportCitation(claim_path="p_0000000000000002", record_id="original", question_id=b)
    historical = first.model_copy(update={"use": "historical"})
    edition = [first.model_dump(), second.model_dump()]
    check_current([first, second], [read(service, owner, study, "original")])
    previous = choose("compare", language)
    assert pending() == pending(b) == set()
    chosen = choose("adopt", language, previous)
    use("after")
    use("eligible")
    assert pending() == {"original", "before", "unsure", "linked"}
    assert answers(client, root, a)["unsure"]["causes"][0]["kind"] == "uncertain"
    original = read(service, owner, study, "original")
    changes = judgment_updates([first, second], [original])
    assert list(changes) == [first.key] and changes[first.key].needs_review
    assert [first.model_dump(), second.model_dump()] == edition
    check_current([historical, second], [original])
    with pytest.raises(InvalidInputError, match="pending review"):
        check_current([first, second], [original])
    assert not pending(b)
    preview = ok(
        client.post(root + "/samples/pairing/preview", json=payload("withdraw", language, chosen))
    )
    assert {f["id"] for f in preview["affected"]} == {"after", "eligible", "unsure"}
    assert {f["id"] for f in preview["restored"]} == {"before", "original", "linked"}
    # Revisiting a comparison must not silently undo the active choice.
    compared = choose("compare", language, chosen)
    assert pending() == {"original", "before", "unsure", "linked"}
    assert (
        client.post(
            root + "/samples/pairing/preview", json=payload("withdraw", language, chosen)
        ).status_code
        == 409
    )
    withdrawn = choose("withdraw", language, compared)
    check_current([first, second], [read(service, owner, study, "original")])
    assert pending() == {"after", "eligible", "unsure"}
    assert not pending(b)
    assert (
        client.post(
            root + "/samples/pairing/preview", json=payload("withdraw", language, withdrawn)
        ).status_code
        == 409
    )
    restored = choose("adopt", language, withdrawn)
    other = choose("adopt", exclude, restored)
    assert pending() == {
        "original",
        "before",
        "after",
        "eligible",
        "unsure",
        "difference",
        "linked",
    }
    assert not pending(b)
    history = ok(
        client.post(root + "/samples/pairing/read", json=dict(view="alternatives", sample_ref=ref))
    )
    events = {e["id"]: e for option in history["items"] for e in option["decisions"]}
    assert events[chosen]["ended"] == "withdrawn"
    assert events[restored]["ended"] == "replaced" and events[other]["active"]
    choose("withdraw", exclude, other)
    correction = decide(
        client,
        root,
        "correct_fact",
        source=dict(kind="code", id=run.id, artifact_name="original.csv"),
    )
    for q in (a, b):
        assert answers(client, root, q)["original"]["causes"][0]["id"] == correction["id"]

    assert {"past", "bounded", "linked"} <= pending()


def test_common_purge_keeps_same_training_set_only_for_shared_alternatives():
    from grammosaic.data.observation_units import LANGUAGE, SOCIETY
    from grammosaic.research.pairing_dependencies import _eligible_link_role

    columns = {"field": {"unit": SOCIETY}, "aux": {"unit": LANGUAGE}}
    frame = dict(population="eligible", target_column="field", predictor_columns=["aux"])
    assert _eligible_link_role(frame, columns, "trial") == "auxiliary"
    scheme = {"designs": [{"purge_links": ["linked_languages", "source_works"]}]}
    frame["assessment"] = scheme
    assert _eligible_link_role(frame, columns, "trial") == "grouping"
    frame["isolate_with"] = ["trial"]
    for scenario in (None, "trial"):
        assert _eligible_link_role(frame, columns, scenario) is None
    assert _eligible_link_role(frame, columns, "other") == "grouping"
    # A shared split does not freeze the predictor or a stratified reading.
    scheme["auxiliaries"] = [{"name": "aux"}]
    assert _eligible_link_role(frame, columns, "trial") == "auxiliary"
    scheme.pop("auxiliaries")
    scheme["recovery"] = [{"group": "aux"}]
    assert _eligible_link_role(frame, columns, "trial") == "auxiliary"
    scheme["recovery"] = [{"group": "language"}]
    assert _eligible_link_role(frame, columns, "trial") == "grouping"


def test_pair_review_follows_actual_groups_and_the_order_of_weighting(foundation_app):
    client, service = foundation_app
    ids = ["grambank:GB043", "dplace:EA076"]
    study, root, owner, materials = setup_study(client, service, ids)
    x, g = [materials[k]["id"] for k in ids]
    target = dict(
        outcome_id=x,
        category="GB043-1",
        contrast=dict(column=g, reference="EA076-7", comparison="EA076-1"),
    )
    form = dict(mode="freeze", uses=[dict(label="direct", material_ids=[x, g], **target)])
    design = ok(client.post(root + "/samples/form", json=form))
    ref = design["joint"]["sample_ref"]
    exact = ref + "/exact_glottocode"
    question = save(client, root, dict(kind="question", text="组间差值依赖哪些配对？"))["id"]
    files = []
    for name, source, rule, retained in [
        ("all", ref, "equal_language", False),
        ("pairs", ref, "members", False),
        ("within", ref, "equal_language_within_group", False),
        ("exact", exact, "equal_language", False),
        ("retained", exact, "equal_language", True),
    ]:
        files.append(
            dict(
                kind="common_sample",
                name=name,
                sample_ref=source,
                weighting=rule,
                estimate=dict(**target, retain_parent_weights=retained),
            )
        )
    run = code.execute(
        service,
        owner,
        study,
        code.CodeCommand(
            operation_id=uuid4().hex,
            title="比较同一张表的不同贡献",
            language="python",
            files=files,
            science_choices=dict(
                estimand="Difference in shares",
                sample_selection="All or exact pairs",
                method="Read each frozen comparison",
                weighting="As specified for each input",
                calculation_inputs=[dict(name=f["name"], output=f["name"] + ".csv") for f in files],
            ),
            code=r"""
import json
from pathlib import Path
for f in Path('files').iterdir():
    delta = json.loads(f.read_text())['estimate']['estimate']
    Path('outputs/' + f.name + '.csv').write_text('delta\n' + str(delta) + '\n')
""",
        ),
    )
    assert run.status == "succeeded", (run.error, run.stderr)

    def cite(name, address):
        seed(service, study, name, [address], scope_basis="current")
        decide(client, root, "apply", question_id=question, record_id=name)

    for f in files:
        name = f["name"]
        cite(name, dict(kind="code", id=run.id, artifact_name=name + ".csv"))
    for name, part in [("denominator", "comparison"), ("numerator", "comparison_event")]:
        cite(
            name,
            dict(
                kind="common_sample",
                id=exact,
                sample_reading=dict(
                    weighting="members",
                    estimate=dict(**target, part=part),
                ),
            ),
        )
    cite(
        "planned",
        dict(
            kind="common_sample",
            id=exact,
            sample_reading=dict(
                design=dict(design_ref=design["design_ref"], use="direct"),
                weighting="equal_language",
                estimate=target,
            ),
        ),
    )

    def preview(society):
        trial = evaluate_scenario(
            service,
            owner,
            study,
            dict(
                sample_ref=ref,
                changes=[
                    dict(
                        society_key="dplace:dplace-dataset-ea:" + society,
                        language_key=None,
                        basis="Withhold one assignment.",
                    )
                ],
            ),
        )
        scenario = trial["scenario_ref"]
        choice = dict(
            kind="pairing",
            question_id=question,
            expected_question_version=1,
            sample_ref=ref,
            scenario_ref=scenario,
            disposition="adopt",
            previous_id=None,
        )
        result = ok(client.post(root + "/samples/pairing/preview", json=choice))
        return {item["id"] for item in result["affected"]}, scenario

    # Nc10 contributes to the comparison denominator but is not an event.
    assert preview("Nc10")[0] == {f["name"] for f in files} | {"planned", "denominator"}
    # These other-group assignments have respectively unrelated and shared languages.
    assert not preview("Ci12")[0]
    assert preview("Ae30")[0] == {"all", "exact", "retained", "planned"}
    # Na3 is not exact. Its exact peer Na22 already has a full share after reallocation.
    affected, scenario = preview("Na3")
    assert affected == {"all", "retained"}
    report = ok(
        client.post(
            root + "/samples/pairing/read", json=dict(view="impacts", scenario_ref=scenario)
        )
    )
    mounts = {m["name"]: m for m in report["runs"][0]["mounts"]}
    # The script can inspect the third group on the full table even if its estimate did not.
    assert set(mounts) == {"all", "pairs", "within", "retained"}
    assert not mounts["within"]["reweighted"]
    for key in ("all", "retained"):
        (change,) = mounts[key]["reweighted"]
        assert change["society_key"].endswith(":Na22")
        assert (change["before"], change["after"]) == (0.5, 1.0)


def test_pair_review_tracks_selected_marks_through_summary_and_detail_rows(foundation_app):
    from grammosaic.research import code_views
    from tests.fixtures.workspace import op

    client, service = foundation_app
    ids = ["grambank:GB043", "dplace:EA076"]
    study, root, owner, materials = setup_study(client, service, ids)
    x, g = [materials[k]["id"] for k in ids]
    target = dict(
        outcome_id=x,
        category="GB043-1",
        contrast=dict(column=g, reference="EA076-7", comparison="EA076-1"),
    )
    form = dict(mode="freeze", uses=[dict(label="direct", material_ids=[x, g], **target)])
    ref = ok(client.post(root + "/samples/form", json=form))["joint"]["sample_ref"]
    question = save(client, root, dict(kind="question", text="哪些贡献会改变各组占比？"))["id"]

    def compute(file, links, script):
        result = code.execute(
            service,
            owner,
            study,
            code.CodeCommand(
                operation_id=uuid4().hex,
                title="精确配对沿用全表权重",
                language="python",
                files=[file],
                science_choices=dict(
                    estimand="Weighted share on each side",
                    sample_selection="Exact pairs",
                    method="Read the numerator and denominator within each group",
                    weighting="Retain the full population shares",
                    calculation_inputs=links,
                ),
                code=script,
            ),
        )
        assert result.status == "succeeded", (result.error, result.stderr)
        return result.id

    run = compute(
        dict(
            kind="common_sample",
            name="base",
            sample_ref=ref + "/exact_glottocode",
            weighting="equal_language",
            estimate=dict(**target, retain_parent_weights=True),
        ),
        [
            dict(name="base", output="detail.csv", source_rows_column="member", rowwise=True),
            dict(name="outputs/detail.csv", output="rates.csv", source_rows_column="members"),
            dict(name="base", output="unmapped.csv"),
        ],
        r"""
import csv, json
from pathlib import Path
rows = json.loads(Path('files/base').read_text())['members']
used = [(i, r) for i, r in enumerate(rows) if r['side']]
with open('outputs/detail.csv','w') as out:
    write = csv.writer(out).writerow
    write(['member','side','society','weight','event'])
    for i, r in used:
        write([i, r['side'], r['society_key'], r['weight'], int(r['event'])])
with open('outputs/rates.csv','w') as out:
    write = csv.writer(out).writerow
    write(['side','rate','members'])
    for side in ('reference','comparison'):
        indices = [i for i, (_, r) in enumerate(used) if r['side'] == side]
        part = [used[i][1] for i in indices]
        rate = sum(r['weight'] for r in part if r['event']) / sum(r['weight'] for r in part)
        write([side, rate, json.dumps(indices)])
Path('outputs/unmapped.csv').write_bytes(Path('outputs/rates.csv').read_bytes())
""",
    )
    chart = code_views.save_chart(
        service,
        owner,
        study,
        run,
        code_views.SaveChart(
            operation_id=uuid4().hex,
            title="各组占比",
            chart=dict(kind="bar", source=dict(artifact_name="rates.csv"), x="side", y="rate"),
        ),
    )
    reversed_run = compute(
        dict(
            kind="artifact", name="rates", run_id=run, artifact_name="rates.csv", row_indices=[1, 0]
        ),
        [dict(name="rates", output="selected.csv", source_rows_column="source", rowwise=True)],
        r"""
import csv
with open('files/rates') as original, open('outputs/selected.csv', 'w') as out:
    write = csv.writer(out).writerow
    write(['source','side','rate'])
    for i, row in enumerate(csv.DictReader(original)):
        write([i,row['side'],row['rate']])
""",
    )

    def cite(label, target):
        seed(service, study, label, [target], scope_basis="current")
        decide(client, root, "apply", question_id=question, record_id=label)

    def address(name, i, identity=run):
        return dict(kind="code", id=identity, artifact_name=name, row_indices=[i])

    for i, side in enumerate(("reference", "comparison")):
        rate = address("rates.csv", i)
        trace = ok(client.post(root + "/evidence/trace", json=rate))
        mark = next(
            u["target"] for u in trace["uses"] if (u.get("target") or {}).get("artifact_name")
            == chart.name
        )
        detail = next(u["target"] for u in trace["inputs"] if u["role"] == "declared")
        assert len(detail["row_indices"]) == (210, 41)[i]
        cite(side + "_summary", rate)
        cite(side + "_mark", mark)
        cite(side + "_detail", address("detail.csv", detail["row_indices"][0]))
    cite("reverse", address("selected.csv", 0, reversed_run))
    cite("unknown", address("unmapped.csv", 0))

    def project(origin):
        entry = dict(
            kind="coding",
            title="各组占比",
            statement="按原始分组核查。",
            table=dict(
                unit="group",
                key=["side"],
                fields={"side": "组别", "rate": "比例"},
                unknown={"rate": ["?"]},
                origin=origin,
            ),
        )
        (saved,) = ok(client.post(root + "/knowledge", json=op(entries=[entry])))
        return saved["target"]

    original = project(dict(kind="artifact", run_id=run, artifact_name="rates.csv"))
    edited = project(
        dict(
            kind="edition",
            id=original["id"],
            adjustments=[
                dict(key=["reference"], exclude=True, reason="只看比较组"),
                dict(key=["comparison"], values={"rate": "?"}, reason="留待核实"),
            ],
        )
    )
    cite("copy_reference", dict(original, row_indices=[0], column="rate"))
    cite("copy_comparison", dict(original, row_indices=[1], column="rate"))
    cite("recoded", dict(edited, row_indices=[0], column="rate"))
    reused = compute(
        dict(kind="knowledge", name="edition", edition_id=original["id"]),
        [dict(name="edition", output="stdout", row_indices=[1])],
        'import csv; print(list(csv.DictReader(open("files/edition")))[1]["rate"])',
    )
    cite("reused", dict(kind="code", id=reused, pointer="/stdout"))

    def choice(society):
        trial = evaluate_scenario(
            service, owner, study,
            dict(
                sample_ref=ref,
                changes=[
                    dict(
                        society_key="dplace:dplace-dataset-ea:" + society,
                        language_key=None,
                        basis="Withhold this pair.",
                    )
                ],
            ),
        )
        return dict(
            kind="pairing", question_id=question, expected_question_version=1,
            sample_ref=ref, scenario_ref=trial["scenario_ref"],
            disposition="adopt", previous_id=None,
        )

    def affected(society):
        preview = ok(client.post(root + "/samples/pairing/preview", json=choice(society)))
        return {v["id"] for v in preview["affected"]}

    comparison = {
        "comparison_mark", "comparison_summary", "reverse", "unknown",
        "copy_comparison", "recoded", "reused",
    }
    assert affected("Ci12") == set()
    assert affected("Ae30") == {
        "reference_mark", "reference_summary", "unknown", "copy_reference"
    }
    assert affected("Nc10") == comparison | {"comparison_detail"}
    assert affected("Na3") == comparison
    ok(client.post(root + "/samples/pairing/decision", json=dict(
        operation_id=uuid4().hex, reason="先不采用这项对应。", decision=choice("Na3")
    )))
    uses = answers(client, root, question)
    assert uses["unknown"]["causes"][0]["kind"] == "uncertain"
    assert uses["recoded"]["causes"][0]["kind"] == "uncertain"
    assert uses["reused"]["causes"][0]["kind"] == "condition"
    assert uses["comparison_mark"]["causes"][0]["kind"] == "condition"


def test_pair_review_distinguishes_single_member_counts_from_fixed_rows(foundation_app):
    from grammosaic.research.pairing_scenarios import read_scenario
    from tests.fixtures.workspace import op

    client, service = foundation_app
    columns = ["grambank:GB020", "dplace:SCCS1"]
    study, root, owner, materials = setup_study(client, service, columns)
    ids = [materials[c]["id"] for c in columns]
    ok(
        client.post(
            root + "/materials/categories", json=op(material_id=ids[0], included_codes=["GB020-0"])
        )
    )
    form = dict(mode="freeze", uses=[dict(label="eligible", material_ids=ids)])
    ref = ok(client.post(root + "/samples/form", json=form))["joint"]["sample_ref"]

    def pair(society, language, reason):
        change = dict(
            society_key="dplace:dplace-dataset-sccs:" + society, language_key=language, basis=reason
        )
        return evaluate_scenario(service, owner, study, dict(sample_ref=ref, changes=[change]))

    # The recorded Cirebon alternative adds SCCS83 without replacing an eligible member.
    trial = pair("SCCS83", "grambank:cire1240", "Compare the recorded dialect coding.")
    assert trial["membership_changes"]["added"] == 1
    assert trial["scenario"]["count"] == trial["baseline"]["count"] + 1
    (change,) = read_scenario(
        service, owner, study, dict(scenario_ref=trial["scenario_ref"], view="changes")
    )["items"]
    assert change["candidate"]["relationship"] == "dialect_to_language"
    assert change["before"]["member"] is None
    assert change["after"]["member"]["values"][ids[0]] == "GB020-0"

    def count(source, select, *outputs):
        counts = r"""
with open("outputs/counts.csv", "w") as out:
    write = csv.writer(out).writerow
    write(["n", "rows"])
    for group in (["SCCS83", "SCCS103"], ["SCCS83"]):
        indices = [selected[s] for s in group if s in selected]
        write([len(indices), json.dumps(indices)])
"""
        run = code.execute(
            service,
            owner,
            study,
            code.CodeCommand(
                operation_id=uuid4().hex,
                title="核对两项社会记录中合资格的对应",
                language="python",
                files=[source],
                science_choices=dict(
                    estimand="Number of eligible pairs",
                    sample_selection="GB020-0 in SCCS83 and SCCS103, and in SCCS83 alone",
                    weighting="Each pair once",
                    method="Count eligible members of each group",
                    calculation_inputs=[
                        dict(name=source["name"], output="counts.csv", source_rows_column="rows"),
                        *outputs,
                    ],
                ),
                code=select + counts,
            ),
        )
        assert run.status == "succeeded", (run.error, run.stderr)
        return run.id

    direct = count(
        dict(kind="common_sample", name="base", sample_ref=ref),
        r"""
import csv, json
rows = json.load(open("files/base"))["members"]
selected = {r["society_key"].split(":")[-1]: i for i, r in enumerate(rows)
            if r["society_key"].endswith((":SCCS83", ":SCCS103"))}
with open("outputs/detail.csv", "w") as out:
    write = csv.writer(out).writerow
    write(["society", "row"])
    for society, i in selected.items():
        write([society, i])
""",
        dict(name="base", output="detail.csv", source_rows_column="row", rowwise=True),
    )
    # A summary over an unchanged local projection can gain members too.
    entry = dict(
        kind="coding",
        title="合资格的对应",
        statement="按原表保留社会与位置。",
        table=dict(
            unit="society",
            key=["society"],
            fields=dict(society="社会", row="位置"),
            unknown={"row": ["?"]},
            origin=dict(kind="artifact", run_id=direct, artifact_name="detail.csv"),
        ),
    )
    (saved,) = ok(client.post(root + "/knowledge", json=op(entries=[entry])))
    local = count(
        dict(kind="knowledge", name="local", edition_id=saved["target"]["id"]),
        r"""
import csv, json
selected = {r["society"]: i for i, r in enumerate(csv.DictReader(open("files/local")))}
""",
    )
    question = save(client, root, dict(kind="question", text="合资格的对应有几项？"))["id"]
    for label, run, file, i, column, expected in (
        ("one", direct, "counts.csv", 0, "n", "1"),
        ("empty", direct, "counts.csv", 1, "n", "0"),
        ("fixed", direct, "detail.csv", 0, "society", "SCCS103"),
        ("local_one", local, "counts.csv", 0, "n", "1"),
        ("local_empty", local, "counts.csv", 1, "n", "0"),
    ):
        cell = dict(kind="code", id=run, artifact_name=file, row_indices=[i], column=column)
        trace = ok(client.post(root + "/evidence/trace", json=cell))
        assert trace["original"]["table"]["rows"][0][0] == expected
        seed(service, study, label, [cell], scope_basis="current")
        decide(client, root, "apply", question_id=question, record_id=label)

    def decision(scenario):
        return dict(
            kind="pairing",
            question_id=question,
            expected_question_version=1,
            sample_ref=ref,
            scenario_ref=scenario["scenario_ref"],
            disposition="adopt",
            previous_id=None,
        )

    def affected(scenario):
        preview = ok(client.post(root + "/samples/pairing/preview", json=decision(scenario)))
        return {item["id"] for item in preview["affected"]}

    # Removing the only old member cannot affect the originally empty group.
    assert affected(pair("SCCS103", None, "Withhold this pair.")) == {"one", "local_one", "fixed"}
    summaries = {"one", "empty", "local_one", "local_empty"}
    assert affected(trial) == summaries
    ok(
        client.post(
            root + "/samples/pairing/decision",
            json=op(reason="核查变体的记录。", decision=decision(trial)),
        )
    )
    uses = answers(client, root, question)
    assert uses["fixed"]["status"] == "current"
    for label in summaries:
        assert uses[label]["status"] == "pending", label
        assert uses[label]["causes"][0]["kind"] == "uncertain"
