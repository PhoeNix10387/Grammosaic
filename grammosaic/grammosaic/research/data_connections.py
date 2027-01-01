"""Shared, read-only connection queries for the workbench and research assistant."""

from collections import Counter
from typing import Literal

from pydantic import Field, model_validator
from research_data.observation_context import SOURCES, work_keys
from research_data.source_catalog import OBJECT_SOURCES, ObjectSource

from grammosaic.errors import AssetUnavailableError, InvalidInputError
from grammosaic.platform.contracts import Model

from .source_review import cited_bibliography, observation_detail, provenance_read


class ConnectionQuery(Model):
    kind: Literal[
        "profiles",
        "matching",
        "candidates",
        "objects",
        "object_features",
        "observation",
        "classification",
        "edge_matches",
        "phylogeny",
        "coverage",
    ]
    language_source: Literal["grambank", "wals"] | None = Field(
        default=None,
        description="For matching or candidates, choose a language_source and society_collection_id "
                    "listed by profiles. For coverage of language and society measurements, this "
                    "selects which language source supplies the correspondence.",
    )
    society_collection_id: str | None = Field(
        default=None,
        min_length=1,
        description=(
            "D-PLACE society collection. Required for matching and candidates, "
            "optional for measurement coverage."
        ),
    )
    object_ids: list[str] | None = None
    source: ObjectSource | None = None
    source_id: str | None = None
    observation_id: str | None = Field(
        default=None, min_length=1,
        description="With kind=observation and source, open one native record and its provenance.",
    )
    version: str | None = Field(default=None, min_length=1)
    ordinal: int | None = Field(default=None, ge=1, strict=True)
    name: str | None = None
    glottocode: str | None = None
    glottolog_iso639_3: str | None = None
    iso639_3: str | None = None
    classification_view: Literal["position", "topology", "attributes"] | None = Field(
        default=None,
        description="Position lists the node and its immediate children. Topology returns "
        "all connected nodes and edges. Attributes returns the complete public node record.",
    )
    include_subtree: bool = False
    usable_only: bool = False
    measurement_ids: list[str] | None = Field(
        default=None,
        description=(
            "Public measurement.id values from variable search or variables.read. "
            "Required for coverage. Optional for object_features, "
            "where they select exact measurements from the canonical object's source."
        ),
    )
    reference_ids: list[str] | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=1000)

    @model_validator(mode="after")
    def selection(self):
        if self.kind == "observation":
            if self.source not in SOURCES or not (self.observation_id or "").strip():
                raise ValueError("Use a CLDF source and one exact observation_id.")
            if self.ordinal is not None and not self.version:
                raise ValueError("An original ordinal requires its database version.")
            selectors = {"kind", "source", "observation_id", "version", "ordinal"}
            if any(
                getattr(self, key) != field.default
                for key, field in type(self).model_fields.items() if key not in selectors
            ):
                raise ValueError("A single observation has no object, filter or page selectors.")
            return self
        if any(item is not None for item in (self.observation_id, self.version, self.ordinal)):
            raise ValueError("Use kind=observation for a versioned original.")
        object_queries = {"objects", "object_features"}
        if self.kind in object_queries and self.language_source:
            if self.source is not None and self.source != self.language_source:
                raise ValueError("source and language_source identify different databases")
            self.source = self.language_source
        if self.object_ids is not None and self.kind not in object_queries | {
            "matching",
            "candidates",
        }:
            raise ValueError("Use kind=objects to look up canonical object_ids")
        if self.source is not None and self.kind not in object_queries:
            raise ValueError("Use kind=objects to look up records by source")
        if self.kind == "coverage" and self.language_source and self.measurement_ids:
            language_sources = {identity.partition(":")[0] for identity in self.measurement_ids} & {"grambank", "wals"}
            if self.language_source not in language_sources:
                raise ValueError("Choose a language source present in measurement_ids.")
            if len(language_sources) > 1 and not any(
                identity.startswith("dplace:") for identity in self.measurement_ids
            ):
                raise ValueError("A language-only intersection has no society matching source.")
        if self.language_source is not None and self.kind not in object_queries | {
            "profiles",
            "matching",
            "candidates",
            "coverage",
        }:
            raise ValueError("Use source for object lookup; language_source selects a profile")
        if self.society_collection_id is not None and self.kind in {
            "classification", "edge_matches", "phylogeny"
        }:
            raise ValueError("Use kind=objects to look up records by society_collection_id")
        if self.kind in {"matching", "candidates"} and (
            not self.language_source or not self.society_collection_id
        ):
            raise ValueError("Select language_source and society_collection_id from profiles")
        if self.kind == "phylogeny" and not self.reference_ids:
            raise ValueError("Select explicit reference_ids from object attributes")
        if self.kind != "phylogeny" and self.reference_ids is not None:
            raise ValueError("Use kind=phylogeny with explicit reference_ids")
        if self.kind == "coverage" and not self.measurement_ids:
            raise ValueError("Select the public measurement IDs whose coverage is required")
        if self.kind == "coverage" and self.society_collection_id is not None and not any(
            key.startswith("dplace:") for key in self.measurement_ids
        ):
            raise ValueError("A society collection requires a society measurement.")
        if self.measurement_ids is not None:
            if self.kind not in {"coverage", "object_features"}:
                raise ValueError("measurement_ids apply to coverage and object_features only")
            if self.kind == "object_features" and not self.measurement_ids:
                raise ValueError("Select at least one public measurement ID or omit measurement_ids")
        object_fields = (self.source_id, self.name, self.glottolog_iso639_3, self.iso639_3)
        if self.kind != "objects" and any(value is not None for value in object_fields):
            raise ValueError("source_id, name and ISO fields apply to objects only")
        if self.glottocode is not None and self.kind not in {
            "objects", "classification", "edge_matches"
        }:
            raise ValueError("Use kind=objects, classification or edge_matches for a Glottocode")
        if self.kind == "edge_matches" and not self.glottocode:
            raise ValueError("Select the exact Glottocode to look up original EDGE leaves")
        if self.classification_view is not None:
            if self.kind != "classification":
                raise ValueError("classification_view applies only to classification")
            if self.classification_view != "position" and not self.glottocode:
                raise ValueError("Select a glottocode for topology or node attributes")
            if self.include_subtree and self.classification_view != "topology":
                raise ValueError("include_subtree selects topology")
        if self.include_subtree and (self.kind != "classification" or not self.glottocode):
            raise ValueError("include_subtree requires classification and an explicit glottocode")
        if self.kind == "object_features" and (
            not self.object_ids or len(set(self.object_ids)) != 1
        ):
            raise ValueError("Select one canonical object ID for object_features")
        if self.usable_only and self.kind != "object_features":
            raise ValueError("usable_only applies to object_features only")
        return self


