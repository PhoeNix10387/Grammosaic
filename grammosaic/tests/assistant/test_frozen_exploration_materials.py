"""Message exploration identities survive trial edits without publishing materials."""

from copy import deepcopy

import pytest

from grammosaic.app.research.discussion_contracts import ExplorationReference
from grammosaic.app.research.discussions import freeze_reference
from grammosaic.app.research.user_messages import read_user_message
from grammosaic.app.storage import ResearchRecord, TaskRow
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.data.measurements.semantics import default_interpretation
from grammosaic.errors import InvalidInputError
from grammosaic.research.objects import ResearchExplorationQuery
from tests.fixtures.measurements import adopt_frozen_materials, definition
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op, seed_trial


@pytest.mark.parametrize("change", ["scope", "discard"])
def test_explicit_exploration_keeps_send_time_scope(clients, monkeypatch, change):
    client, _, config = clients
    service = client.app.state.relationships.research
    monkeypatch.setattr(service.evidence, "measurements", lambda _: None)
    monkeypatch.setattr(service.preparations.assets, "ready", lambda: None)
    research = create(client)
    identity = research["id"]
    root = "/api/researches/" + identity
    variables = [
        dict(
            id="draft:y",
            measurement=dict(id="grambank:Y", sha256="y"),
            name="Y",
            scope=dict(kind="language"),
        ),
        dict(
            id="draft:x",
            measurement=dict(id="dplace:X", sha256="x"),
            name="X",
            scope=dict(kind="society"),
        ),
        dict(
            id="draft:z",
            measurement=dict(id="dplace:Z", sha256="z"),
            name="Z",
            scope=dict(kind="society"),
        ),
    ]
    from grammosaic.research.materials import material_for

    with service.database.session() as session:
        record = session.get(ResearchRecord, identity)
        record.payload = {
            **record.payload,
            "materials": [
                material_for(
                    {
                        "measurement": item["measurement"],
                        "name": "Original " + item["name"],
                        "scope": item["scope"],
                    }
                )
                for item in variables
            ],
        }
        definitions = {
            item["measurement"]["id"]: definition(
                item["measurement"]["id"], kind=item["scope"]["kind"]
            )
            for item in variables
        }
        interpretations = {
            key: [default_interpretation(value)] for key, value in definitions.items()
        }
        adopt_frozen_materials(
            session, record, record.payload["materials"], definitions, interpretations
        )
        adopt_frozen_materials(session, record, variables, definitions, interpretations)
        session.commit()
    request_query = dict(
        variables=["draft:y", "draft:x"],
        sample_variables=["draft:y", "draft:x", "draft:z"],
        offset=0,
        limit=100,
    )
    seed_trial(
        client,
        root,
        variables=variables,
        focus=dict(
            variable_ids=request_query["variables"],
            sample_variables=request_query["sample_variables"],
        ),
    )
    with service.database.session() as session:
        owner = session.get(ResearchRecord, identity).owner_id
    before = service.get(owner, identity)
    reference = ExplorationReference(query=request_query)
    preview = freeze_reference(service, owner, identity, reference)
    assert len(service.get(owner, identity)["materials"]) == 3
    store = TaskStore(service, config)
    command = StartTask(
        **op(
            expected_version=before["version"],
            question="Read the original exploration",
            references=[reference],
        )
    )
    task = store.command(owner, identity, "start", command)
    with service.database.session() as session:
        row = session.get(TaskRow, task["id"])
        message = read_user_message(session, row)
        assert message.trial_focus is None
    read_query = ResearchExplorationQuery.model_validate(task["references"][0]["read_query"])
    after_send = service.get(owner, identity)
    # Message reads retain separate stable content identities beside live materials.
    assert len(after_send["materials"]) == 6
    assert {item["id"] for item in before["materials"]} <= {
        item["id"] for item in after_send["materials"]
    }
    assert after_send["bag"] == before["bag"] == []
    assert after_send["trial"] == before["trial"]
    assert after_send["plans"] == before["plans"]
    assert task["references"][0]["request"]["query"] == reference.query.model_dump(mode="json")
    assert task["references"][0]["read_query"] == preview["read_query"]
    # Retries reuse the same identities and do not publish or duplicate materials.
    assert store.command(owner, identity, "start", command) == task
    assert service.get(owner, identity)["materials"] == after_send["materials"]
    trial = after_send["trial"]
    if change == "discard":
        response = client.post(
            root + "/trial/discard", json=op(expected_trial_version=trial["version"])
        )
        assert response.status_code == 200, response.text
    else:
        edited = deepcopy(trial["variables"])
        for item in edited:
            item["scope"][
                "family_roots" if item["scope"]["kind"] == "language" else "society_areas"
            ] = []
        seed_trial(client, root, variables=edited, focus=trial["focus"])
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
    if change == "discard":
        with pytest.raises(InvalidInputError):
            service.read_exploration(owner, identity, request_query)
    else:
        current = service.read_exploration(owner, identity, request_query)
        assert all(
            v.scope["family_roots"] == []
            if v.scope["kind"] == "language"
            else v.scope["society_areas"] == []
            for v in current.variables
        )
        # A live scoped read and an unscoped formation-source read serve different stages.
        assert [(q.variables[0], q.family_roots, q.society_areas) for q in calls[3:]] == [
            ("grambank:Y", [], None),
            ("grambank:Y", None, None),
            ("dplace:X", None, []),
            ("dplace:X", None, None),
            ("dplace:Z", None, []),
            ("dplace:Z", None, None),
        ]
    assert service.get(owner, identity)["bag"] == []
