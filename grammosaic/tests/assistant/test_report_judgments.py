"""One archived report, separate question-scoped readings, and a live revision trail."""

import re

import pytest

from grammosaic.app import reports
from tests.fixtures.assistant.report_author import draft, writing_task
from tests.fixtures.inquiry import answers, decide, ok, save
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op

ORIGINAL = "The observed groups differ."
REVISED = "Only the pooled relationship was evaluated."
GENERATE = "workspace.report.generate"


@pytest.fixture
def author(clients):
    client, _, config = clients
    tools, ctx, store = writing_task(client, config, create(client))

    class Author:
        root = "/api/researches/" + ctx.research_id
        args = tools.service, ctx.owner, ctx.research_id

        def call(self, name, **args):
            return tools.call(ctx, name, args)

        def run(self, name, **args):
            result = self.call(name, **args)
            assert result.status == "ok", result.error
            if name not in ("research.record.save", GENERATE):
                assert store.write(
                    ctx.task_id,
                    ctx.task_generation,
                    "tool_completed",
                    {},
                    artifact=result.model_dump(mode="json"),
                )
            return result

        def finding(self, summary, **fields):
            return self.run(
                "research.record.save",
                **op(
                    title="Reported contrast",
                    basis="inference",
                    record_type="finding",
                    judgment_kind="interpretation",
                    summary=summary,
                    content=summary,
                    evidence_refs=[self.source],
                    **fields,
                ),
            )

        def amend(self):
            return self.finding(REVISED, action="correct", supersedes=self.old)

        def check(self, rid):
            return self.run("workspace.report.read", report_id=rid, reading="body").data["value"]

        def write(self, **args):
            return self.run(GENERATE, **args).data["value"]["report_id"]

        def claim_ids(self, rid):
            narrative = reports.read_report(*self.args, rid).materials.narrative
            return [claim["id"] for claim in narrative["blocks"][0]["claims"]]

        def preview(self, rid):
            return reports.read_report_preview(*self.args, rid)

        def release(self, rid):
            self.run(GENERATE, report_id=rid, complete=True)
            return reports.read_report(*self.args, rid)

        def resume(self):
            from grammosaic.assistant.tasks.store import TaskCommand

            store.recover()
            task = store.get(ctx.owner, ctx.research_id, ctx.task_id)
            resumed = store.command(
                ctx.owner, ctx.research_id, "continue",
                TaskCommand(**op(expected_version=task["version"])), ctx.task_id,
            )
            ctx.task_generation = resumed["generation"]
            assert store.write(ctx.task_id, ctx.task_generation, "started", {}, status="running")

        def apply(self, question, *, another_task=False):
            command = op(
                decision=dict(kind="apply", record_id=self.old, question_id=question),
                reason="Descriptive comparison.",
            )
            if another_task:
                study = tools.service.get(ctx.owner, ctx.research_id)
                other, turn, _ = writing_task(client, config, study, question="Check the finding.")
                result = other.call(turn, "workspace.judgment.save", command)
                assert result.status == "ok", result.error
            else:
                result = self.run("workspace.judgment.save", **command)
            return result.data["value"]

        def finish(self, update):
            return store.write(
                ctx.task_id, ctx.task_generation, "result",
                {"text": "The report is available.", "disposition": "answer"},
                status="succeeded", reply_direction=(update, {}),
            )

    writer = Author()
    writer.client = client
    writer.source = writer.run("research.context").result_ref
    writer.saved = writer.finding(ORIGINAL)
    writer.old = writer.saved.data["value"]["id"]
    return writer


def reference(author, source):
    if source == "save":
        return author.saved.result_ref
    read = author.run("research.record.read", record_id=author.old).result_ref
    if source == "result":
        return author.run("evidence.result", result_ref=read).result_ref
    return read + "#/data/value/content"


