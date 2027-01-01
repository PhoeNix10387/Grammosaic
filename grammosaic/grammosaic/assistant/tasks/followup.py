"""Build an ordinary user turn around the message, its referent and the preceding exchange."""

import json


def ordinary_turn(frame):
    return (frame.get("current_request") or {}).get("source") == "actual_user_message" and not any(
        frame.get(key)
        for key in (
            "delegation",
            "delegated_request",
            "autoresearch",
            "background_delivery_scope",
            "saved_report_draft",
        )
    )


def _group_artifact_addresses(addresses):
    """Share the kind and ID of consecutive addresses for a single object."""
    from itertools import groupby

    def object_key(address):
        if set(address) <= {"kind", "id", "artifact_name"}:
            return address.get("kind"), address.get("id")
        return None

    grouped = []
    for key, items in groupby(addresses, key=object_key):
        items = list(items)
        if key is None or None in key or len(items) == 1:
            grouped.extend(items)
        else:
            kind, identity = key
            grouped.append({
                "kind": kind,
                "id": identity,
                "artifact_names": [item.get("artifact_name") for item in items],
            })
    return grouped


def continuation_memory_frame(frame):
    """Supply a standalone ordinary continuation with the latest scoped memory."""
    memory = frame.get("research_memory") or {}
    if not ordinary_turn(frame) or not memory.get("entries"):
        return frame
    entries = []
    grouped_addresses = False
    for entry in memory["entries"]:
        projected = dict(entry)
        for field in ("targets", "evidence_objects"):
            if entry.get(field):
                addresses = _group_artifact_addresses(entry[field])
                grouped_addresses |= addresses != entry[field]
                projected[field] = addresses
        entries.append(projected)
    if not grouped_addresses:
        return frame
    return {
        **frame,
        "research_memory": {
            **memory,
            "entries": entries,
            "continuation_reading": (
                "artifact_names lists separate addresses at the given kind and ID; "
                "null denotes the whole object."
            ),
        },
    }


def _turn_samples(turn):
    return [
        *turn.get("question", {}).get("common_samples", []),
        *turn.get("index", {}).get("common_samples", []),
    ]


def _last_event(turn):
    return max(
        (entry.get("last_event", entry["event_id"]) for role, entry in turn.items()
         if role in {"question", "answer", "index"}),
        default=0,
    )


def _sample_key(sample):
    """A membership may be read in several directions within a single exchange."""
    focus = sample.get("sample_reading") or {}
    source = sample.get("source_record") or {}
    return (
        sample["sample_ref"],
        # Whole tables are views collected under "tables". Only a cell needs
        # its axes to disambiguate the same codes in a different direction.
        tuple(focus.get("axes") or ()) if focus.get("cell") else (),
        tuple(focus.get("cell") or ()),
        focus.get("metric"),
        focus.get("member_index"),
        tuple(source.get(k) for k in ("column_id", "object_key", "observation_id", "ordinal")),
        focus.get("weighting", "members"),
        json.dumps(focus.get("audit"), sort_keys=True),
        json.dumps(focus.get("estimate"), sort_keys=True),
        json.dumps(focus.get("design"), sort_keys=True),
    )


