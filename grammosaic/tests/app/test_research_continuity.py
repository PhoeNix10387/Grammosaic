"""Isolated owned persistence/navigation tests; no numerical or provider execution."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.evidence.navigation import NavigationService
from grammosaic.app.evidence.navigation_contracts import NavigationRequest
from grammosaic.app.research.continuity import ContinuityService
from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.platform.database import Base, Database
from grammosaic.research.workbench.continuity import (
    ResearchContinuity,
    SaveContinuity,
    SourcePosition,
    preserve_view_continuity,
)
from grammosaic.research.workspace import ResearchService
from grammosaic.storage.accounts import UserRecord
from grammosaic.storage.workspace import (
    TABLES,
    ArtifactRow,
    EventRow,
    ResearchRecord,
    RevisionRecord,
    TaskRow,
)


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


def _citing_task(database, *, root="original", generation=1):
    with database.session() as session:
        session.add(TaskRow(
            id="follow", research_id="study", kind="assistant", status="succeeded",
            version=2, generation=2, payload={"input": {"id": "study"}},
        ))
        session.flush()
        session.add(EventRow(
            task_id="follow", generation=generation,
            payload={"kind": "evidence_inherited", "data": {
                "from_task": "task", "result_refs": [root],
            }},
        ))
        session.commit()


def test_cited_receipt_keeps_the_current_discussion_and_exact_original(owned):
    database, continuity, navigation, focus = owned
    _citing_task(database, generation=2)
    command = NavigationRequest(task_id="follow", reference=focus["reference"])
    answer = navigation.resolve("owner", "study", command)
    assert answer["value"] == 3
    assert answer["task_id"] == answer["target"]["task_id"] == "follow"
    assert answer["target"]["reference"] == command.reference
    saved = save(continuity, reading(answer["target"]))
    assert saved["value"]["reading"]["task_id"] == "follow"
    with database.session() as session:
        assert session.get(ArtifactRow, ("follow", "original")) is None
    with pytest.raises(NotFoundError):
        navigation.resolve("other", "study", command)
    with pytest.raises(ConflictError):
        navigation.resolve("owner", "study", command.model_copy(
            update={"reference": "original#/data/wrong_path"}
        ))


@pytest.mark.parametrize("invalid", ["old_generation", "other_study", "withdrawn", "other_ref"])
def test_receipts_cannot_be_chosen_from_unrelated_or_retracted_work(owned, invalid):
    database, _, navigation, focus = owned
    _citing_task(database, generation=1 if invalid == "old_generation" else 2)
    with database.session() as session:
        original = session.get(TaskRow, "task")
        if invalid == "other_study":
            session.add(ResearchRecord(
                id="another", owner_id="owner", version=1, view_version=1,
                payload={}, view={}, updated_at="test",
            ))
            session.flush()
            original.research_id = "another"
        elif invalid == "withdrawn":
            original.payload = {**original.payload, "withdrawn": True}
        elif invalid == "other_ref":
            artifact = session.get(ArtifactRow, ("task", "original"))
            artifact.ref = "different"
            artifact.payload = {**artifact.payload, "result_ref": "different"}
        session.commit()
    reference = "different" if invalid == "other_ref" else focus["reference"]
    with pytest.raises(NotFoundError):
        navigation.resolve(
            "owner", "study", NavigationRequest(task_id="follow", reference=reference)
        )


@pytest.mark.parametrize("task_id", ["task", "follow"])
def test_inherited_link_is_invalidated_by_change_at_either_end(owned, monkeypatch, task_id):
    database, _, navigation, focus = owned
    _citing_task(database, generation=2)
    original = navigation._target

    def withdraw(*args):
        target = original(*args)
        with database.session() as session:
            row = session.get(TaskRow, task_id)
            row.payload = {**row.payload, "withdrawn": True}
            session.commit()
        return target

    monkeypatch.setattr(navigation, "_target", withdraw)
    with pytest.raises(ConflictError):
        navigation.resolve(
            "owner", "study", NavigationRequest(task_id="follow", reference=focus["reference"])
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
    _citing_task(database, root="source-read", generation=2)
    cited = navigation.resolve(
        "owner", "study", NavigationRequest(task_id="follow", reference="source-read")
    )
    assert cited["target"] == {
        **result["target"], "reference": "source-read", "task_id": "follow",
    }
    with database.session() as session:
        navigation.validate_position(
            session, "owner", "study", SourcePosition.model_validate(cited["target"])
        )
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