@pytest.mark.parametrize("source", ["read", "save", "result"])
@pytest.mark.parametrize("when", ["before_draft", "after_read", "after_publication"])
def test_delivery_at_each_correction_boundary(author, source, when):
    old_ref = reference(author, source)
    doc = draft(old_ref)
    doc["blocks"][0]["claims"][0]["text"] = ORIGINAL
    other = author.finding("The two categories are measured independently.")
    doc["blocks"][0]["claims"] += [
        {
            **doc["blocks"][0]["claims"][0],
            "text": "The two categories are measured independently.",
            "evidence_refs": [other.result_ref],
        }
    ]
    if when == "before_draft":
        new = author.amend()
        rejected = author.call(GENERATE, report=doc)
        assert rejected.status != "ok" and re.search(r"p_[0-9a-f]{16}:", str(rejected.error))
        assert new.data["value"]["id"] in str(rejected.error)
        doc["blocks"][0]["claims"] += [
            dict(
                doc["blocks"][0]["claims"][0],
                judgment_uses=[dict(record_id=author.old, use="historical")],
            )
        ]
        doc["blocks"][0]["claims"][0].update(text=REVISED, evidence_refs=[new.result_ref])
    rid = author.write(report=doc)
    reading = author.check(rid)
    paths = author.claim_ids(rid)
    if when == "after_read":
        new = author.amend()
        denied = author.call(GENERATE, report_id=rid, complete=True)
        assert denied.status != "ok"
        assert paths[0] in str(denied.error) and paths[1] not in str(denied.error)
        assert new.data["value"]["id"] in str(denied.error)
        old_draft = rid
        rid = author.write(
            report_id=old_draft,
            text_edits=[dict(claim_path=paths[0], before=ORIGINAL, after=REVISED)],
            citation_edits=[dict(claim_path=paths[0], evidence_refs=[new.result_ref])],
        )
        assert rid != old_draft
        assert author.call(GENERATE, report_id=rid, complete=True).status != "ok"
        author.check(rid)
    final = author.release(rid)
    assert doc["blocks"][0]["claims"][1]["text"] in final.html
    assert final.publication == "published"
    if when == "after_publication":
        assert not author.preview(rid).affected_passages
        new = author.amend()
        assert author.preview(rid).html == final.html
        assert ORIGINAL in final.html and REVISED not in final.html
        assert reports.read_report(*author.args, rid).materials == final.materials
        assert any(
            c.record_id == author.old and c.claim_path == paths[0]
            for c in final.materials.judgment_citations
        )
        assert not reading.get("judgment_updates")
    else:
        assert REVISED in final.html
    changes = author.preview(rid).affected_passages
    if when == "after_read":
        assert not changes and ORIGINAL not in final.html
    else:
        historical = when == "before_draft"
        path = paths[2] if historical else paths[0]
        assert ("回顾当时的判断" in final.html) == historical
        assert list(changes) == [path]
        assert changes[path].status == "revised"
        assert list(changes[path].citations) == [f"{path}:{author.old}"]
        (change,) = changes[path].citations.values()
        assert change.current_id == new.data["value"]["id"]
        assert change.summary == REVISED and change.historical == historical
        assert REVISED in str(author.check(rid)["judgment_updates"])


