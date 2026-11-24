"""Model input projections of current shared state and actual task inputs."""

from grammosaic.assistant.workflows.tool_feedback import compact


def research_content(research):
    """The shared object state available to the researcher, without browser layout."""
    result = {
        key: research.get(key)
        for key in (
            "id",
            "title",
            "question",
            "goal_origin",
            "notes",
            "bag",
            "materials",
            "measurement_readings",
            "literature",
            "files",
            "exclusions",
            "requirements",
            "delegations",
            "exploration",
            "analyses",
            "plans",
            "trial",
            "products",
            "reductions",
            "version",
            "updated_at",
        )
    }
    from grammosaic.research.reading import current_requirements

    result["requirements"] = current_requirements(research.get("requirements", []))
    result["files"] = research.get("files", [])
    return result


def backend_research(research):
    """Freeze research facts without inferring a write target from browsing."""
    from grammosaic.app.research.contracts.views import ViewState

    result = dict(research)
    result["view"] = ViewState(evidence=research.get("evidence")).model_dump(mode="json")
    return result


def model_research_state(service, owner, research_id, research):
    """Current object directory; detailed scientific records have explicit readers."""
    from grammosaic.research.reading import research_overview

    overview = {
        **research_overview(service, owner, research_id, research),
        "files": research.get("files", []),
        "updated_at": research.get("updated_at"),
    }
    for plan, saved_plan in zip(overview["plans"], research.get("plans", []), strict=True):
        materials = {item["id"]: item for item in saved_plan["variables"]}
        for variable in plan["variables"]:
            material = materials[variable["material_id"]]
            variable["adoption"] = material.get("adoption")
            variable["included_codes"] = material.get("included_codes")
            if variable["role"] == "y":
                variable["event_codes"] = saved_plan["definition"].get("y_codes", {})
    meanings = {}
    if research.get("products"):
        from grammosaic.research.reading import product_meanings

        meanings = product_meanings(
            service, research_id, [item["measurement"]["id"] for item in research["products"]]
        )
    return model_object_overview(overview, meanings)