def _focused_samples(by_turn, latest, adjacent, parent_id, references):
    # Only identical frozen memberships can share readings. For a branch, use
    # knowledge available by the end of its parent exchange.
    branch_end = _last_event(by_turn[latest]) if latest and latest[0] == parent_id else None
    observed = {
        key: readings for key, turn in by_turn.items()
        if (readings := _turn_samples(turn)) and (branch_end is None or _last_event(turn) <= branch_end)
    }
    if references:
        selected = {r["sample_ref"] for r in references if r.get("kind") == "common_sample"}
    else:
        selected = {s["sample_ref"] for key in adjacent for s in observed.get(key, [])}
        if not selected and latest:
            # A turn spent reading a paper may have no sample of its own.
            before = _last_event(by_turn[latest])
            prior = [
                key for key in observed if key not in adjacent and _last_event(by_turn[key]) < before
                and (not parent_id or by_turn[key].get("index", {}).get("task_context", {}).get("explicit_predecessor"))
            ]
            if prior:
                last = max(prior, key=lambda key: _last_event(by_turn[key]))
                selected = {s["sample_ref"] for s in observed[last]}

    focused = {
        _sample_key(r)
        for r in references
        if r.get("kind") == "common_sample" and (r.get("sample_reading") or r.get("source_record"))
    }
    samples = {}
    last_seen = {}
    for key, readings in observed.items():
        for sample in readings:
            if sample["sample_ref"] not in selected:
                continue
            ref = _sample_key(sample)
            if focused and ref not in focused and (
                sample.get("sample_reading") or sample.get("source_record")
            ):
                continue
            current = samples.setdefault(ref, {})
            current.update({k: v for k, v in sample.items() if k != "tables"})
            for table in sample.get("tables", []):
                tables = current.setdefault("tables", [])
                if table not in tables:
                    tables.append(table)
            if key in adjacent or last_seen.get(ref) not in adjacent:
                last_seen[ref] = key
    by_origin = {}
    for ref, sample in samples.items():
        by_origin.setdefault(last_seen[ref], []).append(sample)
    return by_origin


def conversation_index(history, parent_id=None, references=()):
    """Keep adjacent wording; index earlier exchanges by original event, including branches."""
    by_turn = {}
    extra = []
    for entry in history:
        task = entry.get("task_id")
        if not task or "native_web_output" in entry or entry.get("text_from"):
            extra.append(entry)
            continue
        turn = by_turn.setdefault((task, entry.get("generation")), {})
        if entry.get("kind") == "message" and entry.get("source") in {
            "initial_question",
            "user_request",
        }:
            turn.setdefault("user_events", []).append(entry["event_id"])
            turn["question"] = entry
        elif entry.get("source") == "assistant" and entry.get("kind") in {
            "result",
            "model_completed",
        }:
            turn["answer"] = entry
        elif entry.get("kind") == "task_history_index":
            turn["index"] = entry
        elif entry.get("status") == "error" or entry.get("kind") == "error":
            turn["error"] = entry
    dialogue = [
        (key, turn) for key, turn in by_turn.items() if "question" in turn or "answer" in turn
    ]
    adjacent = [item for item in dialogue if item[0][0] == parent_id] or dialogue
    latest = (
        max(
            adjacent,
            key=lambda item: max(
                item[1].get(role, {}).get("event_id", 0) for role in ("question", "answer")
            ),
        )[0]
        if adjacent
        else None
    )
    adjacent_keys = {latest}
    if latest and not parent_id and "question" not in by_turn[latest]:
        earlier = [
            (turn["question"]["event_id"], key)
            for key, turn in dialogue
            if "question" in turn
            and turn["question"]["event_id"] < by_turn[latest]["answer"]["event_id"]
        ]
        if earlier:
            adjacent_keys.add(max(earlier)[1])
    sample_readings = _focused_samples(by_turn, latest, adjacent_keys, parent_id, references)
    directory = []
    for key, turn in by_turn.items():
        fields = {
            role: turn[role]["event_id"] for role in ("question", "answer", "error") if role in turn
        }
        index = turn.get("index", {})
        if fields or index:
            passages = turn.get("question", {}).get("selected_passages", [])
            directory.append(
                {
                    "task_id": key[0],
                    "generation": key[1],
                    **fields,
                    **({"selected_passages": passages} if passages and key in adjacent_keys and not references else {}),
                    **({"common_samples": sample_readings[key]} if key in sample_readings else {}),
                    **({"pairing_scenarios": list(index["pairing_scenarios"].values())}
                       if index.get("pairing_scenarios") and key in adjacent_keys and not references else {}),
                    **(
                        {"other_user_events": turn["user_events"][:-1]}
                        if len(turn.get("user_events", [])) > 1
                        else {}
                    ),
                    **(
                        {"delivery": index["latest_delivery"]["event_id"]}
                        if "latest_delivery" in index and "answer" not in fields
                        else {}
                    ),
                    **({"first_indexed_event": index["event_id"]} if index else {}),
                }
            )
        if key in adjacent_keys:
            for role in ("question", "answer"):
                if role in turn:
                    entry = turn[role]
                    extra.append(
                        {
                            k: entry[k]
                            for k in (
                                "task_id",
                                "event_id",
                                "generation",
                                "kind",
                                "source",
                                "text",
                                "candidates",
                                "next_steps",
                                "question",
                                "status",
                                "historical_context_only",
                                "wording_source",
                                "research_record_links",
                                "record_relation",
                                "gaps",
                            )
                            if k in entry
                        }
                    )
            failure = turn.get("error")
            if failure and failure["event_id"] > turn.get("answer", {}).get("event_id", 0):
                original = failure.get("error") or failure.get("data") or {}
                if isinstance(original, str):
                    original = {"message": original}
                extra.append(
                    {
                        **{
                            k: failure[k]
                            for k in (
                                "event_id",
                                "task_id",
                                "generation",
                                "kind",
                                "tool",
                                "result_ref",
                            )
                            if k in failure
                        },
                        "historical_context_only": True,
                        "error": {
                            k: original[k]
                            for k in ("code", "message", "user_message")
                            if k in original
                        },
                    }
                )
    return extra, directory, latest