def test_affected_question_only_and_unrelated_mutations(author):
    a = author
    shared = reference(a, "save")
    questions = [
        save(a.client, a.root, dict(kind="question", text=q))["id"]
        for q in ("总体差异如何？", "组内差异如何？")
    ]
    left, right = questions
    _, applied = [
        decide(a.client, a.root, "apply", record_id=a.old, question_id=q) for q in questions
    ]
    other = a.finding("A third observation.")
    doc = draft(shared)
    ambiguous = a.call(GENERATE, report=doc)
    assert ambiguous.status != "ok" and "judgment_uses" in str(ambiguous.error)
    doc["blocks"][0]["claims"][0]["judgment_uses"] = [dict(record_id=a.old, question_id=left)]
    doc["blocks"][0]["claims"] += [
        dict(
            doc["blocks"][0]["claims"][0], judgment_uses=[dict(record_id=a.old, question_id=right)]
        )
    ]
    mixed = a.write(report=doc)
    paths = a.claim_ids(mixed)
    assert len(set(paths)) == 2
    assert a.client.get(a.root + f"/reports/{mixed}/judgments").status_code == 404
    a.check(mixed)
    a.release(mixed)
    del doc["blocks"][0]["claims"][1:]
    independent = a.write(report=doc)
    a.check(independent)
    a.finding("Unrelated replacement.", action="correct", supersedes=other.data["value"]["id"])
    challenge = decide(
        a.client, a.root, "challenge", question_id=right, record_id=a.old, previous_id=applied["id"]
    )
    part, = a.preview(mixed).affected_passages.values()
    assert part.status == "review"
    (change,) = part.citations.values()
    assert change.claim_path == paths[1] and change.needs_review and change.question_id == right
    def inspect(**fields):
        return a.run("workspace.report.read", report_id=mixed, **fields).data["value"]

    audit = inspect(reading="audit")
    assert audit["outline"]["review_paths"] == [paths[1]]
    entry = next(x for x in audit["items"] if x.get("id") == a.old)
    assert {q["question_id"]: q["cited_as_current"] for q in entry["question_uses"]} == {
        left: [paths[0]], right: [paths[1]],
    }
    for path, q in zip(paths, questions, strict=True):
        (citation,) = inspect(reading="trace", claim_path=path)["judgments"]
        assert citation["question_id"] == q
        assert ("update" in citation) == (q == right)
    a.release(independent)
    assert not a.preview(independent).affected_passages
    revised = a.finding(REVISED).data["value"]["id"]
    decide(
        a.client,
        a.root,
        "revise",
        question_id=right,
        record_id=a.old,
        previous_id=challenge["id"],
        resulting_record_id=revised,
    )
    part, = a.preview(mixed).affected_passages.values()
    assert part.status == "revised"
    (change,) = part.citations.values()
    assert (change.claim_path, change.current_id, change.summary, change.reason) == (
        paths[1],
        revised,
        REVISED,
        "revise理由",
    )
    assert not a.preview(independent).affected_passages
    assert a.client.get(a.root + f"/reports/{mixed}/judgments").json() == {
        paths[1]: {
            "status": "revised",
            "citations": {f"{paths[1]}:{a.old}": change.model_dump(mode="json")},
        }
    }


def test_authorship_and_endorsement_belong_to_the_cited_question_at_release(author):
    a = author
    left, right = [
        save(a.client, a.root, dict(kind="question", text=q))["id"]
        for q in ("总体差异如何？", "组内差异如何？")
    ]
    proposal = dict(kind="apply", question_id=left, record_id=a.old)
    assert a.call(
        "workspace.judgment.save",
        **op(decision=proposal, reason="Descriptive only.", instruction="I endorse it."),
    ).status != "ok"
    linked = a.run(
        "workspace.judgment.save", **op(decision=proposal, reason="Descriptive only.")
    ).data["value"]
    decide(a.client, a.root, "apply", record_id=a.old, question_id=right)
    node, = ok(a.client.get(a.root + "/history/work"))["inquiry"]["findings"]
    assert {p["question_id"]: p["researcher_confirmed"] for p in node["positions"]} == {
        left: False, right: True,
    }
    assert answers(a.client, a.root, left)[a.old]["researcher_confirmed"] is False
    doc = draft(a.source)
    doc["blocks"][0]["claims"][0]["judgment_uses"] = [dict(record_id=a.old, question_id=left)]
    doc["blocks"][0]["claims"] += [
        dict(
            doc["blocks"][0]["claims"][0], judgment_uses=[dict(record_id=a.old, question_id=right)]
        )
    ]
    rid = a.write(report=doc)
    a.check(rid)
    frozen = a.release(rid)
    assert frozen.html.count("Astra 提出的解释") == 2
    assert "用于「总体差异如何？」" in frozen.html
    assert "用于「组内差异如何？」　研究者在本题采纳" in frozen.html
    assert frozen.html.count("研究者在本题采纳") == 1
    decide(a.client, a.root, "narrow", question_id=left, record_id=a.old, previous_id=linked["id"])
    updated = a.preview(rid)
    assert list(updated.affected_passages) == [a.claim_ids(rid)[0]]
    assert updated.html == frozen.html
    assert reports.read_report(*a.args, rid).materials == frozen.materials


