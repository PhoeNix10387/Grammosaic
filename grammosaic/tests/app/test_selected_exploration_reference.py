"""Selected references retain original records, including sample-only languages."""

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from grammosaic.app.research.discussion_contracts import ExplorationReference
from grammosaic.app.research.discussions import freeze_reference
from grammosaic.data.exploration import explore_data
from grammosaic.errors import ConflictError
from tests.fixtures.data.exploration import exploration as exploration


def test_selection_reads_sample_only_records_and_preserves_original_identity(exploration):
    query = {
        "variables": ["dplace:X1"],
        "sample_variables": ["dplace:X1", "grambank:Y1"],
        "limit": 1,
    }
    original = explore_data(*exploration, query, full_population=True)
    keys = [lang.object_key for lang in original.topology.languages]
    assert len(keys) == 5  # Includes missing coordinates and shared Glottocode originals.
    calls = []

    def read(owner, research_id, query, **kwargs):
        calls.append(query)
        from grammosaic.research.materials import exploration_query

        return explore_data(*exploration, exploration_query(record.payload, query), **kwargs)

    from grammosaic.research.materials import material_for

    record = SimpleNamespace(
        payload={
            "trial": None,
            "materials": [
                {
                    **material_for(
                        dict(
                            measurement=dict(id=identity, sha256="source"),
                            name=identity,
                            scope=dict(
                                kind="society" if identity.startswith("dplace:") else "language"
                            ),
                        )
                    ),
                    "id": identity,
                }
                for identity in query["sample_variables"]
            ],
        }
    )
    service = SimpleNamespace(
        database=SimpleNamespace(session=lambda: nullcontext(None)),
        owned=lambda *args: record,
        read_exploration=read,
    )
    request = ExplorationReference(query=query, object_keys=keys)
    snapshot = freeze_reference(service, "owner", "research", request)
    members = snapshot["members"]
    assert members["object_keys"] == keys
    assert set(calls[0].variables) == {"dplace:X1", "grambank:Y1"}
    assert set(row["object_key"] for row in members["observations"]) == set(keys)
    repeated = [row for row in members["observations"] if row["object_id"] == "l4"]
    assert len(repeated) == 2
    assert repeated[0]["glottocode"] == "lang0001"
    assert (
        len(
            {
                row["object_key"]
                for row in members["observations"]
                if row["glottocode"] == "lang0001"
            }
        )
        == 2
    )
    assert snapshot["value"]["variables"] == request.query.variables
    assert snapshot["value"]["sample_variables"] == request.query.sample_variables
    with pytest.raises(ConflictError):
        freeze_reference(
            service, "owner", "research", request.model_copy(update={"object_keys": ["unknown"]})
        )


@pytest.mark.parametrize("members", [[], ["same", "same"], [" "]])
def test_selected_reference_requires_unique_nonempty_original_members(members):
    from pydantic import ValidationError


    with pytest.raises(ValidationError):
        ExplorationReference(query={"variables": ["grambank:Y1"]}, object_keys=members)


