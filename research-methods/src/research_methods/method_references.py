"""Bibliographic support for individual methodological choices."""

import json
from functools import cache
from importlib.resources import files

_SPATIAL_STUDY = ("typology-spatial", "typology-erratum")


@cache
def _catalogue():
    path = files("research_methods").joinpath("method_references.json")
    return json.loads(path.read_text(encoding="utf-8"))


def method_references(*keys):
    """Return the requested records together with any companion correction or paper."""
    if any(key in keys for key in (*_SPATIAL_STUDY, "typology-settings")):
        keys += _SPATIAL_STUDY
    return [dict(_catalogue()[key]) for key in dict.fromkeys(keys)]


def reference_by_url(url):
    """Resolve an explicitly cited method URL to its curated bibliographic record."""
    for entry in _catalogue().values():
        if entry["url"] == url:
            return dict(entry)
    # Preserve the URL in older drafts. A moving branch cannot identify a commit.
    if url == (
        "https://github.com/OlenaShcherbakova/Sociodemographic_factors_complexity"
        "/blob/main/set_up_inla.R"
    ):
        return {
            "citation": "Shcherbakova et al. R-INLA analysis setup (unversioned link).",
            "url": url,
            "supports": "Identifies the authors' script. The cited revision is unknown.",
        }
    return None