@pytest.mark.parametrize("resumed", [False, True])
def test_checked_draft_accepts_the_same_turns_unique_application(author, resumed):
    a = author
    if resumed:
        a.resume()
    question = save(a.client, a.root, dict(kind="question", text="Overall difference?"))["id"]
    rid = a.write(report=draft(reference(a, "save")))
    checked = a.check(rid)
    assert checked["judgment_citations"][0]["question_id"] is None
    linked = a.apply(question)
    preview = reports.read_report_preview(*a.args, rid, discussion=True, include_drafts=True)
    citation, = preview.judgment_citations
    assert (citation.question_id, citation.decision_id) == (question, linked["id"])
    assert not preview.judgment_updates
    published = a.release(rid)
    assert published.html == preview.html
    assert published.materials.judgment_citations[0].question_id is None
    assert not a.preview(rid).affected_passages
    amended = a.write(report_id=rid, text_edits=[dict(
        claim_path="title", before="Evidence brief", after="The observed contrast",
    )])
    # A later turn must not have to infer the scope again from its new source task.
    copied, = reports.read_report(*a.args, amended).materials.judgment_citations
    assert (copied.question_id, copied.decision_id) == (question, linked["id"])
    assert reports.read_report(*a.args, rid).materials.judgment_citations[0].question_id is None


@pytest.mark.parametrize("case", [
    "manual", "other_task", "resumed", "ambiguous", "withdraw", "narrow",
])
def test_checked_draft_rejects_unrelated_or_changed_applications(author, case):
    a = author
    left, right = [
        save(a.client, a.root, dict(kind="question", text=q))["id"] for q in ("总体", "组内")
    ]
    rid = a.write(report=draft(reference(a, "save")))
    a.check(rid)
    if case == "manual":
        decide(a.client, a.root, "apply", record_id=a.old, question_id=left)
    else:
        if case == "resumed":
            a.resume()
        linked = a.apply(left, another_task=case == "other_task")
        if case == "ambiguous":
            a.apply(right)
        if case in {"withdraw", "narrow"}:
            decide(a.client, a.root, case, record_id=a.old, question_id=left,
                   previous_id=linked["id"])
    result = a.call(GENERATE, report_id=rid, complete=True)
    assert result.status != "ok" and a.old in str(result.error)
    assert a.client.get(a.root + f"/reports/{rid}").status_code == 404


def test_resumed_task_cannot_supply_a_previous_attempts_application(author):
    from grammosaic.research.report_judgments import DeliveredCitations

    a = author
    questions = [
        save(a.client, a.root, dict(kind="question", text=q))["id"] for q in ("总体", "组内")
    ]
    raw = [{"claim_path": "p_0000000000000001", "record_id": a.old}]
    service, _, study = a.args
    first = a.apply(questions[0])
    a.resume()
    task = first["origin"]["task_id"]
    with service.database.session() as session:
        citation, = DeliveredCitations(session, study).read(raw, task)
        assert citation.question_id is None
    second = a.apply(questions[1])
    assert second["origin"] == first["origin"]
    with service.database.session() as session:
        citation, = DeliveredCitations(session, study).read(raw, task)
        assert (citation.question_id, citation.decision_id) == (questions[1], second["id"])


def test_same_reply_application_completes_the_report_scope_before_later_changes(author):
    from grammosaic.research.discussion import DiscussionUpdate
    from grammosaic.research.inquiry import published_reports
    from grammosaic.research.records import read_records
    from grammosaic.storage.workspace import ResearchRecord

    a = author
    rid = a.write(report=draft(reference(a, "save")))
    a.check(rid)
    original = a.release(rid)
    assert original.materials.judgment_citations[0].question_id is None
    assert a.finish(DiscussionUpdate(
        action="open", text="Is there a group difference?",
        judgments=[{"action": "apply", "finding": a.old, "reason": "Pooled comparison."}],
    ))

    def edition():
        with a.args[0].database.session() as session:
            records = read_records(session, session.get(ResearchRecord, a.args[2]))
            item, = published_reports(session, a.args[2], records)
            return item

    def updates():
        actual = reports.read_report_updates(*a.args, rid)
        assert actual == a.preview(rid).affected_passages
        return actual

    current = reports.read_report_preview(*a.args, rid, discussion=True, include_html=False)
    citation, = current.judgment_citations
    assert citation.question_id and citation.decision_id
    assert not updates() and edition().passages_to_review == 0
    assert edition().judgments[0].question_id == citation.question_id
    other = save(a.client, a.root, dict(kind="question", text="Within each group?"))["id"]
    later = decide(a.client, a.root, "apply", record_id=a.old, question_id=other)
    decide(a.client, a.root, "narrow", record_id=a.old, question_id=other, previous_id=later["id"])
    assert not updates() and edition().passages_to_review == 0
    decide(a.client, a.root, "narrow", record_id=a.old, question_id=citation.question_id,
           previous_id=citation.decision_id)
    (note,) = updates()[
        original.materials.narrative["blocks"][0]["claims"][0]["id"]
    ].citations.values()
    assert note.needs_review and note.question_id == citation.question_id
    assert edition().passages_to_review == 1
    archived = reports.read_report(*a.args, rid)
    assert archived.materials.judgment_citations == original.materials.judgment_citations
    assert a.preview(rid).html == original.html


