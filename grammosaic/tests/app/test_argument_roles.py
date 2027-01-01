"""Question-local arguments over a shared grammar, one comparison and two rival claims."""

import pytest

from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.objects import RecordTarget
from grammosaic.research.records import read
from grammosaic.research.report_judgments import ReportCitation, judgment_updates
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.inquiry import answers, comparison_analysis, decide, ok, save, seed
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op

CODES = (
    b"language,db_a,db_b,source_a,source_b\n"
    b"L1,marked,marked,Grammar p.32,Grammar p.32\n"
    b"L2,marked,zero,Grammar p.45,Grammar p.49\n"
)


def located(source, role, reason, **extra):
    return {"source": source, "role": role, "reason": reason, **extra}


@pytest.mark.parametrize("saved_csv", [CODES], indirect=True)
def test_one_observation_two_roles_and_question_specific_review(saved_csv):
    client, service, owner, study, run, _ = saved_csv
    root = "/api/researches/" + study
    analysis = comparison_analysis(client, root, run.id)
    table = dict(kind="code", id=run.id, artifact_name="data.csv")
    shared = dict(table, row_indices=[0])
    independent = dict(table, row_indices=[1])
    coding, sampling = [
        save(
            client,
            root,
            dict(
                kind="question",
                text=question,
                uses=[dict(analysis_id=analysis["id"], purpose=purpose)],
            ),
        )["id"]
        for question, purpose in (
            ("两库的编码是否一致？", "比较同一条目的编码"),
            ("观察能否分别计数？", "核查资料有无转引"),
        )
    ]
    for key in ("agree", "twice", "other", "same"):
        seed(service, study, key, [])
    support = located(shared, "support", "两库都记作有标记。", scope="第一种语言")
    opposition = located(
        shared,
        "challenge",
        "两库都引用同页同一例句。",
        scope="第一种语言",
        impact="独立观察数可能虚高，编码一致的读数不变。",
        distinguish_by="核对是否另有独立田野记录或不同的原始例句。",
    )
    original = decide(
        client, root, "apply", question_id=coding, record_id="agree", evidence_roles=[support]
    )
    decision = decide(client, root, "apply", question_id=sampling, record_id="twice")
    decide(
        client,
        root,
        "apply",
        question_id=coding,
        record_id="other",
        evidence_roles=[located(independent, "support", "第二条编码不同。")],
    )
    for qid in (coding, sampling):
        decide(client, root, "apply", question_id=qid, record_id="same")
    citations = [
        ReportCitation(claim_path="p_0000000000000001", record_id="agree", question_id=coding),
        ReportCitation(claim_path="p_0000000000000002", record_id="twice", question_id=sampling),
        ReportCitation(
            claim_path="p_0000000000000003",
            record_id="twice",
            question_id=sampling,
            use="historical",
        ),
    ]

    def updates():
        return judgment_updates(
            citations, [read(service, owner, study, k) for k in ("agree", "twice")]
        )

    assert not updates()
    objection = decide(
        client,
        root,
        "challenge",
        question_id=sampling,
        record_id="twice",
        previous_id=decision["id"],
        evidence_roles=[opposition],
    )
    assert set(updates()) == {citations[1].key}
    left = answers(client, root, coding)
    right = answers(client, root, sampling)
    assert left["agree"]["status"] == "current" and right["twice"]["status"] == "pending"
    (role,) = right["twice"]["evidence_roles"]
    assert role["origin"]["actor"] == "user" and role["decision_id"] == objection["id"]
    assert role["impact"] == opposition["impact"] and role["scope"] == "第一种语言"
    assert role["distinguish_by"] == opposition["distinguish_by"]
    assert right["twice"]["causes"][0]["source"]["row_indices"] == [0]
    graph = ok(client.get(root + "/history/work"))["inquiry"]
    by_id = {f["id"]: f for f in graph["findings"]}
    assert by_id["agree"]["positions"][0]["argument_roles"] == ["support"]
    assert by_id["twice"]["positions"][0]["argument_roles"] == ["challenge"]
    assert by_id["twice"]["positions"][0]["argument_analysis_ids"] == [analysis["id"]]
    assert not by_id["twice"]["cited_records"]
    assert not by_id["twice"]["cited_analysis_ids"]

    def uses(address):
        trace = read_trace(service, owner, study, RecordTarget(**address))
        return {
            (link.question_id, link.target.id, link.role) for link in trace.uses if link.question_id
        }

    assert uses(shared) == {(coding, "agree", "support"), (sampling, "twice", "challenge")}
    assert uses(independent) == {(coding, "other", "support")}
    trace = read_trace(service, owner, study, RecordTarget(kind="record", id="twice"))
    assert [(e.role, e.target.row_indices) for e in trace.inputs] == [("challenge", [0])]
    assert trace.inputs[0].decision_id == objection["id"]
    # A narrower interpretation can survive. The objection remains in its own event.
    limit = located(shared, "limit", "可比较编码。", impact="只评价编码是否一致。")
    decide(
        client,
        root,
        "narrow",
        question_id=sampling,
        record_id="twice",
        previous_id=objection["id"],
        addressed=[objection["id"]],
        evidence_roles=[limit],
    )
    current = answers(client, root, sampling)["twice"]
    assert current["status"] == "current" and not current["causes"]
    assert [v["role"] for v in current["evidence_roles"]] == ["limit"]
    assert uses(shared) == {(coding, "agree", "support"), (sampling, "twice", "limit")}
    assert limit["impact"] in updates()[citations[1].key].reason
    path = f"{root}/inquiry/{sampling}/judgments"
    history = ok(client.get(path, params={"mode": "changes"}))
    prior = next(c for c in history["changes"] if c["id"] == objection["id"])
    assert prior["decision"]["evidence_roles"][0]["role"] == "challenge"
    # The same interpretation of a shared result can differ between questions.
    before = answers(client, root, sampling)["same"]
    decide(
        client,
        root,
        "challenge",
        question_id=sampling,
        record_id="same",
        previous_id=before["decision_id"],
        evidence_roles=[opposition],
    )
    assert answers(client, root, coding)["same"]["status"] == "current"
    assert answers(client, root, sampling)["same"]["status"] == "pending"
    # A correction to the actual original reaches every citing position and only those.
    correction = decide(client, root, "correct_fact", source=shared)
    for qid, key in ((coding, "agree"), (sampling, "twice"), (sampling, "same")):
        current = answers(client, root, qid)[key]
        assert any(c["kind"] == "fact" and c["id"] == correction["id"] for c in current["causes"])
    assert answers(client, root, coding)["same"]["status"] == "current"
    assert answers(client, root, coding)["other"]["status"] == "current"
    assert set(updates()) == {citations[0].key, citations[1].key}
    decide(
        client,
        root,
        "retain",
        question_id=coding,
        record_id="agree",
        previous_id=original["id"],
        addressed=[correction["id"]],
    )
    assert set(updates()) == {citations[1].key}