def model_object_overview(overview, product_readings=None):
    """Project every object; share only exactly equal adopted meanings in this state.

    This is deliberately separate from the browser directory. References are JSON
    pointers within this research_state, never references to an earlier model turn.
    Saved product readings can be supplied from immutable storage for replay.
    """
    import json
    from copy import deepcopy

    result = deepcopy(overview)
    meanings = {}
    adoptions = {}
    models = {}
    model_fields = {}
    for index, plan in enumerate(result.get("plans", [])):
        for position, variable in enumerate(plan["variables"]):
            # Role belongs to this plan. Material, exact measurement, range and
            # actual adoption must all agree before sharing category meanings.
            identity = json.dumps(
                {
                    key: variable.get(key)
                    for key in (
                        "material_id",
                        "measurement",
                        "scope",
                        "adoption",
                        "included_codes",
                        "event_codes",
                        "categories",
                    )
                },
                sort_keys=True,
                ensure_ascii=False,
            )
            if variable.get("categories") and identity in meanings:
                variable.pop("categories")
                variable["categories_ref"] = meanings[identity]
            else:
                meanings[identity] = f"#/plans/{index}/variables/{position}/categories"
            if variable.get("adoption"):
                identity = json.dumps(variable["adoption"], sort_keys=True, ensure_ascii=False)
                if identity in adoptions:
                    variable.pop("adoption")
                    variable["adoption_ref"] = adoptions[identity]
                else:
                    adoptions[identity] = f"#/plans/{index}/variables/{position}/adoption"
        model = plan.get("model")
        if model is not None:
            identity = json.dumps(model, sort_keys=True, ensure_ascii=False)
            if identity in models:
                plan.pop("model")
                plan["model_ref"] = models[identity]
            else:
                models[identity] = f"#/plans/{index}/model"
                for field, value in list(model.items()):
                    if not isinstance(value, (dict, list)) or not value:
                        continue
                    content = (field, json.dumps(value, sort_keys=True, ensure_ascii=False))
                    if content in model_fields:
                        model.pop(field)
                        model[field + "_ref"] = model_fields[content]
                    else:
                        model_fields[content] = f"#/plans/{index}/model/{field}"
        # Reasons are author records, available on the saved plan, rather than
        # another scientific definition of its current adopted method.
        if plan.get("choice_reasons"):
            plan["choice_reasons_read"] = plan["read"]["definition"]
        plan.pop("choice_reasons", None)
    for product in result.get("products", []):
        method = product.get("method") or {}
        if method.get("kind") == "code":
            product["method"] = {key: method[key] for key in ("kind", "coverage") if key in method}
            if method.get("anchor"):
                product["method"]["anchor_variable_id"] = method["anchor"]["variable_id"]
            product["input_scopes"] = [
                {key: item[key] for key in ("variable_ids", "material_ids", "query") if key in item}
                for item in method.get("inputs", [])
            ]
        saved = (product_readings or {}).get(product["measurement"]["id"])
        if saved is None:
            # A saved opening directory may predate scientific meaning fields.
            # Do not infer meaning or missingness from a name or code manifest.
            continue
        definition = saved["definition"]
        derivation = definition.get("derivation") or {}
        parameters = derivation.get("parameters") or {}
        product["meaning"] = {
            **{
                key: definition.get(key)
                for key in ("object_kind", "observation_unit", "value_domain")
            },
            **(
                {"definition": definition.get("definition")} if method.get("kind") == "code" else {}
            ),
            "input_measurements": derivation.get("inputs", []),
            "input_interpretations": derivation.get("input_interpretations", {}),
            "interpretation": {
                key: value
                for key, value in (saved.get("interpretation") or {}).items()
                if key in {"statement", "known_information", "unresolved_information", "basis"}
                and value is not None
            },
            "fixed_parameters": saved.get("fixed_parameters"),
            "declaration_basis": {
                key: value
                for key, value in (parameters.get("science_facts") or {}).items()
                if key in {"basis", "membership_check"}
            },
            "estimation_scope": saved["command"].get("scope"),
            **{
                key: saved.get(key)
                for key in (
                    "estimation_status",
                    "estimation_object_count",
                    "application_object_count",
                    "counts",
                )
            },
            "membership_read": {
                "tool": "workspace.transform.read",
                "arguments": {"variable_id": product["measurement"]["id"], "reading": "product"},
            },
        }
        if method.get("kind") in {
            "binary",
            "category_merge",
            "category_order",
            "category_score",
            "affine",
            "numeric",
            "bin",
            "formula",
            "composite",
        }:
            product["meaning"]["missing_policy"] = (
                "Missing, unresolved and other unavailable source states remain unavailable; "
                "undefined arithmetic produces transform_undefined with a reason."
            )
            if method.get("kind") in {"formula", "composite"}:
                product["meaning"]["input_support"] = (
                    "Each object requires exactly one usable observation for every input."
                )
    shared = {}
    for index, product in enumerate(result.get("products", [])):
        for container, prefix, fields in (
            (product, f"#/products/{index}", ("input_scopes",)),
            (
                product.get("meaning", {}),
                f"#/products/{index}/meaning",
                (
                    "input_measurements",
                    "input_interpretations",
                    "estimation_scope",
                    "value_domain",
                    "fixed_parameters",
                    "declaration_basis",
                ),
            ),
        ):
            for field in fields:
                if not isinstance(container.get(field), (dict, list)) or not container[field]:
                    continue
                identity = (field, json.dumps(container[field], sort_keys=True, ensure_ascii=False))
                if identity in shared:
                    container.pop(field)
                    container[field + "_ref"] = shared[identity]
                else:
                    shared[identity] = prefix + "/" + field
    return result