def test_later_application_is_not_inferred_as_the_reports_own_scope(author):
    a = author
    rid = a.write(report=draft(reference(a, "save")))
    a.check(rid)
    a.release(rid)
    other = save(a.client, a.root, dict(kind="question", text="A new question"))["id"]
    decide(a.client, a.root, "apply", record_id=a.old, question_id=other)
    part, = a.preview(rid).affected_passages.values()
    change, = part.citations.values()
    assert part.status == "unresolved" and change.unresolved
    assert not change.needs_review and change.question_id is None
    assert "暂时无法确定" in change.reason


def test_two_causes_on_one_paragraph_are_individually_addressable(author):
    from grammosaic.research.inquiry import published_reports
    from grammosaic.research.records import read_records
    from grammosaic.storage.workspace import ResearchRecord

    a = author
    q = save(a.client, a.root, {"kind": "question", "text": "Does the direction hold?"})["id"]
    second = a.finding("A second comparison.").data["value"]["id"]
    uses = {i: decide(a.client, a.root, "apply", record_id=i, question_id=q)
            for i in (a.old, second)}
    doc = draft(a.source)
    doc["blocks"][0]["claims"][0]["judgment_uses"] = [
        dict(record_id=i, question_id=q) for i in uses
    ]
    rid = a.write(report=doc)
    a.check(rid)
    archived = a.release(rid)

    def check(ids):
        preview = a.preview(rid)
        assert preview.html == archived.html
        assert reports.read_report_updates(*a.args, rid) == preview.affected_passages
        with a.args[0].database.session() as session:
            records = read_records(session, session.get(ResearchRecord, a.args[2]))
            edition, = published_reports(session, a.args[2], records)
        assert edition.passages_to_review == len(preview.affected_passages) == int(bool(ids))
        if ids:
            passage = preview.affected_passages[
                archived.materials.narrative["blocks"][0]["claims"][0]["id"]
            ]
            assert passage.status == "review"
            assert {n.record_id for n in passage.citations.values()} == ids
            assert {c.id for n in passage.citations.values() for c in n.causes} == {
                objections[i]["id"] for i in ids
            }

    check(set())
    objections = {
        i: decide(a.client, a.root, "challenge", question_id=q, record_id=i, previous_id=use["id"])
        for i, use in uses.items()
    }
    check(set(uses))
    for i, pending in ((a.old, {second}), (second, set())):
        decision = objections[i]["id"]
        decide(a.client, a.root, "retain", question_id=q, record_id=i, previous_id=decision,
               addressed=[decision])
        check(pending)


