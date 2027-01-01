"""Question applications belong to the passage and task that supplied them."""

import pytest

from grammosaic.app.reports import read_report, read_report_preview
from tests.fixtures.assistant.report_author import draft, publish_report, writing_task
from tests.fixtures.assistant.source_receipts import keep
from tests.fixtures.assistant.tools import call
from tests.fixtures.inquiry import decide, ok, save
from tests.fixtures.knowledge import baseline, command
from tests.fixtures.knowledge import question as add_question
from tests.fixtures.knowledge import study as study
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op

WRITE = "workspace.report.generate"


def _finding(tools, ctx, source, text):
    return call(
        tools, ctx, "research.record.save",
        **op(
            title=text, basis="inference", record_type="finding",
            judgment_kind="interpretation", summary=text, content=text,
            evidence_refs=[source],
        ),
    ).data["value"]["id"]


def _publish(client, tools, ctx, store, doc):
    paper = call(tools, ctx, WRITE, report=doc).data["value"]["report_id"]
    publish_report(client, tools, ctx, store, paper)
    root = f"/api/researches/{ctx.research_id}/reports"
    ok(client.put(root + "/primary", json=dict(report_id=paper, expected=None, maintain=True)))
    saved = read_report(tools.service, ctx.owner, ctx.research_id, paper)
    paths = [block["claims"][0]["id"] for block in saved.materials.narrative["blocks"]]
    return paper, paths


def _paper(clients, *, shared):
    client, _, config = clients
    tools, ctx, store = writing_task(client, config, create(client))
    root = f"/api/researches/{ctx.research_id}"
    source = keep(ctx, store, call(tools, ctx, "research.context").model_dump(mode="json"))
    finding = _finding(tools, ctx, source, "A contrast.")
    doc = draft(source)
    first = doc["blocks"][0]["claims"][0]
    use = dict(record_id=finding)
    if shared:
        question = save(client, root, dict(kind="question", text="总体差异如何？"))["id"]
        decide(client, root, "apply", record_id=finding, question_id=question)
        use["question_id"] = question
    first["judgment_uses"] = [use]
    second = dict(first, text="A second comparison.", judgment_uses=[use] if shared else [])
    doc["blocks"].append(dict(kind="paragraph", claims=[second]))
    paper, paths = _publish(client, tools, ctx, store, doc)
    assert store.write(ctx.task_id, ctx.task_generation, "result", {}, status="succeeded")
    question = save(client, root, dict(kind="question", text="组内差异如何？"))["id"]
    study = tools.service.get(ctx.owner, ctx.research_id)
    tools, ctx, _ = writing_task(client, config, study, question="核对两处表述。")
    return tools, ctx, root, paper, paths, finding, question


def test_applied_to_another_question_after_first_delivery(clients):
    client, _, _ = clients
    tools, ctx, root, paper, (first, second), finding, question = _paper(clients, shared=True)
    decision = decide(client, root, "apply", record_id=finding, question_id=question)
    proposal = call(
        tools, ctx, WRITE, report_id=paper, suggestion="Use the within-group comparison here.",
        text_edits=[dict(claim_path=first, before="saved", after="retrieved")],
        citation_edits=[dict(
            claim_path=second, judgment_uses=[dict(record_id=finding, question_id=question)],
        )],
    ).data["value"]["report_id"]
    url = f"{root}/reports/{paper}"
    comparison = ok(client.get(f"{url}/changes/{proposal}"))
    assert comparison["partial"]
    revised = ok(client.post(
        url + "/decision", json=dict(report_id=proposal, decision="accept", paths=[second]),
    ))
    result = read_report(tools.service, ctx.owner, ctx.research_id, revised)
    assert "用于「总体差异如何？」" in result.html
    assert "用于「组内差异如何？」" in result.html
    for path, label in ((first, "总体差异如何？"), (second, "组内差异如何？")):
        trace = call(
            tools, ctx, "workspace.report.read", report_id=revised,
            reading="trace", claim_path=path,
        ).data["value"]
        (citation,) = trace["judgments"]
        application = citation["application"]
        assert application["question"] == label
        assert application["decision_id"] == citation["decision_id"]
        assert (application["decision_id"] == decision["id"]) == (path == second)


@pytest.mark.parametrize("when", ["before_acceptance", "after_acceptance"])
def test_maintenance_task_cannot_bind_a_retained_passage(clients, when):
    client, _, _ = clients
    tools, ctx, root, paper, (first, second), finding, question = _paper(clients, shared=False)
    proposal = call(
        tools, ctx, WRITE, report_id=paper, suggestion="Edit the title and second paragraph.",
        text_edits=[
            dict(claim_path="title", before="Evidence brief", after="Comparisons"),
            dict(claim_path=second, before="second", after="further"),
        ],
    ).data["value"]["report_id"]

    def apply():
        call(tools, ctx, "workspace.judgment.save", **op(
            decision=dict(kind="apply", record_id=finding, question_id=question),
            reason="Separate question.",
        ))

    def read(identity):
        return read_report_preview(
            tools.service, ctx.owner, ctx.research_id, identity,
            discussion=True, include_html=False,
        )

    if when == "before_acceptance":
        apply()
    response = client.post(
        f"{root}/reports/{paper}/decision",
        json=dict(report_id=proposal, decision="accept", paths=[second]),
    )
    if when == "before_acceptance":
        assert response.status_code == 409
        assert read(paper).suggestion.report_id == proposal
        return
    revised = ok(response)
    apply()
    original = read(paper)
    delivered = read(revised)
    (citation,) = delivered.judgment_citations
    assert citation.claim_path == first
    assert citation.question_id is None and citation.decision_id is None
    assert delivered.judgment_updates == original.judgment_updates
    assert delivered.judgment_updates[citation.key].unresolved


