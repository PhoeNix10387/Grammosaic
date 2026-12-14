"""Small identity-only fixtures: never run computations or open scientific artifacts."""

from collections import Counter
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from grammosaic.app.accounts import records as account_records  # noqa: F401
from grammosaic.app.storage import (
    CodeRunRow,
    PreparationRow,
    RelationshipJobRow,
    RelationshipResultRow,
)
from grammosaic.data.measurements.models import Adoption, ContentReference, ExecutionInput
from grammosaic.data.measurements.store import adoption_reference
from grammosaic.research import judgment_dependencies as dependencies


@pytest.fixture
def saved(monkeypatch):
    engine = create_engine("sqlite://")
    for table in (
        CodeRunRow.__table__,
        PreparationRow.__table__,
        RelationshipJobRow.__table__,
        RelationshipResultRow.__table__,
    ):
        table.create(engine)
    adoption = Adoption(
        research_id="r", material_id="m", measurement=ContentReference(id="v", digest="a" * 64)
    )
    execution = ExecutionInput(research_id="r", execution_id="p", materials=[adoption])
    ref = adoption_reference(adoption)

    def adoption_content(research_id, reference):
        if research_id != "r" or reference != ref:
            raise KeyError("No adoption in requested research")
        return adoption

    monkeypatch.setattr(
        dependencies,
        "store_for",
        lambda session: SimpleNamespace(
            adoption_content=adoption_content,
            execution_input=lambda research_id, identity: execution,
        ),
    )
    with Session(engine) as session:
        session.add(
            PreparationRow(
                id="p",
                research_id="r",
                owner_id="o",
                status="ready",
                generation=1,
                payload={"input": {"execution_input": execution.model_dump(mode="json")}},
                binding={},
            )
        )
        session.add(
            RelationshipJobRow(
                id="j",
                research_id="r",
                plan_id="plan",
                kind="run",
                status="ready",
                generation=1,
                payload={"input_id": "input", "content_result_id": "content"},
                binding={"plan": {"preparation": {"source_preparation_id": "p"}}},
            )
        )
        session.add(
            RelationshipResultRow(id="res", run_id="j", payload={"large_table": "must not read"})
        )
        session.commit()
        yield session, SimpleNamespace(id="r", owner_id="o"), ref


def test_original_frozen_preparation_and_result(saved):
    session, research, ref = saved
    entry = {
        "targets": [{"kind": "preparation", "id": "p"}],
        "bindings": [
            {
                "analysis_result": "res",
                "analysis_input_id": "input",
                "analysis_content_result_id": "content",
            }
        ],
    }
    resolved = dependencies.resolve_material_dependencies(session, research, entry)
    assert [d["adoption"] for d in resolved] == [ref.model_dump()]
    assert resolved[0]["aspects"] == list(dependencies.ASPECTS)
    assert "included_codes" in resolved[0]["aspects"]
    # Current material selection is intentionally unrelated to the frozen input.
    research.payload = {"materials": [{"id": "m", "adoption": {"id": "m", "digest": "b" * 64}}]}
    assert dependencies.resolve_material_dependencies(session, research, entry) == resolved


def test_material_target_does_not_infer_current_reading(saved):
    session, research, _ = saved
    assert (
        dependencies.resolve_material_dependencies(
            session, research, {"targets": [{"kind": "material", "id": "m"}]}
        )
        == []
    )


def test_other_owner_preparation_does_not_establish_dependency(saved):
    session, research, _ = saved
    research.owner_id = "other"
    assert (
        dependencies.resolve_material_dependencies(
            session, research, {"targets": [{"kind": "preparation", "id": "p"}]}
        )
        == []
    )


def test_explicit_reference_requires_same_research_and_exact_saved_content(saved):
    session, _, ref = saved
    value = {"adoption": ref.model_dump(), "aspects": ["scope"], "reason": "Scope of this claim"}
    assert dependencies.validate_dependencies(session, "r", [value]) == [value]
    with pytest.raises(KeyError):
        dependencies.validate_dependencies(session, "other", [value])
    with pytest.raises(ValueError):
        dependencies.validate_dependencies(session, "r", [{**value, "aspects": ["invented"]}])


def test_binding_mismatch_is_rejected(saved):
    session, research, _ = saved
    with pytest.raises(ValueError, match="identity"):
        dependencies.resolve_material_dependencies(
            session,
            research,
            {"bindings": [{"analysis_result": "res", "analysis_input_id": "wrong"}]},
        )


def test_missing_frozen_execution_does_not_guess_from_current_material(saved, monkeypatch):
    session, research, _ = saved
    original = dependencies.store_for(session)

    def missing(*args):
        raise KeyError("Legacy preparation has no saved execution")

    monkeypatch.setattr(
        dependencies,
        "store_for",
        lambda session: SimpleNamespace(
            adoption_content=original.adoption_content, execution_input=missing
        ),
    )
    assert (
        dependencies.resolve_material_dependencies(
            session, research, {"targets": [{"kind": "preparation", "id": "p"}]}
        )
        == []
    )


def test_unrelated_nested_payload_is_not_evidence(saved):
    session, research, ref = saved
    entry = {
        "operation": {"tool": {"execution_input": {"materials": [{"adoption": ref.model_dump()}]}}}
    }
    assert dependencies.resolve_material_dependencies(session, research, entry) == []


