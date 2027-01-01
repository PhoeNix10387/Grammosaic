"""Only pass recognized R data through to the isolated interpreter."""

import gzip
import subprocess

import pytest

from grammosaic.research import code, project_execution
from tests.fixtures.calculation_runs import command, intake
from tests.fixtures.workspace import clients as clients


def test_author_r_archives_stay_usable_in_an_isolated_project(clients, tmp_path):
    subprocess.run(
        ["Rscript", "--vanilla", "-e", """
        x <- data.frame(value=c(1, 3))
        save(x, file="raw.RData", version=2, compress=FALSE)
        save(x, file="sample.rda", version=3, compress="xz")
        saveRDS(x, "same.rds")
        save(x, file="named.rda", compress="bzip2")
        """],
        cwd=tmp_path, check=True,
    )
    scope, project = intake(clients[0], *[
        (name, (tmp_path / name).read_bytes())
        for name in ("raw.RData", "sample.rda", "same.rds", "named.rda")
    ])
    run = code.execute(*scope, command(project, [
        "Rscript", "--vanilla", "-e",
        'load("sample.rda"); stopifnot(identical(x,readRDS("same.rds"))); '
        'load("raw.RData"); load("named.rda"); cat(sum(x$value))',
    ], language="r"))
    assert run.status == "succeeded" and run.stdout == "4", (run.error, run.stderr)


@pytest.mark.parametrize(("path", "data"), [
    ("a.rds", b"\x00\x01"),
    ("a.rds", gzip.compress(b"%PDF-1.7\n" * 1000)),
    ("a.rda", b"\xfd7zXZ\x00\x00"),
    ("a.rds", b"%PDF-1.7\n%%EOF"),
    ("a.RData", b"\x1f\x8b" + b"\x00" * 40),
    ("a.rds", b"RDX2\nX\n" + b"\x00" * 30),
    ("a.dat", b"RDX2\nX\n\x00\x00\x00\x02" + b"\x00" * 36),
])
def test_opaque_data_are_not_mounted(path, data):
    assert not project_execution._permitted(data, path, None)
