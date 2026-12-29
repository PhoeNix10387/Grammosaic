"""Discover cited saved objects while preserving the scope of each judgment."""

from grammosaic.research import records
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.storage.workspace import (
    ArtifactRow,
    CodeRunRow,
    MemoryRow,
    ResearchRecord,
    TaskRow,
)
from tests.fixtures.assistant.tools import begin, create
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def task(session, research_id, identity, claims=()):
    session.add(TaskRow(
        id=identity, research_id=research_id, kind="assistant", status="succeeded",
        version=1, generation=1,
        payload={"result": {"claims": [
            {"text": title, "basis": "program_fact", "evidence_refs": references}
            for title, references in claims
        ]}},
    ))
    session.flush()


def numerical_result(session, research_id, identity):
    session.add(
        CodeRunRow(
            id=identity,
            research_id=research_id,
            operation_id=identity,
            payload={"status": "succeeded", "artifacts": [{"name": "table.json"}]},
        )
    )
    session.flush()
def receipt(session, task_id, research_id, ref, tool, *, input=None, value=None, status="ok"):
    session.add(
        ArtifactRow(
            task_id=task_id,
            ref=ref,
            payload={
                "tool": tool,
                "status": status,
                "research_id": research_id,
                "result_ref": ref,
                "input": input or {},
                "data": {"value": value},
            },
        )
    )


def result_receipt(session, task_id, research_id, ref, result_id, *, status="ok"):
    receipt(
        session,
        task_id,
        research_id,
        ref,
        "code.artifact",
        status=status,
        input={"run_id": result_id, "name": "table.json", "pointer": "/parameters"},
        value={
            "run_id": result_id,
            "name": "table.json",
            "pointer": "/parameters",
            "part": [{"estimate": 7, "a/b": 8}],
            "new_computation": {"estimate": 0},
        },
    )


def wrapped(session, task_id, research_id, ref, original, value):
    receipt(
        session, task_id, research_id, ref, "evidence.result",
        input={"result_ref": original}, value=value,
    )


def judgments(session, research_id, *, object_ids=None):
    from sqlalchemy import select

    for turn in session.scalars(select(TaskRow).where(TaskRow.research_id == research_id)):
        index = records.task_citation_index(session, research_id, turn.id, turn.payload["result"])
        turn.payload = {**turn.payload, **index}
    session.flush()
    entries = records.read_records(session, session.get(ResearchRecord, research_id))
    assert all(not item.evidence_objects for item in entries)
    records.project_evidence_objects(session, research_id, entries, object_ids=object_ids)
    return {item.content: item for item in entries}


def test_result_discovery_follows_only_the_cited_wrappers_and_preserves_claim_scope(tools):
    ctx = begin(tools)
    with tools.service.database.session() as session:
        for identity in ("first-result", "other-result"):
            numerical_result(session, ctx.research_id, identity)
        alias = "result:task-local"
        earlier_wrapper = "result:" + "a" * 64
        task(session, ctx.research_id, "original-turn")
        task(
            session,
            ctx.research_id,
            "later-turn",
            [
                (
                    "Exact result",
                    [
                        earlier_wrapper + "#/data/value/0/a~1b",
                        "outer#/data/value",
                        alias + "#/data/value/part/0/estimate",
                    ],
                ),
                ("Request only", [alias + "#/input/run_id"]),
                ("Metadata only", [alias + "#/data/value/name"]),
                ("Unrecognized result field", [alias + "#/data/value/new_computation/estimate"]),
                ("Wrapper metadata only", [earlier_wrapper + "#/input/result_ref"]),
                ("Receipt data envelope", [earlier_wrapper + "#/data"]),
                ("Wrong wrapper pointer", [earlier_wrapper + "#/data/value/9"]),
                ("Wrong original pointer", ["wrong-original"]),
                ("Unread", ["result:original-turn-only"]),
            ],
        )
        result_receipt(session, "original-turn", ctx.research_id, alias, "first-result")
        result_receipt(session, "later-turn", ctx.research_id, alias, "other-result")
        result_receipt(
            session, "original-turn", ctx.research_id, "result:original-turn-only", "first-result"
        )
        wrapped(
            session,
            "original-turn",
            ctx.research_id,
            earlier_wrapper,
            alias + "#/data/value/part",
            [{"estimate": 7, "a/b": 8}],
        )
        wrapped(session, "later-turn", ctx.research_id, "outer",
                earlier_wrapper + "#/data/value/0/estimate", 7)
        wrapped(
            session,
            "later-turn",
            ctx.research_id,
            "wrong-original",
            alias + "#/data/value/part/1",
            {"estimate": 99},
        )
        session.flush()
        entries = judgments(session, ctx.research_id)
        exact = entries.pop("Exact result")
        assert [(item.kind, item.id, item.pointer) for item in exact.evidence_objects] == [
            ("code", "first-result", "/parameters/0/a~1b"),
            ("code", "first-result", "/parameters/0/estimate"),
            ("code", "other-result", "/parameters/0/estimate"),
        ]
        assert exact.evidence_refs[0] == earlier_wrapper + "#/data/value/0/a~1b"
        assert not exact.targets
        new_field = entries.pop("Unrecognized result field")
        assert not new_field.evidence_objects
        envelope = entries.pop("Receipt data envelope")
        assert [target.id for target in envelope.evidence_objects] == ["first-result"]
        assert not {k: v.evidence_objects for k, v in entries.items() if v.evidence_objects}
        scoped = judgments(session, ctx.research_id, object_ids={"first-result"})
        assert [target.id for target in scoped["Exact result"].evidence_objects] == ["first-result", "first-result"]
        assert not scoped["Unrecognized result field"].evidence_objects


