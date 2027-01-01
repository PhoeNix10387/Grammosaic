"""One study, independent works, addressed revisions and reader choice."""

import pytest
from sqlalchemy import func, select

from grammosaic.storage.workspace import ModelRequestRow, ReportRow
from tests.fixtures.assistant.report_author import (
    draft,
    publish_report,
    resume_writing,
    writing_task,
)
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op

WRITE = "workspace.report.generate"


@pytest.fixture
def author(clients):
    a, b, config = clients
    study = create(a)
    tools, ctx, store = writing_task(a, config, study, question="请把论文和讲义分别写好交给我。")
    ref = tools.call(ctx, "workspace.read", {}).result_ref
    doc = draft(ref)
    doc["title"] = "领属关系"
    doc["blocks"].extend([{"kind": "heading", "title": "领属关系"}, draft(ref)["blocks"][0]])

    class Author:
        root = f"/api/researches/{study['id']}/reports"
        first = doc

        def call(self, **args):
            return tools.call(ctx, WRITE, args)

        def save(self, **args):
            result = self.call(**args)
            assert result.status == "ok", result.error
            return result.data["value"]["report_id"]

        def publish(self, rid):
            publish_report(a, tools, ctx, store, rid)
            return self.read(rid)

        def read(self, rid):
            result = a.get(f"{self.root}/{rid}")
            assert result.status_code == 200, result.text[:300]
            return result.json()

        def review(self, rid):
            return tools.call(
                ctx, "workspace.report.read", {"report_id": rid, "reading": "revision"}
            )

        def compare(self, rid, proposed):
            return a.get(f"{self.root}/{rid}/changes/{proposed}")

        def decide(self, rid, proposed, decision, **selection):
            return a.post(
                f"{self.root}/{rid}/decision",
                json={
                    "report_id": proposed,
                    "decision": decision,
                    **selection,
                },
            )

        def disconnect(self, action):
            from grammosaic.assistant.tasks.store import TaskCommand

            task = store.get(ctx.owner, ctx.research_id, ctx.task_id)
            if action == "stop":
                store.command(
                    ctx.owner,
                    ctx.research_id,
                    action,
                    TaskCommand(**op(expected_version=task["version"])),
                    ctx.task_id,
                )
                return
            assert store.write(
                ctx.task_id, ctx.task_generation, "model_started", {"call_id": "one"}
            )
            store.recover()
            resume_writing(ctx, store)

        def replace_turn(self):
            from grammosaic.assistant.tasks.replacement import replace_message
            from grammosaic.assistant.tasks.store import ReplaceUserMessage

            turn = next(
                item
                for item in store.summaries(ctx.owner, ctx.research_id)
                if item.id == ctx.task_id
            )
            replace_message(
                store,
                ctx.owner,
                ctx.research_id,
                ReplaceUserMessage(
                    **op(
                        event_id=turn.editable_message.event_id,
                        text="重新核对原始资料，不要沿用之前的分析。",
                    ),
                ),
            )

        def read_as(self, rid, mode):
            return tools.call(ctx, "workspace.report.read", {"report_id": rid, "reading": mode})

        def fresh_context(self):
            ctx.results.clear()

        def state(self):
            from grammosaic.assistant.tasks.memory import current_memory
            from grammosaic.research.report_editions import selected_reading

            reading = selected_reading(tools.service, ctx.owner, ctx.research_id)
            memory = current_memory(tools.service, ctx.owner, ctx.research_id, ctx.task_id, [])
            assert memory.get("primary_report") == reading
            assert "html" not in (reading or {}) and "materials" not in (reading or {})
            return reading

        def all(self):
            return a.get(self.root).json()

        def choose(self, rid, expected=None, maintain=False):
            return a.put(
                self.root + "/primary",
                json=dict(
                    report_id=rid,
                    expected=expected,
                    maintain=maintain,
                ),
            )

        def text(self, rid):
            return a.get(f"{self.root}/{rid}/text")

        def edit(self, rid, command):
            return a.post(f"{self.root}/{rid}/text", json=command)

        def stored(self, rid):
            with tools.service.database.session() as s:
                return s.get(ReportRow, rid).payload

        def narrative(self, rid):
            return self.stored(rid)["materials"]["narrative"]

        def restore_body(self, rid, body):
            with tools.service.database.session() as s:
                row = s.get(ReportRow, rid)
                materials = {**row.payload["materials"], "narrative": body}
                row.payload = {**row.payload, "materials": materials}
                s.commit()

        def calls(self):
            with tools.service.database.session() as s:
                return s.scalar(select(func.count()).select_from(ModelRequestRow))

    return Author()