def operation_context(state, task_id=None, job_reads=()):
    """Separate current operations from published suggestions and historical receipts."""
    state = state or {}
    preparations = {value["id"]: value for value in state.get("preparations", [])}
    current_jobs = {
        value["data"]["value"]["id"]: value["data"]["value"]
        for value in job_reads
        if value.get("tool") == "analysis.job" and value.get("status") == "ok"
    }

    def unfinished(value):
        return value is not None and (
            value.get("status") in {"queued", "running"}
            or (
                value.get("status") == "ready"
                and value.get("analysis_requested")
                and not value.get("analysis_stopped")
                and not value.get("analysis_input_job_id")
                and not value.get("analysis_error")
            )
        )

    def operation(value):
        if value is None:
            return None
        return {
            key: value.get(key)
            for key in (
                "id",
                "status",
                "phase",
                "generation",
                "analysis_requested",
                "analysis_stopped",
                "analysis_plan_id",
                "analysis_input_job_id",
                "analysis_error",
                "error",
            )
            if key in value
        }

    result = {
        "preparations": [
            operation(value) for value in state.get("preparations", []) if unfinished(value)
        ],
        "submitted_operations": [
            {
                "id": receipt["id"],
                "action": receipt["action"],
                "job": operation(
                    current_jobs.get((receipt.get("job") or {}).get("id")) or receipt.get("job")
                ),
                "preparation": operation(
                    preparations.get((receipt.get("preparation") or {}).get("id"))
                    or receipt.get("preparation")
                ),
                "started_from": {
                    "task_id": receipt.get("origin", {}).get("task_id"),
                    "generation": receipt.get("origin", {}).get("generation"),
                    "user_message_event_id": receipt["user_message_event_id"],
                }
                if receipt.get("action") == "start" and receipt.get("user_message_event_id")
                else None,
            }
            for receipt in state.get("receipts", [])
            if unfinished(current_jobs.get((receipt.get("job") or {}).get("id")))
            or unfinished(preparations.get((receipt.get("preparation") or {}).get("id")))
            or (
                task_id is not None
                and (
                    receipt.get("continuation_task_id") == task_id
                    or receipt.get("origin", {}).get("task_id") == task_id
                )
            )
        ],
        "receipt_note": "Receipt status is historical; analysis.job reads current status. "
        "Cite started_from.evidence_ref for the original start. Reply briefly about the "
        "requested operation; keep IDs, flags and unrelated history in structured citations. "
        "A saved draft already used to start does not need another adoption step.",
        "linked_user_choices": [
            {
                key: choice.get(key)
                for key in ("id", "question_id", "outcome", "selected", "continuation_task_id")
            }
            for choice in state.get("choices", [])
            if choice.get("continuation_task_id") == task_id
        ],
    }
    if not result["preparations"] and not result["submitted_operations"]:
        result.pop("receipt_note")
    return result


def reader_report(value):
    """The published document, without the author's separate working records."""
    return {
        key: value[key]
        for key in ("id", "research_id", "title", "created_at", "narrative", "html")
        if key in value
    }


def reference_directory(references, requested_reads):
    """Point duplicate attachments at the exact captured reading, never a live namesake."""
    directory = []
    for reference in references:
        captured = next(
            (
                read
                for read in requested_reads
                if read.get("tool") == "workspace.reference"
                and read.get("status") == "ok"
                and read.get("data", {}).get("value") == reference
            ),
            None,
        )
        directory.append(
            {
                "kind": reference["kind"],
                "request": reference["request"],
                "read": {
                    "tool": "evidence.result",
                    "arguments": {"result_ref": captured["result_ref"] + "#/data/value"},
                },
            }
            if captured is not None
            else reference
        )
    return directory