def test_enumeration_omits_derived_fields_and_exact_read_queries_one_entry(tools, monkeypatch):
    ctx = begin(tools)
    with tools.service.database.session() as session:
        numerical_result(session, ctx.research_id, "first-result")
        numerical_result(session, ctx.research_id, "other-result")
        task(session, ctx.research_id, "first-turn")
        task(session, ctx.research_id, "other-turn")
        result_receipt(session, "first-turn", ctx.research_id, "shared-alias", "first-result")
        result_receipt(session, "other-turn", ctx.research_id, "shared-alias", "other-result")
        for revision, (identity, source_task, prior) in enumerate(
            (("original", "first-turn", None), ("correction", "other-turn", "original")), 1
        ):
            original = MemoryEntry(
                id=identity,
                kind="evidence",
                record_type="finding",
                text=identity,
                source_task=source_task,
                supersedes=prior,
                evidence_refs=["shared-alias"],
                evidence_objects=[
                    {"kind": "code", "artifact_name": "table.json", "id": "stale-snapshot"}
                ],
            )
            session.add(MemoryRow(
                id=identity, research_id=ctx.research_id, revision=revision,
                payload=original.model_dump(mode="json"),
            ))
        session.commit()

    def unexpected(*args, **kwargs):
        raise AssertionError("Reading a judgment must not reindex its sources")

    monkeypatch.setattr(records, "task_citation_index", unexpected)
    # A local alias without a sealed location is not sufficient to infer a
    # durable judgment's source. A later turn can use that alias differently.
    with tools.service.database.session() as session:
        row = session.get(MemoryRow, "original")
        row.payload = {
            **row.payload,
            "cited_locations": [
                {"kind": "code", "artifact_name": "table.json", "id": "first-result"}
            ],
        }
        session.commit()
    item = records.read(tools.service, ctx.owner, ctx.research_id, "original")
    assert [target.id for target in item.evidence_objects] == ["first-result"]
    correction = records.read(tools.service, ctx.owner, ctx.research_id, "correction")
    assert all(t.id != "other-result" for t in correction.evidence_objects)
    with tools.service.database.session() as session:
        cited = records.read_selected_records(
            session, session.get(ResearchRecord, ctx.research_id), {"original", "correction"}
        )
    assert cited == {"original": item, "correction": correction}


