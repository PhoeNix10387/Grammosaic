from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.accounts.service import AuthService
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskStore
from grammosaic.assistant.tasks.surrogate_threads import (
    ResearchThreadBinding,
    ResearchThreadClaimRejected,
)
from grammosaic.config import ResourceConfig
from grammosaic.data.variables.catalog import FoundationCatalog
from grammosaic.platform.database import Base, Database
from grammosaic.research.workbench.state import CreateResearch
from grammosaic.research.workspace import ResearchService
from grammosaic.storage.workspace import TABLES, TaskRow


@pytest.fixture
def store(tmp_path):
    config = ResourceConfig(runtime_root=tmp_path)
    db = Database(config.database_url)
    initialize_accounts(db)
    Base.metadata.create_all(db.engine, tables=TABLES)
    auth = AuthService(db, session_lifetime_hours=1)
    auth.register("alice", "isolated-password")
    auth.register("bob", "isolated-password")
    service = ResearchService(db, FoundationCatalog(config.research_data_root))
    yield TaskStore(service, config)
    db.dispose()


def create_research(store, owner):
    return store.service.command(
        owner, "create", CreateResearch(operation_id=str(uuid4()), template="blank")
    )["id"]


def start(store, owner, research_id, parent=None):
    return store.command(
        owner, research_id, "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=store.service.get(owner, research_id)["version"],
            question="Read the study",
            parent_id=parent and parent["id"],
        ),
    )


def set_status(store, task, status):
    with store.database.session() as session:
        session.get(TaskRow, task["id"]).status = status
        session.commit()


def binding(store, owner, task):
    return ResearchThreadBinding(
        store.database, owner, task["research_id"], task["id"], task["generation"],
        cwd=store.config.runtime_root / "codex-surrogate",
    )


def test_surrogate_thread_follows_real_start_and_only_one_branch_claims_it(store):
    study = create_research(store, "alice")
    parent = start(store, "alice", study)
    set_status(store, parent, "running")
    root = binding(store, "alice", parent)
    assert root.claim() is None
    catalog = {"definitions": {"read": "hash", "save": "other"}, "available": ["read"]}
    root.save("parent-thread", prompt_state={"study": "fingerprint"}, tool_catalog=catalog)
    set_status(store, parent, "succeeded")
    siblings = [start(store, "alice", study, parent) for _ in range(2)]
    for sibling in siblings:
        set_status(store, sibling, "running")
    branches = [binding(store, "alice", child) for child in siblings]
    with ThreadPoolExecutor(max_workers=2) as executor:
        claimed = list(executor.map(lambda branch: branch.claim(), branches))
    assert claimed.count("parent-thread") == 1
    winner = claimed.index("parent-thread")
    assert branches[winner].prompt_state == {"study": "fingerprint"}
    assert branches[winner].tool_catalog == catalog
    assert branches[1 - winner].prompt_state == {}
    assert branches[1 - winner].tool_catalog is None
    branches[winner].save("replacement-for-lost-thread")
    branches[1 - winner].save("independent-thread")
    duplicate = binding(store, "alice", siblings[winner])
    with pytest.raises(ResearchThreadClaimRejected, match="already claimed"):
        duplicate.claim()
    duplicate.save("duplicate-thread")
    expected_threads = ["independent-thread", "independent-thread"]
    expected_threads[winner] = "replacement-for-lost-thread"
    for sibling, expected in zip(siblings, expected_threads, strict=True):
        set_status(store, sibling, "succeeded")
        followup = start(store, "alice", study, sibling)
        set_status(store, followup, "running")
        assert binding(store, "alice", followup).claim() == expected


