"""Locate test sources in the selected public installation, without downloading any data."""

import json
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
DATA_ROOT = Path(os.environ.get("RESEARCH_DATA_ROOT") or PROJECT).resolve()


def pinned_upstream(name: str) -> Path:
    manifest = PROJECT / "research_data/preprocessing/public_sources.json"
    spec = json.loads(manifest.read_text())[name]
    revision = spec.get("commit")
    snapshot = "snapshot-" + revision[:12] if revision else spec["version"]
    return DATA_ROOT / "databases" / name / "original" / snapshot / "upstream"


def original_source(name: str) -> Path | None:
    """Large raw roundtrips are opt-in, via a single source or the full installation."""
    if location := os.environ.get(f"RESEARCH_DATA_{name.upper()}_SOURCE"):
        return Path(location)
    if not os.environ.get("RESEARCH_DATA_ROOT"):
        return None
    path = pinned_upstream(name)
    if name in {"grambank", "wals", "dplace"}:
        path /= "cldf"
    return path if path.is_dir() else None
