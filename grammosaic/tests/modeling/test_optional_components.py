"""Synthetic component combinations: construction, family geometry and saved preparation."""

import itertools
import json
import subprocess

import pytest
from pydantic import ValidationError
from research_methods.models.binary.execution import RUNNER
from research_methods.models.binary.posterior import component_coverage

from grammosaic.modeling.methods import additive_contracts as c
from grammosaic.modeling.methods import additive_service as service
from grammosaic.modeling.methods import relationship_runtime as storage
from grammosaic.modeling.methods.additive_support import collect_support
from tests.fixtures.modeling.additive import reader_and_spec


@pytest.mark.parametrize(
    "bm,spatial,intercept,coefficient", list(itertools.product([False, True], repeat=4))
)
def test_all_component_combinations_have_one_explicit_contract(bm, spatial, intercept, coefficient):
    reader, original = reader_and_spec(("continuous",))
    value = original.model_dump(mode="json")
    if not bm:
        value["parameters"]["phylogeny"] = None
    if not spatial:
        value["parameters"]["spatial"] = None
    value["family_heterogeneity"] = (
        dict(
            intercept_prior=dict(sigma=1, probability=0.05) if intercept else None,
            coefficient=dict(focal_variable_id="X1", prior=dict(sigma=1, probability=0.05))
            if coefficient
            else None,
        )
        if intercept or coefficient
        else None
    )
    spec = c.Specification.model_validate(value)
    facts = collect_support(reader, spec)
    assert facts["counts"].languages == 8
    assert len(facts["rows"]) == 16
    expected = (
        {"fixed"}
        | ({"phylogeny"} if bm else set())
        | ({"spatial"} if spatial else set())
        | ({"family"} if intercept or coefficient else set())
    )
    assert component_coverage(value) == expected


def test_empty_x_is_pure_intercept_and_coefficient_requires_x():
    reader, original = reader_and_spec(("continuous",))
    value = original.model_dump(mode="json")
    value.update(
        terms=[], parameters=dict(phylogeny=None, spatial=None), society_collection_id=None
    )
    spec = c.Specification.model_validate(value)
    facts = collect_support(reader, spec)
    assert facts["preview"].design["columns"] == ["alpha"]
    assert not facts["preview"].planned_contrasts
    assert facts["counts"].languages == facts["counts"].contributions == 8
    assert facts["counts"].societies == 0
    assert all(row["society_object_key"] is None for row in facts["rows"])
    value["family_heterogeneity"] = dict(
        intercept_prior=None,
        coefficient=dict(focal_variable_id="X1", prior=dict(sigma=1, probability=0.05)),
    )
    with pytest.raises(ValidationError, match="specified X"):
        c.Specification.model_validate(value)


def test_family_independent_geometry_and_prior_only_uses_enabled_effects():
    script = (
        r"""
    library(Matrix)
    source("__BINARY_R__/../../../dependence/components.R")
    source("__BINARY_R__/language_projection.R")
    source("__BINARY_R__/family_heterogeneity.R")
    source("__BINARY_R__/predictive_joint.R")
    for(a in c(FALSE,TRUE)) for(b in c(FALSE,TRUE)) {
      config <- if(a||b) list(intercept_prior=if(a) list(sigma=1,probability=.05),
        coefficient=if(b) list(focal_variable_id="x",prior=list(sigma=1,probability=.05))) else NULL
      prepared <- list(data=data.frame(language_object_key=c("l1","l2"),
        family_root=c("a","b"),weight=c(1,1),y=c(0,1)),
        design=Matrix(cbind(1,c(-1,1))),
        metadata=list(specification=list(family_heterogeneity=config),
          design=list(columns=c("alpha","slope")),terms=list(list(variable_id="x",kind="continuous",parameter="slope",resolved_scale=list(amount=1,reference=0)))))
      d <- family_design(prepared)
      f <- family_stack(prepared)
      stopifnot(length(f$A)==as.integer(a)+as.integer(b),
        length(family_formula(prepared$metadata))==length(f$A))
      if(a||b) {
        stopifnot(is.null(d$Z)==!a,is.null(d$D)==!b)
        prior <- family_prior(prepared,20)
        stopifnot(ncol(prior$hyper)==as.integer(a)+as.integer(b),all(is.finite(prior$eta)))
        summary <- family_summary(d,NULL,prepared,list(),
          function(...) list(mean=1,sd=.1,q025=.8,median=1,q975=1.2))
        stopifnot(is.null(summary$intercept_sigma)==!a,is.null(summary$coefficient_sigma)==!b)
      }
      backend <- list(fixed=list(list(column_index=0L,prior=list(center=0,sd=1)),
        list(column_index=1L,prior=list(center=0,sd=1))),category_blocks=list())
      draws <- joint_prior_predictors(prepared,backend,list(phylogeny=NULL,spatial=NULL),20)
      stopifnot(identical(names(draws$components),c("fixed",if(a||b) "family")),
        all(is.finite(draws$eta)))
    }
    """
    ).replace("__BINARY_R__", str(RUNNER.parent))
    subprocess.run(["Rscript", "-e", script], check=True, capture_output=True, text=True)


