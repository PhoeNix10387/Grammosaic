"""Explicit standalone command defaults, independent of the calling directory."""

import os
from pathlib import Path


def default_library():
    return Path(
        os.environ.get(
            "RESEARCH_LITERATURE_LIBRARY", Path(__file__).resolve().parents[2] / "library"
        )
    )


def model_cache():
    value = os.environ.get("RESEARCH_LITERATURE_MODEL_CACHE")
    return (
        Path(value)
        if value
        else Path(__file__).resolve().parents[3] / "model-assets" / "huggingface" / "hub"
    )
