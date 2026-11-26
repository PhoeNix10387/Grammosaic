"""Coverage references preserve authoritative cells, including empty selections."""

import pytest
from pydantic import ValidationError

from grammosaic.app.research.discussion_contracts import (
    ExplorationReference,
    ExplorationSelection,
    VisualizationReference,
)
from grammosaic.app.research.discussions import coverage_members, freeze_reference
from grammosaic.data.exploration import explore_data
from grammosaic.data.exploration.types import CoverageDimension
from grammosaic.errors import ConflictError
from tests.fixtures.data.exploration import exploration as exploration  # noqa: F401
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401


@pytest.fixture
def data(exploration):
    data = explore_data(
        *exploration,
        dict(
            variables=["grambank:Y1", "dplace:X1"],
            sample_variables=["grambank:Y1", "dplace:X1"],
        ),
        full_population=True,
    )
    # Explicit contrasting Areas share a language; site indices are authoritative.
    paired = [i for i, s in enumerate(data.descriptive.sample_sites) if s.society_key]
    first = paired[0]
    sibling = next(
        i
        for i in paired
        if i != first
        and data.descriptive.sample_sites[i].language_key
        == data.descriptive.sample_sites[first].language_key
    )
    data.descriptive.grouped_coverage = [
        CoverageDimension(
            dimension="area",
            unit="society",
            rows=[
                dict(
                    key="A",
                    label="Area A",
                    candidate_count=1,
                    common_count=1,
                    candidate_site_indices=[first],
                    cells=[
                        dict(
                            variable_id=v,
                            usable_count=1,
                            unavailable_count=0,
                            unresolved_count=0,
                            usable_site_indices=[first],
                            unavailable_site_indices=[],
                            unresolved_site_indices=[],
                        )
                        for v in [None, "dplace:X1"]
                    ],
                ),
                dict(
                    key="B",
                    label="Area B",
                    candidate_count=1,
                    common_count=0,
                    candidate_site_indices=[sibling],
                    cells=[
                        dict(
                            variable_id=None,
                            usable_count=0,
                            unavailable_count=1,
                            unresolved_count=0,
                            usable_site_indices=[],
                            unavailable_site_indices=[sibling],
                            unresolved_site_indices=[],
                        )
                    ],
                ),
            ],
        )
    ]
    return data, first, sibling


def ref(**changes):
    return VisualizationReference(
        visualization_id="view",
        coverage=(dict(dimension="area", group_key="A", status="usable") | changes),
    )


def test_exact_sites_and_semantics(data):
    value, first, sibling = data
    usable = ExplorationSelection(**coverage_members(value, ref()))
    candidate = ExplorationSelection(**coverage_members(value, ref(status="candidate")))
    assert usable.object_keys == candidate.object_keys
    assert usable.coverage.selection.status != candidate.coverage.selection.status
    assert usable.sample_sites == [value.descriptive.sample_sites[first]]
    assert value.descriptive.sample_sites[sibling] not in usable.sample_sites
    assert usable.coverage.unit == "society"
    assert usable.coverage.count == 1
    assert {o.object_key for o in usable.observations} == set(usable.object_keys)
    with pytest.raises(ConflictError, match="不一致"):
        coverage_members(value, ref().model_copy(update={"object_keys": ["foreign"]}))


def test_empty_cell_and_invalid_coordinates(data):
    value, _, _ = data
    empty = ExplorationSelection(**coverage_members(value, ref(status="unavailable")))
    assert empty.object_keys == empty.observations == empty.sample_sites == []
    assert empty.coverage.count == 0
    for change in [dict(group_key="outside"), dict(variable_id="outside")]:
        selection = ref().coverage.model_copy(update=change)
        with pytest.raises(ConflictError):
            coverage_members(value, ref().model_copy(update={"coverage": selection}))
    for change in [
        dict(dimension="outside"),
        dict(status="outside"),
        dict(status="candidate", variable_id="dplace:X1"),
    ]:
        selection = ref().coverage.model_dump() | change
        with pytest.raises(ValidationError):
            VisualizationReference(visualization_id="view", coverage=selection)


def test_saved_freeze_keeps_empty_members(data, monkeypatch):
    from grammosaic.research import visualizations

    value, _, _ = data
    view = visualizations.Visualization(
        id="view",
        research_id="research",
        created_at="2026-10-23",
        title="Coverage",
        material_ids=[],
        view="missing",
        data=value,
        materials=[],
    )
    monkeypatch.setattr(visualizations, "read", lambda *args: view)
    frozen = freeze_reference(None, None, "research", ref(status="unavailable"))
    assert frozen["members"]["coverage"]["count"] == 0
    assert frozen["members"]["object_keys"] == []
    assert frozen["request"]["coverage"]["status"] == "unavailable"


def test_exploration_reference_accepts_same_selection():
    request = ExplorationReference(query=dict(variables=["grambank:Y1"]), coverage=ref().coverage)
    assert request.object_keys is None
    assert request.coverage.group_key == "A"