def _object_matches(row, field, value):
    if field == "iso639_3":
        return any(value in codes for codes in row["iso639_3_candidates"].values())
    return row[field] == value


def lookup_object_keys(foundation, source, selectors, *, measurement_ids):
    """Resolve requested identities without conflating a key match with an observation."""
    if source not in OBJECT_SOURCES:
        return {"available": False, "reason": "Use the native source table for this database."}
    rows = foundation.connections.objects(source=source)
    fields = ("source_id", "name", "glottocode", "object_id", "iso639_3_candidates",
              "iso639_3_conflict")
    if source == "dplace":
        fields += ("collection_id",)
    results = []
    for item in selectors:
        matches = [row for row in rows if _object_matches(row, item.field, item.value)]
        query = {"kind": "objects", "source": source, item.field: item.value}
        results.append({
            **item.model_dump(), "candidate_count": len(matches),
            "candidates": [
                {
                    **{key: row[key] for key in fields},
                    "read": {
                        "tool": "data.connections",
                        "arguments": {
                            "kind": "object_features",
                            "object_ids": [row["object_id"]],
                            "measurement_ids": measurement_ids,
                        },
                    },
                }
                for row in matches[:8]
            ],
            **({"all_matches": {"tool": "data.connections", "arguments": query}}
               if len(matches) > 8 else {}),
        })
    return {
        "available": True,
        "objects": results,
        "scope": (
            "Candidate identity only. Use its read for actual records, including absent "
            "or multiple observations."
        ),
    }


