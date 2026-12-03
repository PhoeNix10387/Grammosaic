"""Owned route and assistant use one selected family reader; no fitting or new draws."""

from types import SimpleNamespace

import pytest

from grammosaic.assistant.tools.handlers.analysis import FamilyComparisonReference, family_evidence
from grammosaic.modeling.methods.additive_contracts import FamilyComparisonRead
from tests.fixtures.modeling.additive_owned import additive_owned as additive_owned  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401


def test_owned_selected_read_matches_http_assistant_and_checks_identity(
    additive_owned, monkeypatch
):
    o = additive_owned
    calls = []
    posterior = dict(mean=0.2, sd=0.1, q025=0.01, median=0.19, q975=0.4)
    selected = dict(family_root="a", comparison_family_root="b", contrast_id="x→y")
    value = FamilyComparisonRead(
        input_id=o.input_id,
        result_id=o.result_id,
        focal_variable_id="x",
        comparison={**selected, "log_odds": posterior, "odds_ratio": posterior},
    )

    def reader(*args, **kwargs):
        calls.append((args, kwargs))
        return value

    monkeypatch.setattr(
        "grammosaic.modeling.methods.family_comparisons.read_family_comparison", reader
    )
    query = dict(input_id=o.input_id, content_result_id=o.result_id, **selected)
    url = o.root + "/results/saved-result/family-comparison"
    response = o.a.get(url, params=query)
    assert response.status_code == 200, response.text
    args = FamilyComparisonReference(result_id="saved-result", **selected)
    assistant = family_evidence(
        SimpleNamespace(relationships=o.service),
        SimpleNamespace(owner=o.owner, research_id=o.research["id"]),
        args,
        comparison=True,
    )
    assert response.json() == assistant["value"] == value.model_dump(mode="json")
    assert calls[0][1] == calls[1][1]
    assert calls[0][1]["request"].model_dump(mode="json") == selected
    bad = o.a.get(url, params={**query, "content_result_id": "different-result"})
    assert bad.status_code == 409
    assert len(calls) == 2
    foreign = o.b.get(url, params=query)
    assert foreign.status_code == 404
    assert len(calls) == 2


def test_family_reader_distinguishes_selection_from_changed_asset():
    import pytest

    from grammosaic.app.relationships.service import RelationshipService
    from grammosaic.errors import AssetChangedError, InvalidInputError
    from grammosaic.modeling.methods.family_comparisons import FamilyComparisonSelectionError

    host = SimpleNamespace(_path=lambda value: value)
    binding = dict(input_directory="input", directory="result")

    def invalid_selection(*args, **kwargs):
        raise FamilyComparisonSelectionError("selected pair lacks support")

    def changed_asset(*args, **kwargs):
        raise ValueError("sealed content changed")

    with pytest.raises(InvalidInputError, match="selected pair"):
        RelationshipService._family_read(host, invalid_selection, binding, "input-id", "result-id")
    with pytest.raises(AssetChangedError):
        RelationshipService._family_read(host, changed_asset, binding, "input-id", "result-id")


@pytest.mark.parametrize("intercept_only", [False, True])
def test_family_options_without_fitted_coefficient_is_recoverable(
    additive_owned, monkeypatch, intercept_only
):
    from grammosaic.modeling.methods import additive_contracts as c

    o = additive_owned
    specification = c.frozen_specification(o.plan["specification"])
    if intercept_only:
        specification = specification.model_copy(
            update={"family_heterogeneity": SimpleNamespace(coefficient=None)}
        )
    result = SimpleNamespace(
        specification=specification,
        family_heterogeneity=SimpleNamespace(coefficient_sigma=None) if intercept_only else None,
    )
    monkeypatch.setattr(
        "grammosaic.modeling.methods.additive_service.read_input",
        lambda *a, **kw: {"specification": o.plan["specification"]},
    )
    # Compare the exact same frozen specification; this fixture only tests eligibility.
    monkeypatch.setattr(c, "frozen_specification", lambda value: specification)
    monkeypatch.setattr(
        "grammosaic.modeling.methods.additive_service.read_result", lambda *a, **kw: result
    )
    url = o.root + "/results/saved-result/family-options"
    query = dict(input_id=o.input_id, content_result_id=o.result_id, contrast_id="/contrasts/3")
    response = o.a.get(url, params=query)
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "invalid_input"
    assert "no family-varying coefficient" in response.text
    # A real identity mismatch must still fail before selection or domain reads.
    stale = o.a.get(url, params={**query, "content_result_id": "different-result"})
    assert stale.status_code == 409


