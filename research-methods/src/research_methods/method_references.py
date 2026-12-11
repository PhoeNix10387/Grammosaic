"""Bibliographic support for individual methodological choices."""

import json
from functools import cache
from importlib.resources import files


@cache
def _catalogue():
    path = files("research_methods").joinpath("method_references.json")
    return json.loads(path.read_text(encoding="utf-8"))


def method_references(*keys):
    """Return citation, canonical URL and supported step for the requested methods."""
    return [dict(_catalogue()[key]) for key in dict.fromkeys(keys)]


def reference_by_url(url):
    """Resolve an explicitly cited method URL to its curated bibliographic record."""
    for entry in _catalogue().values():
        if entry["url"] == url:
            return dict(entry)
    return None