def test_exploration_freeze_uses_exact_cell_and_empty_members(data, clients, monkeypatch):
    from grammosaic.app.storage import ResearchRecord
    from tests.fixtures.workspace import create

    client, _, _ = clients
    research = create(client)
    service = client.app.state.relationships.research
    value, first, _ = data
    with service.database.session() as session:
        from grammosaic.research.materials import material_for

        record = session.get(ResearchRecord, research["id"])
        owner = record.owner_id
        materials = [
            material_for(
                dict(
                    measurement=dict(id=identity, sha256="fixture"),
                    name=identity,
                    scope=dict(kind="society" if identity.startswith("dplace:") else "language"),
                )
            )
            for identity in ["grambank:Y1", "dplace:X1"]
        ]
        record.payload = {**record.payload, "materials": materials}
        session.commit()
    calls = []

    def read(*args, **kwargs):
        calls.append(kwargs)
        return value

    monkeypatch.setattr(service, "read_exploration", read)
    for status in ["usable", "unavailable"]:
        request = ExplorationReference(
            query=dict(variables=[m["id"] for m in materials]),
            coverage=ref(status=status).coverage,
        )
        frozen = freeze_reference(service, owner, research["id"], request)
        assert frozen["members"]["coverage"]["selection"]["status"] == status
        expected = (
            [value.descriptive.sample_sites[first].model_dump(mode="json")]
            if status == "usable"
            else []
        )
        assert frozen["members"]["sample_sites"] == expected
        assert frozen["members"]["coverage"]["count"] == len(expected)
    assert calls == [{"full_population": True}] * 2


def test_visualization_observation_is_reading_only(data, monkeypatch):
    from grammosaic.research import visualizations

    value, _, _ = data
    original = visualizations.Visualization(
        id="view",
        research_id="research",
        created_at="2026-11-05",
        title="Coverage",
        material_ids=["original", "other"],
        view="map",
        color_variable_id="original",
        data=value,
        materials=[],
    )
    monkeypatch.setattr(visualizations, "read", lambda *args: original)
    for observation, expected in [(None, "original"), ("other", "other"), ("__common__", None)]:
        request = VisualizationReference(
            visualization_id="view", observation_material_id=observation
        )
        frozen = freeze_reference(None, None, "research", request)
        assert frozen["value"]["color_variable_id"] == expected
        assert frozen["request"]["observation_material_id"] == observation
        assert original.color_variable_id == "original"
    with pytest.raises(ConflictError):
        freeze_reference(
            None,
            None,
            "research",
            VisualizationReference(visualization_id="view", observation_material_id="outside"),
        )


def test_saved_observation_returns_to_same_material_and_rejects_foreign_selection(data, clients):
    from grammosaic.app.storage import ResearchRecord, VisualizationRow
    from grammosaic.research.visualizations import Visualization
    from tests.fixtures.workspace import create

    client, _, _ = clients
    research = create(client)
    app = client.app.state
    value, _, _ = data
    view = Visualization(
        id="reading-view",
        research_id=research["id"],
        created_at="2026-11-05",
        title="Original view",
        material_ids=["saved-material"],
        view="map",
        color_variable_id=None,
        materials=[],
        data=value,
    )
    with app.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
        session.add(
            VisualizationRow(
                id=view.id,
                research_id=research["id"],
                operation_id="reading-view",
                payload=view.model_dump(mode="json"),
            )
        )
        session.commit()
    request = VisualizationReference(
        visualization_id=view.id, reading="phylogeny", observation_material_id="saved-material"
    )
    snapshot = freeze_reference(app.relationships.research, owner, research["id"], request)
    with app.database.session() as session:
        position, _ = app.navigation._target(
            session,
            owner,
            research["id"],
            None,
            {"tool": "workspace.reference", "data": {"value": snapshot}},
        )
        assert position.observation_material_id == "saved-material"
        assert position.reading == "phylogeny"
        with pytest.raises(ConflictError):
            app.navigation.validate_position(
                session,
                owner,
                research["id"],
                position.model_copy(update={"observation_material_id": "foreign"}),
            )


def test_missing_pattern_reference_keeps_only_matching_links(data):
    from grammosaic.app.research.discussions import missing_pattern_members
    from grammosaic.data.exploration.types import DescriptiveMissingPattern

    view, first, sibling = data
    site = view.descriptive.sample_sites[first]
    reasons = {"dplace:X1": "transform_undefined"}
    site.reasons = reasons
    view.descriptive.missing_patterns = [
        DescriptiveMissingPattern(
            reasons=reasons,
            units=1,
            cause_groups=[dict(reasons={"dplace:X1": "outside domain"}, units=1)],
        )
    ]
    request = VisualizationReference(
        visualization_id="view", missing_pattern=reasons, object_keys=site.object_keys
    )
    members = ExplorationSelection(**missing_pattern_members(view, request))
    assert members.sample_sites == [site]
    assert view.descriptive.sample_sites[sibling] not in members.sample_sites
    assert members.missing_pattern.cause_groups[0].units == 1
    with pytest.raises(ConflictError):
        missing_pattern_members(view, request.model_copy(update={"object_keys": ["other"]}))


def test_common_and_not_common_discussions_keep_the_same_sites_as_the_chart(data):
    from grammosaic.app.research.discussions import missing_pattern_members

    value, first, sibling = data
    sites = value.descriptive.sample_sites
    request = VisualizationReference(visualization_id="view", missing_pattern={})
    result = ExplorationSelection(**missing_pattern_members(value, request))
    assert result.sample_sites == [site for site in sites if site.common_usable is True]
    assert result.missing_pattern.units == value.descriptive.common_units

    cell = value.descriptive.grouped_coverage[0].rows[1].cells[0]
    cell.unavailable_site_indices = []
    cell.unavailable_count = 0
    cell.excluded_by_selection_site_indices = [sibling]
    cell.excluded_by_selection_count = 1
    result = ExplorationSelection(**coverage_members(value, ref(group_key="B", status="not_common")))
    assert result.sample_sites == [sites[sibling]]
    assert result.coverage.count == 1
