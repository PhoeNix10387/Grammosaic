"""One calculation may serve several questions. Only decisions give it a local role."""

from uuid import uuid4

from grammosaic.research import code as programs
from grammosaic.research.code_views import save_chart
from grammosaic.research.memory_contracts import record_reading
from grammosaic.research.records import read
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import answers, decide, ok, save, seed
from tests.fixtures.saved_chart import command
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def finding(client, root, title, **fields):
    return ok(
        client.post(
            root + "/records",
            json=op(
                record_type="finding",
                judgment_kind="hypothesis",
                title=title,
                summary=title,
                content=title,
                basis="inference",
                **fields,
            ),
        )
    )["id"]


def test_independent_adoption_local_revision_and_alternatives(saved_csv):
    client, service, owner, study, run, _ = saved_csv
    root = "/api/researches/" + study
    analysis = ok(client.post(root + "/analyses", json=op(title="共同分析", code_run_ids=[run.id])))
    left, right = [
        save(
            client,
            root,
            dict(
                kind="question", text=label, uses=[dict(analysis_id=analysis["id"], purpose=label)]
            ),
        )["id"]
        for label in ("总体", "组内")
    ]
    old = finding(client, root, "原解释", scope_basis="current")
    alt = finding(client, root, "另一解释")
    new = finding(client, root, "较窄解释")
    for question in (left, right):
        decide(client, root, "apply", question_id=question, record_id=old)
    assert answers(client, root, left)[old]["status"] == "current"
    assert answers(client, root, right)[old]["status"] == "current"
    body = op(
        decision=dict(
            kind="adopt",
            question_id=left,
            analysis_id=analysis["id"],
            condition="只采用有直接对应的样本",
            basis=dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[0]),
        ),
        reason="排除有歧义的对应",
    )
    event = ok(client.post(root + "/judgments", json=body))
    assert ok(client.post(root + "/judgments", json=body)) == event
    assert (
        client.post(root + "/judgments", json={**body, "operation_id": str(uuid4())}).status_code
        == 409
    )
    use = answers(client, root, left)[old]
    assert use["status"] == "pending" and use["causes"][0]["id"] == event["id"]
    assert answers(client, root, right)[old]["status"] == "current"
    original = read(service, owner, study, old)
    assert record_reading(original, question_id=left) == "pending"
    assert record_reading(original, question_id=right) == "current"
    # Limiting the old finding may never transfer its use to another finding.
    invalid = client.post(
        root + "/judgments",
        json=op(
            decision={
                "kind": "narrow", "question_id": left, "record_id": old,
                "previous_id": use["decision_id"], "resulting_record_id": new,
            },
            reason="只限于原条件。",
        ),
    )
    assert invalid.status_code == 400 and "限定范围" in invalid.json()["detail"]
    assert answers(client, root, left)[old] == use
    decide(
        client,
        root,
        "revise",
        question_id=left,
        record_id=old,
        previous_id=use["decision_id"],
        resulting_record_id=new,
        addressed=[event["id"]],
    )
    assert list(answers(client, root, left)) == [new]
    assert list(answers(client, root, right)) == [old]
    history = answers(client, root, left, "history")
    assert history[old]["successor"] == new and history[new]["predecessor"] == old
    assert history[old]["status"] == "history"
    turns = ok(client.get(root + "/history/turns"))["turns"]
    notes = [n for t in turns for n in t["notes"]]
    adoption = next(n for n in notes if n["id"] == event["id"])
    assert adoption["basis"]["row_indices"] == [0]
    assert adoption["analysis_id"] == analysis["id"]
    assert adoption["reason"] == "排除有歧义的对应"
    prior = next(n for n in notes if n["kind"] == "apply" and n["question_id"] == left)
    scopes = {s["question_id"]: s for s in prior["scopes"]}
    assert scopes[left]["status"] == "history" and scopes[left]["successor"] == new
    assert scopes[right]["status"] == "current" and not scopes[right].get("successor")
    revision_note = next(n for n in notes if n["kind"] == "revise")
    assert revision_note["previous_id"] == old and revision_note["record_id"] == new
    assert revision_note["previous"] == prior["text"] and revision_note["question_id"] == left
    endpoint = f"{root}/inquiry/{left}/judgments"
    assert "transitions" not in ok(client.get(endpoint, params={"mode": "history"}))
    diff = ok(client.get(endpoint, params={"mode": "changes"}))
    comparison = diff["transitions"][-1]
    assert comparison["before"]["id"] == old and comparison["after"]["id"] == new
    assert comparison["change_id"] == diff["changes"][-1]["id"]
    assert diff["transitions"][-2]["after"]["row_indices"] == [0]
    coexist = decide(
        client,
        root,
        "coexist",
        question_id=left,
        record_id=new,
        previous_id=history[new]["decision_id"],
        resulting_record_id=alt,
    )
    assert set(answers(client, root, left)) == {new, alt}
    decide(client, root, "withdraw", question_id=left, record_id=new, previous_id=coexist["id"])
    assert list(answers(client, root, left)) == [alt]
    assert answers(client, root, right)[old]["status"] == "current"
    assert read(service, owner, study, old).superseded_by is None


