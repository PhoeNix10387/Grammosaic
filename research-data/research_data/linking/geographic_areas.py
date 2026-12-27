"""Independent geographic Areas from immutable source coordinates and AUTOTYP points."""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import sqlite3
import tempfile
from collections import Counter
from contextlib import suppress
from decimal import Context, Decimal, InvalidOperation, localcontext
from pathlib import Path

from ..access import open_database
from ..source_catalog import OBJECT_SOURCES as SOURCES
from .selection import object_records, reference_records

FORMAT = "geographic-areas-v2"
EARTH_RADIUS_KM = 6378.388
RULE = "nearest-original-reference-point-exact-ties-stable-coordinate-v2"


def _root(root=None):
    return (
        Path(root or os.environ.get("RESEARCH_DATA_ROOT") or Path(__file__).resolve().parents[2])
        .expanduser()
        .resolve()
    )


def _default_path(root):
    return root / "associations" / "geographic-areas" / "prepared" / "data.sqlite"


def _dump(value):
    return json.dumps(value, ensure_ascii=False, default=str, allow_nan=False)


def _coordinate(value):
    """Store source decimals exactly, including explicit non-finite spellings."""
    if value is None or value == "":
        return None
    return str(value)


def _point(latitude, longitude):
    if latitude in (None, "") or longitude in (None, ""):
        return None, "missing"
    try:
        if isinstance(latitude, bool) or isinstance(longitude, bool):
            return None, "invalid"
        lat, lon = Decimal(str(latitude)), Decimal(str(longitude))
        if (
            not lat.is_finite()
            or not lon.is_finite()
            or not -90 <= lat <= 90
            or not -180 <= lon <= 180
        ):
            return None, "invalid"
        # Use one physical point for distance, caching and seeded tie selection.
        # The source records retain their original longitude.
        if lat in (-90, 90):
            lon = Decimal(0)
        elif lon == 180:
            lon = Decimal(-180)
        return (lat, lon), "valid"
    except (InvalidOperation, ValueError, TypeError):
        return None, "invalid"


