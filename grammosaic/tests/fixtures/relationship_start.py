"""Saved no-fit workers for relationship lifecycle checks."""

import shutil
from types import SimpleNamespace

from grammosaic.modeling.methods import additive_service, loo
from tests.fixtures.workspace import op


def start_command(o, **patch):
    return op(
        **{k: v for k, v in o.command.items() if k != "operation_id"},
        **patch,
    )


def saved_workers(o, monkeypatch, *, during_prepare=None):
    monkeypatch.setattr(
        "grammosaic.data.samples.frozen_review.FrozenPreparationReader.open",
        lambda *args, **kwargs: SimpleNamespace(
            binding=lambda: SimpleNamespace(
                catalog_context_id=o.plan["preparation"]["catalog_context_id"]
            )
        ),
    )

    def prepare(source, catalog, specification, directory, **kwargs):
        assert kwargs["stop_requested"]() is False
        shutil.copytree(o.input_dir, directory)
        if during_prepare:
            during_prepare()

    def fit(source, directory, **kwargs):
        assert kwargs["stop_requested"]() is False
        assert kwargs["authorization_note"] == "用户点击开始分析"
        shutil.copytree(o.run_dir, directory)

    monkeypatch.setattr(additive_service, "prepare_saved", prepare)
    monkeypatch.setattr(additive_service, "fit_saved", fit)
    monkeypatch.setattr(loo, "calculate_loo", lambda *args, **kwargs: None)
