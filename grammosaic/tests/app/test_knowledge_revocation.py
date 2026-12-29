"""Withdrawal fences long-lived private reads without losing independent research."""

# ruff: noqa: F401,F811
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import select

from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage, TaskCommand
from grammosaic.assistant.tasks.surrogate_threads import (
    ResearchThreadBinding,
    ResearchThreadClaimRejected,
)
from grammosaic.assistant.tasks.usage import ResearchUsage
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research import privacy
from grammosaic.research.knowledge import access, store
from grammosaic.research.private_files import cli_home, writing
from grammosaic.storage.workspace import (
    EventRow,
    KnowledgeUseRow,
    ModelRequestRow,
    ModelResponseRow,
    TaskRow,
    TaskThreadRow,
)
from tests.fixtures.assistant.report_author import writing_task
from tests.fixtures.knowledge import new_study, note, ok, save, study
from tests.fixtures.workspace import op


def keep(f):
    entry = note(f)
    return ok(
        f.a.post(f.base + "/retain", json=op(entries=[dict(id=entry["id"], include="excerpts")]))
    )[0]


def issue(f, *, save_thread=True):
    host, ctx, log = writing_task(f.a, f.config, ok(f.a.get(f.root)))
    binding = ResearchThreadBinding(
        log.database, f.owner, f.id, ctx.task_id, ctx.task_generation, cwd=f.config.runtime_root
    )
    assert binding.claim() is None
    if save_thread:
        binding.save("thread-" + f.id, prompt_state={"title": "note"})
    return host, ctx, log, binding


def test_reply_reservation_carries_revocation_even_before_the_first_thread_id(study):
    f = study
    edition = keep(f)
    host, ctx, log, source = issue(f, save_thread=False)
    tid, generation = ctx.task_id, ctx.task_generation
    assert host.call(ctx, "knowledge.read", {"id": edition["id"]}).status == "ok"
    source.save("confirmed-thread")
    assert log.write(tid, generation, "result", {"text": "待补充。"}, status="waiting_for_input")
    waiting = log.get(f.owner, f.id, tid)
    reply = log.command(
        f.owner,
        f.id,
        "reply",
        TaskCommand(**op(expected_version=waiting["version"], reply="保留当前口径。")),
        tid,
    )
    current = reply["generation"]
    with log.database.session() as session:
        assert session.get(TaskThreadRow, tid).token == ""
        usage = session.scalars(
            select(KnowledgeUseRow).filter_by(
                task_id=tid,
                generation=current,
                edition_id=edition["id"],
            )
        ).one()
        assert usage.thread_id == "confirmed-thread"
    ok(f.a.post(f.base + "/withdraw", json=op(id=edition["id"])))
    source.save("late")
    assert not log.write(tid, current, "started", {}, status="running")
    with log.database.session() as session:
        assert session.get(TaskThreadRow, tid) is None
        assert access.withdrawn(session, f.id, tid, current)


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


@pytest.mark.parametrize("order", ["withdraw", "stop_withdraw", "stop_receipts_withdraw"])
def test_withdrawal_keeps_only_metering_for_late_calls_in_either_order(study, order):
    f = study
    edition = keep(f)
    host, ctx, log, _ = issue(f)
    tid, g = ctx.task_id, ctx.task_generation
    assert host.call(ctx, "knowledge.read", {"id": edition["id"]}).status == "ok"
    if order.startswith("stop"):
        task = log.get(f.owner, f.id, tid)
        log.command(f.owner, f.id, "stop", TaskCommand(**op(expected_version=task["version"])), tid)

    def withdraw():
        ok(f.a.post(f.base + "/withdraw", json=op(id=edition["id"])))

    if order != "stop_receipts_withdraw":
        withdraw()
    metrics = dict(
        codex_thread_id="thread",
        codex_resumed=False,
        codex_thread_usage=dict(input_tokens=10, cached_input_tokens=4, output_tokens=2),
    )
    partial = dict(codex_thread_id="thread", codex_usage_incomplete=True, codex_interrupted=True)
    for kind, data in [
        (
            "model_completed",
            dict(
                call_id="a",
                response={"text": "private reply"},
                metrics={**metrics, "codex_unexpected_item": "private diagnostic"},
            ),
        ),
        (
            "model_failed",
            dict(
                call_id="b",
                response_body=b"private body",
                code="private failure",
                metrics={**partial, "log": "private log", "codex_padding_characters": 331709},
            ),
        ),
        ("model_failed", dict(call_id="c", response_body=b"private unmetered failure")),
    ]:
        assert not log.write(tid, g, kind, data)
        log.late_audit(tid, g, kind, data)
    if order == "stop_receipts_withdraw":
        withdraw()

    with log.database.session() as session:
        events = session.scalars(
            select(EventRow.payload).filter_by(task_id=tid, generation=g).order_by(EventRow.id)
        ).all()
        assert [e["data"] for e in events if e["kind"].startswith("late_")] == [
            dict(call_id="a", metrics=metrics, discarded=True),
            dict(call_id="b", metrics=partial, discarded=True),
        ]
        assert not session.scalar(select(ModelResponseRow))
        assert not access.pending(session, f.id)
        assert access.withdrawn(session, f.id, tid, g)
        assert not access.withdrawn(session, f.id, tid, g + 1)
    assert ResearchUsage(log.database).total(f.id) == (14, True)


