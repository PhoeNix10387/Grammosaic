"""Owned synthetic additive artifacts without numerical fitting."""

import pytest

from grammosaic.modeling.methods import additive_service
from tests.fixtures.modeling.additive_saved import frozen
from tests.fixtures.relationships import owned as owned_fixture


@pytest.fixture
def additive_owned(clients, monkeypatch, request):
    config = clients[2]
    decomposition = getattr(request, "param", False)
    directory, view, reader, _ = frozen(
        config.runtime_root,
        monkeypatch,
        kinds=("nominal",) if decomposition == "nominal" else ("nominal", "continuous", "ordinal"),
        decomposition=bool(decomposition),
    )
    result_dir = config.runtime_root / "result"
    result = additive_service.fit_saved(
        directory,
        result_dir,
        expected_input_id=view.input_id,
        authorization_note="Synthetic mock lifecycle; no numerical fit",
    )
    saved = directory, result_dir, view.input_id, result.result_id
    for owned in owned_fixture.__wrapped__(clients, saved, monkeypatch):
        owned.reader = reader
        monkeypatch.setattr(owned.a.app.state.frozen_reviews, "_open", lambda *a: reader)
        yield owned