def test_distinguish_name_change_clarification_and_specific_objection(clients):
    client, other, _ = clients
    root = "/api/researches/" + create(client)["id"]
    concept = save(client, root, dict(kind="concept", name="领属", definition="可让渡性"))
    question = save(
        client, root, dict(kind="question", text="有何差异？", concept_ids=[concept["id"]])
    )
    q = question["id"]
    meaning = finding(client, root, "解释")
    count = finding(client, root, "原计数", scope_basis="frozen")
    old = decide(client, root, "apply", question_id=q, record_id=meaning)
    decide(client, root, "apply", question_id=q, record_id=count)
    concept = save(client, root, {**concept["content"], "name": "领属类型"}, concept)
    question = save(client, root, {**question["content"], "text": "是否有差异？"}, question)
    assert {r["status"] for r in answers(client, root, q).values()} == {"current"}
    original = ok(client.get(root + "/history/turns"))["turns"]
    notes = [n for turn in original for n in turn["notes"]]
    assert next(n for n in notes if n["id"] == old["id"])["question_at_time"] == "有何差异？"
    assert not any(n["kind"] == "clarify" for n in notes)
    concept = save(
        client, root, {**concept["content"], "definition": "只考虑身体部位名词"}, concept
    )
    affected = answers(client, root, q)
    assert affected[count]["status"] == "current"
    (trigger,) = affected[meaning]["causes"]
    assert trigger["kind"] == "concept" and trigger["source"]["version"] == "3"
    challenge = decide(
        client, root, "challenge", question_id=q, record_id=meaning, previous_id=old["id"]
    )
    first = decide(
        client,
        root,
        "retain",
        question_id=q,
        record_id=meaning,
        previous_id=challenge["id"],
        addressed=[trigger["id"]],
    )
    assert [c["id"] for c in answers(client, root, q)[meaning]["causes"]] == [challenge["id"]]
    assert first["reviewed"][0]["source"] == trigger["source"]
    decide(
        client,
        root,
        "retain",
        question_id=q,
        record_id=meaning,
        previous_id=first["id"],
        addressed=[challenge["id"]],
    )
    save(client, root, {**concept["content"], "name": "改名"}, concept)
    assert answers(client, root, q)[meaning]["status"] == "current"
    ok(
        client.post(
            root + "/inquiry",
            json=op(
                subject_id=q,
                expected_version=question["version"],
                clarification="原问题关心历时变化",
                content={**question["content"], "text": "何时丧失？"},
            ),
        )
    )
    assert answers(client, root, q)[meaning]["causes"][0]["kind"] == "intent"
    assert answers(client, root, q)[count]["status"] == "current"
    assert other.get(f"{root}/inquiry/{q}/judgments").status_code in (403, 404)
    foreign = "/api/researches/" + create(client)["id"]
    assert (
        client.post(
            foreign + "/judgments",
            json=op(
                reason="跨研究", decision={"kind": "apply", "question_id": q, "record_id": meaning}
            ),
        ).status_code
        == 404
    )


