"""Small identity-only fixtures: never run computations or open scientific artifacts."""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from grammosaic.app.accounts import records as account_records  # noqa: F401
from grammosaic.app.storage import PreparationRow, RelationshipJobRow, RelationshipResultRow
from grammosaic.data.measurements.models import Adoption, ContentReference, ExecutionInput
from grammosaic.data.measurements.store import adoption_reference
from grammosaic.research import judgment_dependencies as dependencies


@pytest.fixture
def saved(monkeypatch):
    engine = create_engine("sqlite://")
    for table in (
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
