"""Reproducible paper-style nearest representative point Area transfer.

The two random draws and first-distance-minimum choice are explicit. These
predictions are research evidence, not adopted original AUTOTYP coding.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict

import numpy as np

from grammosaic.data.samples.coordinates import valid_area_point

EARTH_RADIUS_KM = 6378.388  # fields::rdist.earth(..., miles=FALSE) default.
NEAREST_RULE_VERSION = "paper-nearest-area-pilot-v1"


AREA_METHOD = "paper_nearest"

PAPER_DOI = "10.1126/sciadv.adf7704"

PAPER_CITATION = (
    "Shcherbakova et al. (2023). Societies of strangers do not speak less complex languages. "
    "Science Advances 9(33), eadf7704. doi:10.1126/sciadv.adf7704."
)

PAPER_CODE_COMMIT = "3abede874ed1ad57751ca01f7e0094a7df159675"

PAPER_CODE_URL = (
    "https://github.com/OlenaShcherbakova/Sociodemographic_factors_complexity/blob/"
    + PAPER_CODE_COMMIT
    + "/assigning_AUTOTYP_areas.R#L33-L81"
)


def _unit(point):
    lat, lon = (math.radians(value) for value in point)
    return (math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat))


def _group_order(key):
    code, area = key
    return (code is None, code or "", area is None, area or "")


class PaperNearestArea:
    """One representative per original code+Area group, then uniform code Area.

    RNG is Python's local Random instance; it does not reproduce R's random
    stream. The algorithm preserves the paper's two sampling distributions.
    Source guards follow the existing point contract, with no repairs/retries.
    """

    def __init__(self, register: list[dict], *, seed: int):
        if type(seed) is not int:
            raise ValueError("Nearest Area seed must be an integer")
        self.seed = seed
        self.rng = random.Random(seed)
        groups = defaultdict(list)
        for ordinal, record in enumerate(register, 1):
            groups[(record.get("Glottocode"), record.get("Area"))].append((ordinal, record))
        self.representatives = []
        self.areas = defaultdict(list)
        for group in sorted(groups, key=_group_order):
            ordinal, row = self.rng.choice(groups[group])
            code, area = group
            point, state = valid_area_point(row.get("Latitude"), row.get("Longitude"))
            if code and area:
                self.areas[code].append(area)
            self.representatives.append(
                {
                    "seed": seed,
                    "register_ordinal": ordinal,
                    "register_lid": row.get("LID"),
                    "register_language": row.get("Language"),
                    "glottocode": code,
                    "area": area,
                    "latitude": point[0] if point else None,
                    "longitude": point[1] if point else None,
                    "point_state": state,
                    "source_group_size": len(groups[group]),
                    "distance_eligible": bool(code and area and point is not None),
                }
            )
        self.donors = [row for row in self.representatives if row["distance_eligible"]]
        self.units = np.array([_unit((row["latitude"], row["longitude"])) for row in self.donors])

    def predict(self, targets: list[dict], *, exclude_target_code: bool = False) -> list[dict]:
        """Predict in target order, preserving missing points and original donors.

        The exclusion variant holds out every representative of the target
        original code, including its other Areas. It is a quality diagnostic.
        """
        points = [valid_area_point(row.get("latitude"), row.get("longitude")) for row in targets]
        valid = [position for position, (point, _) in enumerate(points) if point is not None]
        distances = {}
        if self.donors and valid:
            target_units = np.array([_unit(points[position][0]) for position in valid])
            matrix = EARTH_RADIUS_KM * np.arccos(np.clip(target_units @ self.units.T, -1, 1))
            distances = dict(zip(valid, matrix, strict=True))
        result = []
        for position, target in enumerate(targets):
            point, state = points[position]
            base = {
                "seed": self.seed,
                "prediction_area": None,
                "prediction_state": "point_" + state if point is None else "no_reference_points",
                "donor_glottocode": None,
                "donor_register_ordinal": None,
                "donor_register_lid": None,
                "donor_point_area": None,
                "donor_latitude": None,
                "donor_longitude": None,
                "distance_km": None,
                "same_target_code": None,
                "distance_tie_count": 0,
                "donor_area_candidate_count": 0,
                "other_point_area_distance_km": None,
                "distance_gap_km": None,
            }
            if position not in distances:
                result.append(base)
                continue
            distance = distances[position].copy()
            if exclude_target_code and target.get("glottocode"):
                for index, donor in enumerate(self.donors):
                    if donor["glottocode"] == target["glottocode"]:
                        distance[index] = np.inf
            nearest = int(np.argmin(distance))
            if not math.isfinite(float(distance[nearest])):
                result.append(base)
                continue
            donor = self.donors[nearest]
            candidates = self.areas[donor["glottocode"]]
            # A donor code's distinct Areas, not the weight of its original rows.
            chosen = self.rng.choice(candidates)
            other = min(
                (
                    float(distance[i])
                    for i, row in enumerate(self.donors)
                    if row["area"] != donor["area"] and math.isfinite(float(distance[i]))
                ),
                default=None,
            )
            result.append(
                {
                    **base,
                    "prediction_area": chosen,
                    "prediction_state": "single",
                    "donor_glottocode": donor["glottocode"],
                    "donor_register_ordinal": donor["register_ordinal"],
                    "donor_register_lid": donor["register_lid"],
                    "donor_point_area": donor["area"],
                    "donor_latitude": donor["latitude"],
                    "donor_longitude": donor["longitude"],
                    "distance_km": float(distance[nearest]),
                    "same_target_code": target.get("glottocode") == donor["glottocode"],
                    "distance_tie_count": int(np.sum(distance == distance[nearest])),
                    "donor_area_candidate_count": len(candidates),
                    "other_point_area_distance_km": other,
                    "distance_gap_km": other - float(distance[nearest])
                    if other is not None
                    else None,
                }
            )
        return result
