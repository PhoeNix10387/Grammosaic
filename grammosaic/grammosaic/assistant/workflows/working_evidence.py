"""Project saved observations into the native request for the next decision."""

import json
from dataclasses import dataclass, field

from grammosaic.app.evidence.references import reading_target

from .analysis_evidence import evidence_read
from .object_facts import scientific_facts
from .segment_supply import retained_receipt, share_retained_fields


def _wire(value):
    return json.dumps(value, ensure_ascii=False)


def _location(receipt, origin):
    # The saved result, rather than a repeat of a mutable query, reopens this observation.
    result = {
        k: receipt[k]
        for k in ("tool", "status", "result_ref", "resource_versions_ref")
        if k in receipt
    }
    result["original_read"] = evidence_read(origin)
    if scope := receipt.get("evidence_scope"):
        result["evidence_scope"] = scope
    return result


def _bound_refs(obj):
    """Only structured evidence bindings convey use. Prose and source text do not."""
    if not isinstance(obj, dict):
        return set()
    refs = set()
    for key, value in obj.items():
        if key in {"evidence_refs", "source_refs", "fact_refs", "analysis_fact_refs"}:
            if isinstance(value, list):
                refs.update(v for v in value if isinstance(v, str))
        elif key in {"reference", "evidence_ref"} and isinstance(value, str):
            refs.add(value)
        elif isinstance(value, dict):
            refs.update(_bound_refs(value))
        elif isinstance(value, list):
            for child in value:
                if isinstance(child, dict):
                    refs.update(_bound_refs(child))
    return refs


def _exploration_reading(receipt, origin):
    if receipt.get("tool") != "exploration.read" or receipt.get("projection") != "descriptive_statistics":
        return None

    def scientific_fields(value):
        if isinstance(value, list):
            return [scientific_fields(item) for item in value]
        if not isinstance(value, dict):
            return value
        # Remove only generated reader instructions. A field with scientific fields
        # alongside its locator (e.g. a count) retains those fields.
        result = {}
        for key, item in value.items():
            if key.endswith("_read") and isinstance(item, dict) and item.get("tool") == "evidence.result":
                item = {k: v for k, v in item.items() if k not in {"tool", "arguments"}}
                if not item:
                    continue
            result[key] = scientific_fields(item)
        return result

    projected = {k: v for k, v in receipt.items() if k not in {"detail_reads", "detail_guide"}}
    projected["data"] = scientific_fields(receipt["data"])
    projected["original_read"] = evidence_read(origin)
    return _wire(projected)


def _distribution_counts(value):
    """Retain the scope and counting units of the inspected categorical distribution."""
    columns = value.get("variables", [])
    if len(columns) != 1 or columns[0].get("distribution_kind") == "continuous":
        return None
    column = columns[0]
    counts = [{k: row[k] for k in ("code", "source_cell_counts") if k in row}
              for row in column.get("source_code_counts", []) if row.get("source_cell_counts")]
    if not counts:
        return None
    sample = value.get("descriptive") or {}
    return {
        **{k: column[k] for k in ("column_id", "variable_id", "scope", "unit", "population_basis", "coverage") if k in column},
        "source_code_counts": counts,
        "sample": {k: sample[k] for k in ("sample_column_ids", "basis", "candidate_unit", "candidate_units",
                                          "common_units", "total_weight") if k in sample},
    }


@dataclass
class Reading:
    ref: str
    origin: str
    full: str
    brief: str
    # An operational overview can stay useful after its transient detail is consumed.
    overview: str | None
    scientific: str | None = None
    visible_once: bool = False
    same_observation_in: str | None = None
    # A sample may cite this measurement instead of repeating these exact fields.
    column_meaning: dict = field(default_factory=dict)
    needed_by: set = field(default_factory=set)