def focus_ids(refs):
    identities = set()
    for ref in refs:
        for k in (
            "sample_ref",
            "file_id",
            "project_id",
            "source_ref",
            "material_id",
            "analysis_id",
            "variable_id",
            "run_id",
            "visualization_id",
            "report_id",
            "activity_id",
            "calculation_id",
            "work_id",
            "measurement_id",
        ):
            if isinstance(ref.get(k), str):
                identities.add(ref[k])
        for side in ("left", "right", "source"):
            obj = ref.get(side) or {}
            if isinstance(obj, dict):
                identities.update(obj[k] for k in ("id", "run_id") if isinstance(obj.get(k), str))
        if isinstance(ref.get("measurement"), dict) and ref["measurement"].get("id"):
            identities.add(ref["measurement"]["id"])
        identities.update(m for m in (ref.get("measurement_ids") or []) if isinstance(m, str))
        query = ref.get("query") or {}
        if not isinstance(query, dict):
            continue
        identities.update(
            v
            for v in [*(query.get("variables") or []), *(query.get("sample_variables") or [])]
            if isinstance(v, str)
        )
    return identities


def _matches_focus(target, identities, requested, *, evidence=False):
    """Use the full address when the send-time reference identifies a particular object."""
    from grammosaic.research.objects import RecordTarget

    candidates = [ref for ref in requested if ref.id == target.get("id")]
    if candidates and target.get("kind"):
        actual = RecordTarget.model_validate(target)
        matches = actual.evidence_for if evidence else actual.overlaps
        return any(matches(ref) for ref in candidates)
    return target.get("id") in identities


def _target_relation(targets, identities, requested):
    if any(_matches_focus(target, identities, requested) for target in targets):
        return "matches"
    # The same parent run contains different saved files, and the same chart
    # may have reasoning attached to disjoint marks.
    if any(
        target.get("kind") == ref.kind and target.get("id") == ref.id
        and (ref.artifact_name or ref.kind == "upload")
        for target in targets for ref in requested
    ):
        return "different_part"
    return None


