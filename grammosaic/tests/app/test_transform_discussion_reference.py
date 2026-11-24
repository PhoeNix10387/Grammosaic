"""Transform discussions retain saved selected facts without changing trial state."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from pydantic import TypeAdapter, ValidationError

from grammosaic.app.research.discussion_contracts import (
    ResearchObjectReference,
    ResearchObjectSnapshot,
    TransformReference,
)
from grammosaic.app.research.discussions import freeze_reference
from grammosaic.data.exploration.types import TransformComparison
from grammosaic.errors import ConflictError, NotFoundError


@pytest.fixture
def comparison_service(monkeypatch):
    value = TransformComparison(
        variable_id="derived:merged",
        method={"kind": "binary", "selected_codes": ["one"]},
        scope=None,
        unit="original_language_record",
        variables=[
            dict(
                variable_id=identifier,
                name=identifier,
                measurement_unit=None,
                distribution=dict(
                    variable_id=identifier,
                    kind="nominal",
                    valid_units=2,
                    excluded_units=0,
                    weight=2,
                    exclusion_reasons={},
                    categories=[dict(code=code, label=code, weight=2, proportion=1)],
                ),
            )
            for identifier, code in [("source:original", "one"), ("derived:merged", "1")]
        ],
        rows=[
            dict(
                object_key=key,
                name=key,
                unit="original_language_record",
                values={
                    identifier: dict(
                        value=code,
                        reason="usable",
                        observations=[
                            dict(
                                observation_id=key + ":original",
                                value=code,
                                raw_value=code,
                                raw_code=code,
                                status="usable",
                                unit_usable=True,
                            )
                        ],
                    )
                    for identifier, code in [("source:original", "one"), ("derived:merged", "1")]
                },
            )
            for key in ["language:a", "language:b"]
        ],
        conditions=["Saved observations only."],
    )
    service = SimpleNamespace(
        payload={
            "trial": {"focus": "unrelated", "transform_draft": {"method": "draft"}},
            "materials": [],
        }
    )
    calls = []

    def compare(actual_service, owner, research_id, variable_id):
        assert actual_service is service
        calls.append((owner, research_id, variable_id))
        if owner != "owner" or research_id != "study" or variable_id != value.variable_id:
            raise NotFoundError("本研究中没有该加工产物")
        return value

    monkeypatch.setattr("grammosaic.research.transforms.compare", compare)
    return service, value, calls


def test_selected_saved_before_after_is_frozen_without_changing_trial(comparison_service):
    service, comparison, calls = comparison_service
    before = deepcopy(service.payload)
    request = TransformReference(
        variable_id=comparison.variable_id,
        input_variable_id="source:original",
        object_keys=["language:b"],
    )
    assert TypeAdapter(ResearchObjectReference).validate_python(request.model_dump()) == request
    snapshot = freeze_reference(service, "owner", "study", request)
    TypeAdapter(ResearchObjectSnapshot).validate_python(snapshot)
    assert calls == [("owner", "study", comparison.variable_id)]
    assert snapshot["rows_scope"] == "selection"
    assert snapshot["distribution_scope"] == "saved_product"
    assert snapshot["total_objects"] == 2
    assert snapshot["changes_scope"] is False
    assert snapshot["value"]["variables"][0]["distribution"]["valid_units"] == 2
    assert len(snapshot["value"]["rows"]) == 1
    selected = snapshot["value"]["rows"][0]
    assert selected["object_key"] == "language:b"
    assert selected["values"]["source:original"]["value"] == "one"
    assert selected["values"]["derived:merged"]["value"] == "1"
    assert len(comparison.rows) == 2
    comparison.rows[1].values["source:original"].value = "later mutation"
    assert selected["values"]["source:original"]["value"] == "one"
    assert service.payload == before


def test_no_selection_omits_object_details_but_keeps_full_distributions(comparison_service):
    service, comparison, _ = comparison_service
    snapshot = freeze_reference(
        service,
        "owner",
        "study",
        TransformReference(
            variable_id=comparison.variable_id,
        ),
    )
    assert snapshot["rows_scope"] == "none"
    assert snapshot["value"]["rows"] == []
    assert snapshot["total_objects"] == 2
    assert snapshot["value"]["variables"] == [
        v.model_dump(mode="json") for v in comparison.variables
    ]


@pytest.mark.parametrize("input_id", ["unrelated", "derived:merged"])
def test_input_must_be_an_actual_product_input(comparison_service, input_id):
    service, comparison, _ = comparison_service
    with pytest.raises(ConflictError, match="输入测量"):
        freeze_reference(
            service,
            "owner",
            "study",
            TransformReference(
                variable_id=comparison.variable_id,
                input_variable_id=input_id,
            ),
        )


def test_object_must_belong_to_saved_product(comparison_service):
    service, comparison, _ = comparison_service
    with pytest.raises(ConflictError, match="原对象"):
        freeze_reference(
            service,
            "owner",
            "study",
            TransformReference(
                variable_id=comparison.variable_id,
                object_keys=["outside"],
            ),
        )


@pytest.mark.parametrize("keys", [[], [""], [" "], ["language:a", "language:a"]])
def test_object_selection_requires_nonempty_unique_keys(keys):
    with pytest.raises(ValidationError):
        TransformReference(variable_id="derived:merged", object_keys=keys)


@pytest.mark.parametrize("owner,research_id", [("other", "study"), ("owner", "other")])
def test_ownership_error_from_saved_reader_propagates(comparison_service, owner, research_id):
    service, comparison, _ = comparison_service
    with pytest.raises(NotFoundError):
        freeze_reference(
            service,
            owner,
            research_id,
            TransformReference(
                variable_id=comparison.variable_id,
            ),
        )