def test_reported_observation_is_a_dependency_only_where_it_supports_a_claim(saved_csv):
    client, service, owner, study, run, _ = saved_csv
    root = "/api/researches/" + study
    a, b = [save(client, root, dict(kind="question", text=q))["id"] for q in ("编码", "抽样")]
    for key in ("observation", "claim", "alternative"):
        seed(service, study, key, [])
    target = dict(kind="record", id="observation")
    for qid in (a, b):
        decide(
            client,
            root,
            "apply",
            question_id=qid,
            record_id="claim",
            evidence_roles=([located(target, "support", "两项编码相同")] if qid == a else []),
        )
    record = decide(client, root, "apply", question_id=a, record_id="observation")
    decide(
        client,
        root,
        "apply",
        question_id=a,
        record_id="alternative",
        evidence_roles=[located(target, "challenge", "存在例外")],
    )
    challenge = decide(
        client, root, "challenge", question_id=a, record_id="observation", previous_id=record["id"]
    )
    left = answers(client, root, a)
    assert left["claim"]["causes"][0]["kind"] == "support"
    assert left["claim"]["causes"][0]["id"] == challenge["id"]
    assert [cause["kind"] for cause in left["alternative"]["causes"]] == ["objection"]
    assert answers(client, root, b)["claim"]["status"] == "current"
    decide(
        client,
        root,
        "withdraw",
        question_id=a,
        record_id="observation",
        previous_id=challenge["id"],
    )
    seed(service, study, "new", [])
    for source in (
        target,
        dict(kind="record", id="new"),
        dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[41]),
    ):
        response = client.post(
            root + "/judgments",
            json=op(
                decision=dict(
                    kind="apply",
                    question_id=a,
                    record_id="new",
                    evidence_roles=[located(source, "support", "依据")],
                ),
                reason="核对原件",
            ),
        )
        assert response.status_code in {400, 404, 409}, response.text
    assert "new" not in answers(client, root, a)


def test_changing_support_to_a_limit_does_not_resolve_either_objection(saved_csv):
    client, service, _, study, _, _ = saved_csv
    root = "/api/researches/" + study
    qid = save(client, root, dict(kind="question", text="记载是否相互独立？"))["id"]
    for key in ("observation", "claim"):
        seed(service, study, key, [])
    source = dict(kind="record", id="observation")

    def contest(key, **fields):
        use = decide(client, root, "apply", question_id=qid, record_id=key, **fields)
        return decide(
            client, root, "challenge", question_id=qid, record_id=key, previous_id=use["id"],
        )["id"]

    upstream = contest("observation")
    direct = contest("claim", evidence_roles=[located(source, "support", "两本语法书。")])

    def unresolved():
        return {
            key: {cause["id"] for cause in use["causes"]}
            for key, use in answers(client, root, qid).items()
        }

    both = {"claim": {direct, upstream}, "observation": {upstream}}
    assert unresolved() == both
    changed = decide(
        client, root, "retain", question_id=qid, record_id="claim", previous_id=direct,
        addressed=[], evidence_roles=[located(source, "limit", "两处可能转引同一来源。")],
    )
    assert unresolved() == {"claim": {direct}, "observation": {upstream}}
    decide(
        client, root, "retain", question_id=qid, record_id="claim", previous_id=changed["id"],
        addressed=[], evidence_roles=[located(source, "support", "重新采用此依据。")],
    )
    assert unresolved() == both