@pytest.mark.parametrize("damage", ["claim_id", "missing_claims", "empty", "missing", "array"])
def test_incomplete_edition_still_opens_but_cannot_be_edited(author, damage):
    a = author
    paper = a.save(report=a.first)
    published = a.publish(paper)
    body = a.narrative(paper)
    if damage == "claim_id":
        del body["blocks"][-1]["claims"][0]["id"]
    elif damage == "missing_claims":
        del body["blocks"][-1]["claims"]
    else:
        body = {"empty": {}, "missing": None, "array": []}[damage]
    a.restore_body(paper, body)
    original = a.stored(paper)
    assert a.read(paper)["html"] == published["html"]
    for reading in ("html", "body", "details", "figures"):
        assert a.read_as(paper, reading).status == "ok"
    edit = dict(path="title", field="title", before="领属关系", after="改稿")
    for response in (a.text(paper), a.edit(paper, op(**edit))):
        assert response.status_code == 409, response.text
        assert "原版 HTML" in response.json()["detail"]
    for receipt in (
        a.review(paper), a.read_as(paper, "draft"),
        a.call(report_id=paper, text_edits=[dict(before="关系", after="范围")]),
        a.call(report=a.first, revision_of=paper),
    ):
        assert receipt.status == "error", receipt
        assert "原版 HTML" in receipt.error.message
    assert a.stored(paper) == original and len(a.all()) == 1


@pytest.mark.parametrize("damage", ["heading", "array"])
def test_damaged_remainder_cannot_replace_manual_text(author, damage):
    a = author
    paper = a.save(report=a.first)
    a.publish(paper)
    a.choose(paper, maintain=True).raise_for_status()
    heading = a.narrative(paper)["blocks"][1]["id"]
    field = next(x for x in a.text(paper).json() if x["path"] == heading)
    manual = a.edit(paper, op(**field, after="我的标题")).json()
    edits = _proposal(a, manual)
    edits["text_edits"][1]["before"] = "我的标题"
    proposal = a.save(**edits)
    claim = edits["text_edits"][0]["claim_path"]
    current = a.decide(manual, proposal, "accept", paths=[claim]).json()
    delivered = a.read(current)
    remaining = delivered["suggestion"]["report_id"]
    assert delivered["edition"]["manual_fields"] == {heading: ["title"]}
    body = a.narrative(remaining)
    if damage == "heading":
        del body["blocks"][1]["id"]
    else:
        body = []
    a.restore_body(remaining, body)
    assert a.compare(current, remaining).status_code == 409
    assert a.decide(current, remaining, "accept").status_code == 409
    assert a.read(current) == delivered
    assert a.narrative(remaining) == body
    assert a.decide(current, remaining, "decline").json() == current


def test_two_drafts_from_one_request_have_separate_editions_and_one_explicit_choice(author):
    a = author
    paper = a.save(report=a.first)
    handout = a.save(report=a.first)
    assert not a.all() and a.choose(paper).status_code == 404
    one = a.publish(paper)
    other = a.publish(handout)
    assert one["edition"]["number"] == other["edition"]["number"] == 1
    assert one["edition"]["work_id"] != other["edition"]["work_id"]
    chosen = a.choose(paper, maintain=True).json()
    assert chosen == {"work_id": one["edition"]["work_id"], "maintain": True}
    assert a.choose(handout).status_code == 409
    revision = a.save(
        report_id=paper,
        text_edits=[
            dict(
                claim_path=a.narrative(paper)["blocks"][1]["id"],
                before="领属关系",
                after="两端的标记",
            )
        ],
    )
    new = a.publish(revision)
    assert new["edition"]["previous_id"] == paper
    assert new["edition"]["number"] == 2 and new["primary"] == chosen
    assert a.state()["read"]["arguments"]["report_id"] == revision
    assert a.read(paper)["html"] == one["html"]
    assert a.read(handout) == other
    assert [item["id"] for item in a.all()] == [revision, handout, paper]
    assert a.choose(None, expected=chosen).status_code == 200
    assert all("primary" not in item for item in a.all())
    assert a.state() is None
    replacement = a.publish(
        a.save(report={**a.narrative(handout), "title": "独立讲义的新版"}, revision_of=handout)
    )
    assert replacement["edition"]["previous_id"] == handout
    assert replacement["edition"]["number"] == 2


