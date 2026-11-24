"""Application source binding for independent numerical execution."""

from __future__ import annotations

import configparser
from pathlib import Path

import research_methods
from research_methods.dependence.phylogeny import bm_branch_basis, foundation_bm_branch_basis
from research_methods.execution import (
    _new_directory as _new_directory,
)
from research_methods.execution import (
    _run_r as _run_r,
)
from research_methods.execution import (
    _seal as _seal,
)
from research_methods.execution import (
    _verify as _verify,
)
from research_methods.execution import (
    digest as digest,
)
from research_methods.execution import (
    process_identity as process_identity,
)
from research_methods.execution import (
    save as save,
)
from research_methods.execution import (
    terminate_owned as terminate_owned,
)

from grammosaic.data.samples.phylogeny import _load_tree, tree_identity
from grammosaic.data.samples.preparation import _identity
from grammosaic.data.samples.readable_utils import key
from grammosaic.data.sources.database import SourceDatabase

ROOT = Path(__file__).resolve().parents[3]
METHODS_ROOT = Path(research_methods.__file__).resolve().parent


def code_path(name):
    """Resolve saved logical code names in either installed package."""
    if name.startswith("research_methods/"):
        return METHODS_ROOT / name.removeprefix("research_methods/")
    return ROOT / name


def build_phylogeny(source, catalog, rows, resources, expected_tree_hash):
    """Full-tree BM resources bound to the frozen source and catalog."""
    if catalog.header.get("version") == "foundation-analysis-context-v1":
        catalog.check()
        payload = catalog.header["phylogeny"]
        basis = foundation_bm_branch_basis(payload, rows)
        families = {
            row["language_object_key"]: catalog.by_key(row["language_object_key"])
            .get("classification", {})
            .get("language_classification_root_code")
            for row in rows
        }
        return basis, families, None
    tree_hash = tree_identity(resources.edge_tree)
    if tree_hash != expected_tree_hash:
        raise ValueError("Tree differs from frozen catalog")
    tree = _load_tree(str(resources.edge_tree), tree_hash)
    database = SourceDatabase(resources.prepared_root / "glottolog")
    identity = _identity(database.description()).model_dump(mode="json")
    if identity != catalog.header["sources"]["glottolog"]:
        raise ValueError("Classification source differs from frozen catalog")
    records = list(database.records("languoids"))
    if (
        key("languoids", records)
        != catalog.header["source_table_content_ids"]["glottolog"]["languoids"]
    ):
        raise ValueError("Full classification bytes differ from frozen catalog")
    type_path = (
        resources.data_root
        / "public/glottolog"
        / identity["snapshot"]
        / "upstream/config/language_types.ini"
    )
    if (
        digest(type_path)
        != source.data_enrichment["catalog_context"]["bindings"]["type_config_identity"]
    ):
        raise ValueError("Classification types differ from frozen catalog")
    parser = configparser.ConfigParser()
    parser.read(type_path)
    pseudo = {parser[s].get("pseudo_family_id", "").strip() for s in parser.sections()}
    nodes = {r["ID"]: r for r in records}
    families = {}
    for code in tree.paths:
        root = next(iter(nodes[code].get("ancestors", [])), code)
        families[code] = f"independent:{code}" if root in pseudo else root
    return bm_branch_basis(tree.paths, tree.depths, rows), families, type_path
