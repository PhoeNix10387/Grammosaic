"""Empty-study integration environment with original synthetic sources and fake R only."""

from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from tests.fixtures.modeling.additive_saved import fake_bm, mock_fit_files, mock_prepare_files
from tests.fixtures.workspace import op


@pytest.fixture
def journey(clients, derived_preparation, monkeypatch, tmp_path):
    return build_journey(clients, derived_preparation, monkeypatch, tmp_path)


@pytest.fixture
def native_journey(clients, code_foundation, monkeypatch, tmp_path):
    assets, variables = code_foundation
    return build_journey(clients, (assets, variables, None), monkeypatch, tmp_path)


def build_journey(clients, prepared, monkeypatch, tmp_path):
    from grammosaic.data.exploration.measurement_reading import load_measurement
    from grammosaic.data.samples.frozen_review import FrozenPreparationReader
    from grammosaic.modeling.methods import relationship_runtime as runtime

    a, b, config = clients
    assets, variables, catalog = prepared
    native = catalog is None
    object.__setattr__(
        config, "data_root", assets.root if native else Path(assets.manifest["data_root"])
    )
    service = a.app.state.relationships
    research = service.research
    research.evidence = variables
    if not native:
        catalog.directory = tmp_path / "synthetic-catalog"
        catalog.directory.mkdir()
        catalog.header["source_table_content_ids"] = {"glottolog": {"languoids": "synthetic"}}
        catalog.header["bindings"] = {"tree_identity": "synthetic-tree"}
        variables.foundation = NS(definition=lambda identity: load_measurement(assets, identity))
        assets.definition = variables.foundation.definition
        assets.connections = NS()
    monkeypatch.setattr(research, "exploration_assets", lambda: assets)
    if not native:
        for method in ("ready", "require"):
            monkeypatch.setattr(research.preparations.assets, method, lambda *args: assets)
        monkeypatch.setattr(research.preparations.assets, "catalog", lambda *args: catalog)
        monkeypatch.setattr(
            research.preparations.assets, "area_directory", lambda: tmp_path / "area"
        )
        for module in (
            "grammosaic.data.samples.catalog_context_store",
            "grammosaic.data.samples.analysis_wide_reader",
        ):
            monkeypatch.setattr(module + ".CatalogContextReader", lambda *args, **kwargs: catalog)
    queued = []
    actions = []
    monkeypatch.setattr(a.app.state.assistant, "submit", lambda *args: queued.append(args))
    monkeypatch.setattr(research.preparations, "dispatch", queued.append)
    monkeypatch.setattr(service.executor, "submit", lambda *args: queued.append(args))
    types = tmp_path / "synthetic-types.ini"
    types.write_text("synthetic classification stub")

    def phylogeny(reader, *args, **kwargs):
        # The scientific producer is replaced; all sample/design construction remains real.
        return fake_bm(NS(source=reader)), {}, types

    monkeypatch.setattr(runtime, "build_phylogeny", phylogeny)

    def run(action, source, directory, **kwargs):
        actions.append(action)
        assert not kwargs["stop_requested"]()
        if action == "prepare":
            mock_prepare_files(directory)
        else:
            mock_fit_files(source, directory)

    monkeypatch.setattr(runtime, "_run_r", run)
    monkeypatch.setattr(
        "grammosaic.modeling.methods.category_probabilities.produce_category_probabilities",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(service, "calculate_ess", lambda *args: None)
    monkeypatch.setattr(
        "grammosaic.modeling.methods.loo.calculate_loo",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_for_run", lambda *args: None
    )
    study = a.post("/api/researches", json=op(title="Synthetic relationship journey")).json()
    owner = a.get("/api/auth/me").json()["id"]
    return NS(
        a=a,
        b=b,
        config=config,
        assets=assets,
        variables=variables,
        catalog=catalog,
        research=study,
        owner=owner,
        service=service,
        queued=queued,
        actions=actions,
        root=f"/api/researches/{study['id']}",
        reader_type=FrozenPreparationReader,
    )