def test_missing_configured_family_coefficient_still_means_changed_asset(monkeypatch):
    from grammosaic.app.relationships.service import RelationshipService
    from grammosaic.errors import AssetChangedError
    from grammosaic.modeling.methods import additive_contracts as c
    from grammosaic.modeling.methods.family_comparisons import read_family_options

    specification = SimpleNamespace(family_heterogeneity=SimpleNamespace(coefficient=object()))
    monkeypatch.setattr(c, "frozen_specification", lambda value: specification)
    monkeypatch.setattr(
        "grammosaic.modeling.methods.additive_service.read_input",
        lambda *a, **kw: {"specification": {}},
    )
    monkeypatch.setattr(
        "grammosaic.modeling.methods.additive_service.read_result",
        lambda *a, **kw: SimpleNamespace(specification=specification, family_heterogeneity=None),
    )
    host = SimpleNamespace(_path=lambda value: value)
    binding = dict(input_directory="input", directory="result")
    with pytest.raises(AssetChangedError):
        RelationshipService._family_read(host, read_family_options, binding, "input", "result")


@pytest.mark.parametrize("other", [None, "b"])
def test_family_discussion_and_return_keep_exact_selected_relationship(
    additive_owned, monkeypatch, other
):
    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.research.objects import ResultDiscussion
    from tests.fixtures.workspace import op

    o = additive_owned
    posterior = dict(mean=0.2, sd=0.1, q025=-0.1, median=0.19, q975=0.4)
    selection = dict(family_root="a", comparison_family_root=other, contrast_id="x→y")
    value = FamilyComparisonRead(
        input_id=o.input_id,
        result_id=o.result_id,
        focal_variable_id="x",
        comparison={**selection, "log_odds": posterior, "odds_ratio": posterior},
    )
    calls = []

    def read(*args, **kwargs):
        calls.append(kwargs["request"].model_dump(mode="json"))
        return value

    monkeypatch.setattr(
        "grammosaic.modeling.methods.family_comparisons.read_family_comparison", read
    )
    request = ResultDiscussion(
        kind="result",
        result_handle="saved-result",
        input_id=o.input_id,
        content_result_id=o.result_id,
        family_comparison=selection,
    )
    root = f"/api/researches/{o.research['id']}"
    before = o.a.get(root).json()
    response = o.a.post(root + "/references/read", json=request.model_dump(mode="json"))
    assert response.status_code == 200, response.text
    snapshot = response.json()
    assert snapshot["family_comparison"] == value.model_dump(mode="json")
    assert snapshot["request"]["family_comparison"] == selection
    assert snapshot["changes_scope"] is False
    assert o.a.get(root).json()["version"] == before["version"]
    service = o.service.research
    assert freeze_reference(service, o.owner, o.research["id"], request) == snapshot
    focus = {
        "analysis_contract": o.plan["specification"]["version"],
        "analysis_plan": o.plan["id"],
        "analysis_revision": o.plan["revision"],
        "analysis_input_job": snapshot["value"]["binding"]["analysis_input_job"],
        "analysis_input_id": o.input_id,
        "analysis_result": "saved-result",
        "analysis_content_result_id": o.result_id,
    }
    assert snapshot["value"]["scope"] == "selection" and snapshot["value"]["binding"] == focus
    position = {
        "kind": "relationship",
        "mode": "result",
        "focus": focus,
        "family_comparison": selection,
    }
    saved = o.a.put(
        root + "/continuity",
        json=op(
            expected_view_version=before["view_version"],
            continuity={"reading": position},
        ),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["value"]["reading"]["family_comparison"] == selection
    assert all(call == selection for call in calls)
    assert (
        o.b.post(root + "/references/read", json=request.model_dump(mode="json")).status_code == 404
    )
    stale = request.model_dump(mode="json") | {"content_result_id": "not-the-result"}
    assert o.a.post(root + "/references/read", json=stale).status_code == 409
    mixed = request.model_dump(mode="json") | {"contrast_index": 0}
    assert o.a.post(root + "/references/read", json=mixed).status_code == 422


def test_family_discussion_rejects_unsupported_selection(additive_owned, monkeypatch):
    from grammosaic.modeling.methods.family_comparisons import FamilyComparisonSelectionError

    def reject(*args, **kwargs):
        raise FamilyComparisonSelectionError("Selected family pair lacks support")

    monkeypatch.setattr(
        "grammosaic.modeling.methods.family_comparisons.read_family_comparison", reject
    )
    o = additive_owned
    response = o.a.post(
        f"/api/researches/{o.research['id']}/references/read",
        json={
            "kind": "result",
            "result_handle": "saved-result",
            "input_id": o.input_id,
            "content_result_id": o.result_id,
            "family_comparison": {
                "family_root": "a",
                "comparison_family_root": "b",
                "contrast_id": "x→y",
            },
        },
    )
    assert response.status_code == 400
    assert "lacks support" in response.text
