"""Reuse identical evidence already supplied in the current reading segment."""

import json
from difflib import SequenceMatcher

from .analysis_evidence import evidence_read
from .sample_feedback import exploration_column


def memory_prompt_entry(entry):
    """Share default record readers and identical origin task identities."""
    identity = entry.get("id")
    reader = {"tool": "research.record.read", "arguments": {"record_id": identity}}
    if identity and entry.get("read") == reader:
        entry = {key: value for key, value in entry.items() if key != "read"}
        entry["read_by_id"] = True
    origin = entry.get("origin")
    if (
        isinstance(origin, dict)
        and origin.get("task_id")
        and origin["task_id"] == entry.get("source_task")
    ):
        copied = {key: value for key, value in origin.items() if key != "task_id"}
        entry = {**entry, "origin": {**copied, "same_task": True}}
    return entry


def memory_prompt(memory):
    return {
        **memory,
        "entries": [memory_prompt_entry(entry) for entry in memory["entries"]],
    }


def segment_feedback(result, *, context, supplied):
    """Reference exact content already supplied in this reading segment.

    Only the outgoing view changes. Explicit evidence reads and saved originals
    stay complete; context references refer to the state before this tool call.
    """
    def same(left, right):
        return json.dumps(left, sort_keys=True, ensure_ascii=False) == json.dumps(
            right, sort_keys=True, ensure_ascii=False
        )

    if result.get("status") != "ok":
        return result
    value = (result.get("data") or {}).get("value")
    if result.get("tool") == "research.memory" and isinstance(value, dict):
        # The opening/delta context already supplies current shared judgments.
        # Match the whole displayed record, not just its ID or memory revision:
        # a scoped read may add records or expose changed applicability.
        known = {
            entry["id"]: entry
            for entry in (context.get("research_memory") or {}).get("entries", [])
        }
        entries, reused = [], []
        for entry in value.get("entries", []):
            observed = {key: item for key, item in entry.items() if key != "entry_read"}
            previous = known.get(entry["id"])
            if previous is not None and same(
                memory_prompt_entry(observed), memory_prompt_entry(previous)
            ):
                reused.append(entry["id"])
                entries.append(
                    {
                        "id": entry["id"],
                        "supplied_from": "research_memory.entries",
                        "entry_read": entry["entry_read"],
                    }
                )
            else:
                entries.append(entry)
        if not reused:
            return result
        return {
            **result,
            "data": {**result["data"], "value": {**value, "entries": entries}},
            "supplied_context_entries": reused,
            "reading_note": "Entries marked supplied_from exactly match the research_memory "
            "records supplied for this tool call. The entry list preserves this read's scope "
            "and order; other entries are shown in full. This is an observation at the time "
            "of the call, not a reference to future updates. entry_read retrieves the complete "
            "saved record; research.record.read retrieves its current content.",
        }
    if result.get("tool") == "workspace.read" and isinstance(value, dict):
        state = context.get("research_state") or {}
        shared = [key for key in value if key in state and same(value[key], state[key])]
        if not shared:
            return result
        return {
            **result,
            "data": {
                **result["data"],
                "value": {k: v for k, v in value.items() if k not in shared},
            },
            "supplied_context_fields": shared,
            "reading_note": "Listed supplied_context_fields equal research_state in the context "
            "supplied for this tool call. Other fields are returned here. This receipt records "
            "that observation time, not later state updates. Read the saved full observation "
            "through expand when needed.",
            "expand": evidence_read(result["result_ref"] + "#/data/value"),
        }
    if result.get("tool") != "exploration.read" or not isinstance(value, dict):
        return result
    columns = []
    changed = False
    for column in value.get("variables", []):
        view = dict(column)
        for reference, seen in supplied.items():
            prior = seen["result"]
            if prior.get("tool") != "measurement.read" or prior.get("status") != "ok":
                continue
            meaning = (prior.get("data") or {}).get("value") or {}
            # These references hash different objects: the exploration product
            # versus the measurement definition. Locate the measurement by ID,
            # then compare each displayed field exactly; retain the column's
            # own version and adoption rather than claiming version equivalence.
            identity = (column.get("source_measurement") or {}).get("id")
            if not identity or identity != (meaning.get("measurement_ref") or {}).get("id"):
                continue
            known = exploration_column(
                {
                    "measurement": meaning["measurement"],
                    "adopted_interpretations": meaning["interpretations"],
                },
                reference + "#/data/value",
            )
            shared = [
                key
                for key in ("measurement", "interpretation_summary")
                if key in view and key in known and same(view[key], known[key])
            ]
            if shared:
                for key in shared:
                    view.pop(key)
                view["meaning_from"] = {
                    "result_ref": reference,
                    "call_id": seen["call_id"],
                    "fields": shared,
                }
                changed = True
                break
        columns.append(view)
    if not changed:
        return result
    return {
        **result,
        "data": {**result["data"], "value": {**value, "variables": columns}},
        "supplied_meaning_note": "meaning_from identifies displayed definition or interpretation "
        "fields equal to the earlier measurement.read in this segment. It does not equate "
        "measurement versions or adoptions. Current column version, adoption, scope, category "
        "eligibility, effective rules and sample counts remain here. Original column detail "
        "reads remain complete.",
    }


