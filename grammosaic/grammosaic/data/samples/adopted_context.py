"""Required adopted society coordinates and language genealogy facts."""

import math


def adopted_coordinates(language, society):
    """Return adopted coordinates when point and phylogeny evidence are available."""
    point, phy = society["analysis_point"], language["phylogeny"]
    lat, lon = point.get("latitude"), point.get("longitude")
    if (
        point["state"] != "valid"
        or type(lat) not in (int, float)
        or type(lon) not in (int, float)
        or not math.isfinite(lat)
        or not math.isfinite(lon)
        or not -90 <= lat <= 90
        or not -180 <= lon <= 180
        or not phy.get("reference_id")
    ):
        return None
    return lat, lon