def read_connections(service, query, *, owner=None, research_id=None):
    foundation = getattr(service.evidence, "foundation", None)
    if foundation is None:
        raise AssetUnavailableError("新数据基础尚未在当前实例启用。")
    query = ConnectionQuery.model_validate(query)
    if query.kind == "observation":
        return observation_detail(service, foundation, query)
    connections = foundation.connections
    summary = {}
    try:
        if query.kind == "coverage":
            from grammosaic.data.exploration.reader import read_observations
            from grammosaic.data.exploration.sampling import (
                coverage_stages,
                select_population_sample,
            )
            from grammosaic.data.exploration.types import ExplorationQuery

            # With one language source the optional name only confirms that source.
            # With two and a society measurement it selects an actual alignment.
            sources = {key.partition(":")[0] for key in query.measurement_ids}
            requested = ExplorationQuery(
                variables=query.measurement_ids, society_collection_id=query.society_collection_id,
                matching_language_source=query.language_source
                if {"grambank", "wals", "dplace"} <= sources else None,
            )
            population = read_observations(foundation, service.evidence, requested)
            sample = None
            if len(requested.variables) > 1:
                sample = select_population_sample(
                    foundation, population, population.observations, requested.variables
                )
            summary = coverage_stages(population, sample)
            if sample is not None and research_id is not None:
                from grammosaic.research.common_samples import freeze
                ref = freeze(service, owner, research_id, population, sample, coverage_only=True)
                if ref:
                    joint=summary["matched_sample"]
                    joint["sample_ref"] = ref
                    if len(joint["column_ids"]) == 2 and all(
                        v.distribution_kind != "continuous" for v in population.variables
                    ):
                        joint["table_read"] = {
                            "sample_ref":ref,"view":"table","weighting":"members",
                            "column_ids":joint["column_ids"],
                        }
                else:
                    summary["matched_sample"]["not_frozen"] = "excluded_measurement"
            return {"kind": "coverage", "summary": summary}
        if query.kind == "profiles":
            rows = connections.profiles(
                query.language_source,
                [query.society_collection_id] if query.society_collection_id else None,
            )
        elif query.kind == "matching":
            decision = connections.decisions(
                query.language_source, query.society_collection_id, object_ids=query.object_ids
            )
            profile, rows = decision["profile"], decision["matches"]
            summary = {
                "profile": profile, "states": dict(Counter(r["state"] for r in rows)),
                "selection_rule": decision["selection_rule"],
            }
            page = rows[query.offset : query.offset + query.limit]
            if page:
                example = next((row for row in page if row["state"] == "matched"), page[0])
                summary["decision_example"] = connections.assignment_example(
                    profile, example["society_object_id"]
                )
        elif query.kind == "candidates":
            rows = connections.candidates(
                query.language_source,
                query.society_collection_id,
                society_object_ids=query.object_ids,
            )
        elif query.kind in {"objects", "object_features"}:
            rows = connections.objects(
                query.object_ids,
                source=query.source,
                collection_ids=[query.society_collection_id]
                if query.society_collection_id
                else None,
            )
            if query.kind == "object_features":
                if len(rows) != 1:
                    raise InvalidInputError(
                        "The selected source must contain the requested object."
                    )
                summary = {"object": rows[0]}
                rows, summary["feature_counts"] = _object_features(
                    foundation, rows[0], measurement_ids=query.measurement_ids
                )
                if query.usable_only:
                    rows = [row for row in rows if row["usable"]]
            else:
                fields = {
                    field: getattr(query, field)
                    for field in ("source_id", "name", "glottocode", "glottolog_iso639_3")
                    if getattr(query, field) is not None
                }
                summary = {
                    "filters": fields
                    | {
                        field: getattr(query, field)
                        for field in ("object_ids", "source", "society_collection_id", "iso639_3")
                        if getattr(query, field) is not None
                    }
                }
                rows = [
                    row
                    for row in rows
                    if all(_object_matches(row, field, value) for field, value in fields.items())
                    and (
                        query.iso639_3 is None
                        or _object_matches(row, "iso639_3", query.iso639_3)
                    )
                ]
                if len(query.object_ids or ()) == 1 and rows and not query.offset:
                    rows = connections.with_evidence(rows)
        elif query.kind == "classification":
            if query.classification_view == "attributes":
                node = connections.classification_attributes(query.glottocode)
                return {"kind": query.kind, "value": _classification_node(node)}
            if query.include_subtree or query.classification_view == "topology":
                # Explicit subtree reading retains the real edges and ancestors.
                subtree = connections.classification_subtree(
                    query.glottocode, columns=("glottocode", "name", "level", "parent_id")
                )
                return {
                    "kind": query.kind,
                    "value": subtree,
                }
            node, rows = connections.classification_overview(query.glottocode)
            summary = {"node": node}
        elif query.kind == "edge_matches":
            rows = connections.edge_matches(query.glottocode)
            summary = {
                "glottocode": query.glottocode,
                "unit": "original_edge_leaf",
                "scope": "installed direct EDGE leaf matches for this Glottocode",
            }
        else:
            return {"kind": query.kind, "value": connections.phylogeny(query.reference_ids)}
    except (ValueError, KeyError) as error:
        raise InvalidInputError(str(error)) from error
    stop = query.offset + query.limit
    result = {
        "kind": query.kind,
        "summary": summary,
        "items": rows[query.offset : stop],
        "total": len(rows),
        "offset": query.offset,
        "limit": query.limit,
        "next_offset": stop if stop < len(rows) else None,
    }
    if query.kind == "object_features" and query.measurement_ids is not None:
        citations = (
            (row["source_location"]["source"], row.get("source_works"))
            for item in result["items"]
            for row in item["observations"]
        )
        result["works"] = cited_bibliography(foundation.root, citations)
    return result


