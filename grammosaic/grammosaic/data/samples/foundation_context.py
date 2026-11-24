"""Immutable native foundation objects and their independent reference evidence."""

import json
import tempfile
from copy import deepcopy
from pathlib import Path

from grammosaic.data.samples.readable_utils import key
from grammosaic.data.sources.frozen import FrozenFiles, digest

VERSION = "foundation-analysis-context-v1"


class FrozenFoundationContext:
    def __init__(self, directory, *, expected_id=None):
        self.directory = Path(directory)
        path = self.directory / "context.json"
        self._guard = FrozenFiles({path: digest(path)})
        payload = json.loads(path.read_text())
        if payload.get("version") != VERSION:
            raise ValueError("Unsupported foundation context")
        self.id = payload["id"]
        if self.id != key(VERSION, {k: v for k, v in payload.items() if k != "id"}):
            raise ValueError("Foundation context content identity differs")
        if expected_id is not None and self.id != expected_id:
            raise ValueError("Foundation context identity differs")
        self._objects = {o["object_key"]: o for o in payload["objects"]}
        if len(self._objects) != len(payload["objects"]):
            raise ValueError("Repeated foundation object")
        self.header = {k: v for k, v in payload.items() if k != "objects"}

    def check(self):
        self._guard.check()

    def select(self, object_keys):
        self.check()
        return {k: deepcopy(self._objects[k]) for k in object_keys}

    def by_key(self, object_key):
        return self.select([object_key])[object_key]


def freeze_foundation_context(
    directory, *, objects, sources, references, phylogeny, classification_nodes, provenance
):
    payload = dict(
        version=VERSION,
        objects=objects,
        sources=sources,
        references=references,
        phylogeny=phylogeny,
        classification_nodes=classification_nodes,
        provenance=provenance,
    )
    payload["id"] = key(VERSION, payload)
    directory = Path(directory)
    if directory.exists():
        raise FileExistsError(directory)
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent, prefix=".foundation-context-") as temp:
        stage = Path(temp) / "context"
        stage.mkdir()
        (stage / "context.json").write_text(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n"
        )
        stage.rename(directory)
    return FrozenFoundationContext(directory, expected_id=payload["id"])


def open_analysis_context(path, expected_id=None):
    directory = Path(path)
    if directory.is_dir() and (directory / "context.json").exists():
        return FrozenFoundationContext(directory, expected_id=expected_id)
    from grammosaic.data.samples.catalog_context_store import CatalogContextReader

    return CatalogContextReader(directory, expected_id=expected_id)