def relevant_memory(entries, identities, record_ids, task_ids, scoped_requirements, requested):
    """Follow actual correction and dependency edges in both directions as appropriate."""
    from grammosaic.research.memory_contracts import routine_operation, study_wide_guidance

    anchors = set(record_ids) | set(identities)
    by_id = {row["id"]: row for row in entries}
    adjacent = {}
    for row in entries:
        rid = row["id"]
        targets = row.get("targets", [])
        adoptions = set(
            dep["adoption"]["id"]
            for dep in row.get("material_dependencies", [])
            if dep.get("adoption", {}).get("id")
        )
        global_guidance = rid not in scoped_requirements and study_wide_guidance(row)
        relation = _target_relation(targets, identities, requested)
        # A selected object supplies its own plots and backing records. A sibling
        # execution in the same conversation carries no additional scientific scope.
        separate_operation = requested and targets and routine_operation(row) and relation != "matches"
        nearby = row.get("source_task") in task_ids and relation != "different_part" and not separate_operation
        cites_focus = any(_matches_focus(obj, identities, requested, evidence=True)
                         for obj in row.get("evidence_objects", []))
        if (
            global_guidance
            or relation == "matches"
            or cites_focus
            or adoptions & identities
            or (nearby and rid not in scoped_requirements)
        ):
            anchors.add(rid)
        # Replacement versions belong to the same judgment. Review triggers may
        # be shared by several unrelated judgments and must not join their branches.
        review = row.get("judgment_review") or {}
        for other in (
            row.get("supersedes"),
            row.get("superseded_by"),
            review.get("reviewed_record_id"),
            review.get("resulting_record_id"),
            *row.get("challenges_record_ids", []),
        ):
            if other in by_id:
                adjacent.setdefault(other, set()).add(rid)
                adjacent.setdefault(rid, set()).add(other)
        if (row.get("concern") or {}).get("status") == "open":
            for other in row.get("related_record_ids", []):
                adjacent.setdefault(other, set()).add(rid)
        if (
            row.get("record_type") == "expert_guidance"
            or (row.get("origin") or {}).get("actor") == "user"
        ):
            for other in row.get("related_record_ids", []):
                adjacent.setdefault(other, set()).add(rid)
    selected = anchors.intersection(by_id)
    pending = list(selected)
    while pending:
        rid = pending.pop()
        row = by_id[rid]
        triggers = {i.get("trigger_record_id") for i in row.get("pending_impacts", [])}
        triggers.update((row.get("judgment_review") or {}).get("trigger_record_ids", []))
        added = (adjacent.get(rid, set()) | triggers).intersection(by_id) - selected
        selected.update(added)
        pending.extend(added)
    return [row for row in entries if row["id"] in selected]


def _current_sample_readings(frame):
    for receipt in frame.get("requested_reads", []):
        data = receipt.get("data") or {}
        value = data.get("value") or {}
        if data.get("kind") == "common_sample" and value.get("sample_ref"):
            yield value
    for reading in frame.get("object_readings", []):
        if reading.get("kind") == "common_sample" and reading.get("sample_ref"):
            yield reading


def object_ids(frame):
    references = [item.get("request", item) for item in frame.get("references", [])]
    request = frame.get("current_request") or {}
    screen = request.get("screen_focus_at_send")
    if not references and screen:
        references = [screen]
    identities = focus_ids(references)
    samples = [s for turn in frame.get("previous_turns", []) for s in turn.get("common_samples", [])]
    for sample in [*samples, *_current_sample_readings(frame)]:
        identities.add(sample["sample_ref"])
        identities.update(sample.get("column_ids", []))
    identities.update(frame.get("current_measurements", []))
    # A chart can be built from a table on another run. Keep that source in scope.
    for reading in frame.get("object_readings", []):
        if reading.get("kind") != "code":
            continue
        source = (reading.get("encoding") or {}).get("source") or {}
        identities.update(focus_ids([reading, source]))
    for receipt in frame.get("requested_reads", []):
        value = (receipt.get("data") or {}).get("value")
        if isinstance(value, dict) and value.get("kind") == "code":
            for item in (value.get("visual_selection") or {}).get("items", []):
                identities.update(
                    focus_ids([s.get("reference", s) for s in item.get("sources", [])])
                )
    return identities


def study_counts(state):
    if "study_counts" in state:
        return state["study_counts"]
    counts = {
        key: len(state[key]) for key in ("materials", "bag")
        if isinstance(state.get(key), list)
    }
    if isinstance(files := state.get("files"), list):
        # The opening directory groups archive members. Follow-ups see individual files.
        counts["files"] = sum(
            item["count"] if item.get("kind") == "zip_import" else 1 for item in files
        )
    if projects := state.get("projects"):
        counts["projects"] = len(projects)
    return counts


def applicable_requirements(requirements, identities, requested):
    """An attached example is a source. Only declared targets limit applicability."""
    return [
        req for req in requirements
        if not req.get("targets") or any(
            _matches_focus(target, identities, requested) for target in req["targets"]
        )
    ]


