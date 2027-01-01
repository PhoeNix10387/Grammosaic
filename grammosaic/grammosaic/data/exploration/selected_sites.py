"""Exact, temporary slices of an already resolved correspondence frame."""

from grammosaic.data.exploration.sampling import summarize_sites
from grammosaic.errors import ConflictError


def positions_for(sites, keys, indices=None):
    """A specific society pins its link. A language alone selects all of its links."""
    selected = set(keys)
    if indices is not None:
        positions = set(indices)
        if not positions or min(positions) < 0 or max(positions) >= len(sites):
            raise ConflictError("选中的配对位置不在原样本中。")
        linked = {k for i in positions for k in sites[i]["object_keys"]}
        if not selected <= linked or any(
            not selected.intersection(sites[i]["object_keys"]) for i in positions
        ):
            raise ConflictError("选中的原对象与配对位置不一致，请重新选择。")
        return positions
    specific = {
        site["language_key"]
        for site in sites
        if site["society_key"] in selected and site["language_key"] is not None
    }
    return {
        i
        for i, site in enumerate(sites)
        if site["society_key"] in selected
        or (site["language_key"] not in specific and selected.intersection(site["object_keys"]))
    }


def project_sample(sample, positions, *, allocate=False):
    """Never re-match endpoints. Only a newly formed sample re-allocates weights."""
    sites = [row for i, row in enumerate(sample["sample_sites"]) if i in positions]
    candidates = [row for i, row in enumerate(sample["candidates"]) if i in positions]
    # Members follow the usable candidates in order. Unusable and ambiguous rows are
    # still part of the frame and remain available for missingness calculations.
    usable = (i for i, site in enumerate(sample["sample_sites"]) if site["common_usable"] is True)
    points = [p for i, p in zip(usable, sample["members"], strict=True) if i in positions]
    if allocate and sample["basis"] == "language_equal_paired":
        sites = [dict(site) for site in sites]
        points = [dict(row) for row in points]
        candidates = [
            {k: v for k, v in row.items() if k not in {"weight", "complete_societies"}}
            for row in candidates
        ]
    return {
        **sample,
        **summarize_sites(
            sites,
            candidates,
            points,
            sample["basis"],
            sample.get("pair_qualifications"),
            allocate=allocate,
        ),
    }


def site_objects(sites, positions):
    return {key for i in positions for key in sites[i]["object_keys"]}


def ambiguous_site(site):
    return "ambiguous_language_identity" in site["reasons"].values()


def split_objects(sites, selected, observations, object_keys):
    """A rejected crosswalk need not invalidate an exact language–society pair."""
    other = set(range(len(sites))) - selected
    requested = set(object_keys)
    left = requested.copy()
    for i in selected:
        site = sites[i]
        if not ambiguous_site(site):
            left.update(site["object_keys"])
        elif site["society_key"] and site["language_key"] in site["object_keys"]:
            pair = {site["language_key"], site["society_key"]}
            if requested.intersection(pair):
                left.update(pair)
    right = site_objects(sites, other)
    right.update(r.object_key for r in observations if r.object_key not in left)
    return left, right
