"""An independent review must keep its original evidence through every dispatch."""

import asyncio
import threading
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks import review
from grammosaic.assistant.tasks.usage import ResearchUsage
from grammosaic.platform.model_requests import ModelResponseError
from grammosaic.platform.time import utc_now_iso
from grammosaic.research import code, review_calculation
from grammosaic.research.code_scheduling import CalculationScheduler
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import clients as clients
from tests.fixtures.assistant.independent_review import OUTCOME, SCRIPT, review_events, run_review
from tests.fixtures.assistant.independent_review import lab as lab
from tests.fixtures.knowledge import upload
from tests.fixtures.saved_chart import add_csv


@pytest.fixture
def replace_original(lab):
    host, ctx = lab.host, lab.ctx
    lab.bind("trial")
    run = code.CodeRun(
        id="run-stale", research_id=ctx.research_id, operation_id="fixture", title="Saved",
        language="python", code="# saved", status="succeeded", created_at=utc_now_iso(),
    )
    add_csv(host.service, run, "data.csv", b"a,b\nx,1\ny,1\n")
    add_csv(host.service, run, "new.csv", b"a,b\nx,1\ny,2\nz,3\n")
    original = dict(run_id=run.id, name="data.csv")
    record = host.call(ctx, "code.artifact", original)
    assert record.status == "ok"
    lab.args.update(
        allow_calculation=True, sources=[{"result_ref": record.result_ref, "whole_file": True}]
    )

    def replace():
        code.replace_artifact(host.service, ctx.owner, ctx.research_id, code.ReplaceArtifact(
            operation_id=uuid4().hex, original=original,
            replacement=dict(run_id=run.id, name="new.csv", reason="corrected"),
        ))

    return replace


def _stopped(lab, result, completed):
    assert result.status == "error" and result.error.code == "invalid_reference"
    assert "Reopen" in result.error.message and not result.data
    assert len(lab.requests) == len(review_events(lab, "model_started")) == completed
    assert len(review_events(lab, "model_completed")) == completed
    assert not review_events(lab, "model_failed")


@pytest.mark.parametrize("responses", [(SCRIPT, OUTCOME), (OUTCOME,)])
def test_replacement_after_response_preserves_charge_and_stops(
    lab, replace_original, monkeypatch, responses
):
    emit = lab.host.emit

    def after_response(kind, data):
        if kind == "model_completed":
            data["metrics"]["codex_resumed"] = False
            accepted = emit(kind, data)
            replace_original()
            return accepted
        return emit(kind, data)

    def unexpected(*args, **kwargs):
        pytest.fail("Superseded evidence entered the calculation queue")

    monkeypatch.setattr(lab.host, "emit", after_response)
    monkeypatch.setattr(review, "run_review_calculation", unexpected)
    _stopped(lab, run_review(lab, *responses), 1)
    assert ResearchUsage(lab.host.service.database).total(lab.ctx.research_id) == (16, False)


@pytest.mark.parametrize("completed", [0, 1])
def test_replacement_while_waiting_for_model_slot(lab, replace_original, monkeypatch, completed):
    slots = lab.host.runtime.model_slots
    acquire = slots.slot

    @asynccontextmanager
    async def slot(*args, **kwargs):
        if len(lab.requests) == completed:
            await asyncio.to_thread(replace_original)
        async with acquire(*args, **kwargs):
            yield

    monkeypatch.setattr(slots, "slot", slot)
    _stopped(lab, run_review(lab, SCRIPT, OUTCOME), completed)
    assert len(lab.closed) == completed + 1


def test_retry_after_confirmed_non_delivery_rechecks_source(lab, replace_original, monkeypatch):
    emit = lab.host.emit

    def retry(kind, data):
        if kind == "model_progress" and data["state"] == "retrying":
            replace_original()
        return emit(kind, data)

    monkeypatch.setattr(lab.host, "emit", retry)
    error = ModelResponseError(code="provider_connection", metrics={"codex_not_sent": True})
    assert run_review(lab, error, OUTCOME).error.code == "invalid_reference"
    assert len(lab.requests) == len(review_events(lab, "model_started")) == 1
    assert review_events(lab, "model_failed")[0]["outcome"] == "not_sent"
    assert not review_events(lab, "model_completed")


