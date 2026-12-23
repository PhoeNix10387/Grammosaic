"""Withdrawal fences long-lived private reads without losing independent research."""

# ruff: noqa: F401,F811
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import select

from grammosaic.app.storage import (
    EventRow,
    KnowledgeUseRow,
    ModelRequestRow,
    ModelResponseRow,
    TaskRow,
    TaskThreadRow,
)
from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage
from grammosaic.assistant.tasks.surrogate_threads import (
    ResearchThreadBinding,
    ResearchThreadClaimRejected,
)
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research import privacy
from grammosaic.research.knowledge import access, store
from grammosaic.research.private_files import cli_home, writing
from tests.fixtures.assistant.report_author import writing_task
from tests.fixtures.knowledge import new_study, note, ok, save, study
from tests.fixtures.workspace import op


def keep(f):
    entry = note(f)
    return ok(
        f.a.post(f.base + "/retain", json=op(entries=[dict(id=entry["id"], include="excerpts")]))
    )[0]


def issue(f):
    host, ctx, log = writing_task(f.a, f.config, ok(f.a.get(f.root)))
    binding = ResearchThreadBinding(
        log.database, f.owner, f.id, ctx.task_id, ctx.task_generation, cwd=f.config.runtime_root
    )
    assert binding.claim() is None
    binding.save("thread-" + f.id, prompt_state={"title": "note"})
    return host, ctx, log, binding


def test_inflight_claim_retired_late_writer_cannot_restore_and_new_thread_is_clean(study):
    f = study
    edition = keep(f)
    other = new_study(f)
    unrelated = new_study(f)
    independent = ok(other.a.post(other.base + "/copy", json=op(id=edition["id"])))
    _, u, _, _ = issue(unrelated)
    host, ctx, log, binding = issue(other)
    tid, g = ctx.task_id, ctx.task_generation

    def model_input(text):
        assert log.write(
            tid,
            g,
            "model_started",
            dict(input=[text], name="test", tools=[], input_metrics={"length": 20}),
        )
        return [e for e in log.events(f.owner, other.id, tid) if e["kind"] == "model_started"][-1][
            "id"
        ]

    safe = model_input("before read")
    area = "cli-state/" + (f.config.cli_scope or f.config.environment) + "/researches"
    kept = cli_home(f.config, unrelated.id)
    (kept / "stay").write_text("keep")
    with writing(f.service, other.id, "codex-surrogate", area, owner=f.owner):
        folder = cli_home(f.config, other.id)
        (folder / "private-data").write_text("private")
        read = host.call(ctx, "knowledge.read", {"id": edition["id"]})
        assert read.status == "ok", read.error
        assert access.transient(read.model_dump(), ctx.results)
        alias = {
            "tool": "evidence.result",
            "input": {"result_ref": read.result_ref + "#/data/value/statement"},
        }
        assert access.transient(alias, ctx.results)
        assert access.transient(
            {"tool": "evidence.result", "object_ref": "second"},
            dict(ctx.results) | {"second": alias},
        )
        with pytest.raises(Exception, match="个人资料"):
            host._report_evidence(ctx, read.result_ref)
        private = model_input("entry-note")
        assert log.write(tid, g, "model_failed", dict(response_body=b"private", code="provider"))
        ok(f.a.post(f.base + "/withdraw", json=op(id=edition["id"])))
        assert not log.write(tid, g, "result", {"text": "late", "claims": []}, status="succeeded")
        binding.save("revived")
        with pytest.raises(ResearchThreadClaimRejected):
            binding.claim()
        log.late_audit(tid, g, "model_failed", dict(response_body=b"private leak", code="late"))
        with log.database.session() as session:
            assert session.get(TaskThreadRow, tid) is None
            assert session.get(TaskRow, tid).status == "stopped"
            assert session.get(TaskThreadRow, u.task_id).thread_id == "thread-" + unrelated.id
            assert session.get(TaskRow, u.task_id).status == "running"
            assert (
                session.get(ModelRequestRow, safe) and session.get(ModelRequestRow, private) is None
            )
            assert not session.scalar(select(ModelResponseRow))
            assert access.pending(session, other.id)
        assert folder.is_dir()
        with (
            pytest.raises(ConflictError),
            writing(f.service, other.id, "codex-surrogate", area, owner=f.owner),
        ):
            pytest.fail("old home should not be admissible")
        assert log.model_request(f.owner, other.id, tid, safe)["input"] == ["before read"]
        assert log.model_request(f.owner, other.id, tid, private)["input_withdrawn"]
    assert not folder.exists() and (kept / "stay").is_file()
    assert f.a.get(other.base + "/editions/" + edition["id"]).status_code == 404
    assert f.a.get(other.base + "/editions/" + independent["id"]).status_code == 200
    with writing(f.service, other.id, "codex-surrogate", area, owner=f.owner):
        assert not (cli_home(f.config, other.id) / "private-data").exists()
    privacy.before_recovery(log.database, f.config.runtime_root)
    with log.database.session() as session:
        assert not access.pending(session, other.id)