def segment_evidence_index(index, supplied):
    """A segment's visible exploration receipt supplies its own scientific summary."""
    output = []
    for entry in index:
        seen = supplied.get(entry["result_ref"])
        if (
            entry.get("tool") == "exploration.read"
            and seen is not None
            and seen["result"].get("tool") == "exploration.read"
            and seen["result"].get("status") == "ok"
        ):
            output.append(
                {
                    **{
                        key: value
                        for key, value in entry.items()
                        if key not in {"saved_columns", "saved_scope", "saved_counts", "input"}
                    },
                    "supplied_in_call": seen["call_id"],
                }
            )
        else:
            output.append(entry)
    return output


def retained_navigation(receipt):
    """Keep reusable identities after a model decision has consumed a discovery list."""
    if receipt.get("status") != "ok" or not receipt.get("result_ref"):
        return None
    name = receipt.get("tool")
    data = receipt.get("data") or {}
    rows = data.get("items")
    if not isinstance(rows, list) or not rows:
        return None

    if name in {"literature.hybrid", "literature.keyword"} and data.get("view") == "passage_matches":
        # The discovery reader owns the meaning of this projection. Keyword
        # and semantic retrieval have the same lifecycle. Located source reads
        # and explicitly selected bibliography metadata keep their full content.
        if not all(row.get("source_ref") and "excerpt" in row for row in rows):
            return None
        return {**receipt, "data": {
            **data,
            "items": [{k: v for k, v in row.items() if k != "excerpt"} for row in rows],
            "reading_note": "Discovery matches in original order. For a passage and its context, "
            "use literature.read with its source_ref. For the exact saved hit use evidence.result.",
        }}
    if name == "web.search":
        retained = {"items": [{key: row[key] for key in ("title", "url") if key in row}
                              for row in rows]}
    elif name == "code.list" and all("artifacts" in row for row in rows):
        items = []
        for row in rows:
            run = {key: row[key] for key in ("id", "title", "status", "error") if row.get(key)}
            run["artifacts"] = [
                {key: artifact[key] for key in ("name", "superseded_by", "adopted_read")
                 if key in artifact}
                for artifact in row.get("artifacts", [])
            ]
            items.append(run)
        retained = {"items": items}
    else:
        return None

    header = ("tool", "status", "result_ref", "input", "input_from_call", "input_overrides", "omitted_input_fields", "resource_versions_ref")
    return {
        **{key: receipt[key] for key in header if key in receipt},
        "data": retained,
        "reading": "Previously displayed discovery list in original order. Use evidence.result "
        "on result_ref plus #/data/items or #/data/items/N for exact details."
        + (" Search results are leads only." if name == "web.search" else ""),
    }