def test_surrogate_thread_retry_cancellation_and_duplicate_claim_are_isolated(store):
    study = create_research(store, "alice")
    parent = start(store, "alice", study)
    set_status(store, parent, "running")
    parent_binding = binding(store, "alice", parent)
    assert parent_binding.claim() is None
    parent_binding.save("parent")
    set_status(store, parent, "succeeded")

    child = start(store, "alice", study, parent)
    set_status(store, child, "running")
    original = binding(store, "alice", child)
    assert original.claim() == "parent"
    duplicate = binding(store, "alice", child)
    with pytest.raises(ResearchThreadClaimRejected, match="already claimed"):
        duplicate.claim()
    stopped = store.command(
        "alice", study, "stop",
        TaskCommand(operation_id=str(uuid4()), expected_version=child["version"]),
        child["id"],
    )
    with pytest.raises(ResearchThreadClaimRejected, match="no longer active"):
        binding(store, "alice", child).claim()
    retry = store.command(
        "alice", study, "continue",
        TaskCommand(operation_id=str(uuid4()), expected_version=stopped["version"]),
        child["id"],
    )
    set_status(store, retry, "running")
    restarted = binding(store, "alice", retry)
    assert restarted.claim() is None
    restarted.save("retry")
    original.save("late")
    duplicate.save("duplicate")
    set_status(store, retry, "succeeded")
    followup = start(store, "alice", study, retry)
    set_status(store, followup, "running")
    assert binding(store, "alice", followup).claim() == "retry"


def test_interjection_borrows_cursor_then_returns_updated_tools_and_addresses(store):
    study = create_research(store, "alice")
    parent = start(store, "alice", study)
    set_status(store, parent, "running")
    original = binding(store, "alice", parent)
    assert original.claim() is None
    original.save("word-order", prompt_state={"addresses": {"table": "first"}})
    original.lending(True)
    for label in ("second", "third"):
        question = start(store, "alice", study, parent)
        set_status(store, question, "running")
        reader = binding(store, "alice", question)
        assert reader.claim() == "word-order"
        reader.save("word-order", prompt_state={"addresses": {"table": label}},
                    tool_catalog={"definitions": {"tables": label}, "available": []})
        set_status(store, question, "succeeded")
    restored = original.lending(False)
    assert restored["prompt_state"]["addresses"] == {"table": "third"}
    assert restored["tool_catalog"] == {"definitions": {"tables": "third"}, "available": []}
    set_status(store, parent, "succeeded")
    separate_branch = start(store, "alice", study, question)
    set_status(store, separate_branch, "running")
    assert binding(store, "alice", separate_branch).claim() is None
    next_turn = start(store, "alice", study, parent)
    set_status(store, next_turn, "running")
    assert binding(store, "alice", next_turn).claim() == "word-order"


@pytest.mark.parametrize("restricted", ["borrower", "lender"])
def test_rewritten_task_cannot_share_a_full_discussion_cursor(store, restricted):
    study = create_research(store, "alice")
    parent = start(store, "alice", study)
    set_status(store, parent, "running")
    original = binding(store, "alice", parent)
    assert original.claim() is None
    original.save("full-scope", prompt_state={"addresses": {"table": "private"}})
    original.lending(True)
    child = start(store, "alice", study, parent)
    set_status(store, child, "running")
    with store.database.session() as session:
        affected = child if restricted == "borrower" else parent
        row = session.get(TaskRow, affected["id"])
        row.payload = {**row.payload, "withdrawn_from_generation": row.generation}
        session.commit()
    reader = binding(store, "alice", child)
    if restricted == "borrower":
        with pytest.raises(ResearchThreadClaimRejected):
            reader.claim()
        return
    assert reader.claim() is None and reader.prompt_state == {}
    reader.save("separate")
    assert original.lending(False)["thread_id"] == "full-scope"


def test_fulfilling_followup_is_the_only_successor_with_the_shared_thread(store):
    study = create_research(store, "alice")
    parent = start(store, "alice", study)
    set_status(store, parent, "running")
    original = binding(store, "alice", parent)
    assert original.claim() is None
    original.save("word-order")
    original.lending(True)
    question = start(store, "alice", study, parent)
    set_status(store, question, "running")
    reader = binding(store, "alice", question)
    assert reader.claim() == "word-order"
    reader.save("word-order")
    assert store.write(question["id"], 1, "result", {
        "disposition": "answer", "text": "The verified comparison.",
        "interrupted_work_disposition": "fulfilled",
    }, status="succeeded")

    old_branch = start(store, "alice", study, parent)
    set_status(store, old_branch, "running")
    assert binding(store, "alice", old_branch).claim() is None
    set_status(store, old_branch, "succeeded")
    next_turn = start(store, "alice", study, question)
    set_status(store, next_turn, "running")
    assert binding(store, "alice", next_turn).claim() == "word-order"


