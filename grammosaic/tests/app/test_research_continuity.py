"""Isolated owned persistence/navigation tests; no numerical or provider execution."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.accounts.records import UserRecord
from grammosaic.app.evidence.navigation import NavigationService
from grammosaic.app.evidence.navigation_contracts import NavigationRequest
from grammosaic.app.relationships.assistance import freeze_focus
from grammosaic.app.research.continuity import ContinuityService, preserve_view_continuity
from grammosaic.app.research.contracts.continuity import ResearchContinuity, SaveContinuity
from grammosaic.app.storage import (
    TABLES,
    ArtifactRow,
    PreparationRow,
    RelationshipPlanRow,
    RelationshipRevisionRow,
    ResearchRecord,
    RevisionRecord,
    TaskRow,
)
from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.modeling.methods.additive_contracts import CONTRACT
from grammosaic.platform.database import Base, Database
from grammosaic.research.workspace import ResearchService
from tests.fixtures.modeling.additive import reader_and_spec


@pytest.fixture
def owned(tmp_path):
    database = Database(f"sqlite+pysqlite:///{tmp_path / 'continuity.sqlite'}")
    initialize_accounts(database)
    Base.metadata.create_all(database.engine, tables=TABLES)
    research = ResearchService(database, SimpleNamespace())

    class Relationships:
        def validate_focus(self, session, owner, identity, view):
            research.owned(session, owner, identity)
            freeze_focus(session, identity, view)

    relationships = Relationships()
    tasks = TaskStore(research)
    navigation = NavigationService(research, tasks, relationships, SimpleNamespace())
    continuity = ContinuityService(research, relationships, navigation)
    _, current_spec = reader_and_spec(("nominal",))
    specification = current_spec.model_dump(mode="json")
    focus = {"analysis_contract": CONTRACT, "analysis_plan": "plan", "analysis_revision": 1}
    with database.session() as session:
        for owner in ("owner", "other"):
            session.add(
                UserRecord(
                    id=owner,
                    username=owner,
                    created_at=datetime.now(UTC),
                    registered_app_version="test",
                    password_algorithm="test",
                    password_rounds=1,
                    password_salt="test",
                    password_hash="test",
                )
            )
        session.flush()
        session.add(
            ResearchRecord(
                id="study",
                owner_id="owner",
                version=2,
                view_version=1,
                payload={"bag": [], "excluded_variables": [], "exploration": {}, "plans": []},
                view={},
                updated_at="test",
            )
        )
        session.flush()
        session.add(
            RevisionRecord(
                id="old-research",
                research_id="study",
                version=1,
                payload={
                    "research": {
                        "bag": [],
                    }
                },
            )
        )
        session.add(RelationshipPlanRow(id="plan", research_id="study", revision=2, payload={}))
        session.flush()
        session.add(
            RelationshipRevisionRow(
                plan_id="plan", revision=1, payload={"specification": specification}
            )
        )
        session.add(
            RelationshipRevisionRow(
                plan_id="plan", revision=2, payload={"specification": specification}
            )
        )
        session.add(
            TaskRow(
                id="task",
                research_id="study",
                kind="assistant",
                status="succeeded",
                version=1,
                generation=1,
                payload={
                    "input": {"id": "study", "view": {}},
                    "result": {
                        "plan_reviews": [
                            {
                                "plan_ref": "original",
                                "claims": [
                                    {
                                        "text": "original",
                                        "evidence_refs": ["original#/data/value/nested/a~1b"],
                                    }
                                ],
                            }
                        ]
                    },
                },
            )
        )
        session.add(
            PreparationRow(
                id="prepared",
                owner_id="owner",
                research_id="study",
                status="ready",
                generation=1,
                binding={},
                payload={
                    "preparation_id": "readable",
                    "source_preparation_id": "ordinary",
                    "catalog_context_id": "catalog",
                    "input": {
                        "bag": [],
                        "response_variable_id": "y",
                        "variables": ["y", "x"],
                    },
                },
            )
        )
        session.flush()
        artifact = {
            "result_ref": "original",
            "research_id": "study",
            "status": "ok",
            "tool": "analysis.plan",
            "input": {"plan_id": "plan"},
            "data": {
                "value": {
                    "plan": {
                        "id": "plan",
                        "revision": 1,
                        "research_id": "study",
                        "specification": specification,
                    },
                    "input_binding": None,
                    "nested": {"a/b": 3},
                }
            },
        }
        session.add(ArtifactRow(task_id="task", ref="original", payload=artifact))
        session.commit()
    yield database, continuity, navigation, focus
    database.dispose()


def save(continuity, value, version=1, operation=None):
    return continuity.save(
        "owner",
        "study",
        SaveContinuity(
            operation_id=operation or str(uuid4()),
            expected_view_version=version,
            continuity=value,
        ),
    )


def reading(focus):
    return ResearchContinuity.model_validate(
        {"reading": {"kind": "relationship", "mode": "plan", "focus": focus, "scroll": 23}}
    )


def test_reading_roundtrip_preserves_original_revision_without_content_change(owned):
    database, continuity, _, focus = owned
    value = reading(focus)
    result = save(continuity, value)
    assert result["value"] == value.model_dump(mode="json")
    assert continuity.read("owner", "study") == result
    with database.session() as session:
        research = session.get(ResearchRecord, "study")
        assert (research.version, research.view_version) == (2, 2)
        assert session.get(RelationshipPlanRow, "plan").revision == 2


def test_retry_receipt_and_cas_do_not_overwrite(owned):
    _, continuity, _, focus = owned
    operation = str(uuid4())
    first = save(continuity, reading(focus), operation=operation)
    assert save(continuity, reading(focus), operation=operation) == first
    with pytest.raises(ConflictError):
        save(continuity, ResearchContinuity(), operation=operation)
    with pytest.raises(ConflictError):
        save(continuity, ResearchContinuity())
    assert continuity.read("owner", "study")["value"] == first["value"]


def test_owner_method_and_missing_original_plan_rejected(owned):
    _, continuity, _, focus = owned
    with pytest.raises(NotFoundError):
        continuity.read("other", "study")
    with pytest.raises(ValidationError):
        reading({**focus, "analysis_contract": "unsupported-retired-method"})
    with pytest.raises(NotFoundError):
        save(continuity, reading({**focus, "analysis_plan": "absent"}))


def test_ordinary_view_omission_preserves_explicit_change_rejected(owned):
    _, continuity, _, focus = owned
    existing = {"continuity": save(continuity, reading(focus))["value"]}
    assert preserve_view_continuity(
        existing, {"continuity": None, "center": "source"}, continuity_explicit=False
    ) == {**existing, "center": "source"}
    with pytest.raises(ConflictError):
        preserve_view_continuity(existing, {"continuity": None}, continuity_explicit=True)
    assert preserve_view_continuity(existing, existing, continuity_explicit=True) == existing


def test_original_reference_uses_original_revision_and_pointer(owned):
    _, _, navigation, _ = owned
    result = navigation.resolve(
        "owner",
        "study",
        NavigationRequest(
            task_id="task",
            reference="original#/data/value/nested/a~1b",
        ),
    )
    assert result["status"] == "resolved"
    assert result["value"] == 3
    assert result["target"]["focus"]["analysis_revision"] == 1
    assert result["target"]["focus"]["analysis_contract"] == CONTRACT
    with pytest.raises(ConflictError):
        navigation.resolve(
            "owner", "study", NavigationRequest(task_id="task", reference="original#/a~2b")
        )
    with pytest.raises(ConflictError):
        navigation.resolve(
            "owner", "study", NavigationRequest(task_id="task", reference="original#/absent")
        )


def test_alias_unknown_and_ownership_precedes_reference(owned):
    _, _, navigation, _ = owned
    command = NavigationRequest(task_id="task", reference="E1")
    assert navigation.resolve("owner", "study", command)["reason"] == "unknown_alias_mapping"
    with pytest.raises(NotFoundError):
        navigation.resolve("other", "study", command)
    with pytest.raises(NotFoundError):
        navigation.resolve("owner", "study", NavigationRequest(task_id="absent", reference="E1"))


def test_interpretation_and_original_return_roundtrip(owned):
    _, continuity, navigation, focus = owned
    reading = {
        "kind": "interpretation",
        "task_id": "task",
        "pointer": "/result/plan_reviews/0/claims/0",
        "scroll": 42,
    }
    back = {"kind": "relationship", "focus": focus, "mode": "plan", "scroll": 17}
    value = ResearchContinuity.model_validate({"reading": reading, "return_to": back})
    result = save(continuity, value)
    assert result["value"]["reading"]["scroll"] == 42
    assert result["value"]["return_to"]["focus"]["analysis_revision"] == 1
    resolve = navigation.resolve(
        "owner",
        "study",
        NavigationRequest(
            task_id="task",
            reference="original",
            return_to=back,
        ),
    )
    assert resolve["return_to"] == result["value"]["return_to"]
    invalid = {**reading, "pointer": "/result/plan_reviews/0/claims/9"}
    with pytest.raises(ConflictError):
        save(continuity, ResearchContinuity.model_validate({"reading": invalid}), version=2)


def test_strict_continuity_and_incomplete_position_shapes():
    with pytest.raises(ValidationError):
        ResearchContinuity.model_validate({"arbitrary": {"authorization": True}})
    with pytest.raises(ValidationError):
        ResearchContinuity.model_validate(
            {
                "reading": {
                    "kind": "relationship",
                    "mode": "result",
                    "focus": {
                        "analysis_contract": CONTRACT,
                        "analysis_plan": "p",
                        "analysis_revision": 1,
                    },
                }
            }
        )


def test_snapshot_and_artifact_binding_cannot_be_reinterpreted(owned):
    database, _, navigation, _ = owned
    with database.session() as session:
        artifact = session.get(ArtifactRow, ("task", "original"))
        artifact.payload = {**artifact.payload, "research_id": "other-study"}
        session.commit()
    with pytest.raises(ConflictError):
        navigation.resolve(
            "owner", "study", NavigationRequest(task_id="task", reference="original")
        )
    with database.session() as session:
        artifact = session.get(ArtifactRow, ("task", "original"))
        artifact.payload = {
            **artifact.payload,
            "research_id": "study",
            "input": {"plan_id": "other"},
        }
        session.commit()
    with pytest.raises(ConflictError):
        navigation.resolve(
            "owner", "study", NavigationRequest(task_id="task", reference="original")
        )
    with database.session() as session:
        task = session.get(TaskRow, "task")
        task.payload = {**task.payload, "input": {**task.payload["input"], "id": "other-study"}}
        session.commit()
    with pytest.raises(ConflictError):
        navigation.resolve("owner", "study", NavigationRequest(task_id="task", reference="E1"))


def test_nested_interpretation_refs_are_checked_in_original_task(owned):
    database, continuity, _, _ = owned
    with database.session() as session:
        task = session.get(TaskRow, "task")
        task.payload = {
            **task.payload,
            "result": {
                "plan_reviews": [
                    {
                        "plan_ref": "original",
                        "claims": [{"text": "saved", "evidence_refs": ["E1"]}],
                    }
                ]
            },
        }
        session.commit()
    with pytest.raises(ConflictError):
        save(
            continuity,
            ResearchContinuity.model_validate(
                {
                    "reading": {
                        "kind": "interpretation",
                        "task_id": "task",
                        "pointer": "/result/plan_reviews/0/claims/0",
                    }
                }
            ),
        )


def test_task_generation_change_during_resolution_is_rejected(owned, monkeypatch):
    database, _, navigation, _ = owned
    original = navigation._target

    def change_generation(*args):
        target = original(*args)
        with database.session() as session:
            task = session.get(TaskRow, "task")
            task.generation += 1
            session.commit()
        return target

    monkeypatch.setattr(navigation, "_target", change_generation)
    with pytest.raises(ConflictError):
        navigation.resolve(
            "owner", "study", NavigationRequest(task_id="task", reference="original")
        )


def test_source_locator_requires_original_saved_source_and_exact_identity(owned, monkeypatch):
    database, continuity, navigation, _ = owned
    import grammosaic.app.evidence.navigation as navigation_module

    reference = 'source:{"document_id":"doc","identity":"unit:1","release":"release"}'
    with pytest.raises(NotFoundError):
        navigation.resolve("owner", "study", NavigationRequest(task_id="task", reference=reference))
    with database.session() as session:
        session.add(
            ArtifactRow(
                task_id="task",
                ref="source-read",
                payload={
                    "result_ref": "source-read",
                    "research_id": "study",
                    "status": "ok",
                    "tool": "literature.read",
                    "resource_versions": {"literature": "release"},
                    "data": {
                        "value": {
                            "source": {
                                "work_id": "work",
                                "document_id": "doc",
                                "file_sha256": "sha",
                            },
                            "content": {"hit": {"id": "unit:1", "page": 2}},
                        }
                    },
                },
            )
        )
        session.commit()
    monkeypatch.setattr(
        navigation_module, "resolve_source", lambda *args: {"source": {"document_id": "doc"}}
    )
    monkeypatch.setattr(navigation, "_validate_source_page", lambda position: None)
    result = navigation.resolve(
        "owner", "study", NavigationRequest(task_id="task", reference=reference)
    )
    assert result["target"]["document_id"] == "doc"
    assert result["target"]["page"] == 2
    reading = {**result["target"], "reference": reference, "page": 3, "zoom": 1.5, "scroll": 41}
    state = save(continuity, ResearchContinuity.model_validate({"reading": reading}))
    assert state["value"]["reading"]["page"] == 3
    assert state["value"]["reading"]["scroll"] == 41
    with pytest.raises(ConflictError):
        save(
            continuity,
            ResearchContinuity.model_validate({"reading": {**reading, "release": "wrong"}}),
            version=2,
        )


def test_contribution_filters_page_and_measurement_source_roundtrip(owned, monkeypatch):
    database, continuity, navigation, focus = owned
    from grammosaic.app.storage import RelationshipJobRow

    focus = {**focus, "analysis_input_job": "input-job", "analysis_input_id": "input-content"}
    location = {
        "input_id": "input-content",
        "result_id": None,
        "artifact": "codebooks",
        "pointer": "/variables/0",
    }
    with database.session() as session:
        session.add(
            RelationshipJobRow(
                id="input-job",
                research_id="study",
                plan_id="plan",
                kind="input",
                status="ready",
                generation=1,
                binding={},
                payload={"revision": 1, "input_id": "input-content"},
            )
        )
        task = session.get(TaskRow, "task")
        task.payload = {**task.payload, "input": {**task.payload["input"], "view": {}}}
        for ref, tool, args, value in (
            (
                "contributions",
                "analysis.contributions",
                {
                    "offset": 40,
                    "limit": 20,
                    "scope": {"family_roots": ["family"], "society_areas": None},
                },
                {
                    "input_id": "input-content",
                    "offset": 40,
                    "limit": 20,
                    "scope": {"family_roots": ["family"], "society_areas": None},
                },
            ),
            (
                "measurement",
                "analysis.measurement",
                {"variable_id": "x"},
                {"input_id": "input-content", "variable_id": "x", "source": location},
            ),
        ):
            session.add(
                ArtifactRow(
                    task_id="task",
                    ref=ref,
                    payload={
                        "result_ref": ref,
                        "research_id": "study",
                        "status": "ok",
                        "tool": tool,
                        "input": {"input_job_id": "input-job", "input_id": "input-content", **args},
                        "data": {"value": value},
                    },
                )
            )
        session.commit()
    calls = []
    monkeypatch.setattr(
        navigation.relationships,
        "contributions",
        lambda owner, study, job, request: calls.append(request.model_dump()),
        raising=False,
    )
    monkeypatch.setattr(navigation.relationships, "measurement", lambda *args: None, raising=False)
    monkeypatch.setattr(
        navigation.relationships, "location", lambda *args, **kwargs: None, raising=False
    )
    result = navigation.resolve(
        "owner", "study", NavigationRequest(task_id="task", reference="contributions")
    )
    reading = result["target"]
    assert (
        reading["offset"],
        reading["limit"],
        reading["scope"],
    ) == (
        40,
        20,
        {
            "family_roots": ["family"],
            "society_areas": None,
            "excluded_family_roots": None,
            "excluded_society_areas": None,
            "glottocodes": None,
        },
    )
    saved = save(continuity, ResearchContinuity.model_validate({"reading": reading}))
    assert saved["value"]["reading"] == reading
    assert calls[-1] == {
        "input_id": "input-content",
        "offset": 40,
        "limit": 20,
        "scope": reading["scope"],
    }
    measurement = navigation.resolve(
        "owner", "study", NavigationRequest(task_id="task", reference="measurement")
    )
    assert measurement["source"] == location
    assert measurement["target"]["variable_id"] == "x"


def test_source_page_bound_checked_by_host(owned, monkeypatch):
    _, _, navigation, _ = owned
    from research_literature.search import knowledge_base

    from grammosaic.app.research.contracts.continuity import SourcePosition

    class Library:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def reader(self, *_args):
            return self

        def get(self, *_args):
            return {"pages": [{}, {}, {}]}

    monkeypatch.setattr(knowledge_base, "LiteratureKnowledgeBase", Library)
    navigation.config = SimpleNamespace(literature_root="saved-test-fixture")
    position = SourcePosition(
        task_id="task",
        reference="source-read",
        document_id="doc",
        release="release",
        identity="unit:1",
        page=4,
    )
    with pytest.raises(ConflictError):
        navigation._validate_source_page(position)


def test_reference_reading_validates_known_analysis_and_allows_generic_artifact(owned):
    database, continuity, _, _ = owned
    reading = {"kind": "reference", "task_id": "task", "reference": "original"}
    saved = save(continuity, ResearchContinuity.model_validate({"reading": reading}))
    assert saved["value"]["reading"]["reference"] == "original"
    with database.session() as session:
        artifact = session.get(ArtifactRow, ("task", "original"))
        artifact.payload = {**artifact.payload, "input": {"plan_id": "wrong-plan"}}
        session.add(
            ArtifactRow(
                task_id="task",
                ref="generic",
                payload={
                    "result_ref": "generic",
                    "research_id": "study",
                    "status": "ok",
                    "tool": "data.context",
                    "data": {"value": {"saved": "original context"}},
                },
            )
        )
        session.commit()
    with pytest.raises(ConflictError):
        save(continuity, ResearchContinuity.model_validate({"reading": reading}), version=2)
    with database.session() as session:
        artifact = session.get(ArtifactRow, ("task", "original"))
        artifact.payload = {**artifact.payload, "data": {"value": None}}
        session.commit()
    with pytest.raises(ConflictError):
        save(continuity, ResearchContinuity.model_validate({"reading": reading}), version=2)
    generic = {**reading, "reference": "generic#/data/value/saved"}
    result = save(continuity, ResearchContinuity.model_validate({"reading": generic}), version=2)
    assert result["value"]["reading"]["reference"] == "generic#/data/value/saved"


@pytest.mark.parametrize("generation", [1, 2])
def test_stopped_task_rejects_late_result_and_artifact_writes(owned, generation):
    database, _, navigation, _ = owned
    with database.session() as session:
        task = session.get(TaskRow, "task")
        task.status = "cancelled"
        task.generation = 2
        original = task.payload
        session.commit()
    assert not navigation.tasks.live("task", generation)
    assert not navigation.tasks.write(
        "task",
        generation,
        "result",
        {"late": True},
        status="succeeded",
        artifact={"result_ref": "late-result"},
    )
    with database.session() as session:
        task = session.get(TaskRow, "task")
        assert task.status == "cancelled"
        assert task.payload == original
        assert session.get(ArtifactRow, ("task", "late-result")) is None
