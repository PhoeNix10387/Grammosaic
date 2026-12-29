import json
import shutil
import subprocess
from importlib.resources import files
from pathlib import Path

import pytest
from pydantic import ValidationError

from research_methods.results import Part, ResultSet, save_results


def test_result_set_is_a_reference_not_a_copy(tmp_path: Path):
    path = tmp_path / "comparison.science.json"
    item = dict(
        key="a",
        label="Expected count",
        kind="estimate",
        fields={"point": "mean"},
        source={"file": "fit.json", "pointer": "/a~1b"},
        relations=[
            dict(role="members", source={"run_id": "previous", "file": "frame.csv", "rows": [2, 0]})
        ],
        diagnostics=[dict(affects="interval", message="One cluster", source={"file": "check.txt"})],
    )
    record = save_results(
        path,
        title="Counts",
        items=[item],
        unassigned=[dict(affects="unknown", message="Warnings lack term IDs")],
    )
    assert ResultSet.model_validate_json(path.read_bytes()) == record
    assert json.loads(path.read_text())["items"][0]["source"] == item["source"]
    with pytest.raises(ValidationError, match="distinct key"):
        save_results(path, title="Counts", items=[item, item | {"key": " a "}])
    assert ResultSet.model_validate_json(path.read_bytes()) == record


@pytest.mark.parametrize(
    "kwargs",
    [
        {"file": "a.csv", "rows": [True]},
        {"file": "a.csv", "rows": [-1]},
        {"file": "a.csv", "rows": [1, 1]},
        {"file": "a.csv", "rows": []},
        {"file": "a.csv", "pointer": "/0"},
        {"file": "a.json", "rows": [2]},
        {"file": "a.json", "pointer": "missing slash"},
        {"file": "a.json", "pointer": "/~2"},
    ],
)
def test_invalid_locations_fail_while_writing(kwargs):
    with pytest.raises(ValidationError):
        Part(**kwargs)


@pytest.mark.skipif(not shutil.which("Rscript"), reason="requires R")
def test_r_preserves_named_vectors_and_checks_trimmed_keys(tmp_path):
    path = tmp_path / "estimate.science.json"
    result = subprocess.run(
        ["Rscript", "--vanilla", "-", str(files("research_methods") / "results.R"), str(path)],
        input="""
        if (!requireNamespace("jsonlite", quietly = TRUE)) quit(status = 77)
        args <- commandArgs(trailingOnly = TRUE)
        source(args[1])
        x <- list(key="x", label="Estimate", kind="mean", source=list(file="data.csv", rows=0L),
                  fields=c(point=" mean"), labels=c(point="Mean count"))
        save_results(args[2], "Test", list(x))
        y <- x
        y$key <- " x "
        duplicate <- try(save_results(args[2], "Test", list(x, y)), silent=TRUE)
        stopifnot(inherits(duplicate, "try-error"))
        """,
        text=True,
        capture_output=True,
    )
    if result.returncode == 77:
        pytest.skip("requires jsonlite")
    assert result.returncode == 0, result.stderr
    (item,) = ResultSet.model_validate_json(path.read_bytes()).items
    assert item.fields == {"point": " mean"}
    assert item.labels == {"point": "Mean count"}