def test_withdrawal_covers_a_shared_cursor_after_cleanup_and_spares_other_attempts(study):
    f = study
    edition = keep(f)
    _, unrelated, log = writing_task(f.a, f.config, ok(f.a.get(f.root)))
    assert log.write(
        unrelated.task_id, unrelated.task_generation, "error", {"message": "中断"}, status="failed"
    )
    _, original, log, _ = issue(f)
    tid, g = original.task_id, original.task_generation
    assert log.write(tid, g, "result", dict(text="已有答复", claims=[]), status="succeeded")
    # Both fixtures use the same study thread. The later turn first introduces
    # this edition after the original turn has already finished.
    host, borrower, _, _ = issue(f)
    assert host.call(borrower, "knowledge.read", {"id": edition["id"]}).status == "ok"
    ok(f.a.post(f.base + "/withdraw", json=op(id=edition["id"])))

    failure = dict(code="private error", response_body=b"private diagnostic")
    log.late_audit(tid, g, "model_failed", failure)
    log.late_audit(unrelated.task_id, unrelated.task_generation, "model_failed", failure)
    with log.database.session() as session:
        assert not access.pending(session, f.id)
        assert access.withdrawn(session, f.id, tid, g)
        assert session.get(TaskRow, tid).payload["result"]["text"] == "已有答复"
        assert session.scalars(select(EventRow.task_id).join(ModelResponseRow)).all() == [
            unrelated.task_id
        ]


def test_withdrawal_resolves_a_lent_cursor_first_bound_after_the_private_read(study):
    f = study
    edition = keep(f)
    _, original, log, lender = issue(f, save_thread=False)
    lender.lending(True)
    host, reader, _, cursor = issue(f, save_thread=False)
    assert host.call(reader, "knowledge.read", {"id": edition["id"]}).status == "ok"
    cursor.save("shared")
    assert lender.lending(False)["thread_id"] == "shared"
    other = new_study(f)
    _, unrelated, _, independent = issue(other, save_thread=False)
    independent.save("shared")
    with log.database.session() as session:
        use = session.scalars(select(KnowledgeUseRow).filter_by(edition_id=edition["id"])).one()
        assert use.task_id == reader.task_id and use.thread_id is None

    ok(f.a.post(f.base + "/withdraw", json=op(id=edition["id"])))
    tid, g = original.task_id, original.task_generation
    failure = dict(code="private error", response_body=b"private diagnostic")
    assert not log.write(tid, g, "model_failed", failure)
    log.late_audit(tid, g, "model_failed", failure)
    with log.database.session() as session:
        assert access.withdrawn(session, f.id, tid, g)
        assert session.get(TaskRow, tid).status == "stopped"
        assert not session.scalar(select(ModelResponseRow))
        assert session.get(TaskRow, unrelated.task_id).status == "running"
        assert session.get(TaskThreadRow, unrelated.task_id).thread_id == "shared"


def test_withdrawal_does_not_infer_a_thread_from_a_later_generation(study):
    f = study
    edition = keep(f)
    host, reader, log, _ = issue(f, save_thread=False)
    tid, g = reader.task_id, reader.task_generation
    assert host.call(reader, "knowledge.read", {"id": edition["id"]}).status == "ok"
    assert log.write(tid, g, "error", {"message": "中断"}, status="failed")
    task = log.get(f.owner, f.id, tid)
    retry = log.command(
        f.owner, f.id, "continue", TaskCommand(**op(expected_version=task["version"])), tid
    )
    current = retry["generation"]
    assert current > g and log.write(tid, current, "started", {}, status="running")
    cursor = ResearchThreadBinding(
        log.database, f.owner, f.id, tid, current, cwd=f.config.runtime_root
    )
    assert cursor.claim() is None
    cursor.save("new")
    ok(f.a.post(f.base + "/withdraw", json=op(id=edition["id"])))
    with log.database.session() as session:
        assert access.withdrawn(session, f.id, tid, g)
        assert not access.withdrawn(session, f.id, tid, current)
        assert session.get(TaskRow, tid).status == "running"


def test_history_after_restart_keeps_deliveries_but_cannot_reintroduce_a_withdrawn_quote(study):
    from grammosaic.assistant.tasks.session import recent_history
    from grammosaic.research.task_history import HistoryRead, read_history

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