class EvidenceWindow:
    """Evidence on the desk, independent of the append-only native protocol history.

    A successful acquisition shows its requested view. During a further acquisition
    both sides are available for comparison. Explicit selection keeps any set open
    across intervening work. A successful, evidence-bound successor can take over;
    an error or an unrelated change to the workspace cannot stand in for it.
    """

    def __init__(self):
        self.readings = {}
        self._fresh = set()
        self._current = set()
        self._alongside = set()
        self._starting_acquisition = True
        self._recent_overviews = set()
        self._older_overviews = set()
        self._start_overviews = True
        self._selected = set()
        self._shared_anchors = {}
        self._latest_at = {}
        self._passages = set()
        self._start_passages = True
        self._distribution = None
        self._distribution_brief = None

    def begin_batch(self):
        """Only called once a real provider decision has consumed the last request."""
        for call in self._fresh:
            self.readings[call].visible_once = True
        self._fresh.clear()
        self._starting_acquisition = self._start_overviews = True
        self._start_passages = True

    def select(self, refs):
        """Select previously issued reads in this segment. Null leaves selection alone."""
        if refs is None:
            return []
        known = {ref for reading in self.readings.values() for ref in (reading.ref, reading.origin)}
        self._selected = set(refs) & known
        return sorted(set(refs) - known)

    def _acquire(self, call):
        if self._starting_acquisition:
            self._alongside, self._current = self._current, set()
            self._starting_acquisition = False
        self._current.add(call)

    def touch(self, call):
        """An explicit repeat may reuse an already visible observation."""
        if call in self.readings:
            self._acquire(call)

    def observe(self, call_id, receipt, arguments=None, *, is_read=True, serialized=None):
        arguments = arguments if isinstance(arguments, dict) else {}
        if receipt.get("status") != "ok" or not receipt.get("result_ref") or "data" not in receipt:
            return
        data = receipt.get("data") or {}
        value = data.get("value") if isinstance(data, dict) else None
        if (
            receipt.get("tool") in {"code.execute", "code.read"}
            and isinstance(value, dict)
            and value.get("status") in {"queued", "running", "failed", "timed_out"}
        ):
            # Preserve the exact pending state or repair instructions after the first view.
            # These receipts do not replace a scientific reading still being compared.
            if overview := retained_receipt(receipt):
                brief = _wire(overview)
                self.readings[call_id] = Reading(
                    receipt["result_ref"], reading_target(receipt, arguments),
                    serialized or _wire(receipt), brief, brief,
                )
                self._fresh.add(call_id)
            return
        if isinstance(value, dict) and (
            value.get("error")
            or value.get("status")
            in ("error", "failed", "queued", "running", "cancelled", "stopped")
        ):
            return
        origin = reading_target(receipt, arguments)
        if not isinstance(origin, str):
            return
        overview = retained_receipt(receipt)
        if receipt.get("tool") in {"data.wide_schema", "workspace.plan.read"}:
            shared = share_retained_fields(overview or receipt, self._shared_anchors)
            if shared != receipt:
                overview = shared
        brief = _location(receipt, origin)
        if facts := scientific_facts(receipt):
            brief["object_facts"] = facts
        if isinstance(value, dict) and isinstance(overview, dict):
            for field in ("stdout", "stderr"):
                if isinstance(value.get(field), str) and value[field]:
                    brief[field + "_read"] = evidence_read(
                        receipt["result_ref"] + "#/data/value/" + field
                    )
        # A short scalar can carry its scientific meaning more economically than a reader alone.
        if (
            isinstance(data, dict)
            and "value" in data
            and not isinstance(value, (list, dict))
            and len(_wire(value)) <= len(_wire(brief["original_read"]))
        ):
            brief["data"] = {"value": value}
        if not is_read and isinstance(value, dict):
            # Keep the scientific outcome of a write and its local qualifications.
            kept = {
                k: value[k]
                for k in (
                    "id",
                    "report_id",
                    "record_type",
                    "status",
                    "action",
                    "publication",
                    "title",
                    "summary",
                    "qualification",
                    "applicability",
                    "applicability_note",
                    "superseded_by",
                    "limitations",
                    "concern",
                    "basis",
                    "supersedes",
                    "evidence_refs",
                    "targets",
                    "key_comparisons",
                    "reconsider_when",
                    "complete",
                    "fulfilled_result_ids",
                )
                if value.get(k) is not None
            }
            if receipt.get("tool") in {"code.workspace", "code.edit"} and value.get("revision"):
                kept.update({k: value[k] for k in ("name", "revision", "read") if k in value})
            if kept:
                brief["data"] = {"value": kept}
                if data.get("feedback"):
                    brief["data"]["feedback"] = data["feedback"]
            feedback = data.get("feedback") or {}
            if feedback.get("effective") is not False:
                bindings = _bound_refs(arguments) | _bound_refs(value)
                consumed = {
                    call
                    for call, reading in self.readings.items()
                    if reading.ref in bindings or reading.origin in bindings
                }
                if consumed:
                    # Only actual source bindings close a reading. A sibling read in the
                    # same native batch can still be needed for a different comparison.
                    for call in consumed:
                        reading = self.readings[call]
                        reading.brief = _wire(
                            {**json.loads(reading.brief), "used_in": receipt["result_ref"]}
                        )
                    self._current.difference_update(consumed)
                    self._alongside.difference_update(consumed)
                    self._passages.difference_update(consumed)
                    if self._distribution in consumed:
                        self._distribution = self._distribution_brief = None
        if is_read:
            previous = self.readings.get(self._latest_at.get(origin))
            if previous and previous.ref != receipt["result_ref"]:
                old = json.loads(previous.full)["data"]
                # The same address can be presented at a different level of detail.
                # Combine only equal readings of the same saved object and scope.
                if json.dumps(old, sort_keys=True) == json.dumps(data, sort_keys=True):
                    previous.same_observation_in = receipt["result_ref"]
                    if facts:
                        previous_brief = json.loads(previous.brief)
                        if previous_brief.get("object_facts") == facts:
                            previous_brief.pop("object_facts")
                            previous.brief = _wire(previous_brief)
            self._latest_at[origin] = call_id
        self.readings[call_id] = Reading(
            receipt["result_ref"],
            origin,
            serialized or _wire(receipt),
            _wire(brief),
            _wire(overview) if overview is not None else None,
            _exploration_reading(receipt, origin),
        )
        if receipt.get("tool") == "exploration.read" and isinstance(value, dict):
            self._distribution = call_id
            self._distribution_brief = _distribution_counts(value)
            self._bind_column_meanings(call_id, value.get("variables", []))
        if receipt.get("projection") == "selected_search_passage" and isinstance(value, dict) and value.get("text"):
            if self._start_passages:
                self._passages.clear()
                self._start_passages = False
            self._passages.add(call_id)
        self._fresh.add(call_id)
        if is_read or overview is not None:
            # Operational receipts can themselves contain a complete reading. Their
            # navigation is useful while working but cannot justify permanent carriage.
            # Consulting a directory does not displace a scientific source under comparison.
            if self._start_overviews:
                self._older_overviews, self._recent_overviews = self._recent_overviews, set()
                self._start_overviews = False
            if overview is not None:
                self._recent_overviews.add(call_id)
        if is_read and overview is None:
            self._acquire(call_id)

    def _bind_column_meanings(self, call, columns):
        from .sample_feedback import exploration_column

        for column in columns:
            link = column.get("meaning_from") or {}
            source = self.readings.get(link.get("call_id"))
            if source is None or source.ref != link.get("result_ref"):
                continue
            original = json.loads(source.full)
            if original.get("tool") != "measurement.read":
                continue
            meaning = original["data"]["value"]
            compact = exploration_column(
                {"measurement": meaning["measurement"], "adopted_interpretations": meaning["interpretations"]},
                source.origin,
            )
            source.needed_by.add(call)
            source.column_meaning.update({k: compact[k] for k in link["fields"]})

    def set_scope(self, call_id, scope):
        reading = self.readings.get(call_id)
        if reading is None:
            return
        for key in ("full", "brief", "overview", "scientific"):
            text = getattr(reading, key)
            if text is not None:
                setattr(reading, key, _wire({"evidence_scope": scope, **json.loads(text)}))

    def handoff(self, surviving):
        self.readings = {k: v for k, v in self.readings.items() if k in surviving}
        for reading in self.readings.values():
            reading.needed_by.intersection_update(surviving)
        self._current.intersection_update(surviving)
        self._alongside.intersection_update(surviving)
        self._recent_overviews.intersection_update(surviving)
        self._older_overviews.intersection_update(surviving)
        self._fresh.intersection_update(surviving)
        self._selected.clear()
        self._passages.intersection_update(surviving)
        if self._distribution not in surviving:
            self._distribution = self._distribution_brief = None
        self._latest_at = {r.origin: k for k, r in self.readings.items()}
        self._shared_anchors.clear()

    def project(self, call_id, original):
        reading = self.readings.get(call_id)
        if reading is None or not reading.visible_once:
            return original
        if self._selected.intersection((reading.ref, reading.origin)):
            return original
        active = call_id in self._current or call_id in self._alongside
        if reading.needed_by and (not active or reading.same_observation_in) and any(
            dep in self._fresh or dep in self._current or dep in self._alongside
            or self._selected.intersection((self.readings[dep].ref, self.readings[dep].origin))
            for dep in reading.needed_by
        ):
            return _wire({**json.loads(reading.brief), "linked_column_meaning": reading.column_meaning})
        if reading.same_observation_in:
            shared = _wire(
                {**json.loads(reading.brief), "same_observation_in": reading.same_observation_in}
            )
            if len(shared) < len(original):
                return shared
        if active or call_id in self._recent_overviews or call_id in self._older_overviews:
            return reading.scientific or reading.overview or original
        if call_id in self._passages:
            return original
        if call_id == self._distribution and self._distribution_brief:
            return _wire({**json.loads(reading.brief), "distribution_counts": self._distribution_brief})
        # A small operational outcome can cost less than its locator.
        return min((reading.brief, reading.overview or original, original), key=len)

    def body_visible(self, call_id):
        reading = self.readings.get(call_id)
        if reading is None or not self.condensed(call_id):
            return True
        full = json.loads(reading.full).get("data")
        shown = json.loads(self.project(call_id, reading.full)).get("data")
        return shown is not None and _wire(full) == _wire(shown)

    def condensed(self, call_id):
        reading = self.readings.get(call_id)
        return bool(reading and self.project(call_id, reading.full) != reading.full)
