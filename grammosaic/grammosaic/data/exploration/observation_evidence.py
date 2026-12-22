"""Resolve a saved measurement observation and its direct inputs to their sources."""

from typing import Literal

from pydantic import ValidationError

from grammosaic.data.exploration.sampling import has_source_record
from grammosaic.data.exploration.types import ExplorationObservation
from grammosaic.data.measurements.models import ContentReference, SourceLocation
from grammosaic.errors import ConflictError
from grammosaic.platform.contracts import Model


class ObservationEvidence(Model):
    record_kind: Literal["original", "derived", "gap"]
    observation: ExplorationObservation
    location: SourceLocation | None = None
    uploaded_file: dict | None = None
    execution_ref: str | None = None
    measurement_ref: ContentReference | None = None


def published_work_keys(source, raw):
    """Bibliographic keys within one CLDF source, independent of page locators."""
    if source not in {"wals", "grambank", "dplace"} or not raw or "source" not in raw:
        return None
    keys = {part.partition("[")[0].strip() for part in (raw["source"] or "").split(";")}
    return sorted(keys - {""})


def observation_identity(row):
    return (
        row.variable_id,
        row.source,
        row.source_version,
        row.object_key,
        row.observation_id,
        row.ordinal,
    )


def _record_kind(row, execution_ref):
    if row.outside_measurement_scope or not has_source_record(row):
        return "gap"
    if execution_ref or (row.observation_id or "").startswith("derived:"):
        return "derived"
    return "original"


def _evidence(row, bindings, execution_ref, measurement_ref=None):
    kind = _record_kind(row, execution_ref)
    location = uploaded = None
    raw = row.raw_record or {}
    if kind == "original":
        if row.source == "uploaded" and raw:
            uploaded = {
                key: raw[key]
                for key in (
                    "file",
                    "file_id",
                    "run_id",
                    "artifact_name",
                    "sha256",
                    "ordinal",
                    "sheet",
                    "worksheet_row",
                )
                if key in raw
            } or None
        matches = [
            b
            for b in bindings
            if b.source.source == row.source and b.source.version == row.source_version
        ]
        if len(matches) == 1 and row.ordinal is not None:
            binding = matches[0]
            location = SourceLocation(
                source=binding.source,
                table=binding.table,
                ordinal=row.ordinal,
                path=binding.value_path,
            )
    return ObservationEvidence(
        record_kind=kind,
        observation=row,
        location=location,
        execution_ref=execution_ref,
        uploaded_file=uploaded,
        measurement_ref=measurement_ref,
    )


def observation_evidence(card, row):
    definition = card.measurement
    bindings = definition.bindings if definition else []
    if not bindings and card.object_binding:
        bindings = [card.object_binding]
    execution = (
        definition.derivation.execution_ref if definition and definition.derivation else None
    )
    return _evidence(row, bindings, execution)


def direct_input_evidence(card, row, originals=None):
    """Read only the inputs sealed with this output. Never search by a mutable variable name."""
    inputs = (row.raw_record or {}).get("inputs")
    if not isinstance(inputs, dict):
        return
    derivation = card.measurement.derivation if card.measurement else None
    references = {ref.id: ref for ref in derivation.inputs} if derivation else {}
    for measurement, entries in sorted(inputs.items()):
        if not isinstance(entries, list):
            continue
        source = card.input_sources.get(measurement)
        for entry in entries:
            try:
                linked = ExplorationObservation.model_validate(entry)
            except ValidationError as exc:
                raise ConflictError("保存的加工输入观测无法读取。") from exc
            if linked.variable_id != measurement:
                raise ConflictError("保存的加工输入与测量身份不一致。")
            if linked.raw_record is None and originals is not None:
                original = originals.get(observation_identity(linked))
                if original is not None:
                    linked = linked.model_copy(update={"raw_record": original.raw_record})
            yield _evidence(
                linked,
                source.bindings if source else [],
                source.execution_ref if source else None,
                references.get(measurement),
            )


def in_measurement_domain(row):
    return not row.outside_measurement_scope and row.status != "not_applicable"


def excluded_by_categories(row):
    return has_source_record(row) and not row.selection_eligible


def exclusion_details(rows, primary):
    """Retain simultaneous causes, counting a missing placeholder separately from actual records."""
    explanations = {}
    if primary and primary != "usable":
        explanations[primary] = set()
    counts = {}
    for row in rows:
        counts[row.object_key] = counts.get(row.object_key, 0) + 1
        if row.outside_measurement_scope:
            explanations.setdefault("outside_saved_measurement_scope", set())
            continue
        if row.status != "usable":
            details = explanations.setdefault(row.status, set())
            if row.transform_reason:
                details.add(row.transform_reason)
        if excluded_by_categories(row):
            explanations.setdefault("outside_category_selection", set())
    if any(count > 1 for count in counts.values()):
        explanations.setdefault("multiple_observations", set())
    return {
        (reason, detail) for reason, details in explanations.items() for detail in details or {None}
    }


def site_exclusions(site, rows_by_column):
    return {
        (column, reason, detail)
        for column in set(rows_by_column) | site.reasons.keys()
        for reason, detail in exclusion_details(
            rows_by_column.get(column, ()), site.reasons.get(column)
        )
    }
