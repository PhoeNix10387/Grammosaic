"""Read source coordinates for sample exploration and numerical inputs."""

import math


def valid_area_point(latitude, longitude) -> tuple[tuple[float, float] | None, str]:
    """Read a complete finite point without mixing fields or repairing the source."""
    point_state = "valid"
    point = None
    if latitude in (None, "") or longitude in (None, ""):
        point_state = "missing"
    else:
        try:
            lat, lon = float(latitude), float(longitude)
            if (
                isinstance(latitude, bool)
                or isinstance(longitude, bool)
                or not math.isfinite(lat)
                or not math.isfinite(lon)
                or not -90 <= lat <= 90
                or not -180 <= lon <= 180
            ):
                point_state = "invalid"
            else:
                point = (lat, lon)
        except (TypeError, ValueError, OverflowError):
            point_state = "invalid"
    return point, point_state
