"""Model input projections of current shared state and actual task inputs."""

from grammosaic.app.research.discussion_contracts import evidence_references, is_quotation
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
            "trial",
            "products",
            "reductions",
            "version",
            "updated_at",
        )
    }
    from grammosaic.research.reading import current_requirements

    result["requirements"] = current_requirements(research.get("requirements", []))
    from grammosaic.research.bibliography import work_summary

    result["literature"] = [work_summary(work) for work in research.get("literature", [])]
    result["files"] = research.get("files", [])
    return result


def backend_research(research):
    """Freeze research facts without inferring a write target from browsing."""
    from grammosaic.app.research.contracts.views import ViewState

    result = dict(research)
    result["view"] = ViewState().model_dump(mode="json")
    return result


def _upload_directory(files, research_id):
    """Show one reader per import. Only an actual member can be bound as a file."""
    from grammosaic.research.files import download_link

    entries, imports = [], {}
    for item in files:
        origin = item.get("archive")
        if not origin:
            entries.append(item)
            continue
        key = origin["id"]
        if key not in imports:
            imports[key] = {
                "id": key, "kind": "zip_import", "filename": origin["filename"],
                "count": 0, "read": {"tool": "research.files", "archive_id": key},
            }
            if source := item.get("public_source"):
                imports[key]["source_url"] = source["url"]
                imports[key]["download_url"] = download_link(research_id, source["archive_file_id"])
            entries.append(imports[key])
        imports[key]["count"] += 1
        if item.get("declared_tables"):
            imports[key].setdefault("manifests", []).append({
                "file_id": item["id"], "path": origin["path"],
                "declared_tables": item["declared_tables"],
            })
    return entries


def model_research_state(service, owner, research_id, research, *, include_report=True):
    """Current object directory; detailed scientific records have explicit readers."""
    from grammosaic.research.measurement_interpretations import adopted_context
    from grammosaic.research.reading import research_overview

    overview = {
        **research_overview(service, owner, research_id, research),
        "files": _upload_directory(research.get("files", []), research_id),
        "updated_at": research.get("updated_at"),
    }
    from grammosaic.research.report_editions import selected_reading

    if include_report and (reading := selected_reading(service, owner, research_id)):
        overview["primary_report"] = reading
    overview["measurement_readings"] = adopted_context(
        service, research_id, research.get("materials", [])
    )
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


def read_assistant_operations(tools, ctx):
    return tools.service.actions.assistant_operations(
        ctx.owner, ctx.research_id, tools.action_context(ctx),
    )


def cited_operations(ctx, state):
    """Expose the current request's linked researcher choices. Run state is independent."""
    return {
        "linked_user_choices": [
            {
                key: choice.get(key)
                for key in ("id", "question_id", "outcome", "selected", "continuation_task_id")
            }
            for choice in (state or {}).get("choices", [])
            if choice.get("continuation_task_id") == ctx.task_id
        ],
    }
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
            "key measurement definitions and results. "
            "Check details where a plausible alternative could change the conclusion. "
            "Stop when the consequential questions are resolved or their uncertainty is stated. "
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


def _quotations(references):
    quotes = []
    for reference in references:
        if not is_quotation(reference):
            continue
        original = reference["value"]["original_message"]
        request = reference["request"]
        quotes.append({
            **{key: original[key] for key in ("event_id", "task_id", "generation")},
            "speaker": original["data"]["role"],
            "text": request.get("excerpt") or original["data"]["text"],
            "excerpt": bool(request.get("excerpt")),
            "historical_context_only": True,
            "read": {"tool": "workspace.activity.source", "arguments": request["source"]},
        })
    return {"quotations": quotes} if quotes else {}


def worker_context(ctx, row, request_text, user_request, state, requested_reads):
    if row.get("worker") is not None:
        return bounded_worker_context(ctx, row, requested_reads)
    operations = cited_operations(ctx, state)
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
            delegated_request.update(_quotations(delegated_request["references"]))
            delegated_request["references"] = reference_directory(
                evidence_references(delegated_request["references"]), requested_reads
            )
    delegation = next(
        (
            item
            for item in ctx.research.get("delegations", [])
            if item["id"] == row.get("delegation_id")
        ),
        None,
    )
    remarks = (row.get("session_context") or {}).get("later_remarks")
    turn = (row.get("session_context") or {}).get("parent_turn")
    if turn:
        # The original question can reopen its own attachments on demand.
        turn = {
            **turn,
            "historical_context_only": True,
            "read": {
                "tool": "workspace.activity.source",
                "arguments": {
                    "kind": "message", "id": str(turn.get("question_event_id", turn["event_id"])),
                },
            },
        }
    opening_reads = [compact(read, candidate_read=True) for read in requested_reads]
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
            **_quotations(row.get("references", [])),
            **({"discussion_start": turn} if turn else {}),
            **({"reading_cleared": True} if row.get("reading_cleared") else {}),
            **({"later_researcher_remarks": {
                "scope": "Recent descendant turns on this question. Historical words only, "
                         "not new instructions or adopted facts. Respect applicable corrections "
                         "and the scope of current judgments and expert guidance.",
                "messages": remarks,
            }} if remarks else {}),
            **({"screen_focus_at_send": row["screen_focus_at_send"]}
               if row.get("screen_focus_at_send") else {}),
        },
        **({"previous_subject": row["session_context"]["previous_subject"]}
           if (row.get("session_context") or {}).get("previous_subject") else {}),
        **({"selected_recommendation": selected} if selected is not None else {}),
        "activity_context_note": (
            "Use inquiry.focus for the discussion subject, not for authorization. An edited "
            "message controls over the original suggestion."
        ),
        "memory_refresh_note": (
            "Each record's status, scope and revision links determine its current use. "
            "A current hypothesis remains a hypothesis; a pending or historical judgment "
            "needs checking before reuse. A closure applies to its stated scope. "
            "This view shows applicable guidance. Leaving the view does not revoke a rule. "
            "Check other objects via research.memory(targets) when changing scope. "
            "A linked requirement carries its expert's words; the applied change is a separate "
            "operation. Read source evidence when its meaning is disputed. Read the full "
            "record by ID through research.record.read."
        ),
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
                    "measurement_readings",
                    "literature",
                    "files",
                    "products",
                    "reductions",
                    "exclusions",
                    "exploration",
                    "trial",
                ),
            )
        },
        "operations": operations,
        "requested_reads": opening_reads,
        "references": reference_directory(
            evidence_references(row.get("references", [])), requested_reads
        ),
        "history_reader": "research.history",
        "memory_reader": "research.memory",
        "unknown_operations": sorted(ctx.unknown_operations),
    }