def test_exact_researcher_text_edit_is_scoped_frozen_idempotent_and_independent_of_cli(
    author, clients
):
    a = author
    _, b, _ = clients
    rid = a.save(report=a.first)
    assert a.text(rid).status_code == 404
    original = a.publish(rid)
    old = a.stored(rid)
    url = f"{a.root}/{rid}/text"
    before = a.calls()
    fields = a.text(rid).json()
    assert "evidence_refs" not in str(fields)
    heading = a.narrative(rid)["blocks"][1]["id"]
    (target,) = (f for f in fields if f["path"] == heading)
    command = op(**target, after="A 与 B <script> + “甲”")
    assert b.get(url).status_code == b.post(url, json=command).status_code == 404
    assert a.edit(rid, {**command, "before": "同名标题"}).status_code == 409
    assert a.edit(rid, {**command, "path": "p_0000000000000001"}).status_code == 409
    result = a.edit(rid, command)
    assert result.status_code == 200
    identity = result.json()
    assert a.edit(rid, command).json() == identity
    assert a.edit(rid, op(**target, after="另一处理")).status_code == 409
    assert a.calls() == before
    assert len(a.all()) == 2 and a.read(rid) == original
    new = a.stored(identity)
    assert new["edition"]["previous_id"] == rid
    assert new["edition"]["editor"] == "researcher"
    assert new["edition"]["manual_fields"] == {heading: ["title"]}
    assert new["edition"]["delivered_at"]
    assert new["title"] == old["title"]
    assert new["materials"]["narrative"]["title"] == "领属关系"
    assert "A 与 B &lt;script&gt;" in new["html"]
    new["materials"]["narrative"]["blocks"][1]["title"] = "领属关系"
    assert new["materials"] == old["materials"]
    assert a.stored(rid) == old


def test_preparing_draft_does_not_lock_work_or_allow_overwriting_newer_edition(author):
    a = author
    rid = a.save(report=a.first)
    a.publish(rid)
    pending = a.save(
        report_id=rid,
        text_edits=[
            {"claim_path": "title", "before": "领属关系", "after": "助手准备的标题"},
        ],
    )
    update = a.edit(rid, op(path="title", field="title", before="领属关系", after="定稿"))
    assert update.status_code == 200
    refused = a.call(report_id=pending, complete=True)
    assert refused.status != "ok"
    assert "已有新版本" in refused.error.message
    assert a.call(report=a.narrative(rid), revision_of=rid).status != "ok"
    assert a.all()[0]["title"] == "定稿" and len(a.all()) == 2


def _proposal(a, paper, phrase="The comparison holds only in the observed groups."):
    blocks = a.narrative(paper)["blocks"]
    return dict(
        report_id=paper,
        suggestion="The support changes across inclusion rules. Keep both calculations.",
        text_edits=[
            dict(
                claim_path=blocks[0]["claims"][0]["id"],
                before="The relationship remains open.",
                after=phrase,
            ),
            dict(claim_path=blocks[1]["id"], before="领属关系", after="在有记录的组中"),
        ],
    )


