"""Names seen in source are evidence to inspect, not a list of packages to fetch."""

import json

import pytest

from grammosaic.research.software_declarations import inspect_sources, is_source


def test_file_specific_constraints_and_runtime():
    sources = {
        "一/.python-version": "3.12\n",
        "一/pyproject.toml": (
            '[project]\nrequires-python = ">=3.12"\n'
            'dependencies = ["PyYAML ~= 6.0", "helper-pkg==2"]\n'
            '[tool.uv.sources]\nhelper_pkg = {path="private-folder"}\n'
        ),
        "一/requirements.txt": "\ufeff# data\nPyYAML==6.0.1  # pin\nPyYAML==6.0.1\n",
        "二/requirements-dev.txt": "PyYAML==5.1",
        "README.md": "import not_a_package",
    }
    result = inspect_sources(sources)
    rows = result["requirements"]
    assert {r["language"] for r in rows} == {"python"}
    assert [(r["path"], r["name"], r["constraint"], r["kind"], r["line"]) for r in rows] == [
        ("一/.python-version", "python", "==3.12.*", "runtime", 1),
        ("一/pyproject.toml", "python", ">=3.12", "runtime", None),
        ("一/pyproject.toml", "PyYAML", "~=6.0", "declaration", None),
        ("一/requirements.txt", "PyYAML", "==6.0.1", "declaration", 2),
        ("二/requirements-dev.txt", "PyYAML", "==5.1", "declaration", 1),
    ]
    assert [i["path"] for i in result["issues"]] == ["一/pyproject.toml"]
    assert "private-folder" not in str(result)


def test_python_imports_are_hints_local_to_the_selected_tree(tmp_path):
    marker = tmp_path / "effect"
    result = inspect_sources(
        {
            "analysis/main.py": (
                f'open({str(marker)!r}, "w").close()\n'
                '# import not_a_package\n"import ignore"\n'
                "from os.path import exists\nfrom . import stats\n"
                "import script, helpers.api\nfrom yaml.loader import SafeLoader\n"
                "if True: import numpy as np, pandas.io as pio; import yaml\n"
            ),
            "analysis/helpers/__init__.py": "",
            "analysis/script.py": "",
            "other/run.py": "import script",
        }
    )
    assert not marker.exists()
    assert not result["issues"]
    assert [(r["path"], r["name"], r["kind"], r["line"]) for r in result["requirements"]] == [
        ("analysis/main.py", "yaml", "import", 7),
        ("analysis/main.py", "numpy", "import", 8),
        ("analysis/main.py", "pandas", "import", 8),
        ("other/run.py", "script", "import", 1),
    ]


def test_r_lock_and_description_keep_separate_sources_and_use_multiline_fields():
    sources = {
        "renv.lock": json.dumps(
            {
                "R": {"Version": "4.4.2"},
                "Packages": {
                    "MASS": {"Package": "MASS", "Version": "7.3-61", "Source": "Repository"},
                    "wrong": {"Package": "other", "Version": "0.1"},
                    "custom": {"Source": "GitHub", "Version": "0.1", "RemoteUrl": "secret"},
                },
            }
        ),
        "lib/DESCRIPTION": (
            "Package: local\nDepends: R (>= 4.0.0), MASS\n"
            "Imports: dplyr,\n    tidyr (>= 1.1)\nLinkingTo: Rcpp\nSuggests: testthat\n"
        ),
    }
    result = inspect_sources(sources)
    assert [(r["name"], r["constraint"], r["line"], r["kind"]) for r in result["requirements"]] == [
        ("R", ">=4.0.0", 2, "runtime"),
        ("MASS", "", 2, "declaration"),
        ("dplyr", "", 3, "declaration"),
        ("tidyr", ">=1.1", 4, "declaration"),
        ("Rcpp", "", 5, "declaration"),
        ("R", "==4.4.2", None, "runtime"),
        ("MASS", "==7.3-61", None, "declaration"),
    ]
    assert {r["language"] for r in result["requirements"]} == {"r"}
    assert len(result["issues"]) == 2
    assert "secret" not in str(result)


def test_r_quoted_calls_namespaces_and_dynamic_names(tmp_path):
    marker = tmp_path / "effect"
    result = inspect_sources(
        {
            "test.R": (
                f'file.create("{marker}")\n# library(wrong)\n'
                "msg <- 'library(fake) and x::fn()'\n"
                'library( package = "sf" )\n'
                'if (requireNamespace("readr", quietly=TRUE)) readr::read_csv("x")\n'
                "require(\n  dplyr)\n"
                "tidyr:::internal()\n"
                "library(pkg, character.only=TRUE)\nrequireNamespace(pkg)\n"
            )
        }
    )
    assert not marker.exists()
    assert [(r["name"], r["line"]) for r in result["requirements"]] == [
        ("sf", 4),
        ("readr", 5),
        ("dplyr", 6),
        ("tidyr", 8),
    ]
    assert [i["line"] for i in result["issues"]] == [9, 10]


def test_no_remote_origins_or_instructions_are_reflected():
    result = inspect_sources(
        {
            "requirements.in": (
                "local @ https://secret@example.invalid/private.whl\n"
                "-e git+https://secret@example.invalid/private.git\n"
                "--index-url https://secret@example.invalid\n"
                "name===secret\n"
                "optional; python_version < '3'\n"
            ),
            "DESCRIPTION": "Imports: name\nRemotes: secret/repository\n",
            "environment.yml": "channels: [secret]",
        }
    )
    assert not result["requirements"]
    assert len(result["issues"]) == 7
    assert "secret" not in str(result)
    assert "https://" not in str(result)
    assert not is_source("analysis.py.txt")
    assert not is_source("unrelated.csv")


def test_r_group_load_and_install_instructions_are_distinct():
    sources = {
        "requirements.R": (
            "pacman::p_load(\n  broom, # oldname,\n   'here',\n  ggplot2, broom\n)\n"
            "p_load(char = c('dynamic', x))\n"
            "install.packages('not_an_import', repos='https://private')\n"
            "BiocManager::install('candidate')\n"
        )
    }
    result = inspect_sources(sources)
    assert [(r["name"], r["line"]) for r in result["requirements"]] == [
        ("pacman", 1),
        ("broom", 2),
        ("here", 3),
        ("ggplot2", 4),
        ("BiocManager", 8),
    ]
    assert [i["line"] for i in result["issues"]] == [6, 7, 8]
    assert "private" not in str(result)
    assert "candidate" not in str(result)


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("renv.lock", '{"R":[],"Packages":{}}'),
        ("renv.lock", '{"Packages":{},"Packages":{}}'),
        ("renv.lock", "[" * 4000),
        ("pyproject.toml", "[project]\ndependencies = 'wrong'"),
        ("src.py", "def run("),
        ("main.py", "import a\n\x00\nimport b"),
        ("src.R", "s <- 'unfinished"),
        ("requirements.txt", "--wrong\n" * 5000),
        ("requirements.txt", "x" * 2**21),
    ],
)
def test_incomplete_inputs_are_visible(name, bad):
    result = inspect_sources({name: bad})
    assert is_source(name)
    assert not result["requirements"]
    assert 0 < len(result["issues"]) < 5000
    assert all(item["path"] == name for item in result["issues"])
