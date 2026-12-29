"""Small identity-only fixtures: never run computations or open scientific artifacts."""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from grammosaic.data.measurements.models import Adoption, ContentReference
from grammosaic.data.measurements.store import adoption_reference
from grammosaic.research import judgment_dependencies as dependencies
from grammosaic.storage import accounts as account_records  # noqa: F401
from grammosaic.storage.workspace import (
    CodeRunRow,
)


@pytest.fixture
def saved(monkeypatch):
    engine = create_engine("sqlite://")
    for table in (
        CodeRunRow.__table__,
    ):
        table.create(engine)
    adoption = Adoption(
        research_id="r", material_id="m", measurement=ContentReference(id="v", digest="a" * 64)
    )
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
        ),
    )
    with Session(engine) as session:
        yield session, SimpleNamespace(id="r", owner_id="o"), ref


def test_material_target_does_not_infer_current_reading(saved):
    session, research, _ = saved
    assert (
        dependencies.resolve_material_dependencies(
            session, research, {"targets": [{"kind": "material", "id": "m"}]}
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


def test_unrelated_nested_payload_is_not_evidence(saved):
    session, research, ref = saved
    entry = {
        "operation": {"tool": {"execution_input": {"materials": [{"adoption": ref.model_dump()}]}}}
    }
    assert dependencies.resolve_material_dependencies(session, research, entry) == []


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