def test_proposal_can_be_checked_and_adopted_only_by_owner(author, clients, monkeypatch):
    a = author
    paper = a.save(report=a.first)
    original = a.publish(paper)
    assert a.state() is None
    assert a.call(**_proposal(a, paper)).status != "ok"
    selection = a.choose(paper, maintain=True).json()
    assert a.state()["read"]["arguments"] == {"report_id": paper, "reading": "revision"}
    checklist = a.review(paper).data["value"]
    assert "records" not in checklist and "html" not in checklist
    assert checklist["passages"]["title"]["text"] == "领属关系"
    opening, heading, result = a.narrative(paper)["blocks"]
    path = opening["claims"][0]["id"]
    assert (
        checklist["passages"][path]["evidence_refs"]
        == a.first["blocks"][0]["claims"][0]["evidence_refs"]
    )
    assert heading["id"] in checklist["passages"]
    assert result["claims"][0]["id"] in checklist["passages"]
    # No availability of the original tool context is required to edit frozen prose.
    a.fresh_context()

    def no_redraw(*args, **kwargs):
        raise AssertionError("A prose change must not regenerate figures or analyses")

    monkeypatch.setattr("grammosaic.app.code_reports.collect_artifacts", no_redraw)
    monkeypatch.setattr("grammosaic.app.report_science.collect", no_redraw)
    pending = a.call(**_proposal(a, paper))
    assert pending.status == "ok", pending.error
    item = pending.data["value"]
    assert item["awaiting_researcher"] and item["base_id"] == paper
    draft_id = item["report_id"]
    assert a.state()["awaiting_researcher"]
    assert a.call(report_id=draft_id, complete=True).status != "ok"
    assert (
        a.call(
            report_id=draft_id,
            text_edits=[
                dict(
                    claim_path="title",
                    before="领属关系",
                    after="不应发布",
                )
            ],
        ).status
        != "ok"
    )
    assert len(a.all()) == 1 and a.read(paper)["html"] == original["html"]
    notice = a.all()[0]["suggestion"]
    assert notice["report_id"] == draft_id
    assert set(notice["paths"]) == {path, heading["id"]}
    assert clients[0].get(f"{a.root}/{draft_id}").status_code == 404
    assert clients[1].get(f"{a.root}/{paper}/changes/{draft_id}").status_code == 404
    assert (
        clients[1]
        .post(
            f"{a.root}/{paper}/decision",
            json=dict(
                report_id=draft_id,
                decision="accept",
            ),
        )
        .status_code
        == 404
    )
    diff = a.compare(paper, draft_id).json()
    assert diff["decision_required"]
    assert len(diff["changes"]) == 2
    assert all(not change["citations_changed"] for change in diff["changes"])
    assert a.decide(paper, draft_id, "accept").json() == draft_id
    assert a.decide(paper, draft_id, "accept").json() == draft_id
    assert a.decide(paper, draft_id, "decline").status_code == 409
    assert not a.compare(paper, draft_id).json()["decision_required"]
    assert a.read(paper) == {**original, "primary": selection}
    assert a.read(draft_id)["edition"]["number"] == 2
    assert a.stored(draft_id)["materials"]["evidence"] == a.stored(paper)["materials"]["evidence"]
    assert "awaiting_researcher" not in a.state() and len(a.all()) == 2


def test_separate_scientific_and_editorial_offers_share_one_decision_surface(author):
    a = author
    paper = a.save(report=a.first)
    a.publish(paper)
    a.choose(paper, maintain=True).raise_for_status()
    both = _proposal(a, paper)
    first, second = both["text_edits"]
    science = {**both, "text_edits": [first]}
    copy = {**both, "text_edits": [second], "suggestion": "Shorter heading for the same scope."}
    original = a.save(**science)
    pending = a.save(**copy)
    assert pending != original
    assert a.decide(paper, original, "accept").status_code == 409
    assert a.save(**science) == a.save(**copy) == pending
    comparison = a.compare(paper, pending).json()
    assert comparison["partial"] and not comparison["reason"]
    assert [x["reason"] for x in comparison["changes"]] == [
        science["suggestion"], copy["suggestion"],
    ]
    assert comparison["changes"][1]["field"] == "title"
    assert a.decide(paper, pending, "decline", paths=[second["claim_path"]]).json() == paper
    remainder = a.read(paper)["suggestion"]["report_id"]
    assert a.call(**copy).status != "ok"
    assert a.call(**both).status != "ok"
    assert a.save(**science) == remainder
    rest = a.compare(paper, remainder).json()
    assert rest["reason"] == science["suggestion"] and len(rest["changes"]) == 1
    assert a.decide(paper, remainder, "accept").json() == remainder
    assert a.narrative(remainder)["blocks"][1]["title"] == second["before"]
    assert a.narrative(remainder)["blocks"][0]["claims"][0]["qualification"] == first["after"]