def test_report_origin_cannot_cross_task_generations(author):
    from grammosaic.research.discussion import DiscussionUpdate
    from grammosaic.research.inquiry import published_reports
    from grammosaic.research.records import read_records
    from grammosaic.storage.workspace import ReportRow, ResearchRecord

    a = author
    rid = a.write(report=draft(reference(a, "save")))
    a.check(rid)
    delivered = a.release(rid)
    assert a.finish(DiscussionUpdate(
        action="open", text="What does the overlap tell us?",
        judgments=[{"action":"apply", "finding":a.old, "reason":"Pooled sample."}],
    ))
    assert not a.preview(rid).affected_passages
    with a.args[0].database.session() as session:
        row = session.get(ReportRow, rid)
        row.payload = {
            **row.payload,
            "source_task_generation": row.payload["source_task_generation"] + 1,
        }
        session.commit()
        records = read_records(session, session.get(ResearchRecord, a.args[2]))
        edition, = published_reports(session, a.args[2], records)
        assert edition.task_id is None and not edition.passages_to_review
        assert edition.unresolved_passages == 1
    opened = a.preview(rid)
    assert opened.html == delivered.html
    assert opened.affected_passages == reports.read_report_updates(*a.args, rid)
    assert (
        opened.affected_passages[
            delivered.materials.narrative["blocks"][0]["claims"][0]["id"]
        ].status
        == "unresolved"
    )


def test_same_finding_used_for_another_question_is_visible_in_a_proposal(author):
    a = author
    questions = ("什么语言有这种形式？", "分布是否稳定？")
    left, right = [
        save(a.client, a.root, dict(kind="question", text=q))["id"] for q in questions
    ]
    for q in (left, right):
        decide(a.client, a.root, "apply", record_id=a.old, question_id=q)
    doc = draft(a.source)
    doc["blocks"][0]["claims"][0]["judgment_uses"] = [dict(record_id=a.old, question_id=right)]
    paper = a.write(report=doc)
    a.check(paper)
    a.release(paper)
    root = a.root + "/reports"
    assert a.client.put(
        root + "/primary", json=dict(report_id=paper, expected=None, maintain=True)
    ).status_code == 200
    proposed = a.write(
        report_id=paper,
        suggestion="This is a past position on a different question.",
        citation_edits=[
            dict(
                claim_path=a.claim_ids(paper)[0],
                judgment_uses=[dict(record_id=a.old, question_id=left, use="historical")],
            )
        ],
    )
    change, = a.client.get(f"{root}/{paper}/changes/{proposed}").json()["changes"]
    changed = [r for r in change["links"] if r["change"] != "retained"]
    old, new = changed
    assert old["target"] == new["target"] and old["target"]["id"] == a.old
    assert old["change"] == "removed" and questions[1] in old["label"]
    assert new["change"] == "added" and questions[0] in new["label"]
    assert "用作本段依据" in old["label"] and "回顾先前判断" in new["label"]
    assert all(not any(q in r["label"] for q in (left, right)) for r in changed)


def test_direct_citation_tracks_only_the_named_use_and_edition(author):
    from grammosaic.research.inquiry import published_reports

    a = author
    left, right = [
        save(a.client, a.root, dict(kind="question", text=q))["id"]
        for q in ("哪些语言中有这种形式？", "该形式的分布是否稳定？")
    ]
    for q in (left, right):
        applied = decide(a.client, a.root, "apply", record_id=a.old, question_id=q)
    doc = draft(a.source)
    independent = dict(doc["blocks"][0]["claims"][0])
    doc["blocks"][0]["claims"][0]["judgment_uses"] = [dict(record_id=a.old, question_id=right)]
    doc["blocks"][0]["claims"] += [
        independent,
        dict(independent, judgment_uses=[dict(record_id=a.old, question_id=left)]),
        dict(
            independent, judgment_uses=[dict(record_id=a.old, question_id=right, use="historical")]
        ),
    ]

    def editions():
        from grammosaic.research.records import read_records
        from grammosaic.storage.workspace import ResearchRecord

        with a.args[0].database.session() as session:
            records = read_records(session, session.get(ResearchRecord, a.args[2]))
            return list(published_reports(session, a.args[2], records))

    rid = a.write(report=doc)
    assert not editions()
    a.check(rid)
    original = a.release(rid)
    (edition,) = editions()
    assert edition.id == rid
    assert len(edition.judgments) == 3
    paths = a.claim_ids(rid)
    assert {c.claim_path for c in original.materials.judgment_citations} == {
        paths[0],
        paths[2],
        paths[3],
    }
    assert "查看原判断《Reported contrast》" in original.html
    decide(
        a.client, a.root, "narrow", question_id=right, record_id=a.old, previous_id=applied["id"]
    )
    changed = a.preview(rid)
    assert changed.html == original.html
    links = [u for p in changed.affected_passages.values() for u in p.citations.values()]
    alerts = [u for u in links if u.needs_review]
    assert [(u.claim_path, u.question_id) for u in alerts] == [(paths[0], right)]
    assert "narrow理由" in alerts[0].reason
    assert editions()[0].passages_to_review == 1
    assert all(u.question_id == right for u in links)
    new_id = a.write(report=doc)
    a.check(new_id)
    new = a.release(new_id)
    assert not a.preview(new_id).affected_passages
    assert {r.id: r.passages_to_review for r in editions()} == {rid: 1, new_id: 0}
    assert new.materials.judgment_citations[0].scope_limit == "narrow理由"
    assert new.html.count("适用范围　narrow理由") == 1
    assert "narrow理由" not in original.html


