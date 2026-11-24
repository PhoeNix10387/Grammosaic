"""Shared synthetic fixtures; no scientific recomputation."""

import json

from grammosaic.research.code_inputs import MaterialsInput, resolve_files


def export(f, directory, materials):
    requests = [
        MaterialsInput(name=kind, kind=kind, material_ids=[m["id"] for m in materials])
        for kind in ["materials", "context", "sample"]
    ]
    resolved = resolve_files(f.service.research, f.owner, f.research["id"], requests, directory)
    return {r.name: json.loads((directory / r.name).read_text()) for r in resolved}, resolved
