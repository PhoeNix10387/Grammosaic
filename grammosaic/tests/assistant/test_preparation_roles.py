"""Prepared role reading does not infer scientific identity from source prefixes."""

from types import SimpleNamespace

import pytest

from grammosaic.assistant.tasks.preparation_overview import selected_roles


def test_prepared_derived_response_and_predictor_keep_their_actual_roles():
    preparation = SimpleNamespace(
        input=SimpleNamespace(
            response_variable_id="derived:language-response",
            variables=["derived:language-response", "derived:society-predictor"],
        )
    )
    assert selected_roles(preparation) == (
        "derived:language-response",
        ["derived:society-predictor"],
    )


def test_prepared_response_without_predictors_keeps_empty_predictor_list():
    preparation = SimpleNamespace(
        input=SimpleNamespace(response_variable_id="Y", variables=["Y"]),
    )
    assert selected_roles(preparation) == ("Y", [])


@pytest.mark.parametrize("variables", [["Y", "Y", "X"], ["X"], ["Y", "X", "X"]])
def test_prepared_roles_reject_ambiguous_or_missing_selection(variables):
    preparation = SimpleNamespace(
        input=SimpleNamespace(
            response_variable_id="Y",
            variables=variables,
        )
    )
    with pytest.raises(ValueError, match="exactly one prepared response"):
        selected_roles(preparation)