def test_selected_complementary_missing_connection_keeps_joint_context(exploration):
    """X1/X2 in different societies never become a common usable connection."""
    from grammosaic.research.materials import exploration_query, material_for
    from grammosaic.research.visualizations import joint_sample_summary

    identities = ["grambank:Y1", "dplace:X1", "dplace:X2"]
    query = {"variables": identities, "sample_variables": identities, "limit": 1}
    original = explore_data(*exploration, query, full_population=True)
    record = SimpleNamespace(
        payload={
            "trial": None,
            "materials": [
                {
                    **material_for(
                        dict(
                            measurement=dict(id=identity, sha256="source"),
                            name=identity,
                            scope=dict(
                                kind="society" if identity.startswith("dplace:") else "language"
                            ),
                        )
                    ),
                    "id": identity,
                }
                for identity in identities
            ],
        }
    )
    calls = []

    def read(owner, research_id, command, **kwargs):
        calls.append((command, kwargs))
        return explore_data(*exploration, exploration_query(record.payload, command), **kwargs)

    service = SimpleNamespace(
        database=SimpleNamespace(session=lambda: nullcontext(None)),
        owned=lambda *args: record,
        read_exploration=read,
    )
    society_key = next(row.object_key for row in original.observations if row.object_id == "s1")
    site = next(
        site for site in original.descriptive.sample_sites if site.society_key == society_key
    )
    sibling = next(
        candidate
        for candidate in original.descriptive.sample_sites
        if candidate.society_key is not None
        and candidate.society_key != society_key
        and candidate.language_key == site.language_key
    )
    keys = site.object_keys
    frozen = freeze_reference(
        service, "owner", "research", ExplorationReference(query=query, object_keys=keys)
    )
    members = frozen["members"]
    assert len(calls) == 1
    assert members["object_keys"] == keys
    assert members["observations"] == [
        row.model_dump(mode="json") for row in original.observations if row.object_key in keys
    ]
    assert members["sample"] == joint_sample_summary(original.descriptive)
    assert members["sample"]["sample_variables"] == identities
    assert members["sample"]["common_units"] == 0
    assert members["sample_sites"] == [site.model_dump(mode="json")]
    assert site.common_usable is not True
    assert "dplace:X2" in members["sample_sites"][0]["reasons"]
    assert "dplace:X1" not in members["sample_sites"][0]["reasons"]
    assert sibling.society_key not in {row["society_key"] for row in members["sample_sites"]}


def test_selected_sites_language_alone_expands_but_society_restricts_links():
    from grammosaic.app.research.discussions import selected_sample_sites
    from grammosaic.data.exploration.types import DescriptiveSampleSite

    def site(language, society, reasons, common, weight):
        return DescriptiveSampleSite(
            language_key=language,
            society_key=society,
            object_keys=[language, society],
            reasons=reasons,
            common_usable=common,
            complete_societies=None,
            weight=weight,
            longitude=None,
            latitude=None,
            name=society,
        )

    first = site("language", "society-a", {"X2": "no_observation"}, False, None)
    second = site("language", "society-b", {"X1": "unknown"}, None, None)
    third = site("other-language", "society-c", {}, True, 0.5)
    sites = [first, second, third]
    assert selected_sample_sites(sites, ["language"]) == [first, second]
    assert selected_sample_sites(sites, ["language", "society-b"]) == [second]
    assert selected_sample_sites(sites, ["society-b"]) == [second]
    assert selected_sample_sites(sites, ["language", "society-b", "other-language"]) == [
        second,
        third,
    ]
    assert selected_sample_sites(sites, []) == []


def test_multiple_selected_objects_supply_counts_and_located_original_rows():
    from grammosaic.assistant.workflows.tool_feedback import compact
    from grammosaic.research.evidence_readings import resolve

    original = [
        {
            "object_key": key,
            "variable_id": "X",
            "column_id": "adopted-X",
            "status": status,
            "raw_record": {"source_comment": "preserve the original row"},
        }
        for key, status in [("one", "available"), ("two", "unresolved")]
    ]
    members = {
        "object_keys": ["one", "two"],
        "variables": [{"variable_id": "X", "column_id": "adopted-X"}],
        "observations": original,
    }
    for kind in ("visualization", "exploration"):
        receipt = {
            "tool": "workspace.reference",
            "status": "ok",
            "result_ref": "s",
            "data": {"value": {"kind": kind, "members": members}},
        }
        summary = compact(receipt)["data"]
        assert summary["selected_objects"] == 2
        assert summary["observation_counts_by_column_and_status"] == {
            "adopted-X": {"available": 1, "unresolved": 1}
        }
        assert "raw_record" not in str(summary)
        pointer = summary["members_read"]["arguments"]["result_ref"]
        assert resolve({"s": receipt}, pointer)["observations"] == original


