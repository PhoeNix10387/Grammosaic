"""Keep the study, its correction and the versioned script traceable in both runtimes."""

import json
import shutil
import subprocess
from importlib.resources import files

import pytest

from research_methods.method_references import method_references, reference_by_url


def test_companion_records_keep_requested_order_and_individual_urls():
    paper, correction = method_references("typology-spatial")
    assert paper["url"] == "https://doi.org/10.1126/sciadv.adf7704"
    assert correction["url"] == "https://doi.org/10.1126/sciadv.adn6113"
    assert method_references("typology-erratum") == [correction, paper]
    script, *study = method_references("typology-settings", "typology-settings")
    assert study == [paper, correction]
    assert script["url"].endswith("/3abede874ed1ad57751ca01f7e0094a7df159675/set_up_inla.R#L4-L6")
    assert reference_by_url(script["url"]) == script
    old = script["url"].split("/blob/")[0] + "/blob/main/set_up_inla.R"
    assert reference_by_url(old)["url"] == old
    assert reference_by_url(old)["supports"] != script["supports"]
    with pytest.raises(KeyError):
        method_references("typology-settings", "unknown-study")


@pytest.mark.skipif(not shutil.which("Rscript"), reason="requires R")
def test_r_returns_the_same_companions_as_python():
    package = files("research_methods")
    keys = ("typology-erratum", "bootstrap", "typology-settings", "typology-settings")
    result = subprocess.run(
        [
            "Rscript",
            "--vanilla",
            "-e",
            """
            args <- commandArgs(trailingOnly = TRUE)
            if (!requireNamespace("jsonlite", quietly = TRUE)) quit(status = 77)
            source(args[1])
            refs <- method_references(args[-(1:2)], catalogue = args[2])
            cat(jsonlite::toJSON(refs, auto_unbox = TRUE))
            """,
            str(package.joinpath("results.R")),
            str(package.joinpath("method_references.json")),
            *keys,
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode == 77:
        pytest.skip("requires jsonlite")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == method_references(*keys)