def scoped_state(state, identities, requested=(), *, previous_subject=None):
    scoped = {
        k: state[k] for k in ("question", "requirements", "goal_origin", "version") if k in state
    }
    if counts := study_counts(state):
        scoped["study_counts"] = counts
    if "requirements" in scoped:
        scoped["requirements"] = applicable_requirements(
            state["requirements"], identities, requested
        )
    materials = [
        m
        for m in (state.get("materials") or [])
        if m["id"] in identities or (m.get("measurement") or {}).get("id") in identities
    ]
    # A material can be edited between messages without changing its ID.
    # Keep the earlier edition's reader and make the working copy a separate choice.
    pinned = {
        args["material_id"]: args["adoption_digest"]
        for reader in (previous_subject or {}).get("readers", [])
        if reader["tool"] == "measurement.read"
        and (args := reader["arguments"]).get("adoption_digest")
    }
    for reader in (previous_subject or {}).get("readers", []):
        if reader["tool"] == "exploration.read":
            for item in reader["arguments"]["query"].get("input_materials") or ():
                if adoption := item.get("adoption"):
                    pinned[item["id"]] = adoption["digest"]
    if pinned:
        changed = {
            m["id"]: m for m in materials if m["id"] in pinned and m.get("adoption")
            and m["adoption"]["digest"] != pinned[m["id"]]
        }
        if changed:
            from .discussion_scope import working_material

            scoped["revised_since_reference"] = [working_material(m) for m in changed.values()]
            materials = [m for m in materials if m["id"] not in changed]
    if materials:
        scoped["materials"] = materials
        scoped["measurement_readings"] = {
            m["id"]: state["measurement_readings"][m["id"]]
            for m in materials
            if m["id"] in (state.get("measurement_readings") or {})
        }
    exclusions = [
        choice for choice in state.get("exclusions") or [] if choice.get("id") in identities
    ]
    if exclusions:
        scoped["exclusions"] = exclusions
    for key in ("files", "products", "reductions", "literature", "analyses"):
        selected = [
            x
            for x in (state.get(key) or [])
            if x.get("id") in identities
            or x.get("work_id") in identities
            or (x.get("measurement") or {}).get("id") in identities
        ]
        if selected:
            scoped[key] = selected
    return scoped


