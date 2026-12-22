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
from grammosaic.app.research.continuity import ContinuityService, preserve_view_continuity
from grammosaic.app.research.contracts.continuity import ResearchContinuity, SaveContinuity
from grammosaic.app.storage import (
    TABLES,
    ArtifactRow,
    ResearchRecord,
    RevisionRecord,
    TaskRow,
)
from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.platform.database import Base, Database
from grammosaic.research.workspace import ResearchService


@pytest.fixture
def owned(tmp_path):
    database = Database(f"sqlite+pysqlite:///{tmp_path / 'continuity.sqlite'}")
    initialize_accounts(database)
    Base.metadata.create_all(database.engine, tables=TABLES)
    research = ResearchService(database, SimpleNamespace())

    tasks = TaskStore(research)
    navigation = NavigationService(research, tasks, SimpleNamespace())
    continuity = ContinuityService(research, navigation)
    focus = {
        "kind": "reference",
        "task_id": "task",
        "reference": "original#/data/value/nested/a~1b",
        "scroll": 23,
    }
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
                payload={"bag": [], "excluded_variables": [], "exploration": {}, "analyses": []},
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
                        "claims": [
                            {
                                "text": "original",
                                "basis": "inference",
                                "evidence_refs": [focus["reference"]],
                            }
                        ]
                    },
                },
            )
        )
        session.flush()
        artifact = {
            "result_ref": "original",
            "research_id": "study",
            "status": "ok",
            "tool": "workspace.reduction.read",
            "input": {"calculation_id": "revision-1"},
            "data": {
                "value": {
                    "id": "revision-1",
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
    return ResearchContinuity.model_validate({"reading": focus})


def test_reading_roundtrip_preserves_original_pointer_without_content_change(owned):
    database, continuity, _, focus = owned
    value = reading(focus)
    result = save(continuity, value)
    assert result["value"] == value.model_dump(mode="json")
    assert continuity.read("owner", "study") == result
    with database.session() as session:
        research = session.get(ResearchRecord, "study")
        assert (research.version, research.view_version) == (2, 2)
        assert (
            session.get(ArtifactRow, ("task", "original")).payload["data"]["value"]["id"]
            == "revision-1"
        )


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


def test_owner_and_missing_original_rejected(owned):
    _, continuity, _, focus = owned
    with pytest.raises(NotFoundError):
        continuity.read("other", "study")
    with pytest.raises(ValidationError):
        reading({**focus, "scroll": -1})
    with pytest.raises(NotFoundError):
        save(continuity, reading({**focus, "task_id": "absent"}))


def test_ordinary_view_omission_preserves_explicit_change_rejected(owned):
    _, continuity, _, focus = owned
    existing = {"continuity": save(continuity, reading(focus))["value"]}
    assert preserve_view_continuity(
        existing, {"continuity": None, "center": "source"}, continuity_explicit=False
    ) == {**existing, "center": "source"}
    with pytest.raises(ConflictError):
        preserve_view_continuity(existing, {"continuity": None}, continuity_explicit=True)
    assert preserve_view_continuity(existing, existing, continuity_explicit=True) == existing


def test_selected_receipt_pointer_roundtrip_and_invalid_locations(owned):
    _, continuity, navigation, focus = owned
    command = NavigationRequest(task_id="task", reference=focus["reference"])
    delivery = navigation.resolve("owner", "study", command)
    assert delivery["value"] == 3
    assert delivery["target"]["reference"] == command.reference
    linked = ResearchContinuity(
        reading=delivery["target"], return_to={**focus, "reference": "original"}
    )
    assert save(continuity, linked)["value"] == linked.model_dump(mode="json")
    with pytest.raises(ConflictError):
        navigation.resolve(
            "owner", "study", command.model_copy(update={"reference": "original#/absent"})
        )


def test_alias_unknown_and_ownership_precedes_reference(owned):
    _, _, navigation, _ = owned
    command = NavigationRequest(task_id="task", reference="E1")
    assert navigation.resolve("owner", "study", command)["reason"] == "unknown_alias_mapping"
    with pytest.raises(NotFoundError):
        navigation.resolve("other", "study", command)
    with pytest.raises(NotFoundError):
        navigation.resolve("owner", "study", NavigationRequest(task_id="absent", reference="E1"))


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

        def page_count(self, document_id):
            return None if document_id == "chapters" else 3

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
    navigation._validate_source_page(position.model_copy(update={"page": 3}))
    navigation._validate_source_page(position.model_copy(update={"document_id": "chapters", "page": 1}))
    with pytest.raises(ConflictError):
        navigation._validate_source_page(position.model_copy(update={"document_id": "chapters", "page": 2}))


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