def retained_receipt(receipt, submitted=None):
    """Once seen, retain the decision-relevant parts of a saved operational reading."""
    navigation = retained_navigation(receipt)
    if navigation is not None:
        return navigation
    if receipt.get("status") != "ok" or not receipt.get("result_ref"):
        return None
    data = receipt.get("data") or {}
    value = data.get("value")
    name = receipt.get("tool")
    arguments = (
        submitted or receipt.get("input") or (receipt.get("evidence_scope") or {}).get("input", {})
    )
    original = receipt["result_ref"]

    if name == "evidence.result":
        # Only source code has this lifetime. A returned passage, scientific table
        # or stdout can be the actual basis for the next comparison or delivery.
        original = arguments.get("result_ref", "")
        if not original.endswith("#/data/value/code") or not isinstance(value, str):
            return None
        kept = {"original_script": original}
    elif not isinstance(value, dict):
        return None
    elif name == "research.history" and isinstance(value.get("items"), list):
        # User words, judgments and failures stay verbatim. Successful lifecycle
        # events can be located by their exact event range and evidence reference.
        events = value["items"]
        if not all(isinstance(e, dict) for e in events):
            return None
        successes = {
            e["event_id"]: e
            for e in events
            if e.get("kind") == "tool_completed"
            and e.get("status") == "ok"
            and not e.get("error")
            and e.get("event_id") is not None
        }
        if not successes:
            return None
        starts = {(e.get("original_call") or {}).get("event_id") for e in successes.values()}
        items = []
        for event in events:
            if event.get("kind") == "tool_started" and event.get("event_id") in starts:
                continue
            if event.get("event_id") in successes:
                event = {
                    k: event[k]
                    for k in ("kind", "event_id", "tool", "status", "result_ref")
                    if k in event
                }
            items.append(event)
        kept = {**value, "items": items}
    elif (
        name in {"code.read", "code.execute"}
        and value.get("status") == "succeeded"
        and value.get("id")
    ):
        kept = {
            k: v
            for k, v in value.items()
            if k
            in {
                "id",
                "title",
                "status",
                "analysis_id",
                "stdout",
                "stderr",
                "science_choices",
                "source_refs",
                "operation_basis",
                "submitted_fields_from_call",
            }
        }
        kept["artifacts"] = [
            {
                k: v
                for k, v in a.items()
                if k in {"name", "pairing_counts", "view_error", "superseded_by", "adopted_read"}
                and v is not None
            }
            for a in value.get("artifacts", [])
        ]
        if name == "code.execute" and kept.get("stdout") and kept["artifacts"]:
            # The first provider decision saw the complete console output. The
            # saved products are now addressable; a deliberate later read of
            # stdout remains primary evidence in its own right.
            kept.pop("stdout")
            kept["previous_stdout_ref"] = original + "#/data/value/stdout"
        if value.get("resolved_files"):
            kept["files"] = [
                {k: item[k] for k in ("name", "kind", "source_table", "assignment_read", "mount_again") if k in item}
                for item in value["resolved_files"]
            ]
    elif (
        name == "analysis.job"
        and value.get("status") == "ready"
        and not any(
            value.get(k) for k in ("error", "analysis_error", "overview_error", "public_issues")
        )
    ):
        kept = {
            k: v
            for k, v in value.items()
            if k
            not in {
                "input",
                "created_at",
                "updated_at",
                "research_id",
                "population_id",
                "matching_id",
                "catalog_context_id",
            }
        }
        # Preserve the actual frozen binding, identity and executable input reference.
    elif (
        name in {"workspace.plan.read", "workspace.plan.save"}
        and value.get("id")
        and "variables" in value
    ):
        kept = {k: v for k, v in value.items() if k != "read"}
    else:
        return None
    projected = {
        k: receipt[k]
        for k in (
            "tool",
            "status",
            "result_ref",
            "evidence_scope",
            "input",
            "input_from_call",
            "input_overrides",
            "omitted_input_fields",
        )
        if k in receipt
    }
    projected["data"] = {**data, "value": kept}
    if name in {"code.read", "code.execute"} and receipt.get("detail_reads"):
        projected["detail_refs"] = {
            k: read["arguments"]["result_ref"]
            for k, read in receipt["detail_reads"].items()
            if isinstance(read, dict) and "result_ref" in read.get("arguments", {})
        }
    projected["original_read"] = evidence_read(original)
    return (
        projected
        if len(json.dumps(projected, ensure_ascii=False))
        < len(json.dumps(receipt, ensure_ascii=False))
        else None
    )


