"""Audit the original target population and auxiliary support in a frozen sample."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite
from types import SimpleNamespace

from grammosaic.data.measurements.semantics import code_key
from grammosaic.data.observation_units import LANGUAGE, SOCIETY
from grammosaic.data.samples.identity import key
from grammosaic.errors import InvalidInputError
from grammosaic.research.common_samples import formation_rows, materialize
from grammosaic.research.sample_validation_data import (
    _attribute,
    _observation_key,
    resolve_column,
)

from .pairing_projection import scenario_pairs
from .source_review import coverage_review, provenance_review, work_trace

MISSING = {"no_observation", "source_missing", "unknown"}
SCOPE_EXCLUSIONS = {"outside_saved_measurement_scope", "outside_material_scope"}
IDENTITY_EXCLUSIONS = {"ambiguous_language_identity", "multiple_original_observations"}
TEMPORAL_FIELDS = {"time", "period", "year", "date", "temporal_scope", "time_period"}


@dataclass(frozen=True)
class ImputationPopulation:
    sample_ref: str
    read_assets_id: str
    target: str
    predictors: list[str]
    columns: dict
    rows: list[dict]
    summary: dict
    details: dict


def _ledger(service, study, sample, stage, column=None):
    rows = list(formation_rows(service, study, sample, stage, column))
    declarations = [
        entry["count"]
        for entry in sample["formation"]["stages"]
        if entry["stage"] == stage and entry.get("column_id") == column
    ]
    if declarations != [len(rows)]:
        raise InvalidInputError(f"The frozen formation ledger is incomplete for {stage}.")
    return rows


def _reasons(rows, column=None):
    return {
        entry["reason"]
        for row in rows
        for entry in row["exclusions"]
        if column is None or entry["column_id"] == column
    }


def _column_records(service, study, sample, column):
    applicable = {
        row["object_key"]: row
        for row in _ledger(service, study, sample, "enumerated_population", column)
    }
    source = defaultdict(list)
    for row in _ledger(service, study, sample, "source_records", column):
        source[row["object_key"]].append(row)
    return applicable, source


def _state(applicable, originals, column):
    records = applicable["records"] if applicable else originals
    reasons = _reasons([applicable] if applicable else originals)
    if exclusions := reasons & SCOPE_EXCLUSIONS:
        return sorted(exclusions)[0], records
    if applicable is None:
        if originals and all(record["status"] == "not_applicable" for record in originals):
            return "not_applicable", records
        return "outside_enumerated_population", records
    if len(records) > 1 or "multiple_observations" in reasons:
        return "multiple_observations", records
    if records:
        record = records[0]
        if record["status"] == "usable":
            if not record["selection_eligible"]:
                return "outside_category_selection", records
            if not _usable_value(record["value"]):
                return "unsupported_value", records
        status = record["status"]
    else:
        status = next(iter(reasons)) if len(reasons) == 1 else "no_observation"
    if status in MISSING and column.get("included_codes") is not None:
        domain = {code_key(value) for value in column["included_codes"]}
        if domain != {code_key(value) for value in column.get("categories", {})}:
            return "category_eligibility_unknown", records
    return status, records


def _usable_value(value):
    return type(value) in (str, int, bool) or isinstance(value, float) and isfinite(value)


def source_domain(records):
    """Read code roles before category restrictions or a complete-case intersection."""
    observed, missing = {}, {}
    for record in records:
        raw = record.get("raw_code")
        if not _usable_value(raw):
            continue
        if record["status"] in MISSING:
            missing[type(raw), raw] = raw
        elif record["status"] == "usable":
            observed[type(raw), raw] = raw
    return dict(
        source_missing_markers=[v for k, v in missing.items() if k not in observed],
        source_observed_codes=list(observed.values()),
    )


def _temporal_scope(column):
    return {
        name: code_key(value)
        for node in (column.get("scope"), (column.get("adoption") or {}).get("representation"))
        for name, value in (node or {}).items()
        if name in TEMPORAL_FIELDS and value is not None
    }


def _temporal_status(target, auxiliary):
    left, right = _temporal_scope(target), _temporal_scope(auxiliary)
    if any(left[name] != right[name] for name in left.keys() & right.keys()):
        return "temporal_scope_mismatch"
    if left != right:
        return "temporal_scope_unresolved"
    return "declared_scope_agrees" if left else "no_column_time_constraint"


def _keys(candidate, column):
    return candidate["materials"].get(column, {}).get("object_keys", [])


def _linked(candidate, exact):
    if not candidate["actual_correspondence"]:
        return False
    fixed = candidate["fixed_match"]
    if exact:
        return bool(fixed and fixed["qualification"] == "exact_glottocode")
    return bool(fixed or candidate.get("scenario_ref"))


def _candidate_index(candidates, target, grain):
    endpoint = "language_key" if grain == LANGUAGE else "society_key"
    index = defaultdict(list)
    for candidate in candidates:
        keys = set(_keys(candidate, target))
        if candidate[endpoint] is not None:
            keys.add(candidate[endpoint])
        for original in keys:
            index[original].append(candidate)
    return index


def _correspondences(original, candidates, target, column, same_grain, applicable, source, exact):
    linked = defaultdict(list)
    unavailable = set()
    if same_grain and (original in applicable or original in source):
        linked[original] = []
    for candidate in candidates:
        reasons = _reasons([candidate], column)
        if same_grain:
            # A shared native object key is stronger evidence than a
            # correspondence across releases or across original endpoints.
            keys = _keys(candidate, column)
            if original in keys:
                linked[original].append(candidate)
                continue
            if original not in _keys(candidate, target):
                continue
        else:
            if not _linked(candidate, exact):
                if exact and candidate["actual_correspondence"]:
                    unavailable.add("outside_exact_pairing_selection")
                unavailable.update(
                    entry["reason"]
                    for entry in candidate["exclusions"]
                    if entry["column_id"] is None
                )
                continue
            keys = _keys(candidate, column)
        if (reasons | _reasons([candidate], target)) & IDENTITY_EXCLUSIONS or len(keys) > 1:
            unavailable.add("ambiguous_auxiliary_identity")
            continue
        if not keys:
            unavailable.update(reasons - MISSING)
        for endpoint in keys:
            if not same_grain or endpoint.partition(":")[0] != original.partition(":")[0]:
                linked[endpoint].append(candidate)
    if same_grain and len(linked) > 1:
        # Retain the audit candidates while preventing object-level ambiguity
        # from becoming a value merely because the two records agree.
        unavailable.add("ambiguous_auxiliary_identity")
    return linked, unavailable


def _lineage_hazard(records, measurement, target_id, protected):
    for record in records:
        if _observation_key(record, measurement) in protected:
            return "repeats_target_observation"
        inputs = record.get("inputs", [])
        if any(
            parent["measurement_id"] == target_id
            or _observation_key(parent, parent["measurement_id"]) in protected
            for parent in inputs
        ):
            return "derives_from_target_observation"
        if record["kind"] == "derived" and (
            not inputs
            or any(
                parent.get("execution_ref")
                or _observation_key(parent, parent["measurement_id"]) is None
                for parent in inputs
            )
        ):
            return "unresolved_derived_lineage"
        if record["kind"] != "gap" and _observation_key(record, measurement) is None:
            return "unresolved_observation_identity"
    return None


def _auxiliary(
    original, candidates, target, column, columns, ledgers, protected, exact, column_hazard
):
    applicable, source = ledgers[column]
    target_definition, definition = columns[target], columns[column]
    same_grain = target_definition["unit"] == definition["unit"]
    linked, unavailable = _correspondences(
        original, candidates, target, column, same_grain, applicable, source, exact
    )
    temporal = _temporal_status(target_definition, definition)
    if not linked:
        status = (
            "ambiguous_auxiliary_identity"
            if "ambiguous_auxiliary_identity" in unavailable
            else "no_matching_key"
        )
        if unavailable & SCOPE_EXCLUSIONS:
            status = sorted(unavailable & SCOPE_EXCLUSIONS)[0]
        return None, dict(
            status=status,
            temporal_scope=temporal,
            endpoints=[],
            correspondence_reasons=sorted(unavailable),
        )

    measurement, target_id = definition["measurement_id"], target_definition["measurement_id"]
    endpoints, values = [], {}
    for endpoint, links in linked.items():
        status, records = _state(applicable.get(endpoint), source.get(endpoint, []), definition)
        if status == "usable":
            hazard = column_hazard or _lineage_hazard(records, measurement, target_id, protected)
            if temporal in {"temporal_scope_mismatch", "temporal_scope_unresolved"}:
                hazard = hazard or temporal
            if hazard:
                status = hazard
            else:
                value = records[0]["value"]
                values[code_key(value)] = value
        endpoints.append(
            dict(
                object_key=endpoint,
                status=status,
                records=records,
                correspondences=[
                    {
                        name: candidate[name]
                        for name in (
                            "id",
                            "language_key",
                            "society_key",
                            "fixed_match",
                            "scenario_ref",
                            "assignment_status",
                        )
                        if name in candidate
                    }
                    for candidate in links
                ],
            )
        )
    statuses = {entry["status"] for entry in endpoints}
    hazards = {
        "ambiguous_auxiliary_identity",
        "multiple_observations",
        "unresolved_observation_identity",
        "unresolved_derived_lineage",
        "repeats_target_observation",
        "derives_from_target_observation",
    }
    if blocked := (statuses | unavailable) & hazards:
        status, value = sorted(blocked)[0], None
    elif len(values) > 1:
        status, value = "conflicting_auxiliary_values", None
    elif values:
        status, value = "usable", next(iter(values.values()))
    else:
        status = next(iter(statuses)) if len(statuses) == 1 else "unavailable_linked_values"
        value = None
    return value, dict(
        status=status,
        temporal_scope=temporal,
        endpoints=endpoints,
        correspondence_reasons=sorted(unavailable),
    )


def _coverage(units, columns):
    result = {}
    for column in columns:
        populations = {}
        for group in ("observed", "missing"):
            entries = [
                entry["auxiliary"][column] for entry in units if entry["target_group"] == group
            ]
            counts = Counter(entry["status"] for entry in entries)
            populations[group] = dict(
                denominator=len(entries),
                available=counts.pop("usable", 0),
                reasons=dict(sorted(counts.items())),
                with_correspondence=sum(bool(entry["endpoints"]) for entry in entries),
                evidence_on_available=coverage_review(entries),
            )
        result[column] = populations
    return result


def _group_coverage(units, columns):
    coverage = {}
    for dimension in ("family", "area"):
        groups = defaultdict(list)
        for unit in units:
            groups[unit[dimension]].append(unit)
        coverage[dimension] = [
            dict(
                group=group,
                eligible=len(members),
                target_observed=sum(member["target_group"] == "observed" for member in members),
                auxiliary_coverage=_coverage(members, columns),
            )
            for group, members in sorted(groups.items(), key=lambda entry: entry[0] or "")
        ]
    return coverage


def read_imputation_population(
    service, owner, study, *, sample_ref, target_column, predictor_columns, scenario_ref=None
):
    """Project one row per original target, including eligible source missingness."""
    if scenario_ref:
        from .pairing_review import scenario_data

        overview, changes = scenario_data(service, owner, study, scenario_ref, "changes")
        if sample_ref and sample_ref != overview["sample_ref"]:
            raise InvalidInputError("Compare pairing scenarios on the same frozen sample.")
        sample_ref = overview["sample_ref"]
    selected = materialize(service, owner, study, sample_ref, include_members=False)
    exact = selected["match_filter"] == "exact_glottocode"
    sample = (
        materialize(service, owner, study, sample_ref.partition("/")[0], include_members=False)
        if exact
        else selected
    )
    if not sample.get("formation"):
        raise InvalidInputError("Recreate this selection with a frozen sample formation ledger.")
    columns = sample["columns"]
    resolver = SimpleNamespace(columns=columns)
    target = resolve_column(resolver, target_column)
    predictors = [resolve_column(resolver, column) for column in predictor_columns]
    if len(set(predictors)) != len(predictors):
        raise InvalidInputError("Auxiliary columns must be unique.")
    target_definition = columns[target]
    if any(
        columns[col]["measurement_id"] == target_definition["measurement_id"]
        or (
            target_definition.get("source_measurement")
            and columns[col].get("source_measurement") == target_definition["source_measurement"]
        )
        for col in predictors
    ):
        raise InvalidInputError("An auxiliary would reuse the target measurement.")
    grain = target_definition["unit"]
    if any(columns[col]["unit"] not in {LANGUAGE, SOCIETY} for col in [target, *predictors]):
        raise InvalidInputError(
            "Imputation population requires original language or society units."
        )
    if any(not columns[col].get("definition") for col in [target, *predictors]):
        raise InvalidInputError("Imputation requires content-identified frozen measurements.")

    ledgers = {col: _column_records(service, study, sample, col) for col in [target, *predictors]}
    applicable, source = ledgers[target]
    candidates = (
        _ledger(service, study, sample, "candidate_pairs")
        if predictors or sample.get("matching")
        else []
    )
    if scenario_ref:
        candidates = scenario_pairs(candidates, changes, columns, scenario_ref)
    by_original = _candidate_index(candidates, target, grain)
    read_assets_id = sample["read_assets_id"]
    target_id = target_definition["measurement_id"]
    protected = set()
    for records in source.values():
        for record in records:
            protected.add(_observation_key(record, target_id))
            protected.update(
                _observation_key(parent, parent["measurement_id"])
                for parent in record.get("inputs", [])
            )
    protected.discard(None)
    column_hazards = {}
    for column in predictors:
        if any(
            parent["measurement_id"] == target_id
            or _observation_key(parent, parent["measurement_id"]) in protected
            for records in ledgers[column][1].values()
            for record in records
            for parent in record.get("inputs", [])
        ):
            column_hazards[column] = "derives_from_target_observation"

    rows, units, exclusions = [], [], []
    for original in sorted(applicable.keys() | source.keys()):
        endpoint = applicable.get(original)
        status, records = _state(endpoint, source.get(original, []), target_definition)
        if status == "usable":
            status = _lineage_hazard(records, target_id, target_id, set()) or status
        unit_id = key("imputation-original-unit", target_definition["definition"], original)
        endpoint_info = endpoint or next(iter(source[original]), {})
        provenance = dict(
            unit_id=unit_id,
            object_key=original,
            label=endpoint_info.get("label"),
            glottocode=endpoint_info.get("glottocode"),
            status=status,
            records=records,
            enumerated_population_member=endpoint is not None,
            applicability=endpoint.get("applicability") if endpoint else None,
            reasons=sorted(_reasons([endpoint] if endpoint else source[original])),
        )
        if status != "usable" and status not in MISSING:
            exclusions.append(provenance)
            continue
        family, family_source = _attribute([endpoint], "family_root", read_assets_id)
        area, area_source = _attribute([endpoint], "society_area", read_assets_id)
        values, auxiliary = {}, {}
        for column in predictors:
            values[column], auxiliary[column] = _auxiliary(
                original,
                by_original[original],
                target,
                column,
                columns,
                ledgers,
                protected,
                exact,
                column_hazards.get(column),
            )
            if auxiliary[column]["status"] == "usable":
                auxiliary[column]["evidence"] = provenance_review(
                    records, auxiliary[column]["endpoints"]
                )
        observed = status == "usable"
        endpoints = [e for info in auxiliary.values() for e in info["endpoints"]]
        linked = {
            link["language_key"]
            for link in by_original[original]
            if link["language_key"] and _linked(link, exact)
        }
        trace = work_trace(
            [
                *records,
                *(r for e in endpoints if e["status"] == "usable" for r in e["records"]),
            ]
        )
        works = trace.validation_links()
        rows.append(
            dict(
                unit_id=unit_id,
                target=records[0]["value"] if observed else None,
                predictors=values,
                family=family,
                area=area,
                linked_languages=sorted(linked),
                source_works=works,
            )
        )
        units.append(
            dict(
                **provenance,
                source_coverage=trace.status,
                known_source_works=trace.names(),
                target_group="observed" if observed else "missing",
                linked_languages=sorted(linked),
                source_works=works,
                family=family,
                family_source=family_source,
                area=area,
                area_source=area_source,
                auxiliary=auxiliary,
            )
        )
    observed = sum(row["target"] is not None for row in rows)
    domain = source_domain(record for records in source.values() for record in records)
    summary = dict(
        unit=grain,
        target_label=target_definition["name"],
        source_missing_markers=domain["source_missing_markers"],
        auxiliary_labels={column: columns[column]["name"] for column in predictors},
        auxiliary_temporal_scope={
            column: _temporal_status(target_definition, columns[column]) for column in predictors
        },
        eligible=len(rows),
        target_observed=observed,
        observed_publication_coverage=dict(
            sorted(
                Counter(
                    u["source_coverage"] for u in units if u["target_group"] == "observed"
                ).items()
            )
        ),
        validation_links={
            field: sum(r["target"] is not None and bool(r[field]) for r in rows)
            for field in ("linked_languages", "source_works")
        },
        target_missing=len(rows) - observed,
        original_target_audit={
            "total": len(units) + len(exclusions),
            "applicability_recorded_in_source": dict(
                Counter(
                    item.get("applicability") or "not_reported"
                    for bucket in (units, exclusions)
                    for item in bucket
                )
            ),
            "missing_with_unknown_applicability": sum(
                u["target_group"] == "missing" and u.get("applicability") == "unknown"
                for u in units
            ),
            "overlapping_reasons": dict(
                sorted(
                    Counter(
                        reason
                        for bucket in (units, exclusions)
                        for item in bucket
                        for reason in set(item["reasons"])
                    ).items()
                )
            ),
            "multiple_reasons": sum(
                len(set(item["reasons"])) > 1 for bucket in (units, exclusions) for item in bucket
            ),
        },
        target_missing_by_status=dict(
            sorted(
                Counter(
                    unit["status"] for unit in units if unit["target_group"] == "missing"
                ).items()
            )
        ),
        target_exclusion_counts=dict(
            sorted(Counter(entry["status"] for entry in exclusions).items())
        ),
        auxiliary_coverage=_coverage(units, predictors),
        group_unknowns={
            "family": sum(row["family"] is None for row in rows),
            "area": sum(row["area"] is None for row in rows),
        },
        complete_sample_members=overview["scenario"]["count"]
        if scenario_ref
        else selected["count"],
        match_filter=selected["match_filter"],
    )
    return ImputationPopulation(
        sample_ref=sample_ref,
        read_assets_id=read_assets_id,
        target=target,
        predictors=predictors,
        columns=columns,
        rows=rows,
        summary=summary,
        details=dict(
            source_observed_codes=domain["source_observed_codes"]
            if target_definition["kind"] != "continuous"
            else [],
            units=units,
            excluded_targets=exclusions,
            group_coverage=_group_coverage(units, predictors),
            auxiliary_lineage_exclusions=column_hazards,
            selection=sample["selection"],
            matching=sample["matching"],
            formation=sample["formation"],
        ),
    )
