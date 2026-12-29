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
    doc["findings"] = [{"title": "领属关系", "claim": dict(doc["answer"])}]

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

        def decide(self, rid, proposed, decision):
            return a.post(
                f"{self.root}/{rid}/decision",
                json={
                    "report_id": proposed,
                    "decision": decision,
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

        def calls(self):
            with tools.service.database.session() as s:
                return s.scalar(select(func.count()).select_from(ModelRequestRow))

    return Author()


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
                claim_path="findings[0].title",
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
        a.save(report={**a.first, "title": "独立讲义的新版"}, revision_of=handout)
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
    (target,) = (f for f in fields if f["path"] == "findings[0].title")
    command = op(**target, after="A 与 B <script> + “甲”")
    assert b.get(url).status_code == b.post(url, json=command).status_code == 404
    assert a.edit(rid, {**command, "before": "同名标题"}).status_code == 409
    assert a.edit(rid, {**command, "path": "findings[1].title"}).status_code == 409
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
    assert new["edition"]["manual_fields"] == {"findings[0].title": ["title"]}
    assert new["edition"]["delivered_at"]
    assert new["title"] == old["title"]
    assert new["materials"]["narrative"]["title"] == "领属关系"
    assert "A 与 B &lt;script&gt;" in new["html"]
    new["materials"]["narrative"]["findings"][0]["title"] = "领属关系"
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
    assert a.call(report=a.first, revision_of=rid).status != "ok"
    assert a.all()[0]["title"] == "定稿" and len(a.all()) == 2


def _proposal(paper, phrase="The comparison holds only in the observed groups."):
    return dict(
        report_id=paper,
        suggestion="The support changes across inclusion rules. Keep both calculations.",
        text_edits=[
            dict(claim_path="answer", before="The relationship remains open.", after=phrase),
            dict(claim_path="findings[0].title", before="领属关系", after="在有记录的组中"),
        ],
    )


def test_proposal_can_be_checked_and_adopted_only_by_owner(author, clients, monkeypatch):
    a = author
    paper = a.save(report=a.first)
    original = a.publish(paper)
    assert a.state() is None
    assert a.call(**_proposal(paper)).status != "ok"
    selection = a.choose(paper, maintain=True).json()
    assert a.state()["read"]["arguments"] == {"report_id": paper, "reading": "revision"}
    checklist = a.review(paper).data["value"]
    assert "records" not in checklist and "html" not in checklist
    assert checklist["passages"]["title"]["text"] == "领属关系"
    assert checklist["passages"]["answer"]["evidence_refs"] == a.first["answer"]["evidence_refs"]
    assert "findings[0].title" in checklist["passages"]
    assert "findings[0].claim" in checklist["passages"]
    # No availability of the original tool context is required to edit frozen prose.
    a.fresh_context()

    def no_redraw(*args, **kwargs):
        raise AssertionError("A prose change must not regenerate figures or analyses")

    monkeypatch.setattr("grammosaic.app.code_reports.collect_artifacts", no_redraw)
    monkeypatch.setattr("grammosaic.app.report_science.collect", no_redraw)
    pending = a.call(**_proposal(paper))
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
    assert set(notice["paths"]) == {"answer", "findings[0].title"}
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


def test_review_shows_both_frozen_method_citations_before_a_word_is_changed(author, monkeypatch):
    from research_methods import method_references

    a = author
    first, second = method_references.method_references("sampling-diversity", "bootstrap")
    doc = a.first
    doc["process"] = [dict(
        text="The sampling method follows the cited source.",
        basis="source", qualification="", evidence_refs=[],
        source_use="method", method_references=[first["url"]],
    )]
    paper = a.save(report=doc)
    a.publish(paper)
    assert a.choose(paper, maintain=True).status_code == 200
    proposed = a.save(
        report_id=paper,
        suggestion="Attribute this step to its actual published source.",
        citation_edits=[dict(claim_path="process[0]", method_references=[second["url"]])],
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
    first = a.save(**_proposal(paper))
    second = a.save(**_proposal(paper, "Different readings are possible."))
    assert a.decide(paper, first, "accept").status_code == 409
    assert a.review(first).status != "ok"
    for mode in ("body", "details", "draft", "revision", "html", "figures"):
        result = a.read_as(second, mode)
        assert result.status == "ok"
        value = result.data["value"]
        assert value["publication"] == "draft" and value["awaiting_researcher"]
        assert value["edition"]["previous_id"] == paper and not value.get("primary")
    assert a.save(**_proposal(paper, "Different readings are possible.")) == second
    assert a.decide(paper, second, "decline").json() == paper
    assert a.decide(paper, second, "decline").json() == paper
    assert "suggestion" not in a.read(paper)
    assert a.compare(paper, second).status_code == 404
    a.fresh_context()
    assert a.review(second).status != "ok"
    assert a.call(**_proposal(paper, "Different readings are possible.")).status != "ok"
    assert "suggestion" not in a.read(paper)
    assert a.stored(paper) == frozen
    retired = a.save(**_proposal(paper))
    assert a.choose(None, expected=selection).status_code == 200
    assert a.choose(paper, maintain=True).json() == selection
    assert "suggestion" not in a.read(paper)
    assert a.decide(paper, retired, "accept").status_code == 409
    obsolete = a.save(**_proposal(paper))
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
    candidate = a.save(**_proposal(first))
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
    text = next(i for i in a.text(paper).json() if i["path"] == "answer" and i["field"] == "text")
    claim = "The relationship is causal."
    manual = a.edit(paper, op(**text, after=claim)).json()
    if full:
        updated = dict(a.first, title="新标题", answer=dict(a.first["answer"], text=claim))
        amended = a.save(report=updated, revision_of=manual)
        a.publish(amended)
        assert a.compare(manual, amended).json()["changes"][0]["path"] == "title"
    else:
        amended = a.save(**_proposal(manual))
        assert a.decide(manual, amended, "accept").json() == amended
    latest = a.read(amended)
    assert claim in latest["html"]
    assert latest["edition"]["manual_fields"] == {"answer": ["text"]}
    corrected = a.save(
        report_id=amended,
        text_edits=[
            dict(
                claim_path="answer",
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