def test_shared_frozen_reads_keep_individual_bindings_and_aspects(saved, monkeypatch):
    session, research, ref = saved
    store = dependencies.store_for(session)
    reads = Counter()

    def count_reads(method):
        def read(*args):
            reads[method] += 1
            return getattr(store, method)(*args)

        return read

    monkeypatch.setattr(
        dependencies,
        "store_for",
        lambda _session: SimpleNamespace(
            adoption_content=count_reads("adoption_content"),
            execution_input=count_reads("execution_input"),
        ),
    )

    binding = {"analysis_result": "res", "analysis_input_id": "input"}
    explicit = {"adoption": ref.model_dump(), "aspects": ["scope"], "reason": "Restricted claim"}
    originals = [
        {"record_type": "finding", "bindings": [binding]},
        {
            "record_type": "finding",
            "bindings": [binding],
            "material_dependencies": [explicit],
        },
        {
            "record_type": "finding",
            "bindings": [{**binding, "analysis_input_id": "other input"}],
        },
    ]
    projected = dependencies.enrich_dependencies(session, research, [dict(e) for e in originals])
    assert projected[0]["material_dependencies"][0]["aspects"] == list(dependencies.ASPECTS)
    assert projected[1]["material_dependencies"] == [explicit]
    assert projected[2]["status"] == "needs_review"
    assert "saved analysis identity" in projected[2]["review_reasons"][0]
    assert reads == {"adoption_content": 1, "execution_input": 1}

    dependencies.enrich_dependencies(session, research, [dict(originals[0])])
    assert reads == {"adoption_content": 2, "execution_input": 2}


@pytest.mark.parametrize("status,expected_reads", [("running", 2), ("succeeded", 1)])
def test_shared_code_reads_only_reuse_finished_successes(saved, status, expected_reads):
    session, research, ref = saved
    session.add(
        CodeRunRow(
            id="c",
            research_id=research.id,
            operation_id="create",
            payload={
                "status": status,
                "science_choices": {"calculation_inputs": [{"name": "read", "output": "stdout"}]},
                "resolved_files": [
                    {
                        "name": "read",
                        "kind": "observations",
                        "provenance": {"materials": [{"adoption": ref.model_dump()}]},
                    }
                ],
            },
        )
    )
    session.flush()
    code_queries = []

    def count(_conn, _cursor, statement, _args, _context, _many):
        if "FROM workspace_code_runs" in statement:
            code_queries.append(statement)

    entries = [
        {"record_type": "finding", "evidence_objects": [{"kind": "code", "id": "c"}]} for _ in range(2)
    ]
    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        dependencies.enrich_dependencies(session, research, entries)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(code_queries) == expected_reads
    assert entries[0]["material_dependencies"] == entries[1]["material_dependencies"]
    if status == "succeeded":
        assert entries[0]["material_dependencies"][0]["aspects"] == ["measurement", "interpretations"]
    else:
        assert entries[0]["material_dependencies"] == []


def test_finding_projection_batches_only_cited_successful_runs_in_this_research(saved):
    session, research, ref = saved
    for identity in ("a", "b", "foreign", "uncited", "pending"):
        session.add(CodeRunRow(
            id=identity,
            research_id="another" if identity == "foreign" else research.id,
            operation_id=f"create-{identity}",
            payload={
                "status": "running" if identity == "pending" else "succeeded",
                "science_choices": {"calculation_inputs": [{"name": "read", "output": "stdout"}]},
                "resolved_files": [{
                    "name": "read",
                    "kind": "observations" if identity == "a" else "materials",
                    "provenance": {"materials": [{"adoption": ref.model_dump()}]},
                }],
            },
        ))
    session.flush()

    def finding(identity):
        return {"record_type": "finding", "evidence_objects": [{"kind": "code", "id": identity}]}

    queries = []

    def count(_conn, _cursor, statement, params, _context, _many):
        if "FROM workspace_code_runs" in statement:
            queries.append(params)

    entries = [
        finding("b"), finding("a"), finding("b"), {**finding("uncited"), "record_type": "note"},
    ]
    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        dependencies.enrich_dependencies(session, research, entries)
        assert len(queries) == 1
        assert "uncited" not in queries[0]
        assert entries[0]["material_dependencies"] == entries[2]["material_dependencies"]
        assert entries[0]["material_dependencies"][0]["aspects"] == list(dependencies.ASPECTS)
        assert entries[1]["material_dependencies"][0]["aspects"] == [
            "measurement", "interpretations",
        ]
        queries.clear()
        mixed = [finding("a"), finding("foreign"), finding("pending"), finding("pending")]
        dependencies.enrich_dependencies(session, research, mixed)
        assert mixed[1]["material_dependencies"] == []
        assert len([args for args in queries if "pending" in args and "a" not in args]) == 2
    finally:
        event.remove(engine, "before_cursor_execute", count)


def test_exact_output_use_does_not_spread_to_other_products_or_unread_mounts(saved):
    session, research, ref = saved
    session.add(CodeRunRow(id="c", research_id=research.id, operation_id="declare", payload={
        "status": "succeeded",
        "resolved_files": [
            {"kind": "materials", "name": "chosen", "provenance": {"materials": [{"adoption": ref.model_dump()}]}},
            {"kind": "materials", "name": "unused", "provenance": {"materials": [{"adoption": {"id":"unrelated"}}]}},
        ],
        "artifacts": [{"name":"first.csv"}, {"name":"second.csv"}],
        "science_choices": {"calculation_inputs":[{"name":"chosen","output":"first.csv"}]},
    }))
    session.flush()
    def finding(file):
        source = {"kind":"code", "id":"c", "artifact_name":file}
        return {"record_type":"finding","targets":[{"kind":"code", "id":"c"}],"evidence_objects":[source]}

    first, other, discussion = finding("first.csv"), finding("second.csv"), finding("first.csv")
    discussion["evidence_objects"] = []
    dependencies.enrich_dependencies(session, research, [first, other, discussion])
    assert [item["adoption"] for item in first["material_dependencies"]] == [ref.model_dump()]
    assert not first.get("review_reasons")
    assert other["material_dependencies"] == discussion["material_dependencies"] == []