def test_history_after_restart_keeps_deliveries_but_cannot_reintroduce_a_withdrawn_quote(study):
    from grammosaic.assistant.tasks.session import HistoryRead, read_history, recent_history

    f = study
    edition = keep(f)
    other = new_study(f)
    _, safe, log = writing_task(other.a, other.config, ok(other.a.get(other.root)), "最早的问题")
    assert log.write(
        safe.task_id,
        safe.task_generation,
        "result",
        dict(text="保留正常回答", claims=[]),
        status="succeeded",
    )
    host, ctx, log, binding = issue(other)
    assert host.call(ctx, "knowledge.read", {"id": edition["id"]}).status == "ok"
    generation = ctx.task_generation
    assert log.write(
        ctx.task_id,
        generation,
        "result",
        dict(text="原笔记的引文_K201", claims=[]),
        status="succeeded",
    )
    q = "上一条笔记写的什么"
    _, second, _ = writing_task(other.a, other.config, ok(other.a.get(other.root)), q)
    earlier = read_history(
        f.service, f.owner, other.id, HistoryRead(), current_task_id=second.task_id
    )
    assert "原笔记的引文_K201" in str(earlier) and earlier["includes_personal_notes"]
    assert access.transient({"tool": "research.history", "data": {"value": earlier}}, {})
    assert log.write(
        second.task_id,
        second.task_generation,
        "result",
        dict(text="转述_K202", claims=[]),
        status="succeeded",
    )
    ok(f.a.post(f.base + "/withdraw", json=op(id=edition["id"])))
    privacy.before_recovery(log.database, f.config.runtime_root)
    _, new, _ = writing_task(other.a, other.config, ok(other.a.get(other.root)), "现在再查")
    visible = read_history(f.service, f.owner, other.id, HistoryRead())
    assert "原笔记的引文_K201" in str(visible) and "转述_K202" in str(visible)
    for context in [
        read_history(
            f.service,
            f.owner,
            other.id,
            HistoryRead(include_later=True),
            current_task_id=new.task_id,
        ),
        recent_history(f.service, f.owner, other.id, new.task_id),
    ]:
        assert q in str(context) and "保留正常回答" in str(context)
        assert "原笔记的引文_K201" not in str(context) and "转述_K202" not in str(context)


def test_a_concurrent_revocation_wins_over_stale_materialization(study, monkeypatch):
    f = study
    item = keep(f)
    other = new_study(f)
    barrier = Barrier(2, timeout=12)
    original = access.track

    def slow(session, study, ids, attempt):
        barrier.wait()
        barrier.wait()
        original(session, study, ids, attempt)

    monkeypatch.setattr(access, "track", slow)
    with ThreadPoolExecutor(1) as workers:
        result = workers.submit(
            store.read,
            f.service,
            f.owner,
            other.id,
            item["id"],
            include_personal=True,
            assistant=True,
        )
        barrier.wait()
        ok(f.a.post(f.base + "/withdraw", json=op(id=item["id"])))
        barrier.wait()
        with pytest.raises(NotFoundError):
            result.result(timeout=10)
    with f.service.database.session() as session:
        assert session.scalar(select(KnowledgeUseRow)) is None


def test_message_rewrite_cancels_only_the_personal_edition_created_by_this_turn(study):
    f = study
    independent = keep(f)
    source = note(f)
    text = "请保留这条注释供我的下一个研究使用。"
    host, ctx, events = writing_task(f.a, f.config, ok(f.a.get(f.root)), text)
    a = host.call(
        ctx,
        "knowledge.retain",
        op(entries=[dict(id=source["id"], include="note")], instruction=text),
    )
    assert a.status == "ok", a.error
    retained = a.data["value"]["items"][0]["id"]
    summary = next(x for x in events.summaries(f.owner, f.id) if x.id == ctx.task_id)
    request = ReplaceUserMessage(
        **op(event_id=summary.editable_message.event_id, text="只读原文。")
    )
    replacement, cancelled = replace_message(events, f.owner, f.id, request)
    assert ctx.task_id in cancelled and replacement["question"] == request.text
    assert f.a.get(f.base + "/editions/" + retained).status_code == 404
    assert f.a.get(f.base + "/editions/" + independent["id"]).status_code == 200
    assert (
        "knowledge:" + retained
        in privacy.read_decisions(privacy.journal_path(f.config.runtime_root))[1]
    )
    assert not events.write(
        ctx.task_id, ctx.task_generation, "result", {"text": "late"}, status="succeeded"
    )
    assert replace_message(events, f.owner, f.id, request) == (replacement, set())