def test_direct_citation_requires_an_available_finding(author):
    doc = draft(author.source)
    doc["blocks"][0]["claims"][0]["judgment_uses"] = [dict(record_id="absent")]
    rejected = author.call(GENERATE, report=doc)
    assert rejected.status != "ok" and "absent" in str(rejected.error)


def test_correction_between_collection_and_draft_commit(author, monkeypatch):
    render = reports.render_report

    def correct(*args, **kwargs):
        body = render(*args, **kwargs)
        author.amend()
        return body

    monkeypatch.setattr(reports, "render_report", correct)
    result = author.call(GENERATE, report=draft(author.saved.result_ref))
    assert (
        result.status != "ok"
        and re.search(r"p_[0-9a-f]{16}:", str(result.error))
        and "revised" in str(result.error)
    )


@pytest.mark.parametrize("via", ["answers", "trace", "record"])
def test_selected_application_is_not_interchangeable_with_another_question(author, via):
    a = author
    left, right = [
        save(a.client, a.root, dict(kind="question", text=q))["id"] for q in ("总体", "组内")
    ]
    d, _ = [
        decide(a.client, a.root, "apply", record_id=a.old, question_id=q) for q in (left, right)
    ]
    if via == "answers":
        view = a.run("workspace.read", part="judgments", question_id=left)
        ref = view.result_ref + "#/data/judgments/answers/0/statement"
    elif via == "record":
        view = a.run("research.record.read", record_id=a.old)
        index = next(
            i
            for i, item in enumerate(view.data["value"]["question_uses"])
            if item["question_id"] == left
        )
        ref = view.result_ref + f"#/data/value/question_uses/{index}"
    else:
        view = a.run("workspace.read", part="evidence", target=dict(kind="record", id=a.old))
        ref = view.result_ref + "#/data/evidence/original/text"
    doc = draft(ref)
    if via == "trace":
        doc["blocks"][0]["claims"][0]["judgment_uses"] = [dict(record_id=a.old, question_id=left)]
    else:
        doc["blocks"][0]["claims"][0]["judgment_uses"] = [dict(record_id=a.old, question_id=right)]
        invalid = a.call(GENERATE, report=doc)
        assert invalid.status != "ok" and left in str(invalid.error)
        del doc["blocks"][0]["claims"][0]["judgment_uses"]
    edition = a.write(report=doc)
    (citation,) = a.check(edition)["judgment_citations"]
    assert citation["question_id"] == left and citation["decision_id"] == d["id"]
    decide(a.client, a.root, "withdraw", question_id=left, record_id=a.old, previous_id=d["id"])
    failed = a.call(GENERATE, report_id=edition, complete=True)
    assert failed.status != "ok" and "withdrawn" in str(failed.error)
    assert a.client.get(a.root + f"/reports/{edition}").status_code == 404
    assert a.client.get(a.root + f"/reports/{edition}/judgments").status_code == 404


