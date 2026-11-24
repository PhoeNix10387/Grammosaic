"""Inclusion operates on explicit observations without source readers or fitting."""

import json
import shutil
import subprocess

import pytest
from scipy.io import mmread

from research_methods import execution
from research_methods.models.binary.inclusion import RUNNER, fit_input, prepare_input


def prepared(tmp_path):
    resource = tmp_path / "prepared.rds"
    resource.write_bytes(b"synthetic mesh and SPDE")
    return prepare_input(
        tmp_path / "input",
        rows=[dict(language_object_key=f"l{i}", included=i, y=1 - i) for i in range(2)],
        bm=dict(shape=[2, 2], entries=[[0, 0, 1], [1, 1, 1]], representation="test_basis"),
        parameters=dict(phylogeny=dict(sigma=2, probability=0.1), spatial=dict(range=1)),
        priors=dict(alpha=dict(center=0, sd=1.5), Y=dict(center=0, sd=1)),
        numerical_resource_path=resource,
    )


def fake_r(action, source, output, **kwargs):
    assert action == "fit"
    request = json.loads((output / "request.json").read_text())
    execution.save(output / "result.json", dict(input_id=request["input_id"], mode_status=0))
    shutil.copyfile(source / "data.csv", output / "members.csv")
    (output / "fit.rds").write_bytes(b"synthetic fit")


def test_independent_inclusion_roundtrip(tmp_path):
    value = prepared(tmp_path)
    assert value["metadata"]["languages"] == 2
    assert value["metadata"]["included"] == 1
    basis = mmread(tmp_path / "input/phylogeny_basis.mtx", spmatrix=True)
    assert basis.toarray().tolist() == [[1, 0], [0, 1]]
    fitted = fit_input(
        tmp_path / "input",
        tmp_path / "result",
        expected_input_id=value["manifest"]["id"],
        run_r=fake_r,
    )
    assert fitted["state"]["status"] == "complete"
    assert [m["language_object_key"] for m in fitted["members"]] == ["l0", "l1"]


def test_inclusion_rejects_changed_resources_and_member_binding(tmp_path):
    value = prepared(tmp_path)

    def changed_members(action, source, output, **kwargs):
        fake_r(action, source, output, **kwargs)
        path = output / "members.csv"
        path.write_text(path.read_text().replace("l0", "other"))

    with pytest.raises(ValueError, match="observations"):
        fit_input(
            tmp_path / "input",
            tmp_path / "wrong-members",
            expected_input_id=value["manifest"]["id"],
            run_r=changed_members,
        )
    assert json.loads((tmp_path / "wrong-members/state.json").read_text())["status"] == "failed"
    (tmp_path / "prepared.rds").write_bytes(b"changed")
    with pytest.raises(ValueError, match="resource changed"):
        fit_input(
            tmp_path / "input",
            tmp_path / "wrong-resource",
            expected_input_id=value["manifest"]["id"],
            run_r=fake_r,
        )
    assert not (tmp_path / "wrong-resource").exists()


def test_r_inclusion_formula_uses_explicit_nested_prior():
    """Evaluate the actual formula's prior expression, without invoking INLA."""
    script = r"""
expressions <- parse(commandArgs(TRUE)[[1]])
assignment <- Filter(function(x) is.call(x) && identical(x[[1]], as.name('<-')) &&
  identical(x[[2]], as.name('formula')), as.list(expressions))[[1]]
find_phylo <- function(x) {
  if (!is.call(x)) return(NULL)
  if (identical(x[[1]], as.name('f')) && identical(x[[2]], as.name('phylo'))) return(x)
  for (child in as.list(x)[-1]) {
    found <- find_phylo(child)
    if (!is.null(found)) return(found)
  }
  NULL
}
term <- find_phylo(assignment)
parameters <- list(phylogeny=list(sigma=2.3, probability=0.04))
hyper <- eval(term[['hyper']])
stopifnot(identical(hyper$prec$param, c(2.3, 0.04)))
"""
    subprocess.run(
        ["Rscript", "-e", script, str(RUNNER)], check=True, capture_output=True, text=True
    )
