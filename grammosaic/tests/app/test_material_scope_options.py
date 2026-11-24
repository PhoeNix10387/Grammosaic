"""Scope directory and branch compilation use installed fixtures, never a fit."""

from types import SimpleNamespace

import pytest

from grammosaic.data.samples.frozen_groups import unknown_groups, within_groups
from grammosaic.errors import InvalidInputError
from grammosaic.research import material_scope
from grammosaic.research.objects import LanguageMaterialScope, PlanScope, SocietyMaterialScope
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


@pytest.fixture
def installed(monkeypatch):
    nodes = {
        "root": {"ID": "root", "ancestors": [], "sections": {"core": {"name": "Root"}}},
        "branch": {"ID": "branch", "ancestors": ["root"], "sections": {"core": {"name": "Branch"}}},
        "leaf": {
            "ID": "leaf",
            "ancestors": ["root", "branch"],
            "sections": {"core": {"name": "Leaf"}},
        },
        "other": {"ID": "other", "ancestors": ["root"], "sections": {"core": {"name": "Other"}}},
    }
    return SimpleNamespace(connections=SimpleNamespace(
        classification_nodes=lambda: [
            {"glottocode": code, "name": row["sections"]["core"]["name"],
             "parent_id": (row["ancestors"] or [None])[-1], "ancestors": row["ancestors"]}
            for code, row in nodes.items()
        ],
        areas=lambda: [{"Area": "A"}, {"Area": "B"}],
    ))


def test_options_require_ownership_and_return_installed_branches(clients, monkeypatch, installed):
    a, b, _ = clients
    research = create(a)
    service = a.app.state.relationships.research
    monkeypatch.setattr(service.evidence, "foundation", installed)
    url = f"/api/researches/{research['id']}/material-scope-options"
    assert b.get(url).status_code == 404
    response = a.get(url)
    assert response.status_code == 200, response.text
    result = response.json()
    assert {"id": "leaf", "name": "Leaf", "parent_id": "branch"} in result["nodes"]
    assert result["areas"] == ["A", "B", "__unknown__"]
    assert result["nodes"][-1]["id"] == "__unknown__"


def test_branch_inclusion_exclusion_unknown_and_empty_scope(installed):
    scope = material_scope.execution_scope(
        installed, PlanScope(family_roots=["branch"], excluded_family_roots=["leaf"])
    )
    assert scope.family_roots is None
    assert scope.glottocodes == ["branch"]
    assert within_groups(scope, "root", None, "branch")
    assert not within_groups(scope, "root", None, "leaf")
    exclude = material_scope.execution_scope(installed, PlanScope(excluded_family_roots=["branch"]))
    assert within_groups(exclude, None, None, None)
    assert within_groups(exclude, None, None, "unmatched")
    assert not within_groups(exclude, "root", None, "leaf")
    unknown = material_scope.execution_scope(installed, PlanScope(family_roots=["__unknown__"]))
    assert within_groups(unknown, None, None, "unmatched")
    assert not within_groups(unknown, "root", None, "leaf")
    empty = material_scope.execution_scope(installed, PlanScope(family_roots=[]))
    assert empty.glottocodes == []
    assert not within_groups(empty, None, None, None)
    unlimited = material_scope.execution_scope(installed, PlanScope())
    assert unlimited.glottocodes is None
    assert within_groups(unlimited, None, None, None)


def test_unknown_area_is_explicit_and_invalid_options_fail(installed):
    scope = PlanScope(society_areas=["__unknown__"])
    compiled = material_scope.execution_scope(installed, scope)
    assert within_groups(compiled, "root", None, "leaf")
    assert not within_groups(compiled, "root", "A", "leaf")
    assert unknown_groups(compiled, []) == {"society_areas": []}
    with pytest.raises(InvalidInputError):
        material_scope.execution_scope(installed, PlanScope(family_roots=["absent"]))
    with pytest.raises(InvalidInputError):
        material_scope.execution_scope(installed, PlanScope(society_areas=["absent"]))


def test_scope_normalization_uses_real_ancestry_without_merging_distinct_rules(installed):
    value = LanguageMaterialScope(
        family_roots=["leaf", "branch", "branch"],
        excluded_family_roots=["leaf", "branch", "leaf"],
    )
    normalized = material_scope.normalize_scope(installed, value)
    assert normalized.family_roots == ["branch"]
    assert normalized.excluded_family_roots == ["branch"]
    assert value.family_roots == ["leaf", "branch", "branch"]
    # Equal selected members would not justify rewriting a branch rule as a list of leaves.
    leaves = material_scope.normalize_scope(installed, LanguageMaterialScope(family_roots=["leaf"]))
    assert leaves.family_roots == ["leaf"]
    unknown = material_scope.normalize_scope(
        installed, LanguageMaterialScope(family_roots=["root", "__unknown__"])
    )
    assert unknown.family_roots == ["__unknown__", "root"]
    area = material_scope.normalize_scope(
        installed,
        SocietyMaterialScope(
            society_areas=["B", "A", "B"], excluded_society_areas=["__unknown__", "__unknown__"]
        ),
    )
    assert area.society_areas == ["A", "B"]
    assert area.excluded_society_areas == ["__unknown__"]
    with pytest.raises(InvalidInputError):
        material_scope.normalize_scope(installed, LanguageMaterialScope(family_roots=["absent"]))
    with pytest.raises(InvalidInputError):
        material_scope.normalize_scope(
            installed, SocietyMaterialScope(excluded_society_areas=["absent"])
        )


def test_empty_and_unrestricted_scope_need_no_source_reads():
    assert material_scope.normalize_scope(None, LanguageMaterialScope()).family_roots is None
    assert (
        material_scope.normalize_scope(None, LanguageMaterialScope(family_roots=[])).family_roots
        == []
    )
    assert material_scope.normalize_scope(None, SocietyMaterialScope()).society_areas is None
    assert (
        material_scope.normalize_scope(None, SocietyMaterialScope(society_areas=[])).society_areas
        == []
    )