def test_repeated_excerpt_and_only_its_changed_evidence_are_replaced(author):
    before = reference(author, "read")
    other = author.finding("Different grounds for the same observation.")
    doc = draft(before)
    doc["blocks"][0]["claims"][0]["text"] = ORIGINAL
    doc["blocks"][0]["claims"] += [
        {**doc["blocks"][0]["claims"][0], "evidence_refs": [other.result_ref]}
    ]
    first = author.write(report=doc)
    paths = author.claim_ids(first)
    author.check(first)
    new = author.amend()
    edit = dict(before=ORIGINAL, after=REVISED)
    ambiguous = author.call(GENERATE, report_id=first, text_edits=[edit])
    assert ambiguous.status != "ok" and "exactly once" in str(ambiguous.error)
    next_id = author.write(
        report_id=first,
        text_edits=[dict(claim_path=paths[0], **edit)],
        citation_edits=[dict(claim_path=paths[0], evidence_refs=[new.result_ref])],
    )
    author.check(next_id)
    delivered = author.release(next_id)
    prior = reports.read_report(*author.args, first)
    assert prior.publication == "draft"
    assert (
        prior.materials.narrative["blocks"][0]["claims"][1:]
        == delivered.materials.narrative["blocks"][0]["claims"][1:]
    )
    assert delivered.materials.narrative["blocks"][0]["claims"][0]["text"] == REVISED
    assert prior.materials.narrative["blocks"][0]["claims"][0]["text"] == ORIGINAL
    assert prior.materials.judgment_citations[1] == delivered.materials.judgment_citations[1]


def test_original_identity_ignores_only_live_review_state(author):
    from grammosaic.research.records import read
    from grammosaic.research.report_judgments import same_original

    snapshot = author.saved.data["value"]
    author.amend()
    old = read(*author.args, author.old)
    assert same_original(old, snapshot)
    assert not same_original(old, {**snapshot, "content": REVISED})
    assert not same_original(old, {**snapshot, "research_question": "A different question"})
    assert not same_original(old, {**snapshot, "evidence_refs": []})


def test_direct_upload_citation_changes_only_the_cited_passage_without_a_judgment(author):
    from uuid import uuid4

    from tests.fixtures.inquiry import ok

    source = ok(
        author.client.post(
            author.root + "/files",
            params={"filename": "rows.csv", "purpose": "data", "operation_id": uuid4().hex},
            content=b"language,form\na,affix\nb,affix\n",
            headers={"Content-Type": "application/octet-stream"},
        )
    )
    ref = author.run("research.files", file_id=source["id"]).result_ref
    rows = ref + "#/data/value/rows/"
    doc = draft(rows + "0/1")
    doc["blocks"][0]["claims"][0]["text"] = "The first language has an affix."
    doc["blocks"][0]["claims"] += [
        {
            **doc["blocks"][0]["claims"][0],
            "text": "The second language has an affix.",
            "evidence_refs": [rows + "1/1"],
        },
        {
            **doc["blocks"][0]["claims"][0],
            "text": "The same source supplies the inventory.",
            "evidence_refs": [ref],
        },
    ]
    rid = author.write(report=doc)
    author.check(rid)
    edition = author.release(rid)
    assert "查看上传原表第 2 行" in edition.html
    paths = author.claim_ids(rid)
    assert f'data-evidence-passage="{paths[1]}"' in edition.html
    assert not author.preview(rid).affected_passages
    assert not edition.materials.judgment_citations
    original = dict(kind="upload", id=source["id"], version=source["sha256"])
    cell = dict(original, row_indices=[0], column="form")
    event = decide(author.client, author.root, "correct_fact", source=cell)
    preview = author.preview(rid)
    assert preview.html == edition.html
    passages = preview.affected_passages
    assert {path: p.status for path, p in passages.items()} == {
        paths[0]: "review",
        paths[2]: "unresolved",
    }
    assert passages[paths[0]].evidence_changes[0].id == event["id"]
    assert reports.read_report_updates(*author.args, rid) == passages
    for mode in ("body", "figures", "draft", "html"):
        review = author.run("workspace.report.read", report_id=rid, reading=mode)
        updates = review.data["value"]["evidence_updates"]
        assert set(updates) == set(passages)
        assert updates[paths[0]][0]["source"] == event["decision"]["source"]
    from grammosaic.research.inquiry import published_reports

    service, _, study = author.args
    with service.database.session() as session:
        (report,) = published_reports(session, study, [])
        assert report.passages_to_review == report.unresolved_passages == 1
    assert author.preview(rid).html == edition.html
