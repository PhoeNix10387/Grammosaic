"""Changes of correspondence apply to how a result is used under one question."""

from uuid import uuid4

import pytest

from grammosaic.app.report_judgments import ReportCitation, check_current, judgment_updates
from grammosaic.errors import InvalidInputError
from grammosaic.research import code
from grammosaic.research.pairing_scenarios import evaluate_scenario
from grammosaic.research.records import read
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

    first = ReportCitation(claim_path="/paragraphs/0", record_id="original", question_id=a)
    second = ReportCitation(claim_path="/paragraphs/1", record_id="original", question_id=b)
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