def test_confirmation_of_an_existing_alternative_belongs_to_the_new_passage(clients):
    client, _, config = clients
    tools, ctx, store = writing_task(client, config, create(client))
    root = f"/api/researches/{ctx.research_id}"
    question = save(client, root, dict(kind="question", text="总体差异如何？"))["id"]
    source = keep(ctx, store, call(tools, ctx, "research.context").model_dump(mode="json"))
    original = _finding(tools, ctx, source, "Original view.")
    alternative = _finding(tools, ctx, source, "Another view.")
    use = dict(record_id=original, question_id=question)
    other = dict(record_id=alternative, question_id=question)
    applied = call(tools, ctx, "workspace.judgment.save", **op(
        decision=dict(kind="apply", **use), reason="Descriptive comparison.",
    )).data["value"]
    prior = decide(client, root, "apply", **other)
    doc = draft(source)
    first = doc["blocks"][0]["claims"][0]
    first["judgment_uses"] = [use]
    second = dict(first, text="Another view.", judgment_uses=[other])
    doc["blocks"].append(dict(kind="paragraph", claims=[second]))
    paper, (left, right) = _publish(client, tools, ctx, store, doc)

    # Selecting an already applied alternative changes confirmation but keeps its decision ID.
    decide(client, root, "revise", **other, previous_id=prior["id"], resulting_record_id=original)
    proposal = call(
        tools, ctx, WRITE, report_id=paper, suggestion="Adopt the original view.",
        text_edits=[
            dict(claim_path=left, before="saved", after="retrieved"),
            dict(claim_path=right, before="Another view.", after="Original view."),
        ],
        citation_edits=[dict(claim_path=right, judgment_uses=[use])],
    ).data["value"]["report_id"]
    accepted = ok(client.post(
        f"{root}/reports/{paper}/decision",
        json=dict(report_id=proposal, decision="accept", paths=[right]),
    ))
    revised = read_report(tools.service, ctx.owner, ctx.research_id, accepted)
    assert revised.html.count("研究者在本题采纳") == 1
    for path in (left, right):
        trace = call(
            tools, ctx, "workspace.report.read", report_id=accepted,
            reading="trace", claim_path=path,
        ).data["value"]
        (citation,) = trace["judgments"]
        assert citation["decision_id"] == applied["id"]
        assert citation["application"]["researcher_confirmed"] == (path == right)


def test_one_coding_edition_can_have_different_review_snapshots(study):
    f = study
    item = baseline(f)
    topic = add_question(f, "亲属词分类与婚配偏好")
    tools, ctx, store = writing_task(f.a, f.config, ok(f.a.get(f.root)))

    def cite():
        return call(tools, ctx, "knowledge.read", id=item["id"]).result_ref

    doc = draft(cite())
    doc["blocks"].extend(draft(cite())["blocks"])
    paper, (left, right) = _publish(f.a, tools, ctx, store, doc)
    applied = ok(f.a.post(f.base + "/adopt", json=command(topic, item)))
    ok(f.a.post(f.base + "/review", json=op(
        entries=[dict(id=item["id"], row_indices=[1, 2], accept_rule=True)],
    )))
    proposal = call(
        tools, ctx, WRITE, report_id=paper, suggestion="Include the checked coding.",
        text_edits=[
            dict(claim_path=left, before="saved", after="retrieved"),
            dict(claim_path=right, before="saved", after="checked"),
        ],
        citation_edits=[dict(claim_path=right, evidence_refs=[cite()])],
    ).data["value"]["report_id"]
    accepted = ok(f.a.post(
        f"{f.root}/reports/{paper}/decision",
        json=dict(report_id=proposal, decision="accept", paths=[right]),
    ))
    for path in (left, right):
        trace = call(
            tools, ctx, "workspace.report.read", report_id=accepted,
            reading="trace", claim_path=path,
        ).data["value"]
        (edition,) = trace["editions"]
        assert edition["id"] == item["id"] and edition["passages"] == [path]
        assert edition["review"]["rule_accepted"] == (path == right)
        assert edition["review"]["checked_rows"] == ([1, 2] if path == right else [])
        decisions = [choice["decision_id"] for choice in edition["choices"]]
        assert decisions == ([applied["id"]] if path == right else [])