def test_shared_fact_hits_overlapping_rows_and_chart_but_not_siblings_or_unread_files(saved_csv):
    client, service, owner, study, run, _ = saved_csv
    root = "/api/researches/" + study
    table = dict(kind="code", id=run.id, artifact_name="data.csv")
    chart = save_chart(service, owner, study, run.id, command())
    group = {**table, "row_indices": [0, 1]}
    seed(service, study, "both", [group])
    seed(service, study, "one", [{**table, "row_indices": [0]}])
    seed(service, study, "other", [{**table, "row_indices": [1]}])
    seed(
        service, study, "plot", [{**table, "artifact_name": chart.name, "selection_ids": ["row-0"]}]
    )
    seed(service, study, "summary", [], ["plot"])
    seed(service, study, "whole", [table])
    first, second = [
        save(client, root, dict(kind="question", text=text))["id"] for text in ["总体", "条件比较"]
    ]
    for qid, record_ids in [
        (first, ["both", "summary", "plot", "whole"]),
        (second, ["one", "other"]),
    ]:
        for key in record_ids:
            decide(client, root, "apply", question_id=qid, record_id=key)
    correction = decide(client, root, "correct_fact", source={**table, "row_indices": [0]})
    left, right = answers(client, root, first), answers(client, root, second)
    assert {key for key, item in {**left, **right}.items() if item["status"] == "pending"} == {
        "both",
        "summary",
        "plot",
        "one",
        "whole",
    }
    assert left["whole"]["causes"][0]["kind"] == "uncertain"
    assert left["summary"]["causes"][0]["kind"] == "support"
    decide(
        client,
        root,
        "retain",
        question_id=first,
        record_id="plot",
        previous_id=left["plot"]["decision_id"],
        addressed=[correction["id"]],
    )
    assert answers(client, root, first)["summary"]["status"] == "current"
    assert answers(client, root, second)["one"]["status"] == "pending"
    next_change = decide(client, root, "correct_fact", source={**table, "row_indices": [1]})
    left = answers(client, root, first)
    assert left["plot"]["status"] == "current"
    assert len(left["both"]["causes"]) == 2
    assert answers(client, root, second)["other"]["causes"][0]["id"] == next_change["id"]


def test_a_later_computation_is_affected_only_by_rows_used_by_that_output(saved_csv):
    from grammosaic.research.code import CodeCommand, execute

    client, service, owner, study, run, _ = saved_csv
    root = "/api/researches/" + study
    q = save(client, root, dict(kind="question", text="记录是否可靠？"))["id"]
    source = dict(kind="code", id=run.id, artifact_name="data.csv")
    first = decide(client, root, "correct_fact", source={**source, "row_indices": [1]})
    cmd = CodeCommand(
        title="Two calculations and a control",
        language="python",
        operation_id="late-products",
        files=[dict(name="raw", run_id=run.id, artifact_name="data.csv", kind="artifact")],
        code="""import csv
from pathlib import Path
with open('files/raw') as f:
    rows = list(csv.DictReader(f))
Path('outputs/chosen.csv').write_text('value\\n'+rows[0]['value']+'\\n')
Path('outputs/broad.csv').write_text('value\\n'+rows[1]['value']+'\\n')
Path('outputs/control.csv').write_text('value\\n3\\n')
""",
        science_choices=dict(
            estimand="Values",
            sample_selection="First two",
            weighting="Equal",
            method="Copy original values",
            calculation_inputs=[
                dict(name="raw", output="chosen.csv", row_indices=[0]),
                dict(name="raw", output="broad.csv"),
            ],
        ),
    )
    result = execute(service, owner, study, cmd)
    assert result.status == "succeeded", result.error
    for key in ("chosen", "broad", "control"):
        seed(service, study, key, [dict(kind="code", id=result.id, artifact_name=key + ".csv")])
        decide(client, root, "apply", record_id=key, question_id=q)
    before = answers(client, root, q)
    assert before["chosen"]["status"] == before["control"]["status"] == "current"
    (cause,) = before["broad"]["causes"]
    assert cause["kind"] == "uncertain" and cause["id"] == first["id"]
    second = decide(client, root, "correct_fact", source={**source, "row_indices": [0]})
    after = answers(client, root, q)
    assert after["chosen"]["causes"][0]["id"] == second["id"]
    assert after["chosen"]["causes"][0]["kind"] == "fact"
    assert after["control"]["status"] == "current"
    assert {c["kind"] for c in after["broad"]["causes"]} == {"uncertain"}
    assert len(after["broad"]["causes"]) == 2