@pytest.mark.parametrize("decision", ["accept", "decline"])
def test_decide_one_passage_then_resume_without_losing_manual_prose(author, clients, decision):
    a = author
    paper = a.save(report=a.first)
    a.publish(paper)
    a.choose(paper, maintain=True).raise_for_status()
    heading = a.narrative(paper)["blocks"][1]["id"]
    before = next(x for x in a.text(paper).json() if x["path"] == heading)
    manual = a.edit(paper, op(**before, after="我的标题")).json()
    request = _proposal(a, manual)
    request["text_edits"][1]["before"] = "我的标题"
    claim = request["text_edits"][0]["claim_path"]
    proposal = a.save(**request)
    suggested = a.narrative(proposal)
    comparison = a.compare(manual, proposal).json()
    assert comparison["partial"]
    assert [c["manual_fields"] for c in comparison["changes"]] == [[], ["title"]]
    count = a.calls()
    assert clients[1].post(f"{a.root}/{manual}/decision", json={
        "report_id": proposal, "decision": decision, "paths": [claim],
    }).status_code == 404
    for invalid in ([], [claim, claim], ["title"], [heading, "other"]):
        assert a.decide(manual, proposal, decision, paths=invalid).status_code in (400, 422)
    assert a.compare(manual, proposal).json() == comparison
    current = a.decide(manual, proposal, decision, paths=[claim]).json()
    delivered = a.read(current)
    pending = delivered["suggestion"]["report_id"]
    assert pending != proposal
    assert delivered["suggestion"]["paths"] == [heading]
    assert delivered["edition"]["manual_fields"] == {heading: ["title"]}
    assert a.narrative(current)["blocks"][1]["title"] == "我的标题"
    assert a.narrative(proposal) == suggested
    assert a.review(proposal).status != "ok"
    assert a.decide(manual, proposal, decision, paths=[claim]).json() == current
    assert a.decide(manual, proposal, decision, paths=[heading]).status_code == 409
    assert a.decide(manual, proposal, decision).status_code == 409
    assert a.call(**request).status != "ok"
    change = a.compare(current, pending).json()
    assert not change["partial"] and change["changes"] == comparison["changes"][1:]
    if decision == "accept":
        assert current not in {proposal, manual}
        assert delivered["edition"]["number"] == 3
        assert a.narrative(current)["blocks"][0] == suggested["blocks"][0]
        assert a.decide(current, pending, "decline").json() == current
        assert a.read(current)["edition"]["manual_fields"] == {heading: ["title"]}
    else:
        assert current == manual
        assert a.decide(current, pending, "accept").json() == pending
        assert a.narrative(pending)["blocks"][0] == a.narrative(manual)["blocks"][0]
        assert "manual_fields" not in a.read(pending)["edition"]
    assert len(a.all()) == 3 and "awaiting_researcher" not in a.state()
    assert a.decide(manual, proposal, decision, paths=[claim]).json() == current
    assert a.calls() == count


def test_concurrent_edit_during_partial_render_preserves_the_newer_edition(author, monkeypatch):
    from grammosaic.app import report_selection

    a = author
    paper = a.save(report=a.first)
    a.publish(paper)
    a.choose(paper, maintain=True).raise_for_status()
    proposal = a.save(**_proposal(a, paper))
    first = a.compare(paper, proposal).json()["changes"][0]["path"]
    select = report_selection.selection
    manual = []

    def edit(*args):
        if not manual:
            title = next(t for t in a.text(paper).json() if t["path"] == "title")
            manual.append(a.edit(paper, op(**title, after="最新研究标题")).json())
        return select(*args)

    monkeypatch.setattr(report_selection, "selection", edit)
    assert a.decide(paper, proposal, "accept", paths=[first]).status_code == 409
    assert {r["id"] for r in a.all()} == {paper, *manual}
    assert a.read(manual[0])["title"] == "最新研究标题"
    assert "awaiting_researcher" not in a.state()


def test_review_shows_both_frozen_method_citations_before_a_word_is_changed(author, monkeypatch):
    from research_methods import method_references

    a = author
    first, second = method_references.method_references("sampling-diversity", "bootstrap")
    doc = a.first
    doc["blocks"].append(
        {
            "kind": "paragraph",
            "claims": [
                dict(
                    text="The sampling method follows the cited source.",
                    basis="source",
                    qualification="",
                    evidence_refs=[],
                    source_use="method",
                    method_references=[first["url"]],
                )
            ],
        }
    )
    paper = a.save(report=doc)
    method = a.narrative(paper)["blocks"][-1]["claims"][0]["id"]
    a.publish(paper)
    assert a.choose(paper, maintain=True).status_code == 200
    proposed = a.save(
        report_id=paper,
        suggestion="Attribute this step to its actual published source.",
        citation_edits=[dict(claim_path=method, method_references=[second["url"]])],
    )
    monkeypatch.setattr(method_references, "reference_by_url", lambda url: None)
    change, = a.compare(paper, proposed).json()["changes"]
    assert change["before"] == change["after"] and change["citations_changed"]
    assert [(r["label"], r["url"], r["change"]) for r in change["links"]] == [
        (first["citation"], first["url"], "removed"),
        (second["citation"], second["url"], "added"),
    ]
    assert a.decide(paper, proposed, "accept").status_code == 200
    assert a.compare(paper, proposed).json()["changes"] == [change]