# Paths whose immutable, displayed fields can be shared with a previously seen
# receipt of the same tool. Keep the original receipt's own identity and scope.
_SHARED_FIELDS = {
    "data.wide_schema": {
        ("data", "value", "value"): ("sources", "column_sources"),
        ("data", "value", "value", "measurement_readings"): None,
        ("data", "value", "value", "execution_input", "parameters"): None,
    },
    "workspace.plan.read": {
        ("data",): ("analysis", "method_readiness"),
        ("data", "value"): ("choice_reasons", "outputs"),
        ("data", "value", "definition"): ("y_codes", "intercept_prior", "parameters"),
    },
}
_SHARED_COLUMNS = {
    "columns": "name",
    "stored_columns": "name",
    "variables": "id",
}


def share_retained_fields(receipt, anchors):
    """Leave distinct values inline; reuse only literal fields in this segment."""
    tool = receipt.get("tool")
    if tool not in _SHARED_FIELDS or receipt.get("status") != "ok":
        return receipt
    reference = receipt.get("result_ref")
    if not reference:
        return receipt
    available = anchors.setdefault(tool, {})
    projected = dict(receipt)

    def copy_at(path):
        source = receipt
        for key in path:
            source = source.get(key)
            if not isinstance(source, dict):
                return None
        # Copy on each path so the saved observation and earlier packets are immutable.
        target = projected
        for key in path:
            target[key] = dict(target[key])
            target = target[key]
        return target

    def canonical(value):
        return json.dumps(value, sort_keys=True, ensure_ascii=False)

    additions = {}
    for path, fields in _SHARED_FIELDS[tool].items():
        group = copy_at(path)
        if group is None or "exact_fields_from" in group:
            continue
        reused = {}
        for field in fields if fields is not None else list(group):
            if field not in group:
                continue
            field_path = (*path, field)
            pointer = "/" + "/".join(part.replace("~", "~0").replace("/", "~1") for part in field_path)
            location = reference + "#" + pointer
            serialized = canonical(group[field])
            key = (field_path, serialized)
            prior = available.get(key)
            if prior and prior != location and len(serialized) > len(canonical(prior)) + 10:
                reused[field] = prior
                del group[field]
            else:
                additions[key] = location
        if reused:
            group["exact_fields_from"] = reused

    if tool == "data.wide_schema":
        group = copy_at(("data", "value", "value"))
        for field, identity in _SHARED_COLUMNS.items():
            rows = (group or {}).get(field)
            if not isinstance(rows, list) or not rows or not all(
                isinstance(row, dict) and isinstance(row.get(identity), str) for row in rows
            ):
                continue
            serialized = [canonical(row) for row in rows]
            path = ("data", "value", "value", field)
            previous = available.get(path)
            if previous is None:
                available[path] = (reference, serialized)
                continue
            prior, earlier = previous
            if prior == reference:
                continue
            shown, start = [], 0
            for first, second, count in SequenceMatcher(
                None, earlier, serialized, autojunk=False
            ).get_matching_blocks():
                shown.extend(rows[start:second])
                if count:
                    link = {
                        "exact_rows_from": prior + "#/data/value/value/" + field,
                        "offset": first,
                        "count": count,
                    }
                    shared = rows[second:second + count]
                    shown.extend([link] if len(canonical(link)) < len(canonical(shared)) else shared)
                start = second + count
            group[field] = shown

    available.update(additions)
    return projected