def test_actual_adoption_changes_only_claims_about_the_live_sample(foundation_app):
    client, service = foundation_app
    columns = ["grambank:GB079", "dplace:SCCS787"]
    study, root, owner, materials = setup_study(client, service, columns)
    ids = [materials[key]["id"] for key in columns]

    def explore():
        return ok(
            client.post(
                root + "/exploration/read", json={"variables": ids, "limit": 1, "offset": 0}
            )
        )["descriptive"]["sample_ref"]

    def count(ref):
        return ok(
            client.post(
                root + "/samples/read", json={"sample_ref": ref, "view": "members", "limit": 1000}
            )
        )["count"]

    ref = explore()
    address = dict(kind="common_sample", id=ref)
    run = programs.execute(
        service, owner, study,
        programs.CodeCommand(
            operation_id=uuid4().hex,
            title="按研究采用的材料范围计数",
            language="python",
            files=[dict(kind="common_sample", name="original", sample_ref=ref)],
            science_choices=dict(
                estimand="Complete pairs", sample_selection="Both measurements available",
                method="Count", weighting="One per pair",
                calculation_inputs=[dict(name="original", output="count.csv")],
            ),
            code=r"""
from pathlib import Path
import json
n = len(json.load(open("files/original"))["members"])
assert n == 74
Path("outputs/count.csv").write_text(f"count\n{n}\n")
Path("outputs/independent.csv").write_text("constant\n7\n")
""",
        ),
    )
    assert run.status == "succeeded", (run.error, run.stderr)
    live, old = [
        save(client, root, dict(kind="question", text=label))["id"]
        for label in ["当前样本", "原始样本"]
    ]
    for key, scope in [
        ("original", "frozen"),
        ("unspecified", "unspecified"),
        ("direct", "current"),
    ]:
        seed(service, study, key, [address], scope_basis=scope)
        decide(
            client,
            root,
            "apply",
            record_id=key,
            question_id=live,
            **({"scope_basis": "current"} if key == "original" else {}),
        )
        decide(client, root, "apply", record_id=key, question_id=old, scope_basis="frozen")
    for name in ("count", "independent"):
        source = dict(kind="code", id=run.id, artifact_name=name + ".csv")
        seed(service, study, name, [source], scope_basis="current")
        decide(client, root, "apply", record_id=name, question_id=live)
        decide(client, root, "apply", record_id=name, question_id=old, scope_basis="frozen")
    assert {a["status"] for a in answers(client, root, live).values()} == {"current"}
    ok(
        client.post(
            root + "/materials/categories", json=op(material_id=ids[0], included_codes=["GB079-0"])
        )
    )
    assert (count(ref), count(explore())) == (74, 17)
    latest = answers(client, root, live)
    assert latest.pop("independent")["status"] == "current"
    assert latest["count"]["causes"][0]["kind"] == "material"
    assert {a["status"] for a in latest.values()} == {"pending"}
    assert {a["status"] for a in answers(client, root, old).values()} == {"current"}
    assert "确认" in answers(client, root, live)["unspecified"]["causes"][0]["reason"]


def test_applying_a_frozen_count_to_another_population_stays_local(foundation_app):
    from grammosaic.research.report_judgments import same_original

    client, service = foundation_app
    columns = ["grambank:GB079", "dplace:SCCS787"]
    study, root, owner, materials = setup_study(client, service, columns)
    ids = [materials[key]["id"] for key in columns]
    snapshot = ok(client.post(root + "/exploration/read", json={"variables": ids, "limit": 1}))
    sample = dict(kind="common_sample", id=snapshot["descriptive"]["sample_ref"])
    seed(service, study, "frozen-count", [sample], scope_basis="frozen")
    receipt = read(service, owner, study, "frozen-count").model_dump(mode="json")
    seed(service, study, "comparison", [], ["frozen-count"], scope_basis="current")
    baseline, revised = [
        save(client, root, dict(kind="question", text=label))
        for label in ("原样本的构成", "当前样本的构成")
    ]
    original, live = baseline["id"], revised["id"]
    for question in (original, live):
        decide(client, root, "apply", question_id=question, record_id="comparison")
    limited = ok(client.post(
        root + "/materials/categories", json=op(material_id=ids[0], included_codes=["GB079-0"])
    ))
    before = answers(client, root, original)["comparison"]
    assert before["status"] == "current"
    decide(client, root, "apply", question_id=live, record_id="frozen-count", scope_basis="current")
    assert {row["status"] for row in answers(client, root, live).values()} == {"pending"}
    assert answers(client, root, original)["comparison"] == before
    now = read(service, owner, study, "frozen-count")
    assert not now.pending_impacts and same_original(now, receipt)
    assert not same_original(now, {**receipt, "material_dependencies": [{"id": "other"}]})

    # Adopting the original version here closes only this use's material check.
    def adopt(question, material):
        return save(client, root, {
            **question["content"],
            "material_uses": [dict(adoption=material["adoption"], purpose="样本纳入条件")],
        }, question)

    revised = adopt(revised, materials[columns[0]])
    assert {row["status"] for row in answers(client, root, live).values()} == {"current"}
    adopt(revised, next(m for m in limited["materials"] if m["id"] == ids[0]))
    assert {row["status"] for row in answers(client, root, live).values()} == {"pending"}
    assert answers(client, root, original)["comparison"] == before

    # An error in the shared observation itself still affects both interpretations.
    fact = decide(client, root, "correct_fact", source=sample)
    for question in (original, live):
        causes = answers(client, root, question)["comparison"]["causes"]
        assert fact["id"] in {cause["id"] for cause in causes}


