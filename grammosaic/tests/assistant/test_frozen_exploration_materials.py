"""A sent exploration keeps its original columns and sample through material edits."""

import pytest

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.research.discussion_contracts import (
    ExplorationReference,
    ProcessingDraftReference,
)
from grammosaic.research.objects import ResearchExplorationQuery
from grammosaic.research.user_messages import read_user_message
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.measurements import adopt_materials
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.mark.parametrize("kind", ["exploration", "processing_draft"])
def test_explicit_exploration_keeps_send_time_scope(clients, monkeypatch, kind):
    client, _, config = clients
    service = client.app.state.research
    identity = create(client)["id"]
    root = "/api/researches/" + identity
    variables = adopt_materials(client, root, monkeypatch, [
        dict(id="grambank:Y", sha256="y"),
        dict(id="dplace:X", sha256="x"),
        dict(id="dplace:Z", sha256="z"),
    ])
    ids = [item["id"] for item in variables]
    request_query = dict(variables=ids[:2], sample_variables=ids)
    owner = client.get("/api/auth/me").json()["id"]
    before = service.get(owner, identity)
    if kind == "processing_draft":
        reference = ProcessingDraftReference(draft=dict(
            variables=variables,
            focus=dict(variable_ids=ids[:2], sample_variables=ids),
        ))
    else:
        reference = ExplorationReference(query=request_query)
    preview = freeze_reference(service, owner, identity, reference)
    store = TaskStore(service, config)
    command = StartTask(**op(
        expected_version=before["version"], question="Read the original exploration",
        references=[reference],
    ))
    task = store.command(owner, identity, "start", command)
    with service.database.session() as session:
        row = session.get(TaskRow, task["id"])
        message = read_user_message(session, row)
        assert message.references[0].read_query.model_dump(mode="json") == preview["read_query"]
    read_query = ResearchExplorationQuery.model_validate(task["references"][0]["read_query"])
    assert len(read_query.input_materials) == 3
    assert task["references"][0]["read_query"] == preview["read_query"]
    assert store.command(owner, identity, "start", command) == task
    after_send = service.get(owner, identity)
    for field in ("materials", "bag", "analyses"):
        assert after_send[field] == before[field]

    for selected, scope in (
        (ids[:1], dict(kind="language", family_roots=[])),
        (ids[1:], dict(kind="society", society_areas=[])),
    ):
        client.post(
            root + "/materials/scope", json=op(material_ids=selected, scope=scope)
        ).raise_for_status()
    calls = []
    # This test checks saved query scope; scientific source reads are independent.
    monkeypatch.setattr(service, "exploration_assets", lambda: None)
    def empty_selection(assets, population, rows, required):
        assert not rows
        assert list(required) == population.query.sample_column_ids
        return {
            "sample_column_ids": required,
            "members": [],
            "matching": None,
            "basis": "language_equal_paired",
            "candidates": [],
            "candidate_unit": "language_society_pair",
        }
    monkeypatch.setattr("grammosaic.data.exploration.sampling.select_population_sample", empty_selection)
    from grammosaic.data.exploration.types import (
        DescriptiveSummary,
        ExplorationClassificationTopology,
        ExplorationCoverage,
        ExplorationVariable,
        ObservationPopulation,
    )

    def source_read(assets, catalog, query, **kwargs):
        calls.append(query)
        measurement = kwargs["measurement_definitions"][query.variables[0]]
        return ObservationPopulation(
            read_assets_id="synthetic",
            query=query,
            scope_basis="Synthetic empty source read",
            variables=[
                ExplorationVariable(
                    variable_id=measurement.id,
                    unit=measurement.observation_unit,
                    coverage=ExplorationCoverage(
                        **{
                            key: {} if key == "status_counts" else 0
                            for key in ExplorationCoverage.model_fields
                        }
                    ),
                    collection_id=None,
                    population_basis="synthetic",
                )
            ],
            observations=[],
            topology=ExplorationClassificationTopology(
                read_assets_id="synthetic",
                glottolog_source=None,
                glottolog_table_content_id=None,
                language_count=0,
                unknown_language_count=0,
                nodes=[],
                edges=[],
                display_root_ids=[],
                missing_node_ids=[],
                languages=[],
            ),
            conditions=[],
        )

    monkeypatch.setattr("grammosaic.research.material_description.read_observations", source_read)
    monkeypatch.setattr(
        "grammosaic.research.material_description.describe",
        lambda *args, sample: DescriptiveSummary.model_construct(),
    )
    resolved = service.read_exploration(owner, identity, read_query)
    assert resolved.query.variables == ["grambank:Y", "dplace:X"]
    assert resolved.query.sample_variables == ["grambank:Y", "dplace:X", "dplace:Z"]
    assert [q.variables for q in calls] == [["grambank:Y"], ["dplace:X"], ["dplace:Z"]]
    assert all(q.family_roots is None and q.society_areas is None for q in calls)
    assert all(
        v.scope["family_roots"] is None
        if v.scope["kind"] == "language"
        else v.scope["society_areas"] is None
        for v in resolved.variables
    )
    current = service.read_exploration(owner, identity, request_query)
    assert all(
        v.scope["family_roots"] == []
        if v.scope["kind"] == "language"
        else v.scope["society_areas"] == []
        for v in current.variables
    )
    # A live scoped read and an unscoped formation-source read serve different stages.
    assert [(q.variables[0], q.family_roots, q.society_areas) for q in calls[3:]] == [
        ("grambank:Y", [], None), ("dplace:X", None, []), ("dplace:Z", None, []),
        ("grambank:Y", None, None), ("dplace:X", None, None), ("dplace:Z", None, None),
    ]
    assert service.get(owner, identity)["bag"] == before["bag"]
