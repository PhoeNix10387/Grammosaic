"""Provisional raster-outline candidates, independent of record/Area labels.

Pixel polygons retain source-map framing and wrap. They are derived review
material, not official AUTOTYP geometry or a production assignment policy.
"""

from math import atan, degrees, exp, hypot, isfinite, log, pi, radians, tan

from grammosaic.data.samples.coordinates import valid_area_point

BOUNDARY_VERSION = "global-area-coordinate-draft-v1"


def _ring_point(x, y, ring):
    """Return closed-ring containment and minimum Euclidean segment distance."""
    inside, distance = False, float("inf")
    for (ax, ay), (bx, by) in zip(ring, [*ring[1:], ring[0]], strict=True):
        dx, dy = bx - ax, by - ay
        denominator = dx * dx + dy * dy
        fraction = min(1, max(0, ((x - ax) * dx + (y - ay) * dy) / denominator))
        distance = min(distance, hypot(x - ax - fraction * dx, y - ay - fraction * dy))
        if (ay > y) != (by > y) and x < ax + (y - ay) * dx / dy:
            inside = not inside
    return inside or distance < 1e-9, distance


class CoordinateAreaDraft:
    """Classify coordinate candidates without a code, region or reference label."""

    def __init__(self, draft: dict):
        if draft.get("version") != BOUNDARY_VERSION:
            raise ValueError("Unreviewed coordinate-draft version")
        self.transform = draft["registration"]
        coefficients = (
            "x_intercept_px",
            "x_slope_px_per_deg",
            "y_intercept_px",
            "y_slope_px_per_transformed_deg",
        )
        if any(not isfinite(self.transform[field]) for field in coefficients):
            raise ValueError("Nonfinite image registration")
        if (
            self.transform["x_slope_px_per_deg"] <= 0
            or self.transform["y_slope_px_per_transformed_deg"] >= 0
        ):
            raise ValueError("Expected east-right, north-up registration")
        self.width, self.height = draft["source"]["size"]
        self.band = draft["registration_band_px"] + draft["tracing_allowance_px"]
        if not isfinite(self.band) or self.band < 0:
            raise ValueError("Invalid draft screening margin")
        self.areas = draft["areas"]
        names = [row["area"] for row in self.areas]
        if not names or len(names) != len(set(names)):
            raise ValueError("Draft Area identities must be unique")
        for row in self.areas:
            if not row["polygons_px"]:
                raise ValueError("Empty Area geometry")
            for ring in row["polygons_px"]:
                if len(ring) < 3 or len({tuple(p) for p in ring}) != len(ring):
                    raise ValueError("Degenerate or repeated ring vertices")
                if any(
                    len(p) != 2
                    or not all(isfinite(v) for v in p)
                    or not (0 <= p[0] <= self.width - 1 and 0 <= p[1] <= self.height - 1)
                    for p in ring
                ):
                    raise ValueError("Ring vertex outside finite image frame")

    def project(self, latitude, longitude):
        transform = self.transform
        x = transform["x_intercept_px"] + transform["x_slope_px_per_deg"] * longitude
        y = transform["y_intercept_px"] + transform["y_slope_px_per_transformed_deg"] * degrees(
            log(tan(pi / 4 + radians(latitude) / 2))
        )
        return x, y

    def unproject(self, x, y):
        transform = self.transform
        longitude = (x - transform["x_intercept_px"]) / transform["x_slope_px_per_deg"]
        ordinate = (y - transform["y_intercept_px"]) / transform["y_slope_px_per_transformed_deg"]
        return degrees(2 * atan(exp(radians(ordinate))) - pi / 2), longitude

    def predict(self, latitude, longitude):
        point, point_state = valid_area_point(latitude, longitude)
        empty = {
            "prediction_area": None,
            "central_area": None,
            "central_state": "unavailable",
            "prediction_state": None,
            "pixel_x": None,
            "pixel_y": None,
            "frame_edge_distance_px": None,
            "candidate_count": 0,
            "interior_count": 0,
            "candidates": [],
        }
        if point is None:
            return {**empty, "prediction_state": f"point_{point_state}"}
        lat, lon = point
        if abs(lat) == 90:
            return {**empty, "prediction_state": "outside_map_frame"}
        x, y = self.project(lat, lon)
        period = 360 * self.transform["x_slope_px_per_deg"]
        positions = [(x + offset * period, y, offset) for offset in (-1, 0, 1)]
        positions = [p for p in positions if 0 <= p[0] <= self.width - 1]
        if not positions or not 0 <= y <= self.height - 1:
            return {**empty, "prediction_state": "outside_map_frame"}
        # At a duplicated date-line strip inspect BOTH occurrences, never
        # extrapolate clipped polygons or use a source reference to choose one.
        px, py, _ = min(positions, key=lambda p: abs(p[2]))
        frame_distance = min(min(p[0], self.width - 1 - p[0]) for p in positions)
        frame_distance = min(frame_distance, y, self.height - 1 - y)
        candidates = []
        for row in self.areas:
            domain = row.get("latitude_domain")
            if domain and not domain["minimum"] <= lat <= domain["maximum"]:
                continue
            probes = [
                (*_ring_point(qx, qy, ring), qx, qy, offset)
                for qx, qy, offset in positions
                for ring in row["polygons_px"]
            ]
            inside = any(probe[0] for probe in probes)
            best = (
                min((p for p in probes if p[0]), key=lambda p: p[1])
                if inside
                else min(probes, key=lambda p: p[1])
            )
            if not inside and best[1] > self.band:
                continue
            candidates.append(
                {
                    "area": row["area"],
                    "inside_outline": inside,
                    "edge_distance_px": best[1],
                    "within_screening_margin": best[1] <= self.band,
                    "unresolved_interior": row["unresolved_interior"],
                    "evidence": row["evidence"],
                    "pixel_x": best[2],
                    "pixel_y": best[3],
                    "longitude_wrap": best[4],
                }
            )
        interior = [c for c in candidates if c["inside_outline"]]
        central = (
            interior[0]["area"]
            if len(interior) == 1 and not interior[0]["unresolved_interior"]
            else None
        )
        central_state = (
            "unique_outline"
            if central is not None
            else "unresolved_interior"
            if any(c["unresolved_interior"] for c in interior)
            else "overlapping_outlines"
            if interior
            else "uncovered"
        )
        state = (
            "unresolved_interior"
            if any(c["unresolved_interior"] for c in candidates)
            else "map_frame_edge"
            if frame_distance <= self.band
            else "uncovered"
            if not candidates
            else "near_outline"
            if any(c["within_screening_margin"] for c in candidates)
            else "overlapping_outlines"
            if len(interior) > 1
            else "unique_interior"
        )
        return {
            "prediction_area": central if state == "unique_interior" else None,
            "central_area": central,
            "central_state": central_state,
            "prediction_state": state,
            "pixel_x": px,
            "pixel_y": py,
            "frame_edge_distance_px": frame_distance,
            "candidate_count": len(candidates),
            "interior_count": len(interior),
            "candidates": candidates,
        }
