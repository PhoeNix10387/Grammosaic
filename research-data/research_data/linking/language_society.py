"""Independent, source-identity language–society associations.

Only primary codes, fixed Glottolog classification and published coordinates are
inputs. Decisions never depend on measurements, geographic areas or model trees.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import sqlite3
import tempfile
from collections import Counter, defaultdict
from contextlib import suppress
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..access import open_database
from ..selection import identifiers

FORMAT = "language-society-v1"
ALIGNMENT_RULE = "glottolog-primary-code-alignment-v1"
MATCHING_RULE = "qualification-first-nearest-language-v2"
EARTH_RADIUS_KM = 6371.0088
GRAMBANK_EXCLUSIONS = frozenset(("cent2060", "east2449", "ocea1241", "poly1242"))
LANGUAGE_SOURCES = ("grambank", "wals")
PRIORITIES = {"exact_glottocode": 0, "language_to_dialect": 1}


def _root(root=None):
    return (
        Path(root or os.environ.get("RESEARCH_DATA_ROOT") or Path(__file__).resolve().parents[2])
        .expanduser()
        .resolve()
    )


def _default_path(root):
    return root / "associations/language-society/prepared/data.sqlite"


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, allow_nan=False)


def pairing_point(obj) -> tuple[float, float] | None:
    """Return valid source coordinates in degrees, in latitude, longitude order."""
    lat, lon = obj.get("latitude"), obj.get("longitude")
    if lat is None or lon is None or isinstance(lat, bool) or isinstance(lon, bool):
        return None
    try:
        lat, lon = float(lat), float(lon)
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(lat) or not math.isfinite(lon) or abs(lat) > 90 or abs(lon) > 180:
        return None
    return lat, lon


def pairing_distance_km(first, second, *, earth_radius_km=EARTH_RADIUS_KM) -> float | None:
    """Great-circle distance using the pairing store's Earth radius and source points."""
    a, b = pairing_point(first), pairing_point(second)
    if a is None or b is None:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = min(
        1.0,
        max(
            0.0,
            math.sin((lat2 - lat1) / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2,
        ),
    )
    return earth_radius_km * 2 * math.atan2(math.sqrt(h), math.sqrt(1 - h))


def _object(source, row, nodes):
    society = source == "dplace"
    source_id = str(row["society_id" if society else "language_id"])
    collection = row.get("society_collection_id") if society else None
    code = row.get("glottocode")
    reason = (
        "missing_glottocode"
        if not code
        else "unresolved_glottocode"
        if code not in nodes
        else "grambank_excluded_glottocode"
        if source == "grambank" and code in GRAMBANK_EXCLUSIONS
        else None
    )
    return dict(
        object_id=":".join(str(v) for v in (source, collection, source_id) if v is not None),
        source=source,
        source_id=source_id,
        collection_id=collection,
        name=row.get("name"),
        glottocode=code,
        glottolog_level=nodes.get(code, {}).get("level"),
        latitude=row.get("latitude"),
        longitude=row.get("longitude"),
        xd_id=row.get("xd_id") if society else None,
        eligible=reason is None,
        exclusion_reason=reason,
        language_level_glottocodes=row.get("language_level_glottocodes"),
    )


def _relationship(language, society, nodes, scopes):
    lc, sc = language["glottocode"], society["glottocode"]
    if lc == sc:
        return "exact_glottocode"
    ln, sn = nodes[lc], nodes[sc]
    common = scopes[lc] & scopes[sc]
    if "family" in {ln["level"], sn["level"]}:
        return "coarse_group"
    if len(scopes[lc]) != 1 or len(scopes[sc]) != 1:
        return "classification_unavailable"
    if ln["level"] == "language" and sn["level"] == "dialect" and common:
        return "language_to_dialect"
    if ln["level"] == "dialect" and sn["level"] == "language" and common:
        return "dialect_to_language"
    return "nested_dialect" if lc in sn["ancestors"] or sc in ln["ancestors"] else "shared_language"


def _select(profile_id, source, society, candidates, seed):
    selected, tie_count = None, 0
    state = society["exclusion_reason"] or "no_eligible_candidate"
    eligible = [c for c in candidates if c["eligible"]]
    if eligible:
        best = min(PRIORITIES[c["relationship"]] for c in eligible)
        top = [c for c in eligible if PRIORITIES[c["relationship"]] == best]
        for c in eligible:
            c["reason"] = "coordinate_unresolved" if c in top else "lower_qualification"
        if len(top) == 1:
            selected, tie_count = top[0], 1
            selected["reason"] = "selected_unique_eligible"
        elif any(c["distance_km"] is None for c in top):
            state = "coordinate_unresolved"
        else:
            nearest = min(c["distance_km"] for c in top)
            tied = sorted(
                (
                    c
                    for c in top
                    if math.isclose(c["distance_km"], nearest, rel_tol=0, abs_tol=1e-9)
                ),
                key=lambda c: c["language_object_id"],
            )
            tie_count = len(tied)
            for c in top:
                c["reason"] = "not_selected_random_tie" if c in tied else "farther"
            if len(tied) == 1:
                selected = tied[0]
                selected["reason"] = "selected_nearest"
            else:
                payload = dict(
                    rule=MATCHING_RULE,
                    seed=seed,
                    language_source=source,
                    society_object_key=society["object_id"],
                )
                draw = hashlib.sha256(
                    json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest()
                selected = random.Random(int(draw, 16)).choice(tied)
                selected["reason"] = "selected_random_tie"
        if selected:
            selected["selected"] = True
            state = "matched"
    return dict(
        profile_id=profile_id,
        society_object_id=society["object_id"],
        language_object_id=selected["language_object_id"] if selected else None,
        state=state,
        selected_candidate_id=selected["candidate_id"] if selected else None,
        qualification=selected["relationship"] if selected else None,
        distance_km=selected["distance_km"] if selected else None,
        tie_count=tie_count,
    )


def prepare(root, output=None, *, seed, language_sources=None, collection_ids=None) -> Path:
    """Generate immutable associations from prepared sources, refusing overwrite.

    Namespaced society identity seeds independent lotteries. This identity change
    can change an old tie winner; old selections are never forced into this store.
    """
    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be a nonnegative integer")
    root = _root(root)
    output = Path(output).expanduser().absolute() if output else _default_path(root)
    if output.suffix not in (".sqlite", ".db"):
        output /= "data.sqlite"
    if output.exists():
        raise FileExistsError(output)
    sources = list(LANGUAGE_SOURCES) if language_sources is None else identifiers(language_sources)
    unknown = set(sources) - set(LANGUAGE_SOURCES)
    if unknown:
        raise ValueError(f"Unknown language sources: {sorted(unknown)}; choose grambank, wals")
    inputs = {}
    with open_database("glottolog", root=root) as reader:
        inputs["glottolog"] = dict(path=str(reader.path), source=reader.metadata["source"])
        nodes = {
            n["glottocode"]: n for n in reader.nodes(columns=["glottocode", "level", "ancestors"])
        }
    scopes = defaultdict(set)
    for code, node in nodes.items():
        if node["level"] == "language":
            scopes[code].add(code)
            for ancestor in node["ancestors"]:
                scopes[ancestor].add(code)
    for code, node in nodes.items():
        if node["level"] == "dialect":
            scopes[code] = {a for a in node["ancestors"] if nodes[a]["level"] == "language"}
    with open_database("dplace", root=root) as reader:
        inputs["dplace"] = dict(path=str(reader.path), source=reader.metadata["source"])
        raw_societies = list(reader.societies())
    available = sorted({r["society_collection_id"] for r in raw_societies})
    collections = available if collection_ids is None else identifiers(collection_ids)
    if set(collections) - set(available):
        raise ValueError(
            f"Unknown society collections: {sorted(set(collections) - set(available))}; "
            f"choose {available}"
        )
    societies = [
        _object("dplace", r, nodes)
        for r in raw_societies
        if r["society_collection_id"] in collections
    ]
    objects = list(societies)
    languages = {}
    for source in sources:
        with open_database(source, root=root) as reader:
            inputs[source] = dict(path=str(reader.path), source=reader.metadata["source"])
            languages[source] = [_object(source, r, nodes) for r in reader.languages()]
            objects.extend(languages[source])
    if len({o["object_id"] for o in objects}) != len(objects):
        raise ValueError("Duplicate namespaced source object ID")
    profiles, candidates, matches = [], [], []
    for source in sources:
        at_code, at_scope, under = defaultdict(dict), defaultdict(dict), defaultdict(dict)
        for language in languages[source]:
            if not language["eligible"]:
                continue
            code, oid = language["glottocode"], language["object_id"]
            at_code[code][oid] = language
            for scope in scopes[code]:
                at_scope[scope][oid] = language
            for ancestor in nodes[code]["ancestors"]:
                under[ancestor][oid] = language
        for collection in collections:
            pid = f"{source}:{collection}"
            members = [o for o in societies if o["collection_id"] == collection]
            decisions = []
            for society in members:
                edges = []
                if society["eligible"]:
                    code = society["glottocode"]
                    related = dict(at_code[code])
                    for scope in scopes[code]:
                        related.update(at_scope[scope])
                    related.update(under[code])
                    for ancestor in nodes[code]["ancestors"]:
                        related.update(at_code[ancestor])
                    for oid, language in sorted(related.items()):
                        relation = _relationship(language, society, nodes, scopes)
                        cid = hashlib.sha256(
                            _dump([ALIGNMENT_RULE, pid, society["object_id"], oid]).encode()
                        ).hexdigest()
                        edges.append(
                            dict(
                                candidate_id=cid,
                                profile_id=pid,
                                society_object_id=society["object_id"],
                                language_object_id=oid,
                                relationship=relation,
                                eligible=relation in PRIORITIES,
                                distance_km=pairing_distance_km(language, society),
                                selected=False,
                                reason="not_adopted",
                            )
                        )
                decisions.append(_select(pid, source, society, edges, seed))
                candidates.extend(edges)
            matches.extend(decisions)
            profiles.append(
                dict(
                    profile_id=pid,
                    language_source=source,
                    collection_id=collection,
                    original_language_count=len(languages[source]),
                    eligible_language_count=sum(o["eligible"] for o in languages[source]),
                    society_count=len(members),
                    matched_society_count=sum(d["state"] == "matched" for d in decisions),
                    matched_language_count=len(
                        {d["language_object_id"] for d in decisions if d["language_object_id"]}
                    ),
                    state_counts=dict(Counter(d["state"] for d in decisions)),
                )
            )
    metadata = dict(
        format=FORMAT,
        alignment_rule=ALIGNMENT_RULE,
        matching_rule=MATCHING_RULE,
        seed=seed,
        tie_seed_rule="namespaced-society-independent-sha256-v1",
        inputs=inputs,
        earth_radius_km=EARTH_RADIUS_KM,
        distance_tolerance_km=1e-9,
        identity_rule="source:collection:source_id for societies; source:source_id for languages",
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, staging = tempfile.mkstemp(prefix=".language-society-", suffix=".sqlite", dir=output.parent)
    os.close(fd)
    try:
        with sqlite3.connect(staging) as conn:
            conn.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            conn.executemany(
                "INSERT INTO metadata VALUES (?,?)", [(k, _dump(v)) for k, v in metadata.items()]
            )
            conn.execute(
                "CREATE TABLE profiles (profile_id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )
            conn.executemany(
                "INSERT INTO profiles VALUES (?,?)", [(r["profile_id"], _dump(r)) for r in profiles]
            )
            conn.execute(
                "CREATE TABLE objects (object_id TEXT PRIMARY KEY, source TEXT, "
                "collection_id TEXT, payload TEXT NOT NULL)"
            )
            conn.executemany(
                "INSERT INTO objects VALUES (?,?,?,?)",
                [(r["object_id"], r["source"], r["collection_id"], _dump(r)) for r in objects],
            )
            conn.execute("CREATE INDEX objects_scope ON objects(source,collection_id)")
            for table, rows in (("candidates", candidates), ("matches", matches)):
                key = "candidate_id TEXT PRIMARY KEY," if table == "candidates" else ""
                conn.execute(
                    f"CREATE TABLE {table} ({key}profile_id TEXT, society_object_id TEXT, "
                    "language_object_id TEXT, payload TEXT NOT NULL)"
                )
                fields = ["candidate_id"] if table == "candidates" else []
                fields += ["profile_id", "society_object_id", "language_object_id"]
                placeholders = ",".join("?" for _ in range(len(fields) + 1))
                conn.executemany(
                    f"INSERT INTO {table} VALUES ({placeholders})",
                    [tuple(r[k] for k in fields) + (_dump(r),) for r in rows],
                )
                conn.execute(
                    f"CREATE INDEX {table}_society ON {table}(profile_id,society_object_id)"
                )
                conn.execute(
                    f"CREATE INDEX {table}_language ON {table}(profile_id,language_object_id)"
                )
        os.link(staging, output)
    finally:
        os.unlink(staging)
    return output


class LanguageSocietyReader:
    """Read decisions without opening original sources; close after consumption."""

    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        self.connection = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        try:
            self.metadata = {
                k: json.loads(v)
                for k, v in self.connection.execute("SELECT key,value FROM metadata")
            }
            if self.metadata.get("format") != FORMAT:
                raise ValueError(f"Expected {FORMAT} association store")
        except Exception:
            self.connection.close()
            raise

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _rows(self, table, where="1", parameters=()):
        return [
            json.loads(row[0])
            for row in self.connection.execute(
                f"SELECT payload FROM {table} WHERE {where} ORDER BY rowid", parameters
            )
        ]

    def profiles(self, language_source=None, collection_ids=None):
        profiles = self._rows("profiles")
        rows = profiles
        if language_source is not None:
            if language_source not in {r["language_source"] for r in rows}:
                raise ValueError(f"Unknown language source {language_source!r}; inspect profiles()")
            rows = [r for r in rows if r["language_source"] == language_source]
        if collection_ids is not None:
            ids = identifiers(collection_ids)
            available = {r["collection_id"] for r in profiles}
            if set(ids) - available:
                raise ValueError(
                    f"Unknown society collections: {sorted(set(ids) - available)}; "
                    "inspect profiles()"
                )
            rows = [r for r in rows if r["collection_id"] in ids]
        return rows

    def profile_for(self, language_source, collection_id):
        """Resolve a source and society collection to one stored pairing profile."""
        profiles = self.profiles(language_source, [collection_id])
        if len(profiles) != 1:
            raise ValueError(f"No unique profile for {language_source!r}, {collection_id!r}")
        return profiles[0]

    def _profile(self, profile_id):
        for row in self.profiles():
            if row["profile_id"] == profile_id:
                return row
        raise ValueError(f"Unknown profile {profile_id!r}; inspect profiles()")

    def objects(self, profile_id, side=None, *, object_ids=None):
        profile = self._profile(profile_id)
        if side not in (None, "language", "society"):
            raise ValueError("side must be 'language', 'society', or None")
        conditions, parameters = self._object_scope(profile, side)
        selected = None if object_ids is None else identifiers(object_ids)
        if selected == []:
            return []
        if selected is not None:
            placeholders = ",".join("?" for _ in selected)
            conditions = f"({conditions}) AND object_id IN ({placeholders})"
            parameters.extend(selected)
        rows = self._rows("objects", conditions, parameters)
        if selected is not None and (unknown := set(selected) - {r["object_id"] for r in rows}):
            raise ValueError(f"Unknown object IDs for {profile_id}/{side}: {sorted(unknown)}")
        return [self._decode_object(r) for r in rows]

    @staticmethod
    def _decode_object(row):
        for field in ("latitude", "longitude"):
            if row[field] is not None and not isinstance(row[field], bool):
                with suppress(InvalidOperation):
                    row[field] = Decimal(str(row[field]))
        return row

    @staticmethod
    def _object_scope(profile, side):
        if side == "language":
            return "source=?", [profile["language_source"]]
        if side == "society":
            return "source='dplace' AND collection_id=?", [profile["collection_id"]]
        return "(source=? OR (source='dplace' AND collection_id=?))", [
            profile["language_source"],
            profile["collection_id"],
        ]

    def _filter(self, profile_id, table, language_object_ids, society_object_ids):
        profile = self._profile(profile_id)
        conditions, parameters = ["profile_id=?"], [profile_id]
        for side, values in (("language", language_object_ids), ("society", society_object_ids)):
            if values is not None:
                selected = identifiers(values)
                if not selected:
                    conditions.append("0")
                    continue
                placeholders = ",".join("?" for _ in selected)
                scope, scope_params = self._object_scope(profile, side)
                known = {
                    r[0]
                    for r in self.connection.execute(
                        f"SELECT object_id FROM objects WHERE ({scope}) "
                        f"AND object_id IN ({placeholders})",
                        [*scope_params, *selected],
                    )
                }
                if set(selected) - known:
                    raise ValueError(
                        f"Unknown {side} object IDs for {profile_id}: "
                        f"{sorted(set(selected) - known)}; inspect objects()"
                    )
                conditions.append(f"{side}_object_id IN ({placeholders})")
                parameters.extend(selected)
        return self._rows(table, " AND ".join(conditions), parameters)

    def incident_matches(self, profile_id, object_ids):
        """Decisions touching either selected endpoint, in profile order, each once."""
        if object_ids is None:
            return self.matches(profile_id)
        objects = self.objects(profile_id, object_ids=object_ids)
        if not objects:
            return []
        conditions, parameters = [], [profile_id]
        for side in ("language", "society"):
            keys = [
                row["object_id"] for row in objects
                if (row["source"] == "dplace") == (side == "society")
            ]
            if keys:
                placeholders = ",".join("?" for _ in keys)
                conditions.append(f"{side}_object_id IN ({placeholders})")
                parameters.extend(keys)
        return self._rows("matches", "profile_id=? AND (" + " OR ".join(conditions) + ")", parameters)

    def matches(self, profile_id, language_object_ids=None, society_object_ids=None, state=None):
        rows = self._filter(profile_id, "matches", language_object_ids, society_object_ids)
        if state is not None:
            states = identifiers(state)
            available = {
                "matched",
                "no_eligible_candidate",
                "coordinate_unresolved",
                "missing_glottocode",
                "unresolved_glottocode",
                "grambank_excluded_glottocode",
            }
            if set(states) - available:
                raise ValueError(f"Unknown match states: {sorted(set(states) - available)}")
            rows = [r for r in rows if r["state"] in states]
        return rows

    def candidates(self, profile_id, language_object_ids=None, society_object_ids=None):
        return self._filter(profile_id, "candidates", language_object_ids, society_object_ids)

    def assignment(self, profile_id, society_object_id):
        match = self.matches(profile_id, society_object_ids=[society_object_id])[0]
        endpoint_ids = [society_object_id, match["language_object_id"]]
        objects = {
            r["object_id"]: self._decode_object(r)
            for r in self._rows("objects", "object_id IN (?,?)", endpoint_ids)
        }
        return dict(
            match=match,
            society=objects[society_object_id],
            selected_language=objects.get(match["language_object_id"]),
            candidates=self.candidates(profile_id, society_object_ids=[society_object_id]),
        )

    def summary(self):
        profiles = self.profiles()
        return dict(
            format=FORMAT,
            seed=self.metadata["seed"],
            profile_count=len(profiles),
            profiles=profiles,
        )


def open_language_society(root=None, path=None):
    if root is not None and path is not None:
        raise ValueError("Specify either root or path")
    return LanguageSocietyReader(path if path is not None else _default_path(_root(root)))