def test_refusal_switching_maintenance_and_concurrent_edits_preserve_origins(author):
    a = author
    paper = a.save(report=a.first)
    a.publish(paper)
    frozen = a.stored(paper)
    selection = a.choose(paper, maintain=True).json()
    first = a.save(**_proposal(a, paper))
    second = a.save(**_proposal(a, paper, "Different readings are possible."))
    assert a.decide(paper, first, "accept").status_code == 409
    assert a.review(first).status != "ok"
    for mode in ("body", "details", "draft", "revision", "html", "figures"):
        result = a.read_as(second, mode)
        assert result.status == "ok"
        value = result.data["value"]
        assert value["publication"] == "draft" and value["awaiting_researcher"]
        assert value["edition"]["previous_id"] == paper and not value.get("primary")
    assert a.save(**_proposal(a, paper, "Different readings are possible.")) == second
    assert a.decide(paper, second, "decline").json() == paper
    assert a.decide(paper, second, "decline").json() == paper
    assert "suggestion" not in a.read(paper)
    assert a.compare(paper, second).status_code == 404
    a.fresh_context()
    assert a.review(second).status != "ok"
    assert a.call(**_proposal(a, paper, "Different readings are possible.")).status != "ok"
    assert "suggestion" not in a.read(paper)
    assert a.stored(paper) == frozen
    # A different sentence cannot reintroduce the rejected, identical heading.
    revised = _proposal(a, paper)
    assert a.call(**revised).status != "ok"
    revised["text_edits"].pop()
    retired = a.save(**revised)
    assert a.choose(None, expected=selection).status_code == 200
    assert a.choose(paper, maintain=True).json() == selection
    assert "suggestion" not in a.read(paper)
    assert a.decide(paper, retired, "accept").status_code == 409
    obsolete = a.save(**revised)
    manual = a.edit(
        paper, op(path="title", field="title", before="领属关系", after="最新稿")
    ).json()
    assert a.decide(paper, obsolete, "accept").status_code == 409
    assert a.compare(paper, obsolete).status_code == 409
    assert not any(r.get("suggestion") for r in a.all())
    assert a.compare(paper, manual).json()["changes"][0]["after"] == "最新稿"
    assert a.stored(paper) == frozen


@pytest.mark.parametrize("action", ["resume", "stop"])
def test_proposal_survives_a_reconnect_or_stop_without_reviving_the_task(author, action):
    a = author
    first = a.save(report=a.first)
    a.publish(first)
    a.choose(first, maintain=True).raise_for_status()
    candidate = a.save(**_proposal(a, first))
    a.disconnect(action)
    assert a.compare(first, candidate).json()["decision_required"]
    assert a.state()["awaiting_researcher"]
    assert a.decide(first, candidate, "accept").json() == candidate
    assert a.read(candidate)["edition"]["number"] == 2


@pytest.mark.parametrize("full", [False, True])
def test_manual_text_stays_marked_when_only_qualifier_or_title_is_revised(author, full):
    a = author
    paper = a.save(report=a.first)
    a.publish(paper)
    a.choose(paper, maintain=True).raise_for_status()
    path = a.narrative(paper)["blocks"][0]["claims"][0]["id"]
    text = next(i for i in a.text(paper).json() if i["path"] == path and i["field"] == "text")
    claim = "The relationship is causal."
    manual = a.edit(paper, op(**text, after=claim)).json()
    if full:
        updated = dict(a.narrative(manual), title="新标题")
        amended = a.save(report=updated, revision_of=manual)
        a.publish(amended)
        assert a.compare(manual, amended).json()["changes"][0]["path"] == "title"
    else:
        amended = a.save(**_proposal(a, manual))
        assert a.decide(manual, amended, "accept").json() == amended
    latest = a.read(amended)
    assert claim in latest["html"]
    assert latest["edition"]["manual_fields"] == {path: ["text"]}
    corrected = a.save(
        report_id=amended,
        text_edits=[
            dict(
                claim_path=path,
                before=claim,
                after="We cannot identify a cause.",
            )
        ],
    )
    assert "manual_fields" not in a.publish(corrected)["edition"]


def test_user_rewrite_withdraws_derived_editions_choice_and_receipt(author):
    a = author
    first = a.save(report=a.first)
    a.publish(first)
    a.choose(first, maintain=True).raise_for_status()
    command = op(path="title", field="title", before="领属关系", after="人工改名")
    revised = a.edit(first, command).json()
    assert a.edit(
        revised, op(path="title", field="title", before="人工改名", after="再次改名")
    ).is_success
    a.replace_turn()
    assert a.all() == [] and a.state() is None
    assert a.edit(first, command).status_code == 404