def bounded_worker_context(ctx, row, requested_reads=()):
    """Independent task inputs; no coordinator transcript or selected conclusion."""
    scope = row["worker"]
    if scope.get("purpose") == "readability":
        return {
            "current_request": {
                "text": "Read the supplied document and figures as a language typologist who has "
                "not participated in this research and has little statistical training.",
                "source": "independent_readability_task",
            },
            "reading_task": "Restate the question, measurement meaning, main finding, uncertainty "
            "and inference limits from the material alone. Identify precise passages or figures "
            "that prevent understanding. Report missing information rather than filling it "
            "from private research context. Read supporting detail only when the document "
            "points to it. Read report prose with workspace.report.read(body) and figures "
            "with reading=figures; these expose delivered captions, labels and numerical "
            "support without rendering markup. Raw HTML is for an actual markup inspection, "
            "not a requirement for understanding the figures. State what you actually "
            "inspected; text and numerical readings do not verify visual geometry. "
            "This assesses comprehension, not statistical validity.",
            "references": [ref["request"] for ref in row.get("references", [])],
            "requested_reads": [compact(value, candidate_read=True) for value in requested_reads],
        }
    if review := scope.get("review"):
        focus = (
            "Inspect the supplied document's bound scientific evidence. Establish the "
            "meaning and scope needed to assess its claims in the informed reading, "
            "without restarting the whole investigation. "
            if review.get("subject") == "report"
            else "Assess the coherence of the research as a whole from the supplied facts, "
            "key measurement definitions and results. Check details where a plausible alternative could change the conclusion. Stop when the consequential questions are resolved or their uncertainty is stated. "
        )
        return {
            "current_request": {"text": scope["question"], "source": "independent_review"},
            "review_stage": "independent",
            "scientific_facts": review["facts"],
            "expert_guidance": research_content(ctx.research)["requirements"],
            "instructions": focus
            + "The named evidence directory provides exact saved source reads. Read only those "
            "locations or receipts from your permitted readers; parent paths and unrelated "
            "research evidence are outside this review. "
            "If an unresolved detail could change the answer, tell the coordinator what to "
            "verify and why. Return concise concerns. The author's "
            "interpretation is provided only in the second reading. Empty concerns are valid.",
        }
    continuation = (row.get("session_context") or {}).get("continuation_from") or {}
    return {
        "current_request": {"text": scope["question"], "source": "bounded_worker_task"},
        **(
            {"background_completion": row["question"]}
            if continuation.get("reason") == "background_work"
            else {}
        ),
        "worker_task": {
            key: scope[key]
            for key in ("title", "question", "rationale", "expected_output", "allow_computation")
        },
        "expert_guidance": research_content(ctx.research)["requirements"],
        "references": [reference["request"] for reference in row.get("references", [])],
        "requested_reads": [compact(value, candidate_read=True) for value in requested_reads],
    }