def test_shared_claim_can_have_a_local_challenge_and_multiple_levels_of_support(saved_csv):
    from grammosaic.assistant.tasks.memory import directory

    client, service, owner, study, run, _ = saved_csv
    root = "/api/researches/" + study
    a, b = [save(client, root, dict(kind="question", text=text))["id"] for text in ["总体", "组内"]]
    first = dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[0])
    seed(service, study, "value", [first])
    seed(service, study, "bridge", [], ["value"])
    seed(service, study, "claim", [{"kind": "record", "id": "bridge"}])
    seed(service, study, "other", [], ["claim"])
    for q in [a, b]:
        for finding_id in ["claim", "other"]:
            decide(client, root, "apply", question_id=q, record_id=finding_id)
    start = answers(client, root, a)["claim"]["decision_id"]
    challenge = decide(
        client, root, "challenge", question_id=a, record_id="claim", previous_id=start
    )
    assert {x["status"] for x in answers(client, root, a).values()} == {"pending"}
    assert {x["status"] for x in answers(client, root, b).values()} == {"current"}
    (item,) = directory([read(service, owner, study, "claim")])
    assert item["status"] == "needs_review" and item["reading_role"] == "pending"
    assert {(u["question"], u["status"]) for u in item["question_uses"]} == {
        ("总体", "pending"),
        ("组内", "current"),
    }
    assert all("causes" not in u for u in item["question_uses"])
    global_view = ok(client.get(root + "/history/work"))
    assert set(global_view["inquiry"]["judgment_questions"]) == {a, b}
    assert global_view["inquiry"]["pending_questions"] == [a]
    (claim,) = (f for f in global_view["inquiry"]["findings"] if f["id"] == "claim")
    assert claim["cited_records"] == ["bridge"]
    assert {p["question_id"]: p["status"] for p in claim["positions"]} == {
        a: "pending",
        b: "current",
    }
    pending = next(p for p in claim["positions"] if p["question_id"] == a)
    assert pending["reason"] == answers(client, root, a)["claim"]["causes"][0]["reason"]

    def recorded_challenge():
        turns = ok(client.get(root + "/history/turns"))["turns"]
        return next(
            note for turn in turns for note in turn["notes"] if note["id"] == challenge["id"]
        )

    note = recorded_challenge()
    assert note["kind"] == "challenge" and note["question_id"] == a
    assert note["reason"] == pending["reason"]
    assert {s["question_id"]: s["status"] for s in note["scopes"]} == {a: "pending", b: "current"}
    assert "claim" not in (global_view["research_path"].get("pending_judgments") or {})
    assert not any(row["id"] == "claim" for row in global_view["research_path"]["findings"])
    snapshot = ok(client.get(root + "/memory"))
    assert (
        client.post(
            root + "/memory",
            json=op(
                entry_id="claim",
                action="retire",
                text="跨问题撤回",
                expected_version=snapshot["version"],
                snapshot_token=snapshot["snapshot_token"],
            ),
        ).status_code
        == 409
    )
    decide(
        client,
        root,
        "retain",
        question_id=a,
        record_id="claim",
        previous_id=challenge["id"],
        addressed=[challenge["id"]],
    )
    assert {s["status"] for s in recorded_challenge()["scopes"]} == {"current"}
    fact = decide(client, root, "correct_fact", source=first)
    for q in (a, b):
        for row in answers(client, root, q).values():
            assert [c["id"] for c in row["causes"]] == [fact["id"]]
    claim = answers(client, root, a)["claim"]
    decide(
        client,
        root,
        "retain",
        question_id=a,
        record_id="claim",
        previous_id=claim["decision_id"],
        addressed=[fact["id"]],
    )
    assert {x["status"] for x in answers(client, root, a).values()} == {"current"}
    assert {x["status"] for x in answers(client, root, b).values()} == {"pending"}