def test_comparison_captures_exact_links_and_their_original_distributions(exploration, monkeypatch):
    from grammosaic.assistant.workflows.tool_feedback import compact
    from grammosaic.research import visualizations
    from grammosaic.research.materials import material_for
    from grammosaic.research.objects import VisualizationReference
    from tests.fixtures.data.exploration import with_pairs

    columns = ["grambank:Y1", "dplace:X1"]

    def read():
        return explore_data(*exploration, {"variables": columns}, full_population=True)

    keys = {r.object_id: r.object_key for r in read().observations}
    with_pairs(monkeypatch, exploration[0], keys["l1"], {keys["s1"], keys["s2"]})
    data = read()
    data.descriptive.sample_ref = "current"
    sites = data.descriptive.sample_sites
    index = next(i for i, site in enumerate(sites) if site.society_key == keys["s1"])
    site = sites[index]
    record = SimpleNamespace(
        payload={
            "trial": None,
            "materials": [
                {
                    **material_for(
                        dict(
                            measurement=dict(id=c, sha256="source"),
                            name=c,
                            scope=dict(kind="language" if i == 0 else "society"),
                        )
                    ),
                    "id": c,
                }
                for i, c in enumerate(columns)
            ],
        }
    )
    service = SimpleNamespace(
        database=SimpleNamespace(session=lambda: nullcontext(None)),
        owned=lambda *args: record,
        read_exploration=lambda *a, **kw: data,
    )
    selection = dict(
        object_keys=[site.language_key],
        site_indices=[index],
        selection_mode="compare",
    )
    request = ExplorationReference(
        query=dict(variables=columns, member_list_ref="fixed"),
        common_sample_ref="current",
        **selection,
    )
    snapshot = freeze_reference(service, "owner", "research", request)
    assert snapshot["read_query"]["member_list_ref"] == "fixed"
    assert snapshot["members"]["sample_sites"] == [site.model_dump(mode="json")]
    view = compact(
        dict(
            tool="workspace.reference",
            result_ref="r",
            status="ok",
            data={"value": snapshot},
        ),
        candidate_read=True,
    )["data"]
    assert view["selection_mode"] == "compare"
    assert view["member_list_ref"] == "fixed"
    assert view["common_sample_ref"] == "current"
    assert "source_ref=r " in view["reuse_selection"]
    assert "query.member_list_ref" in view["list_scope"]
    assert "raw_record" not in str(view)
    stats = view["statistics"]
    assert stats["shared_objects"] == 1
    assert stats["selected"]["candidate_units"] == 1
    assert stats["remainder"]["candidate_units"] == len(sites) - 1
    for i, original in enumerate(data.descriptive.variables):
        full = stats["full"]["variables"][i]
        assert full["valid_units"] == original.valid_units
        assert full["excluded_units"] == original.excluded_units
        sides = [stats[key]["variables"][i] for key in ("selected", "remainder")]
        assert sum(v["valid_units"] + v["excluded_units"] for v in sides) == (
            original.valid_units + original.excluded_units + (i == 0)
        )
    for version in ("stale", None):
        with pytest.raises(ConflictError):
            freeze_reference(
                service,
                "owner",
                "research",
                request.model_copy(update={"common_sample_ref": version}),
            )

    saved = visualizations.Visualization(
        id="saved",
        research_id="research",
        title="Saved",
        created_at="2026-12-01",
        material_ids=columns,
        view="map",
        materials=[],
        data=data,
    )
    monkeypatch.setattr(visualizations, "read", lambda *args: saved)
    saved_ref = VisualizationReference(visualization_id="saved", **selection)
    captured = freeze_reference(None, "owner", "research", saved_ref)
    assert captured["members"]["statistics"] == snapshot["members"]["statistics"]
    for mode in ("selected", None):
        captured = freeze_reference(
            None, "owner", "research", saved_ref.model_copy(update={"selection_mode": mode})
        )
        if mode:
            assert "remainder" not in captured["members"]["statistics"]
        else:
            assert "statistics" not in captured["members"]