def _distance(first, second):
    lat1, lon1, lat2, lon2 = map(math.radians, map(float, (*first, *second)))
    h = min(
        1.0,
        max(
            0.0,
            math.sin((lat2 - lat1) / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2,
        ),
    )
    return EARTH_RADIUS_KM * 2 * math.atan2(math.sqrt(h), math.sqrt(1 - h))


def _sin_degrees(angle):
    """Decimal sine for 0..90 degrees, used only to resolve close neighbours."""
    if angle == 90:
        return Decimal(1)
    pi = Decimal("3.141592653589793238462643383279502884197169399375105820974944592")
    term = total = angle * pi / 180
    square = term * term
    n = 2
    while term:
        term *= -square / (n * (n + 1))
        if total + term == total:
            break
        total += term
        n += 2
    return total


def _haversine(first, second):
    lat, lon = first
    other_lat, other_lon = second
    delta = abs(lon - other_lon)
    return (
        _sin_degrees(abs(lat - other_lat) / 2) ** 2
        + _sin_degrees(90 - abs(lat)) * _sin_degrees(90 - abs(other_lat))
        * _sin_degrees(min(delta, 360 - delta) / 2) ** 2
    )


def _nearest(point, locations):
    distances = [_distance(point, location) for location in locations]
    minimum = min(distances)
    # Screen generously even near antipodes, where inversion is ill-conditioned.
    # This margin is never a tie criterion. Rank by monotone haversine before
    # conversion to km, preserving the source decimals through subtraction.
    nearby = [i for i, value in enumerate(distances) if value <= minimum + 0.001]
    if len(nearby) > 1:
        with localcontext(Context(prec=60)):
            scores = {i: _haversine(point, locations[i]) for i in nearby}
            best = min(scores.values())
            nearby = [i for i, value in scores.items() if value == best]
    return distances[nearby[0]], nearby


def _canonical(value):
    # Decimal.normalize() uses the active context and could round long source decimals.
    if value == 0:
        return "0"
    result = format(value, "f")
    return result.rstrip("0").rstrip(".") if "." in result else result


def _choice(seed, point, candidates):
    payload = _dump([seed, *map(_canonical, point)]).encode("utf-8")
    rng = random.Random(int.from_bytes(hashlib.sha256(payload).digest(), "big"))
    return rng.choice(candidates)


def prepare(root, output=None, *, seed) -> Path:
    """Publish a new association store, refusing to overwrite any existing target.

    Each source identity remains independent of Glottocode and analysis eligibility.
    AUTOTYP's published Area wins even without coordinates. Otherwise the chosen
    nearest original AUTOTYP point supplies its own Area, with exact distance ties
    drawn using a coordinate-local seeded generator and LID-sorted candidates.
    """
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    root = _root(root)
    output = Path(output).expanduser().absolute() if output else _default_path(root)
    if output.suffix not in (".sqlite", ".db"):
        output = output / "data.sqlite"
    if output.exists():
        raise FileExistsError(output)
    inputs, objects, refs, seen = {}, [], [], set()
    areas = []
    for source in SOURCES:
        with open_database(source, root=root) as reader:
            inputs[source] = {"path": str(reader.path), "source": reader.metadata["source"]}
            if source == "autotyp":
                areas = reader.areas()
            for row in reader.societies() if source == "dplace" else reader.languages():
                source_id = str(row["society_id"] if source == "dplace" else row["language_id"])
                collection = row.get("society_collection_id") if source == "dplace" else None
                object_id = ":".join(
                    str(v) for v in (source, collection, source_id) if v is not None
                )
                if object_id in seen:
                    raise ValueError(f"Duplicate source object: {object_id}")
                seen.add(object_id)
                point, status = _point(row.get("latitude"), row.get("longitude"))
                source_area = row.get("area") if source == "autotyp" else None
                source_area = None if source_area == "" else source_area
                obj = dict(
                    object_id=object_id,
                    source=source,
                    source_id=source_id,
                    collection_id=collection,
                    name=row.get("name"),
                    glottocode=row.get("glottocode"),
                    latitude=_coordinate(row.get("latitude")),
                    longitude=_coordinate(row.get("longitude")),
                    source_area=source_area,
                    area=source_area,
                    assignment_method="source_area" if source_area is not None else None,
                    coordinate_status=status,
                    reference_id=None,
                    distance_km=None,
                    tie_count=0,
                )
                objects.append(obj)
                if source == "autotyp" and source_area is not None and point is not None:
                    refs.append(
                        dict(
                            reference_id=object_id,
                            source_id=source_id,
                            name=obj["name"],
                            glottocode=obj["glottocode"],
                            latitude=obj["latitude"],
                            longitude=obj["longitude"],
                            area=source_area,
                        )
                    )
    refs.sort(key=lambda r: r["source_id"])
    locations = [_point(r["latitude"], r["longitude"])[0] for r in refs]
    ties, cache = [], {}
    for obj in objects:
        if obj["source_area"] is not None:
            continue
        point, state = _point(obj["latitude"], obj["longitude"])
        if point is None:
            obj["assignment_method"] = state + "_coordinates"
            continue
        if not refs:
            obj["assignment_method"] = "no_reference_points"
            continue
        if point not in cache:
            distance, candidates = _nearest(point, locations)
            chosen = _choice(seed, point, candidates)
            cache[point] = distance, candidates, chosen
        distance, candidates, chosen = cache[point]
        ref = refs[chosen]
        obj.update(
            area=ref["area"],
            assignment_method="nearest_reference_point",
            reference_id=ref["reference_id"],
            distance_km=distance,
            tie_count=len(candidates),
        )
        ties.extend((obj["object_id"], refs[i]["reference_id"]) for i in candidates)
    metadata = {
        "format": FORMAT,
        "root": str(root),
        "seed": seed,
        "rule": RULE,
        "inputs": inputs,
        "distance_unit": "km",
        "coordinate_unit": "degree",
        "earth_radius_km": EARTH_RADIUS_KM,
        "method_description": (
            "Published AUTOTYP Area has priority. All valid original AUTOTYP "
            "points with published Area are donors; nearest spherical distance uses the original "
            "point's own Area. Equal 60-digit decimal haversines use LID order and SHA256(seed, canonical coordinates) "
            "seeded random choice. No Glottocode merging, coordinate imputation "
            "or eligibility filter."
        ),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, staging = tempfile.mkstemp(prefix=".geographic-areas-", suffix=".sqlite", dir=output.parent)
    os.close(fd)
    try:
        with sqlite3.connect(staging) as db:
            db.executescript("""
                CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE objects(object_id TEXT PRIMARY KEY,source TEXT,
                    collection_id TEXT,data TEXT NOT NULL);
                CREATE INDEX objects_source ON objects(source,collection_id);
                CREATE TABLE refs(reference_id TEXT PRIMARY KEY,data TEXT NOT NULL);
                CREATE TABLE ties(object_id TEXT,reference_id TEXT,
                    PRIMARY KEY(object_id,reference_id));
                CREATE TABLE areas(ordinal INTEGER PRIMARY KEY,data TEXT NOT NULL);
            """)
            db.executemany(
                "INSERT INTO metadata VALUES (?,?)", [(k, _dump(v)) for k, v in metadata.items()]
            )
            db.executemany(
                "INSERT INTO objects VALUES (?,?,?,?)",
                [(r["object_id"], r["source"], r["collection_id"], _dump(r)) for r in objects],
            )
            db.executemany(
                "INSERT INTO refs VALUES (?,?)", [(r["reference_id"], _dump(r)) for r in refs]
            )
            db.executemany("INSERT INTO ties VALUES (?,?)", ties)
            db.executemany(
                "INSERT INTO areas VALUES (?,?)", [(i, _dump(a)) for i, a in enumerate(areas)]
            )
        os.link(staging, output)
    finally:
        os.unlink(staging)
    return output


def _decode(data):
    row = json.loads(data)
    for key in ("latitude", "longitude"):
        if row.get(key) is not None:
            # Invalid source coordinate text remains inspectable.
            with suppress(InvalidOperation):
                row[key] = Decimal(row[key])
    return row


class GeographicAreasReader:
    """Read geographic assignments without opening or modifying the source stores."""

    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        self.connection = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        try:
            self.metadata = {
                k: json.loads(v)
                for k, v in self.connection.execute("SELECT key,value FROM metadata")
            }
            if self.metadata.get("format") != FORMAT or self.metadata.get("rule") != RULE:
                raise ValueError(
                    "Unsupported geographic Area format or rule. Rebuild geographic-areas v2."
                )
        except Exception:
            self.close()
            raise

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def objects(self, source=None, object_ids=None, collection_ids=None):
        for data in object_records(self.connection, source, object_ids, collection_ids):
            yield _decode(data)

    def reference_points(self, reference_ids=None):
        for data in reference_records(self.connection, reference_ids, "geographic reference points"):
            yield _decode(data)

    def areas(self):
        return [
            json.loads(data)
            for (data,) in self.connection.execute("SELECT data FROM areas ORDER BY ordinal")
        ]

    def summary(self):
        sources = {}
        for obj in self.objects():
            current = sources.setdefault(
                obj["source"],
                dict(
                    source_count=0,
                    assigned_count=0,
                    assignment_method_counts=Counter(),
                    coordinate_status_counts=Counter(),
                ),
            )
            current["source_count"] += 1
            current["assigned_count"] += obj["area"] is not None
            current["assignment_method_counts"][obj["assignment_method"]] += 1
            current["coordinate_status_counts"][obj["coordinate_status"]] += 1
        return dict(
            source_count=sum(v["source_count"] for v in sources.values()),
            assigned_count=sum(v["assigned_count"] for v in sources.values()),
            sources=sources,
            reference_count=self.connection.execute("SELECT count(*) FROM refs").fetchone()[0],
            area_count=self.connection.execute("SELECT count(*) FROM areas").fetchone()[0],
            seed=self.metadata["seed"],
            rule=self.metadata["rule"],
            distance_unit="km",
        )

    def assignment(self, object_id):
        rows = list(self.objects(object_ids=[object_id]))
        if not rows:
            raise KeyError(f"Unknown source object: {object_id}")
        obj = rows[0]
        tied = [
            dict(_decode(data), distance_km=obj["distance_km"])
            for (data,) in self.connection.execute(
                "SELECT r.data FROM ties t JOIN refs r USING(reference_id) "
                "WHERE t.object_id=? ORDER BY r.reference_id",
                (object_id,),
            )
        ]
        chosen = next((r for r in tied if r["reference_id"] == obj["reference_id"]), None)
        return dict(object=obj, reference_point=chosen, tied_reference_points=tied)


def open_geographic_areas(root=None, path=None):
    """Open the default association or an explicitly selected SQLite, read-only."""
    if root is not None and path is not None:
        raise ValueError("Specify either root or path, not both")
    return GeographicAreasReader(path if path is not None else _default_path(_root(root)))