def followup_frame(frame, history, parent_id=None, *, scope=None):
    """Only the model-facing view changes. All readers retain their normal owned scope."""
    frame = dict(frame)
    references = frame.get("references") or []
    if not references and frame["current_request"].get("screen_focus_at_send"):
        references = [frame["current_request"]["screen_focus_at_send"]]
    from grammosaic.assistant.tasks.discussion_scope import DiscussionScope

    if scope is None:
        scope = DiscussionScope.resolve(frame, frame.get("research_state") or {})
        scope.include_question(frame.get("inquiry") or {})
        frame["research_state"] = scoped_state(
            frame.get("research_state") or {}, scope.identities, scope.targets,
            previous_subject=frame.get("previous_subject"),
        )
    dialogue, turns, latest = (
        conversation_index(history, parent_id, [r.get("request", r) for r in references])
        if history else ([], [], None)
    )
    # Keep the attachment as the observation actually sent. Put only additional
    # historical facts (e.g. per-source coverage) alongside their original turn.
    current_by_ref = {_sample_key(s): s for s in _current_sample_readings(frame)}
    if current_by_ref:
        for turn in turns:
            readings = []
            for sample in turn.pop("common_samples", []):
                known = current_by_ref.get(_sample_key(sample), {})
                extra = {k: v for k, v in sample.items() if k != "sample_ref" and known.get(k) != v}
                if extra:
                    readings.append({"sample_ref": sample["sample_ref"], **extra})
            if readings:
                turn["common_samples"] = readings
    frame["recent_conversation"] = dialogue
    frame["previous_turns"] = turns
    frame["on_demand"] = (
        "The send-time page locates the discussion. The attached reading is an observation; "
        "linked readers give additional detail if needed. Study counts cover the whole research. "
        "Objects from previous turns describe the saved scope at the time. Reuse a matching "
        "object for a follow-up; distinguish alternative populations by columns, conditions "
        "and counting unit. Use its own reader for more detail. Earlier wording: research.history. "
        "Other study objects: workspace.read. Each saved_evidence result_ref reopens its "
        "original observation with evidence.result; append #/input for its full arguments."
    )
    targets = scope.targets
    identities = scope.identities
    scoped_requirements = {
        item["id"]: {"targets": item["targets"]}
        for item in (frame.get("research_memory") or {}).get("entries", [])
        if item.get("record_type") == "expert_guidance" and item.get("targets")
    }
    activities = frame.get("research_activities") or {}
    current = set(activities.get("current_activity_ids", []))
    current.add(activities.get("primary_activity_id"))
    records = {
        r["record_id"]
        for r in frame["research_state"].get("requirements", [])
        if r.get("record_id")
    }
    if activities:
        relevant = [x for x in activities.get("activities", []) if x["id"] in current | identities]
        for activity in relevant:
            if activity["id"] in identities:
                records.update(r["id"] for r in activity.get("key_records", []))
        frame["research_activities"] = {
            k: activities[k]
            for k in ("current_activity_ids", "primary_activity_id")
            if k in activities
        }
        frame["research_activities"]["activities"] = [
            {k: a[k] for k in ("id", "parent_id", "title", "question", "read") if k in a}
            for a in relevant
        ]
    from grammosaic.research.memory_contracts import routine_operation

    memory = frame.get("research_memory") or {}
    action_ids = {r["id"] for r in memory.get("entries", []) if routine_operation(r)} if targets else set()
    records.update(scope.record_ids)
    records.update(
        link["id"]
        for item in dialogue
        for link in item.get("research_record_links", [])
        if link.get("id") and item.get("source") == "assistant"
        and not (item.get("record_relation") == "same_task_authoring" and link["id"] in action_ids)
    )
    cited_refs = set()
    if "entries" in memory:
        tasks = {(frame["current_request"].get("original_message") or {}).get("task_id")} - {None}
        if latest:
            tasks.add(latest[0])
        elif parent_id and not frame.get("inquiry", {}).get("focus"):
            # On a continuous thread there is no transcript to scan for the
            # last task. Its actual author link can still lead to a correction.
            tasks.add(parent_id)
        selected = relevant_memory(
            memory["entries"],
            identities,
            records,
            tasks,
            scoped_requirements,
            targets,
        )
        previous_ids = {r for entry in selected for r in entry.get("related_record_ids", [])}
        previous_ids.difference_update(entry["id"] for entry in selected)
        # Keep what was concluded, its limits, authorship and review status up front.
        # The record reader serves the complete provenance behind that conclusion.
        projected = []
        for record in selected:
            cited_refs.update(
                ref for ref in record.get("evidence_refs", []) if isinstance(ref, str)
            )
            item = dict(record)
            relation = _target_relation(record.get("targets", []), identities, targets)
            if relation != "matches" and any(
                _matches_focus(obj, identities, targets, evidence=True)
                for obj in record.get("evidence_objects", [])
            ):
                item["focus_relation"] = (
                    "cites this object as evidence; the claim retains its own scope"
                )
            elif relation == "different_part":
                item["focus_relation"] = "linked record addressing a different file or selection"
            if record["id"] in scoped_requirements and not any(
                req.get("record_id") == record["id"]
                for req in frame["research_state"].get("requirements", [])
            ):
                item["requirement_scope"] = scoped_requirements[record["id"]]
            if item.get("read_by_id") or item.get("read"):
                for key in ("evidence_refs", "material_dependencies", "judgment_checks"):
                    if key == "evidence_refs" and item.get("basis") == "source":
                        continue  # Source-based claims retain their exact citations.
                    if item.get(key):
                        item[key + "_count"] = len(item.pop(key))
            projected.append(item)
        frame["research_memory"] = {**memory, "entries": projected}
        if targets:
            kept = {row["id"] for row in selected}
            dialogue = [dict(entry) for entry in dialogue]
            for entry in dialogue:
                if entry.get("record_relation") == "same_task_authoring":
                    entry["research_record_links"] = [
                        link for link in entry.get("research_record_links", []) if link.get("id") in kept
                    ]
            frame["recent_conversation"] = dialogue
        if previous_ids:
            frame["research_memory"]["supporting_records"] = [
                {k: record[k] for k in ("id", "title", "reading_role", "status") if k in record}
                for record in memory["entries"]
                if record["id"] in previous_ids
            ]
    # A receipt can always be reopened by its original handle. In the directory
    # keep identities, scientific reading scope, and exact citation locations.
    if "saved_evidence" in frame:
        from collections import Counter

        entries = []
        scopes = Counter((i.get("reading_kind"), i.get("answers")) for i in frame["saved_evidence"])
        shared = {
            scope: "S" + str(n)
            for n, (scope, count) in enumerate(scopes.items(), 1)
            if count > 1 and scope[0] and scope[1]
        }
        if shared:
            frame["evidence_scopes"] = {
                key: {"kind": kind, "answers": answers} for (kind, answers), key in shared.items()
            }
        cited_roots = {ref.partition("#")[0] for ref in cited_refs}
        directory = frame["saved_evidence"]
        for item in directory:
            entry = dict(item)
            if scope_key := shared.get((entry.get("reading_kind"), entry.get("answers"))):
                entry["scope_key"] = scope_key
                del entry["answers"]
            args = entry.get("input")
            if entry.get("status") == "error" and isinstance(args, dict):
                # A failed write may contain the entire program, file bindings or report.
                # Reopen its exact arguments for a retry; scope and status stay in the index.
                entry.pop("input")
                entry["failed_input_read"] = entry["result_ref"] + "#/input"
            elif isinstance(args, dict):
                entry["input"] = {k: v for k, v in args.items() if v is not None}
                if not entry["input"] or entry["input"] == {
                    "result_ref": entry.get("original_ref")
                }:
                    del entry["input"]
            pointer = entry["result_ref"] + "#/input"
            if entry.get("input_read") == pointer:
                entry.pop("input_read")
            if entry.get("read") == {
                "tool": "evidence.result",
                "arguments": {"result_ref": entry.get("original_ref", entry["result_ref"])},
            }:
                del entry["read"]
            args = entry.get("input") or {}
            source = entry.get("source") or {}
            # Artifact and study IDs are stable. Compare literal identities, never
            # infer that two results belong together from a shared label.
            owners = focus_ids([args, entry.get("artifact") or {}, source, entry.get("common_sample") or {}])
            root = entry["result_ref"].partition("#")[0]
            directly_cited = root in cited_roots
            if not (owners & identities or directly_cited or entry.get("status") == "error"):
                entry = {
                    k: entry[k]
                    for k in (
                        "result_ref",
                        "original_ref",
                        "tool",
                        "status",
                        "scope_key",
                        "reading_kind",
                        "answers",
                        "available_for_writing",
                        "citation",
                        "artifact",
                        "supplied_in_call",
                    )
                    if k in entry
                }
                locator = {
                    k: args[k]
                    for k in (
                        "run_id",
                        "variable_id",
                        "work_id",
                        "document_id",
                        "matching_file",
                        "society_object_id",
                        "file_id",
                        "reading",
                        "name",
                        "url",
                    )
                    if isinstance(args.get(k), str)
                }
                query = args.get("query")
                if isinstance(query, str):
                    locator["query"] = query
                elif isinstance(query, dict):
                    locator.update(
                        {k: query[k] for k in ("variables", "sample_variables") if query.get(k)}
                    )
                # These are frozen inputs, not output artifacts. Keep the exact
                # read addresses already issued by the evidence directory.
                frozen = [
                    row["example_read"]["arguments"]
                    for group in item.get("bound_matching_rules", {}).values()
                    for row in group["inputs"]
                ]
                if frozen:
                    entry["frozen_assignment_reads"] = {"tool": "code.read", "inputs": frozen}
                if locator and not entry.get("artifact"):
                    entry["locator"] = locator
                if reading := item.get("reading"):
                    entry["reading"] = {k: v for k, v in reading.items() if k != "location"}
                if source:
                    entry["source"] = {
                        k: source[k]
                        for k in ("title", "work_id", "document_id", "doi", "url")
                        if source.get(k)
                    }
            entries.append(entry)
        frame["saved_evidence"] = entries
    frame.pop("current_measurements", None)
    return frame
