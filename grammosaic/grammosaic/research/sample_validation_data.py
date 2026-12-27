"""Read research-owned, frozen inputs for descriptive sensitivity and masking."""

import json
from collections import defaultdict
from dataclasses import dataclass

from grammosaic.data.exploration.sampling import contribution_weights
from grammosaic.data.observation_units import LANGUAGE
from grammosaic.data.samples.identity import key
from grammosaic.errors import InvalidInputError
from grammosaic.research.common_samples import formation_rows, language_source_keys, materialize
from grammosaic.research.pairing_scenarios import read_scenario


@dataclass(frozen=True)
class ValidationData:
    sample_ref: str
    scenario_ref: str | None
    read_assets_id: str
    unit: str
    columns: dict
    rows: list
    selection: dict
    matching: dict | None
    membership: dict


def scenario_members(service, owner, study, overview):
    members = []
    offset = 0
    while offset is not None:
        page = read_scenario(
            service,
            owner,
            study,
            dict(scenario_ref=overview["scenario_ref"], view="members", offset=offset, limit=100),
        )
        for row in page["items"]:
            state = row["scenario"]
            if state and state["member"]:
                members.append(state["member"])
        offset = page["next_offset"]
    if len(members) != overview["scenario"]["count"]:
        raise InvalidInputError("Frozen scenario membership could not be fully read.")
    return members


def _frozen_records(service, study, sample):
    records = defaultdict(dict)
    by_object = defaultdict(dict)
    if not sample.get("formation"):
        return records, by_object
    for column, definition in sample["columns"].items():
        for row in formation_rows(service, study, sample, "source_records", column):
            record_key = row["object_key"], row["observation_id"]
            bucket = records[column]
            if record_key not in bucket:
                bucket[record_key] = row
            elif bucket[record_key] != row:
                bucket[record_key] = None
            by_object[definition["unit"]].setdefault(row["object_key"], []).append(row)
        for row in formation_rows(service, study, sample, "enumerated_population", column):
            by_object[definition["unit"]].setdefault(row["object_key"], []).append(row)
    return records, by_object


def source_work_keys(records):
    """Return publication-purge keys only for fully documented inputs."""
    from .source_review import work_trace
    return work_trace(records).validation_links()


def _attribute(rows, name, read_assets_id):
    known = {row[name] for row in rows if row and row.get(name) is not None}
    if len(known) != 1:
        return None, None
    value = known.pop()
    proven = next(row for row in rows if row and row.get(name) == value)
    return value, {
        "read_assets_id": read_assets_id,
        "object_key": proven["object_key"],
        "glottocode": proven.get("glottocode"),
        "attribute": "original_object_area" if name == "society_area" else "glottolog_family_root",
    }


def _observation_key(row, measurement_id):
    if row is None:
        return None
    if location := row.get("location"):
        return key("source-observation", location)
    if row.get("observation_id") is not None:
        return key(
            "observation",
            row.get("source"),
            measurement_id,
            row["object_key"],
            row["observation_id"],
        )
    return None


def _project_members(sample, members, weighting, observation_index):
    for member, weight in zip(members, contribution_weights(members, weighting), strict=True):
        language, society = member["language_key"], member["society_key"]
        projected = dict(
            unit_key=society or language,
            language_id=language,
            society_id=society,
            object_keys=member["object_keys"],
            observation_ids=member["observation_ids"],
            values=member["values"],
            weight=weight,
        )
        if observation_index is None:
            yield projected
            continue
        records, by_object = observation_index
        observations = {
            column: records[column].get((object_key, member["observation_ids"].get(column)))
            for column, object_key in member["object_keys"].items()
        }
        language_keys = language_source_keys(member)
        family, family_source = _attribute(
            [r for key in language_keys for r in by_object[LANGUAGE].get(key, ())]
            if language
            else observations.values(),
            "family_root",
            sample["read_assets_id"],
        )
        areas = {
            # The ledger's historical field name stores Area at each original
            # endpoint, so the language target uses its own row even in a pair.
            column: _attribute((record,), "society_area", sample["read_assets_id"])
            for column, record in observations.items()
        }
        language_area, _ = _attribute(
            [
                record
                for record in observations.values()
                if record and record["object_key"] in language_keys
            ],
            "society_area",
            sample["read_assets_id"],
        )
        endpoint_keys = (society,) if society else language_keys
        endpoint_area, endpoint_area_source = _attribute(
            [
                record
                for record in observations.values()
                if record and record["object_key"] in endpoint_keys
            ],
            "society_area",
            sample["read_assets_id"],
        )
        yield dict(
            **projected,
            family=family,
            family_source=family_source,
            area=endpoint_area,
            language_area=language_area,
            society_area=endpoint_area if society else None,
            area_source=endpoint_area_source,
            areas=areas,
            lineage=observations,
            observation_keys={
                column: _observation_key(record, sample["columns"][column]["measurement_id"])
                for column, record in observations.items()
            },
        )


