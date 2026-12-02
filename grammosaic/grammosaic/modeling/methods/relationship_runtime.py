"""Application source binding for independent numerical execution."""

from __future__ import annotations

from pathlib import Path

import research_methods
from research_methods.dependence.phylogeny import foundation_bm_branch_basis

ROOT = Path(__file__).resolve().parents[3]
METHODS_ROOT = Path(research_methods.__file__).resolve().parent


def code_path(name):
    """Resolve saved logical code names in either installed package."""
    if name.startswith("research_methods/"):
        return METHODS_ROOT / name.removeprefix("research_methods/")
    return ROOT / name


def build_phylogeny(catalog, rows):
    """Build the BM basis and family mapping from the frozen analysis context."""
    catalog.check()
    basis = foundation_bm_branch_basis(catalog.header["phylogeny"], rows)
    languages = catalog.select({row["language_object_key"] for row in rows})
    families = {
        key: language.get("classification", {}).get("language_classification_root_code")
        for key, language in languages.items()
    }
    return basis, families