@pytest.mark.parametrize("matching", [True, False])
def test_background_thread_only_transfers_to_the_exact_saved_origin(store, matching):
    study = create_research(store, "alice")
    parent = start(store, "alice", study)
    set_status(store, parent, "running")
    original = binding(store, "alice", parent)
    assert original.claim() is None
    original.save("waiting-for-run")
    set_status(store, parent, "succeeded")
    child = start(store, "alice", study, parent)
    set_status(store, child, "running")
    with store.database.session() as session:
        row = session.get(TaskRow, child["id"])
        origin = {"task_id": parent["id"], "generation": parent["generation"]}
        row.payload = {
            **row.payload, "origin": "host_continuation",
            "session_context": {"source": "host_continuation",
                                "continuation_from": {**origin, "reason": "background_work"}},
            "background_from": origin if matching else {**origin, "generation": 777},
        }
        session.commit()
    assert binding(store, "alice", child).claim() == ("waiting-for-run" if matching else None)


def test_surrogate_thread_rejects_other_research_and_owner(store):
    study = create_research(store, "alice")
    parent = start(store, "alice", study)
    set_status(store, parent, "running")
    original = binding(store, "alice", parent)
    assert original.claim() is None
    original.save("private")
    set_status(store, parent, "succeeded")

    for owner in ("alice", "bob"):
        other = create_research(store, owner)
        unrelated = start(store, owner, other)
        set_status(store, unrelated, "running")
        with store.database.session() as session:
            task = session.get(TaskRow, unrelated["id"])
            task.payload = {
                **task.payload,
                "parent_id": parent["id"],
                "session_context": {
                    "source": "user_request",
                    "continuation_from": {"reason": "start", "task_id": parent["id"]},
                },
            }
            session.commit()
        assert binding(store, owner, unrelated).claim() is None

    followup = start(store, "alice", study, parent)
    set_status(store, followup, "running")
    with pytest.raises(ResearchThreadClaimRejected, match="no longer active"):
        binding(store, "bob", followup).claim()
    assert binding(store, "alice", followup).claim() == "private"


def test_surrogate_thread_does_not_transfer_from_another_owner_within_research(store):
    study = create_research(store, "alice")
    parent = start(store, "alice", study)
    set_status(store, parent, "running")
    parent_binding = binding(store, "alice", parent)
    assert parent_binding.claim() is None
    parent_binding.save("private")
    set_status(store, parent, "succeeded")
    followup = start(store, "alice", study, parent)
    set_status(store, followup, "running")
    with store.database.session() as session:
        task = session.get(TaskRow, parent["id"])
        task.payload = {**task.payload, "owner": "bob"}
        session.commit()
    assert binding(store, "alice", followup).claim() is None


def test_surrogate_thread_does_not_transfer_to_retry_before_first_model_request(store):
    study = create_research(store, "alice")
    parent = start(store, "alice", study)
    set_status(store, parent, "running")
    original = binding(store, "alice", parent)
    assert original.claim() is None
    original.save("parent")
    set_status(store, parent, "succeeded")

    failed = start(store, "alice", study, parent)
    set_status(store, failed, "failed")
    retry = store.command(
        "alice", study, "continue",
        TaskCommand(operation_id=str(uuid4()), expected_version=failed["version"]),
        failed["id"],
    )
    set_status(store, retry, "running")
    assert binding(store, "alice", retry).claim() is None

    followup = start(store, "alice", study, parent)
    set_status(store, followup, "running")
    assert binding(store, "alice", followup).claim() == "parent"