def read_sample_validation_data(
    service,
    owner,
    study,
    *,
    sample_ref=None,
    scenario_ref=None,
    weighting="members",
    include_observations=True,
):
    """Project complete frozen members without consulting the installed source release."""
    if weighting not in {"members", "equal_language"} or bool(sample_ref) == bool(scenario_ref):
        raise InvalidInputError("Choose a sample or pairing scenario and a supported weighting.")
    overview = (
        read_scenario(service, owner, study, dict(scenario_ref=scenario_ref))
        if scenario_ref
        else None
    )
    if overview:
        sample_ref = overview["sample_ref"]
    sample = materialize(service, owner, study, sample_ref, weighting=weighting)
    if overview and any(sample[k] != overview[k] for k in ("read_assets_id", "matching")):
        raise InvalidInputError("Pairing scenario and frozen sample bindings differ.")
    members = scenario_members(service, owner, study, overview) if overview else sample["members"]
    # An exact-only view shares the unfiltered sample's original observation ledger.
    ledger = (
        materialize(service, owner, study, sample_ref.partition("/")[0], include_members=False)
        if sample["match_filter"]
        else sample
    )
    observation_index = _frozen_records(service, study, ledger) if include_observations else None
    rows = list(_project_members(sample, members, weighting, observation_index))
    if any(not row["unit_key"] for row in rows) or len({row["unit_key"] for row in rows}) != len(
        rows
    ):
        raise InvalidInputError("Frozen sample does not identify unique comparison units.")
    selection = dict(sample["selection"])
    if sample["match_filter"] or overview and overview["exact_only"]:
        selection["match_filter"] = "exact_glottocode"
    return ValidationData(
        sample_ref=sample["sample_ref"],
        scenario_ref=scenario_ref,
        read_assets_id=sample["read_assets_id"],
        unit=sample["unit"],
        columns=sample["columns"],
        rows=rows,
        selection=selection,
        matching=sample["matching"],
        membership={
            "complete_members": len(rows),
            "weighting": weighting,
            "baseline_formation": ledger.get("formation"),
            "scenario_membership": overview["scenario"] if overview else None,
            "scenario_membership_changes": overview["membership_changes"] if overview else None,
        },
    )


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def measurement_signature(column):
    """Identify the reading and outcome domain independently of material ID and row scope."""
    if not column.get("definition"):
        raise InvalidInputError("Frozen column lacks a content-identified measurement definition.")
    return _encoded(
        {field: column.get(field) for field in ("definition", "interpretations", "kind", "unit")}
    )


def resolve_column(data, column_or_measurement_ref):
    if column_or_measurement_ref in data.columns:
        return column_or_measurement_ref
    matches = [
        column
        for column, definition in data.columns.items()
        if definition["measurement_id"] == column_or_measurement_ref
    ]
    if len(matches) != 1:
        raise InvalidInputError("Choose an unambiguous frozen column ID in this sample.")
    return matches[0]


def resolve_group(data, target, group_column):
    """A scoped copy of a measurement is not an independent grouping variable."""
    group = resolve_column(data, group_column)
    if data.columns[target]["measurement_id"] == data.columns[group]["measurement_id"]:
        raise InvalidInputError("Use separate outcome and group columns.")
    return group


def sensitivity_rows(data, target_column, group_column=None):
    target = resolve_column(data, target_column)
    group = resolve_group(data, target, group_column) if group_column else None
    rows = []
    for row in data.rows:
        unit, language = row["unit_key"], row["language_id"]
        if data.unit == "original_language":
            # Adding a second source changes the join key, not the target language.
            # Its original object must share one draw across both samples.
            unit = language = row["object_keys"][target]
        observation = row.get("observation_ids", {}).get(target)
        level = row["values"][group] if group else None
        rows.append(
            dict(
                unit_key=unit,
                language_id=language,
                assignment_key=language if row["society_id"] else None,
                outcome_observation=(row["object_keys"][target], str(observation))
                if observation is not None else None,
                value=row["values"][target],
                group=level,
                weight=row["weight"],
            )
        )
    return rows


def _input_observations(record):
    if record is None or record["kind"] == "gap":
        return set()
    if record["kind"] == "derived" and not record.get("inputs"):
        raise InvalidInputError("A derived measurement lacks frozen input lineage.")
    if any(parent.get("execution_ref") for parent in record.get("inputs", [])):
        raise InvalidInputError(
            "A derived measurement has inputs with unresolved upstream lineage."
        )
    return {
        identity
        for parent in record.get("inputs", [])
        if (identity := _observation_key(parent, parent["measurement_id"]))
    }


def masking_rows(data, target_column, predictor_columns):
    """Use the original target observation as the masking unit and check predictor lineage."""
    target = resolve_column(data, target_column)
    predictors = [resolve_column(data, col) for col in predictor_columns]
    target_id = data.columns[target]["measurement_id"]
    if target in predictors or any(
        data.columns[col]["measurement_id"] == target_id for col in predictors
    ):
        raise InvalidInputError("A predictor would reuse the target measurement.")
    rows = {}
    target_observations = {row["observation_keys"][target] for row in data.rows} - {None}
    for row in data.rows:
        target_observations.update(_input_observations(row["lineage"][target]))
    for row in data.rows:
        unit_id = row["observation_keys"][target]
        if unit_id is None:
            raise InvalidInputError("A frozen target source observation cannot be verified.")
        if any(row["lineage"][column] is None for column in predictors):
            raise InvalidInputError("A frozen predictor source observation cannot be verified.")
        for column in predictors:
            record = row["lineage"][column]
            if (
                row["observation_keys"][column] in target_observations
                or _input_observations(record) & target_observations
                or any(p["measurement_id"] == target_id for p in record.get("inputs", []))
            ):
                raise InvalidInputError(
                    "A predictor derives from or repeats the target observations."
                )
        projected = dict(
            unit_id=unit_id,
            target=row["values"][target],
            predictors={column: row["values"][column] for column in predictors},
            family=row["family"],
            area=row["areas"][target][0],
        )
        if unit_id in rows and _encoded(rows[unit_id]) != _encoded(projected):
            raise InvalidInputError(
                "A repeated target has conflicting predictor values or group memberships. "
                "Choose a sample with one predictor profile per target observation."
            )
        rows[unit_id] = projected
    return list(rows.values())