def test_replacement_while_waiting_for_calculation_slot(lab, replace_original, monkeypatch):
    scheduler = CalculationScheduler(1)
    monkeypatch.setattr(lab.host.service, "numerical_executor", scheduler)
    gate = threading.Event()
    blocker = SimpleNamespace(
        id=uuid4().hex, research_id=lab.ctx.research_id, background=False, assessment=None
    )
    submit = scheduler.submit_run
    submit(blocker, gate.wait, 15)

    def queue(job, execute):
        future = submit(job, execute)
        assert not future.running()
        replace_original()
        gate.set()
        return future

    def unexpected(*args):
        pytest.fail("Queued calculation launched with a superseded table")

    monkeypatch.setattr(scheduler, "submit_run", queue)
    monkeypatch.setattr(review_calculation, "_run", unexpected)
    try:
        _stopped(lab, run_review(lab, SCRIPT, OUTCOME), 1)
    finally:
        gate.set()
        scheduler.shutdown()


def test_validation_runs_off_loop_and_outside_cancellation_poll(lab, monkeypatch):
    lab.bind("trial")
    lab.args["allow_calculation"] = True
    load = review.load_sources
    reads = []

    def observe(*args):
        with pytest.raises(RuntimeError, match="no running event loop"):
            asyncio.get_running_loop()
        reads.append(True)
        return load(*args)

    def run(argv, handles, stopped, result):
        before = len(reads)
        for _ in range(5):
            assert not stopped()
        assert len(reads) == before
        result.update(status="succeeded", returncode=0)

    monkeypatch.setattr(review, "load_sources", observe)
    monkeypatch.setattr(review_calculation, "_run", run)
    assert run_review(lab, SCRIPT, OUTCOME).status == "ok"


def test_equivalent_row_addresses_cannot_replay_unknown_call(lab):
    lab.bind("read")
    source = lab.args["sources"][0]
    source["whole_file"] = False
    error = ModelResponseError("Lost response", code="provider_connection")
    assert run_review(lab, error).error.code == "service_unavailable"
    source["result_ref"] += "#/data/value/rows"
    assert run_review(lab, OUTCOME).error.code == "conflict"
    assert len(lab.requests) == 1
    lab.args["question"] = "Which rows are present?"
    result = run_review(lab, OUTCOME)
    assert result.data["value"]["sources"][0]["original_ref"] == source["result_ref"]
    assert len(lab.requests) == 2


def test_different_bytes_beyond_visible_preview_remain_distinct(lab, action_lab):
    lab.bind("trial")
    lab.args["allow_calculation"] = True
    for value in (1, 2):
        item = upload(action_lab, "key,x\n" + "a,1\n" * 2100 + f"b,{value}\n", f"{value}.csv")
        read = lab.host.call(lab.ctx, "research.files", {"file_id": item["id"]})
        lab.args["sources"] = [{"result_ref": read.result_ref, "whole_file": True}]
        assert run_review(lab, OUTCOME).status == "ok"
    assert lab.requests[0]["input"] == lab.requests[1]["input"]


def test_same_bytes_with_different_row_scopes_keep_their_order(lab, action_lab):
    lab.bind("read")
    item = upload(action_lab, "key,x\na,1\na,1\n", "repeated.csv")
    read = lab.host.call(lab.ctx, "research.files", {"file_id": item["id"]})
    selections = [{"result_ref": f"{read.result_ref}#/data/value/rows/{n}"} for n in (0, 1)]
    for order in (selections, selections[::-1]):
        lab.args["sources"] = order
        record = run_review(lab, OUTCOME).data["value"]
        assert [r["original_ref"] for r in record["sources"]] == [s["result_ref"] for s in order]
    assert len(lab.requests) == 2