def test_withdrawing_the_only_use_elsewhere_does_not_retire_the_observation(saved_csv):
    client, service, _, study, _, _ = saved_csv
    root = "/api/researches/" + study
    a, b = [save(client, root, dict(kind="question", text=q))["id"] for q in ("编码", "独立性")]
    for key in ("observation", "before", "after"):
        seed(service, study, key, [])
    evidence = [located(dict(kind="record", id="observation"), "support", "同一处原文。")]
    use = decide(client, root, "apply", question_id=b, record_id="observation")
    decide(client, root, "apply", question_id=a, record_id="before", evidence_roles=evidence)
    decide(client, root, "withdraw", question_id=b, record_id="observation", previous_id=use["id"])

    # An observation may support an inference without being an answer in its own right.
    assert answers(client, root, a)["before"]["status"] == "current"
    decide(client, root, "apply", question_id=a, record_id="after", evidence_roles=evidence)
    left = answers(client, root, a)
    assert {key: value["status"] for key, value in left.items()} == {
        "before": "current", "after": "current",
    }
    assert "observation" not in answers(client, root, b)
    assert answers(client, root, b, "history")["observation"]["status"] == "history"


def test_unassigned_observation_superseded_after_local_citation(saved_csv):
    client, _, _, study, _, _ = saved_csv
    root = "/api/researches/" + study
    a, b = [save(client, root, dict(kind="question", text=q))["id"] for q in ("出处", "描述")]

    def note(text, **fields):
        return ok(
            client.post(
                root + "/records",
                json=op(
                    record_type="finding",
                    judgment_kind="hypothesis",
                    title=text,
                    summary=text,
                    content=text,
                    basis="inference",
                    **fields,
                ),
            )
        )["id"]

    obs = note("两种记法来自两本语法书")
    claim = note("两个资料库都有记录")
    prior = decide(
        client,
        root,
        "apply",
        question_id=a,
        record_id=claim,
        evidence_roles=[located(dict(kind="record", id=obs), "support", "独立核查了原书。")],
    )
    decide(client, root, "apply", question_id=b, record_id=claim)
    revised = note("两种记法转引了同一本语法书", action="correct", supersedes=obs)
    response = client.post(
        root + "/judgments",
        json=op(
            decision=dict(
                kind="apply",
                question_id=b,
                record_id=note("两库证据独立"),
                evidence_roles=[located(dict(kind="record", id=obs), "support", "有两处记录。")],
            ),
            reason="核对原始观察的版本",
        ),
    )
    assert response.status_code == 400, response.text
    assert answers(client, root, b)[claim]["status"] == "current"
    [cause] = answers(client, root, a)[claim]["causes"]
    assert cause["kind"] == "support" and cause["id"] == revised
    decide(
        client,
        root,
        "retain",
        question_id=a,
        record_id=claim,
        previous_id=prior["id"],
        addressed=[revised],
    )
    assert answers(client, root, a)[claim]["status"] == "current"
    third = note("尚不能确定两处是否转引", action="correct", supersedes=revised)
    [cause] = answers(client, root, a)[claim]["causes"]
    assert cause["id"] == third


def test_reverse_read_preserves_each_original_and_rejects_invented_anchors(saved_csv):
    client, service, owner, study, run, _ = saved_csv
    root = "/api/researches/" + study
    question = save(client, root, dict(kind="question", text="记录是否相同？"))["id"]
    for key in ("claim", "origin"):
        seed(service, study, key, [])
    with service.database.session() as session:
        for key, reply, withdrawn in [
            ("gone", {"text": "旧答复"}, True),
            ("empty", None, False),
            ("ok", {"text": "已交付"}, False),
        ]:
            session.add(
                TaskRow(
                    id=key,
                    research_id=study,
                    status="succeeded" if reply else "stopped",
                    kind="discussion",
                    version=1,
                    generation=1,
                    payload={"withdrawn": withdrawn, "result": reply},
                )
            )
        session.commit()
    for invalid in (
        dict(kind="task", id="gone"),
        dict(kind="task", id="empty"),
        dict(kind="task", id="ok", pointer="/never"),
        dict(kind="record", id="origin", artifact_name="invented.csv"),
    ):
        result = client.post(
            root + "/judgments",
            json=op(
                decision=dict(
                    kind="apply",
                    question_id=question,
                    record_id="claim",
                    evidence_roles=[located(invalid, "support", "依据")],
                ),
                reason="核对原件",
            ),
        )
        assert result.status_code in {400, 404, 409}, result.text
    table = dict(kind="code", id=run.id, artifact_name="data.csv")
    event = decide(
        client,
        root,
        "apply",
        question_id=question,
        record_id="claim",
        evidence_roles=[
            located(dict(table, row_indices=[i]), "support", "原始编码") for i in (0, 1)
        ],
    )
    trace = read_trace(service, owner, study, RecordTarget(**table))
    assert [
        (item.source.row_indices, item.decision_id) for item in trace.uses if item.role == "support"
    ] == [([0], event["id"]), ([1], event["id"])]