def test_waiting_branch_cannot_take_parent_cursor_from_a_later_attempt(store):
    study = create_research(store, "alice")
    original = start(store, "alice", study)
    set_status(store, original, "waiting_for_input")
    child = start(store, "alice", study, original)
    # A different window continues the parent while the child is still queued.
    successor = store.command(
        "alice", study, "continue",
        TaskCommand(operation_id=str(uuid4()), expected_version=original["version"]),
        original["id"],
    )
    set_status(store, successor, "running")
    resumed = binding(store, "alice", successor)
    assert resumed.claim() is None
    resumed.save("private-to-resumed-question")
    set_status(store, successor, "succeeded")
    set_status(store, child, "running")
    assert binding(store, "alice", child).claim() is None
    current = start(store, "alice", study, successor)
    set_status(store, current, "running")
    assert binding(store, "alice", current).claim() == "private-to-resumed-question"


@pytest.mark.parametrize("claim_first", [False, True])
def test_formal_reply_and_queued_sibling_cannot_both_acquire_waiting_thread(store, claim_first):
    study = create_research(store, "alice")
    original = start(store, "alice", study)
    set_status(store, original, "running")
    first = binding(store, "alice", original)
    assert first.claim() is None
    first.save("original", prompt_state={"compacted": True}, tool_catalog={})
    set_status(store, original, "waiting_for_input")
    sibling = start(store, "alice", study, original)
    set_status(store, sibling, "running")
    branch = binding(store, "alice", sibling)
    if claim_first:
        assert branch.claim() == "original"
    command = TaskCommand(
        operation_id=str(uuid4()), expected_version=original["version"], reply="Only X"
    )
    answer = store.command("alice", study, "reply", command, original["id"])
    assert store.command("alice", study, "reply", command, original["id"]) == answer
    set_status(store, answer, "running")
    first.save("late", prompt_state={"old": True})
    if not claim_first:
        assert branch.claim() is None
    resumed = binding(store, "alice", answer)
    assert resumed.claim() == (None if claim_first else "original")
    assert resumed.prompt_state == ({} if claim_first else {"compacted": True})
    with pytest.raises(ResearchThreadClaimRejected):
        binding(store, "alice", answer).claim()


@pytest.mark.parametrize("waiting", [True, False])
@pytest.mark.parametrize("finish", ["stopped", "failed", "continued"])
def test_only_a_settled_side_question_returns_its_thread(store, waiting, finish):
    from grammosaic.storage.workspace import TaskThreadRow

    study = create_research(store, "alice")
    parent = start(store, "alice", study)
    set_status(store, parent, "running")
    original = binding(store, "alice", parent)
    assert original.claim() is None
    original.save("shared", prompt_state={"addresses": {"table": "before"}})
    if waiting:
        assert store.write(parent["id"], 1, "result", {
            "disposition": "wait_background", "text": "Checking the source.",
            "delivery": {"status": "blocked", "items": [
                {"id": "pending:first", "state": "blocked", "description": "Still running."},
            ]},
        }, status="succeeded")
    else:
        original.lending(True)
    question = start(store, "alice", study, parent)
    set_status(store, question, "running")
    reader = binding(store, "alice", question)
    assert reader.claim() == "shared"
    reader.save("shared", prompt_state={"addresses": {"table": "after"}})
    if finish == "continued":
        assert store.write(question["id"], 1, "result", {
            "disposition": "answer", "text": "The selected row was checked.",
            "interrupted_work_disposition": "continue",
        }, status="succeeded")
    else:
        if finish == "stopped":
            store.command(
                "alice", study, "stop",
                TaskCommand(operation_id=str(uuid4()), expected_version=question["version"]),
                question["id"],
            )
        else:
            assert store.write(
                question["id"], 1, "error", {"message": "Interrupted."}, status="failed",
            )
        reader.save("too-late")
    with store.database.session() as session:
        source = session.get(TaskThreadRow, parent["id"])
        if finish == "continued":
            assert source.thread_id == "shared"
            assert source.prompt_state["addresses"]["table"] == "after"
        else:
            assert source.thread_id is None and not source.prompt_state