@pytest.mark.parametrize(
    "bm,spatial,family_kind,x",
    [
        (False, False, None, False),
        (True, False, None, False),
        (False, True, None, False),
        (True, True, None, False),
        (False, False, "intercept", False),
        (False, False, "coefficient", True),
        (False, False, "both", True),
        (False, True, "coefficient", True),
    ],
)
def test_disabled_assets_not_read_or_frozen(tmp_path, monkeypatch, bm, spatial, family_kind, x):
    from grammosaic.data.samples.analysis_wide import write_analysis_wide
    from grammosaic.data.samples.frozen_review import FrozenPreparationReader

    reader, spec = reader_and_spec(("continuous",))
    value = spec.model_dump(mode="json")
    if not x:
        value["terms"] = []
    if not bm:
        value["parameters"]["phylogeny"] = None
    if not spatial:
        value["parameters"]["spatial"] = None
    if not x and not spatial:
        value["society_collection_id"] = None
    if family_kind:
        value["family_heterogeneity"] = dict(
            intercept_prior=dict(sigma=1, probability=0.05)
            if family_kind in {"intercept", "both"}
            else None,
            coefficient=dict(focal_variable_id="X1", prior=dict(sigma=1, probability=0.05))
            if family_kind in {"coefficient", "both"}
            else None,
        )
    spec = c.Specification.model_validate(value)
    source = tmp_path / "source"
    write_analysis_wide(reader.header, reader.table, source)
    monkeypatch.setattr(FrozenPreparationReader, "open", lambda *a, **k: reader)
    types = tmp_path / "types.ini"
    types.write_text("Synthetic classification placeholder")

    def build(*args, **kwargs):
        if not bm:
            pytest.fail("disabled BM asset read")
        rows = args[2]
        return (
            dict(shape=[len(rows), 2], entries=[(i, i % 2, 1.0) for i in range(len(rows))]),
            {},
            types,
        )

    monkeypatch.setattr(storage, "build_phylogeny", build)
    output = tmp_path / "input"
    view = service.prepare_saved(source, tmp_path / "catalog", spec, output, resources=None)
    sources = service.read_contribution_sources(
        output, reader, expected_input_id=view.input_id, contribution_index=0
    )
    assert sources.original_sources
    assert (view.phylogeny is not None) == bm
    assert (view.geography is not None) == spatial
    files = set(json.loads((output / "manifest.json").read_text())["files"])
    assert ("phylogeny_basis.mtx" in files) == bm
    assert ("mesh.json" in files) == spatial
    assert ("spatial_projection.mtx" in files) == spatial
    from grammosaic.modeling.methods.predictive_service import calculate_predictive_review

    prior = calculate_predictive_review(
        output,
        tmp_path / "prior",
        kind="prior",
        expected_input_id=view.input_id,
        draws=10,
        seed=123,
    )
    assert set(prior.components) == {"fixed"} | ({"phylogeny"} if bm else set()) | (
        {"space"} if spatial else set()
    ) | ({"family"} if family_kind else set())
    assert prior.model_scope == "full_model"
    if not bm and not spatial and family_kind is None and not x:
        from grammosaic.modeling.methods.local_ess_service import RUNNER
        from grammosaic.modeling.methods.local_ess_types import ConditionalLocalESS

        fitted = tmp_path / "synthetic-result"
        fitted.mkdir()
        storage.save(fitted / "manifest.json", dict(id="result"))
        storage.save(fitted / "result.json", dict(input_id=view.input_id))
        ess = tmp_path / "ess"
        ess.mkdir()
        storage.save(
            ess / "request.json",
            dict(result_directory=str(fitted), input_id=view.input_id, result_id="result"),
        )
        script = r"""
        args <- commandArgs(TRUE)
        n <- as.integer(args[2])
        summary <- data.frame(mean=rep(0,n),row.names=paste0("APredictor:",seq_len(n)))
        saveRDS(list(ok=TRUE,mode=list(mode.status=0),summary.linear.predictor=summary),args[1])
        """
        subprocess.run(
            ["Rscript", "-e", script, str(fitted / "fit.rds"), str(view.sample.languages)],
            check=True,
            capture_output=True,
            text=True,
        )
        storage._run_r("calculate", output, ess, runner=RUNNER, state={})
        value = ConditionalLocalESS.model_validate_json((ess / "ess.json").read_text())
        assert value.conditions.hyperparameters == {}
        assert value.estimates == []
        assert value.parameter_estimates[0].ess == view.sample.languages