def worker_context(ctx, row, request_text, user_request, state, requested_reads):
    if row.get("worker") is not None:
        return bounded_worker_context(ctx, row, requested_reads)
    operations = operation_context(state, ctx.task_id, ctx.results.values())
    for operation in operations["submitted_operations"]:
        started = operation["started_from"]
        if started is None:
            continue
        for ref, result in reversed(list(ctx.results.items())):
            if result.get("status") != "ok" or result.get("tool") != "research.actions":
                continue
            receipts = ((result.get("data") or {}).get("value") or {}).get("receipts", [])
            match = next(
                (i for i, receipt in enumerate(receipts) if receipt["id"] == operation["id"]), None
            )
            if match is not None:
                started["evidence_ref"] = ref + f"#/data/value/receipts/{match}"
                break
    original_message = user_request.model_dump(mode="json") if user_request else None
    if original_message:
        # The user's command nonce belongs to its receipt, never a new model action.
        original_message.pop("operation_id", None)
        request_text = original_message.pop("text")  # Saved real message is authoritative.
        original_message = {
            key: original_message[key]
            for key in ("event_id", "task_id", "generation", "trial_focus")
            if key in original_message
        }
    delegated_request = row.get("delegated_request")
    if delegated_request:
        delegated_request = {
            key: value for key, value in delegated_request.items() if key != "operation_id"
        }
        if "references" in delegated_request:
            delegated_request["references"] = reference_directory(
                delegated_request["references"], requested_reads
            )
    delegation = next(
        (
            item
            for item in ctx.research.get("delegations", [])
            if item["id"] == row.get("delegation_id")
        ),
        None,
    )
    # A selected chart already supplies the exact clicked contrast. Keep the full
    # reader in the journal for citations and expose its focused reading on demand.
    attached_results = {
        ref["request"]["result_handle"] for ref in ctx.references if ref["kind"] == "result"
    } if user_request and not any(ref["kind"] == "comparison" for ref in ctx.references) else set()
    opening_reads = [
        compact(read, candidate_read=True) for read in requested_reads
        if not (read["tool"] == "analysis.result" and
                (read.get("input") or {}).get("result_id") in attached_results)
    ]
    current_content = research_content(ctx.research)
    selected = (row.get("session_context") or {}).get("selected_recommendation")
    source = (row.get("session_context") or {}).get("source", "host_continuation")
    language_source = (
        "current_request"
        if user_request or source in {"user_request", "initial_question"}
        else "delegated_request"
        if delegated_request
        else "delegation.request"
        if delegation
        else "research_state.question"
    )
    return {
        "delivery_language_source": language_source,
        "current_request": {
            "text": request_text,
            "source": (
                "actual_user_message"
                if user_request is not None
                else "linked_user_choice"
                if operations["linked_user_choices"]
                else source
            ),
            "original_message": original_message,
            **({"screen_focus_at_send": row["screen_focus_at_send"]}
               if row.get("screen_focus_at_send") else {}),
        },
        **({"selected_recommendation": selected} if selected is not None else {}),
        "completion_scope": "Complete the actual current request at its entrusted scope. "
        "Finishing a report revision, reading check or other bounded delivery does not itself "
        "reassess whether the scientific investigation should stop. When substantive review "
        "treatment changes a report or judgment, save the treatment linked to the actual reports "
        "and concerns, without closure_review. If the reviewed report is unchanged and no "
        "concerns remain, deliver it directly; do not create a reason merely to record delivery. "
        "Do not correct an earlier scientific closure merely to record that this task is done. "
        "If the work changes scientific findings, uncertainty or the defensible stopping scope, "
        "correct the affected judgments and reassess scientific closure when warranted.",
        "activity_context_note": "research_activities is the current, partial organization of "
        "actual work, not a complete account or a plan prerequisite. Activities can span turns "
        "and background work. An inherited activity gives the starting point. Reuse it while the question holds; when evidence changes the question, scope or interpretation, organize the new stage and link the record explaining why. You organize their scientific meaning, hierarchy and supported "
        "relations; the renderer chooses coordinates and routes. Read workbench/history for "
        "substantial organization or retrospective work. Current effective judgments remain in "
        "research_memory; key_records point to originals. Explicit objects retain their exact "
        "meaning, browsing changes no inputs, and organization grants no new research authority.",
        "memory_refresh_note": "research_memory is refreshed from shared records before each call. "
        "Answer explanatory or unrelated questions in conversation. Write a research record or update an activity "
        "only for a change in this study’s evidence, interpretation, decision, uncertainty or direction; "
        "save the change and its basis, not the tutorial. "
        "Each directory entry has a reading_role: current is an active finding, pending "
        "requires review, history is superseded or retired, closure assesses stopping scope, "
        "and context supplies guidance, concerns or checks. An active hypothesis is not "
        "confirmed truth. A new closure does not replace an old finding: scientific "
        "corrections require explicit supersedes or retire. Read historical explanations "
        "and full closure answers through research.record.read as needed. "
        "Context updates replace changed fields and update memory entries "
        "by ID after tool feedback. A requirement's record_id points to its full wording "
        "in research_memory; "
        "read full records as needed. Old dialogue and tool observations retain their "
        "time and scope. Knowledge summaries retain evidence_refs to saved source readings; "
        "reuse an applicable qualified judgment, or read its exact evidence when the current "
        "question needs more detail or challenges it. Saving a source is not adopting a claim. "
        "Old observations do not override current guidance or corrections. "
        "Preserve the originating user as "
        "guidance author=user with source_message_event_id from the real originating user message "
        "in this research: current_request.original_message.event_id or an earlier message read "
        "from history. Never invent an event ID or reattribute historical user guidance to the "
        "assistant. Your own suggestions use author=assistant. Saving guidance "
        "does not implement it. On actual material, method or code changes, optionally attach "
        "operation_basis: a short reason, exact saved guidance_ids (requirement:<id>:<version>) "
        "and saved finding/reason record_ids. Explain what actually changed and what remains "
        "unresolved, rather than narrating this metadata.",
        "delegated_request": delegated_request,
        "delegation": delegation,
        "research_state": {
            key: current_content.get(key)
            for key in (
                "question",
                "goal_origin",
                "version",
                "updated_at",
                "requirements",
                "delegations",
                "analyses",
                *(
                    "bag",
                    "materials",
                    "literature",
                    "files",
                    "products",
                    "reductions",
                    "exclusions",
                    "exploration",
                    "plans",
                    "trial",
                ),
            )
        },
        "operations": operations,
        "requested_reads": opening_reads,
        "references": reference_directory(row.get("references", []), requested_reads),
        "history_reader": "research.history",
        "memory_reader": "research.memory",
        "unknown_operations": sorted(ctx.unknown_operations),
    }