def _classification_node(row):
    # Local source-file locations are not part of the public classification contract.
    return {key: value for key, value in row.items() if key != "source_path"}


def _object_features(foundation, obj, *, measurement_ids=None):
    from grammosaic.data.exploration.measurement_reading import observation_value
    from grammosaic.data.measurements.foundation import FoundationMeasurementSource
    from grammosaic.data.measurements.semantics import (
        compile_interpretation,
        default_interpretation,
    )
    from grammosaic.data.sources.foundation import VARIABLE_DATABASES

    database = obj["source"]
    counts = dict(observed=0, usable=0, multiple_observations=0)
    if measurement_ids is not None:
        counts["absent"] = 0
        if database not in VARIABLE_DATABASES:
            raise ValueError(f"No public source measurements for {database} objects")
        prefix = f"{database}:"
        if any(not identity.startswith(prefix) for identity in measurement_ids):
            raise ValueError(f"Select public {database} measurement IDs for this source object")
    if database not in VARIABLE_DATABASES:
        return [], counts
    foundation.check()
    rows = []
    with foundation.open(database) as reader:
        source = FoundationMeasurementSource(reader)
        field = "society_id" if database == "dplace" else "language_id"
        if measurement_ids is None:
            variables = dict.fromkeys(
                row["variable_id"]
                for row in reader.table(
                    "observations", columns=["variable_id"], filters={field: obj["source_id"]}
                )
            )
        else:
            variables = dict.fromkeys(identity.removeprefix(prefix) for identity in measurement_ids)
        for variable in variables:
            measurement = source.definition(variable)
            readings = [default_interpretation(measurement)]
            interpret = compile_interpretation(measurement, readings)
            observations = []
            for observation, raw in source.observation_records(
                measurement, object_source_id=obj["source_id"]
            ):
                if observation.conditions["object_id"] != obj["object_id"]:
                    continue
                meaning = interpret(observation)
                value = observation_value(measurement, meaning, interpretations=readings)
                entry = {
                    "observation_id": observation.source_id,
                    "source_location": observation.location.model_dump(mode="json"),
                    "raw_value": observation.conditions["raw_value"],
                    "raw_code": observation.code,
                    "physical_state": observation.physical_state,
                    "semantic": meaning.semantic,
                    "semantic_reason": meaning.reason,
                    "value": value,
                }
                if measurement_ids is not None:
                    entry["raw_record"] = raw
                    entry["raw_code"] = raw["code_id"]
                    if action := provenance_read(entry):
                        entry["provenance_read"] = action
                    if (keys := work_keys(database, raw)) is not None:
                        entry["source_works"] = keys
                observations.append(entry)
            if observations or measurement_ids is not None:
                usable = len(observations) == 1 and observations[0]["value"] is not None
                rows.append(
                    {
                        "measurement_id": measurement.id,
                        "name": measurement.name,
                        "object_id": obj["object_id"],
                        "observations": observations,
                        "usable": usable,
                    }
                )
                counts["observed"] += bool(observations)
                counts["usable"] += usable
                counts["multiple_observations"] += len(observations) > 1
                if measurement_ids is not None:
                    counts["absent"] += not observations
    foundation.check()
    return rows, counts