def test_discovery_rejects_other_studies_failed_or_inconsistent_receipts_and_cycles(tools):
    ctx = begin(tools)
    foreign = create(tools, "bob")["id"]
    with tools.service.database.session() as session:
        numerical_result(session, ctx.research_id, "owned")
        numerical_result(session, foreign, "foreign")
        hash_ref = "result:" + "f" * 64
        duplicate_ref = "result:" + "c" * 64
        task(session, foreign, "foreign-turn")
        task(session, ctx.research_id, "other-owned-turn")
        task(
            session,
            ctx.research_id,
            "reader",
            [
                ("Foreign receipt", [hash_ref]),
                ("Foreign result", ["foreign-handle"]),
                ("Wrong envelope", ["wrong-envelope"]),
                ("Mismatched identity", ["mismatch"]),
                ("Failed receipt", ["failure"]),
                ("Local failure cannot fall back", [duplicate_ref]),
                ("Cyclic wrappers", ["cycle-a"]),
                ("Saved workspace only", ["comparison"]),
            ],
        )
        result_receipt(session, "foreign-turn", foreign, hash_ref, "foreign")
        result_receipt(session, "reader", ctx.research_id, "foreign-handle", "foreign")
        result_receipt(session, "reader", foreign, "wrong-envelope", "owned")
        receipt(
            session,
            "reader",
            ctx.research_id,
            "mismatch",
            "code.artifact",
            input={"run_id": "foreign", "name": "table.json"},
            value={"run_id": "owned", "name": "table.json", "content": "saved"},
        )
        result_receipt(session, "reader", ctx.research_id, "failure", "owned", status="error")
        result_receipt(session, "reader", ctx.research_id, duplicate_ref, "owned", status="error")
        result_receipt(session, "other-owned-turn", ctx.research_id, duplicate_ref, "owned")
        wrapped(session, "reader", ctx.research_id, "cycle-a", "cycle-b", {})
        wrapped(session, "reader", ctx.research_id, "cycle-b", "cycle-a", {})
        receipt(
            session,
            "reader",
            ctx.research_id,
            "comparison",
            "workspace.read",
            input={},
            value={"analysis_id": "owned"},
        )
        session.flush()
        entries = judgments(session, ctx.research_id)
        [observation] = entries.pop("Saved workspace only").evidence_objects
        assert observation.kind == "observation" and observation.id == "comparison"
        assert not {k: v.evidence_objects for k, v in entries.items() if v.evidence_objects}


def test_code_discovery_keeps_stdout_on_its_run_and_exact_artifact_name(tools):
    ctx = begin(tools)
    with tools.service.database.session() as session:
        session.add(CodeRunRow(
            id="run", research_id=ctx.research_id, operation_id="code-operation",
            payload={"status": "succeeded", "artifacts": [{"name": "table.json"}]},
        ))
        task(session, ctx.research_id, "reader", [
            ("Range from stdout", ["stdout", "read#/data/value/stdout"]),
            ("Exact output file", ["artifact#/data/value/fields/result"]),
            ("File request", ["artifact#/input/name", "artifact#/data/value/name"]),
            ("Missing artifact", ["missing"]),
            ("Failed original execution", ["failed-execution"]),
        ])
        receipt(session, "reader", ctx.research_id, "execution", "code.execute",
                value={"id": "run", "stdout": "7", "status": "succeeded"})
        receipt(session, "reader", ctx.research_id, "failed-execution", "code.execute",
                value={"id": "run", "stdout": "7", "status": "failed"})
        receipt(session, "reader", ctx.research_id, "read", "code.read",
                input={"run_id": "run"}, value={"id": "run", "stdout": "7"})
        wrapped(session, "reader", ctx.research_id, "stdout", "execution#/data/value/stdout", "7")
        for ref, name in (("artifact", "table.json"), ("missing", "unavailable.json")):
            receipt(session, "reader", ctx.research_id, ref, "code.artifact",
                    input={"run_id": "run", "name": name},
                    value={"run_id": "run", "name": name, "fields": {"result": 7}})
        session.flush()
        entries = judgments(session, ctx.research_id)
        stdout = entries.pop("Range from stdout").evidence_objects
        assert [(x.kind, x.id, x.artifact_name) for x in stdout] == [("code", "run", None)]
        artifact = entries.pop("Exact output file").evidence_objects
        assert [(x.kind, x.id, x.artifact_name) for x in artifact] == [
            ("code", "run", "table.json")
        ]
        assert not {k: v.evidence_objects for k, v in entries.items() if v.evidence_objects}
