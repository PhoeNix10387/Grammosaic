"""Read saved foundation associations without recomputing research decisions.

All identities and reference kinds belong to research-data. Geography is attached
to each source object, never copied from the selected matching endpoint.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from grammosaic.data.sources.frozen import PinnedProperty


def _safe(value):
    from research_data.tools import json_safe

    return json_safe(value)


def selection_rule(metadata):
    rule = metadata["matching_rule"]
    if rule == "qualification-first-nearest-language-v2":
        return (
            "For each source society, first prefer identical primary Glottocodes, then a "
            "language covering the society's dialect. A sole best-ranked candidate wins "
            "regardless of distance. Multiple best-ranked candidates require coordinates "
            "and are resolved by shortest distance, with a seeded draw for equal distances. "
            "Measurement availability is evaluated after these fixed assignments."
        )
    return rule


def explain_assignment(assignment):
    candidate = next((row for row in assignment["candidates"] if row["selected"]), {})
    result = dict(assignment["match"], selection_reason=candidate.get("reason"))
    for side in ("society", "selected_language"):
        row = assignment[side]
        result[side] = (
            {key: row[key] for key in ("object_id", "name", "glottocode")} if row else None
        )
    return result


@dataclass(frozen=True, slots=True)
class ObservationEndpoint:
    """Only immutable source facts, independent of the study and selected variables."""

    object_id: str
    source_id: str
    collection_id: str | None
    name: str | None
    glottocode: str | None
    area: str | None
    point: tuple[float, float] | None
    source_level: str | None = None


class FoundationConnections:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self._observation_endpoints: dict[str, tuple[ObservationEndpoint, ...]] = {}
        self._endpoint_locks = {}

    def profiles(self, language_source=None, collection_ids=None):
        from research_data.linking import open_language_society

        with open_language_society(root=self.root) as reader:
            return _safe(reader.profiles(language_source, collection_ids))

    def matching(self, language_source, collection, *, include_candidates=True):
        """Return fixed decisions and both complete endpoint populations.

        `unmatched_languages` includes every language without a selected society,
        including source-excluded languages. No variable or model filter applies.
        """
        from research_data.linking import open_language_society

        with open_language_society(root=self.root) as reader:
            profiles = reader.profiles(language_source, [collection])
            if len(profiles) != 1:
                raise ValueError(f"No unique profile for {language_source!r}, {collection!r}")
            profile = profiles[0]
            profile_id = profile["profile_id"]
            rule = selection_rule(reader.metadata)
            languages = reader.objects(profile_id, "language")
            societies = reader.objects(profile_id, "society")
            matches = reader.matches(profile_id)
            candidates = reader.candidates(profile_id) if include_candidates else []
        attributes = {
            row["object_id"]: row
            for row in self.objects([r["object_id"] for r in [*languages, *societies]])
        }
        languages = [{**r, **attributes[r["object_id"]]} for r in languages]
        societies = [{**r, **attributes[r["object_id"]]} for r in societies]
        selected = {r["language_object_id"] for r in matches if r["state"] == "matched"}
        return _safe(
            {
                "profile": profile,
                "selection_rule": rule,
                "languages": languages,
                "societies": societies,
                "matches": matches,
                "candidates": candidates,
                "unmatched_languages": [r for r in languages if r["object_id"] not in selected],
            }
        )

    def decisions(self, language_source, collection, *, object_ids=None):
        from research_data.linking import open_language_society

        with open_language_society(root=self.root) as reader:
            profiles = reader.profiles(language_source, [collection])
            if len(profiles) != 1:
                raise ValueError(f"No unique profile for {language_source!r}, {collection!r}")
            profile = profiles[0]
            return _safe({
                "profile": profile, "selection_rule": selection_rule(reader.metadata),
                "matches": reader.incident_matches(profile["profile_id"], object_ids),
            })

    def candidates(self, language_source, collection, society_object_ids=None):
        from research_data.linking import open_language_society

        with open_language_society(root=self.root) as reader:
            profiles = reader.profiles(language_source, [collection])
            if len(profiles) != 1:
                raise ValueError(f"No unique profile for {language_source!r}, {collection!r}")
            return _safe(
                reader.candidates(profiles[0]["profile_id"], society_object_ids=society_object_ids)
            )

    def assignment_example(self, profile, society_object_id):
        """Explain a saved decision using the two original endpoints and candidate reason."""
        from research_data.linking import open_language_society

        with open_language_society(root=self.root) as reader:
            assignment = reader.assignment(profile["profile_id"], society_object_id)
        return _safe({
            **explain_assignment(assignment),
            "candidate_read": {"kind": "candidates", "language_source": profile["language_source"],
                               "society_collection_id": profile["collection_id"],
                               "object_ids": [society_object_id]},
        })

    @PinnedProperty
    def _iso_sources(self):
        from research_data.access import open_database

        sources = defaultdict(lambda: defaultdict(set))
        with open_database("glottolog", root=self.root) as db:
            for code, iso in db.iso_identifiers():
                sources[code]["glottolog"].add(iso)
        for source, table, id_column in (
            ("wals", "languages", "language_id"),
            ("grambank", "languages", "language_id"),
            ("autotyp", "languages", "language_id"),
            ("dplace", "languoids", "languoid_id"),
        ):
            with open_database(source, root=self.root) as db:
                if "iso639p3code" not in db.schema(table)["columns"]:
                    continue
                for row in db.table(table, [id_column, "glottocode", "iso639p3code"], raw=True):
                    iso = (row["iso639p3code"] or "").strip()
                    if iso:
                        # A native ISO without a Glottocode identifies only this source row.
                        key = (row["glottocode"] or "").strip() or (source, row[id_column])
                        sources[key][source].add(iso)
        return sources

    def iso_identity(self, glottocode, *, source=None, source_id=None):
        sources = self._iso_sources.get(glottocode or (source, source_id), {})
        candidates = {iso for codes in sources.values() for iso in codes}
        canonical = next(iter(sources.get("glottolog", ())), None)
        return {
            "glottolog_iso639_3": canonical,
            "iso639_3_candidates": {source: sorted(values) for source, values in sources.items()},
            "iso639_3_conflict": len(candidates) > 1,
        }

    def objects(self, object_ids=None, *, source=None, collection_ids=None):
        """Return source objects, retaining missing geography and excluded references.

        Coordinates and Area live in `geography`; numerical resolution (including
        exclusion, inheritance, graft/group/independent distinction) lives in
        `language_reference`. Neither restricts object readability.
        """
        from research_data.linking import open_geographic_areas, open_language_references

        if object_ids is not None and not isinstance(object_ids, str):
            object_ids = list(object_ids)
        if collection_ids is not None and not isinstance(collection_ids, str):
            collection_ids = list(collection_ids)
        with open_geographic_areas(root=self.root) as reader:
            geography = list(reader.objects(source, object_ids, collection_ids))
        with open_language_references(root=self.root) as reader:
            references = list(
                reader.objects(source, object_ids, collection_ids, include_excluded=True)
            )
        by_id = {r["object_id"]: r for r in references}
        geo_by_id = {r["object_id"]: r for r in geography}
        identities = dict.fromkeys([*geo_by_id, *by_id])
        if object_ids is not None:
            requested = {object_ids} if isinstance(object_ids, str) else set(object_ids)
            missing = requested - identities.keys()
            if missing:
                raise KeyError(f"Unknown source objects in requested scope: {sorted(missing)}")
        rows = []
        for object_id in identities:
            geo, ref = geo_by_id.get(object_id), by_id.get(object_id)
            origin = geo or ref
            row = {
                key: origin.get(key)
                for key in (
                    "object_id",
                    "source",
                    "source_id",
                    "collection_id",
                    "name",
                    "glottocode",
                )
            }
            row.update(
                geography=geo,
                language_reference=ref,
                **self.iso_identity(
                    row["glottocode"], source=row["source"], source_id=row["source_id"]
                ),
            )
            rows.append(row)
        return _safe(rows)

    def with_evidence(self, rows):
        """Expand only explicitly requested endpoints, once per original object."""
        from research_data.linking import open_geographic_areas, open_language_references

        result = []
        with (
            open_geographic_areas(root=self.root) as areas,
            open_language_references(root=self.root) as references,
        ):
            for row in rows:
                key = row["object_id"]
                assignment = areas.assignment(key)
                facts = references.evidence(key)
                evidence = {
                    "tied_reference_points": assignment["tied_reference_points"],
                    "lineage": [
                        {k: node[k] for k in ("glottocode", "parent_id", "name", "level")}
                        for node in facts["lineage"]
                    ],
                    "edge_matches": facts["edge_matches"],
                    "reference": facts["reference"],
                }
                result.append({**row, "evidence": _safe(evidence)})
        return result

    def attributes(self, object_ids=None, *, source=None, collection_ids=None):
        rows = self.objects(object_ids, source=source, collection_ids=collection_ids)
        return self.with_evidence(rows) if object_ids is not None else rows

    def observation_endpoints(self, source: str) -> tuple[ObservationEndpoint, ...]:
        """Share the source population only within this pinned installation.

        Keep the union and order of the geography and language-reference records.
        Original values, research scopes and decisions are read anew on each query.
        """
        from grammosaic.data.samples.coordinates import valid_area_point

        with self._endpoint_locks.setdefault(source, Lock()):
            if source not in self._observation_endpoints:
                endpoints = []
                for row in self.objects(source=source):
                    geo = row.get("geography") or {}
                    point, _ = valid_area_point(geo.get("latitude"), geo.get("longitude"))
                    endpoints.append(ObservationEndpoint(
                        object_id=row["object_id"], source_id=row["source_id"],
                        collection_id=row["collection_id"], name=row.get("name"),
                        glottocode=row.get("glottocode") or None,
                        area=geo.get("area"), point=point,
                        source_level=(row.get("language_reference") or {}).get("source_level"),
                    ))
                self._observation_endpoints[source] = tuple(endpoints)
            return self._observation_endpoints[source]

    def areas(self):
        from research_data.linking import open_geographic_areas

        with open_geographic_areas(root=self.root) as reader:
            return _safe(reader.areas())

    def families(self):
        """Return source classification roots, including isolates and pseudo-roots."""
        from research_data.access import open_database

        with open_database("glottolog", root=self.root) as reader:
            return _safe(list(reader.roots()))

    @PinnedProperty
    def _classification_nodes(self):
        from research_data.access import open_database

        with open_database("glottolog", root=self.root) as reader:
            return _safe(list(reader.nodes()))

    def classification_nodes(self):
        return self._classification_nodes

    @PinnedProperty
    def classification_content_id(self):
        """Fingerprint the same full node table once per source reader."""
        from grammosaic.data.samples.identity import key

        return key("nodes", self.classification_nodes())

    @PinnedProperty
    def _classification_index(self):
        from research_data.access import open_database

        fields = ["glottocode", "name", "level", "parent_id", "root_id", "ancestors"]
        with open_database("glottolog", root=self.root) as reader:
            nodes = {node["glottocode"]: node for node in reader.nodes(columns=fields)}
        children = defaultdict(list)
        descendants = defaultdict(Counter)
        for code, node in nodes.items():
            children[node["parent_id"]].append(code)
            for ancestor in node["ancestors"]:
                descendants[ancestor][node["level"]] += 1
        return nodes, children, descendants

    def classification_overview(self, glottocode=None):
        """Read a selected branch and its immediate children with descendant counts."""
        nodes, children, descendants = self._classification_index

        def summarize(code):
            node = nodes[code]
            counts = descendants[code]
            return {
                **node,
                "child_count": len(children[code]),
                "descendant_count": counts.total(),
                "descendant_counts_by_level": dict(counts),
            }

        selected = summarize(glottocode) if glottocode is not None else None
        return selected, [summarize(code) for code in children[glottocode]]

    def classification_attributes(self, glottocode):
        from research_data.access import open_database

        with open_database("glottolog", root=self.root) as reader:
            schema = reader.schema("nodes")
            columns = [*schema["columns"], *schema.get("derived_columns", {}), "_source_row"]
            return _safe(reader.node(glottocode, columns=columns))

    def classification_subtree(self, glottocode, *, include_ancestors=True, columns=None):
        from research_data.access import open_database

        with open_database("glottolog", root=self.root) as reader:
            return _safe(
                reader.subtree(glottocode, include_ancestors=include_ancestors, columns=columns)
            )

    def lineage(self, glottocode):
        from research_data.linking import open_language_references

        with open_language_references(root=self.root) as reader:
            return _safe(reader.lineage(glottocode))

    def edge_matches(self, glottocode):
        """Read direct matches to published EDGE leaves for one known Glottocode."""
        from research_data.linking import open_language_references

        with open_language_references(root=self.root) as reader:
            return _safe(reader.edge_matches(glottocode))

    def references(self, reference_ids=None):
        from research_data.linking import open_language_references

        with open_language_references(root=self.root) as reader:
            return _safe(list(reader.references(reference_ids)))

    def phylogeny(self, reference_ids=None):
        """Read root paths and saved grafts; group/independent refs stay separate."""
        from research_data.linking import open_language_references

        with open_language_references(root=self.root) as reader:
            return _safe(reader.phylogeny(reference_ids))

    def provenance(self):
        from research_data.linking import (
            open_geographic_areas,
            open_language_references,
            open_language_society,
        )

        result = {}
        for name, opener in (
            ("language-society", open_language_society),
            ("geographic-areas", open_geographic_areas),
            ("language-references", open_language_references),
        ):
            with opener(root=self.root) as reader:
                metadata = reader.metadata
                result[name] = {
                    key: value for key, value in metadata.items() if key not in {"inputs", "root"}
                }
                result[name]["inputs"] = {
                    database: {
                        "snapshot_commit": item["source"].get("snapshot_commit"),
                        "version": item["source"].get("version")
                        or item["source"].get("provenance", {}).get("version"),
                    }
                    for database, item in metadata.get("inputs", {}).items()
                }
        return _safe(result)
