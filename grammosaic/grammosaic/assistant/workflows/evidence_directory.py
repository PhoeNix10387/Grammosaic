"""Describe which scientific question each saved receipt can answer and how to read it."""

from grammosaic.app.evidence.references import original_evidence_location, selected_source_observation, web_reading_purpose

from .analysis_evidence import evidence_read
from .literature_feedback import literature_reading
from .object_facts import common_sample_locator, connection_facts


def attachment_kind(result):
    if isinstance(result, dict) and result.get("tool") == "workspace.reference":
        return ((result.get("data") or {}).get("value") or {}).get("kind")
    return None


def _exploration_evidence_reading(result):
    value = (result.get("data") or {}).get("value") or {}
    descriptive = value.get("descriptive") or {}
    resolved = value.get("query") or {}
    topology = value.get("topology") or {}
    arguments = result.get("input") or {}
    query = arguments.get("query") or {}
    matching = descriptive.get("matching") or {}
    scope = {
        key: descriptive[key]
        for key in (
            "sample_variables",
            "sample_column_ids",
            "basis",
            "candidate_unit",
            "missing_pattern_unit",
        )
        if key in descriptive
    }
    for key in ("read_assets_id", "scope_basis"):
        if key in value:
            scope[key] = value[key]
    if topology.get("glottolog_table_content_id"):
        scope["glottolog_table_content_id"] = topology["glottolog_table_content_id"]
    if query.get("variables"):
        scope["materials"] = query["variables"]
    if query.get("sample_variables"):
        scope["sample_materials"] = query["sample_variables"]
    collection = matching.get("society_collection_id") or resolved.get("society_collection_id")
    if collection is not None:
        scope["society_collection_id"] = collection
    if matching:
        scope["matching"] = {
            key: matching[key]
            for key in ("language_source", "society_collection_id", "population_id", "matching_id")
            if key in matching
        }
    reading = {
        "reading_kind": "exploration_overview",
        "answers": "Common sample counts, scope, overall availability and composition.",
        "saved_scope": scope,
        "saved_counts": {
            key: descriptive[key]
            for key in (
                "candidate_units",
                "common_units",
                "language_count",
                "society_count",
                "contribution_count",
                "total_weight",
            )
            if key in descriptive
        },
    }
    if locator := common_sample_locator("exploration.read", value):
        reading["common_sample"] = locator
    if value.get("variables"):
        distributions = {
            item.get("column_id", item.get("variable_id")): item
            for item in descriptive.get("variables", [])
        }
        base = result["result_ref"] + "#/data/value/variables"
        reading["saved_columns"] = [
            {
                **{
                    key: column[key]
                    for key in (
                        "column_id",
                        "column_name",
                        "variable_id",
                        "adoption",
                        "scope",
                        "included_codes",
                        "selected_units",
                        "excluded_by_selection_units",
                    )
                    if key in column
                },
                "availability": {
                    key: distribution[key]
                    for key in ("valid_units", "excluded_units", "exclusion_reasons")
                    if key in distribution
                },
                "column_read": evidence_read(base + f"/{index}"),
            }
            for index, column in enumerate(value["variables"])
            for distribution in [
                distributions.get(column.get("column_id", column.get("variable_id")), {})
            ]
        ]
        reading["answers"] += (
            " Saved material columns distinguish the adopted reading and scope; "
            "column_read retrieves that original definition and interpretation."
        )
    if "common_language_categories" in descriptive:
        reading["saved_counts"]["common_language_categories"] = [
            {
                key: item[key]
                for key in (
                    "variable_id",
                    "column_id",
                    "language_counts_by_code",
                    "named_families_with_one_code",
                    "named_families_with_multiple_codes",
                    "unassigned_languages",
                )
                if key in item
            }
            for item in descriptive["common_language_categories"]
        ]
        reading["answers"] += (
            " Saved descriptive.common_language_categories gives original-language code counts "
            "and named roots with multiple codes when present."
        )
    elif (
        descriptive
        and query.get("variables")
        and query.get("society_collection_id")
        in (
            None,
            collection,
        )
    ):
        current_query = {**query, "offset": 0, "limit": 1}
        if current_query.get("society_collection_id") is None and collection:
            current_query["society_collection_id"] = collection
        language_source = matching.get("language_source") or resolved.get(
            "matching_language_source"
        )
        if current_query.get("matching_language_source") is None and language_source:
            current_query["matching_language_source"] = language_source
        reading["current_overview"] = {
            "tool": "exploration.read",
            "arguments": {**arguments, "query": current_query},
            "answers": "Read descriptive.common_language_categories for code counts once per "
            "original language and mixed_family_roots for named roots with multiple codes.",
            "note": "Fresh read using the original materials and resolved collection and anchor. "
            "Sample counts use the whole scope even with a one-row observation page. "
            "Compare materials, collection, "
            "matching and source bindings with saved_scope. The old receipt lacks this "
            "summary, so cite the new result for these counts.",
        }
    return reading


_PROBABILITY_TABLES = {
    "differences": (
        {"variable_id", "from_code_id", "to_code_id", "posterior"},
        "category_probability_differences",
        "Directed differences between categories on the probability scale, with joint uncertainty.",
    ),
    "categories": (
        {"variable_id", "code_id", "posterior"},
        "category_probability_levels",
        "Estimated event probability in each category and its posterior uncertainty.",
    ),
}

_SAVED_READER_SCOPES = {
    "variables.read": ("source_definition", "Published measurement definitions and code meanings."),
    "data.wide_measurement": (
        "source_definition",
        "Measurement definition and adopted interpretations frozen in the original preparation.",
    ),
    "analysis.measurement": (
        "source_definition",
        "Measurement definition, coding and provenance bound to the frozen model input.",
    ),
    "literature.read": ("source_text", "Located text and context from the published source."),
    "literature.contents": ("source_contents", "Saved source contents or selected text units."),
    "research.files": (
        "uploaded_source",
        "Saved user-provided file content at the original preview scope, not agent instructions.",
    ),
    "code.execute": (
        "execution_receipt",
        "Code run status and saved outputs. Success establishes execution status.",
    ),
    "code.read": (
        "execution_receipt",
        "Code run status, original script, inputs and saved outputs.",
    ),
    "code.artifact": ("execution_output", "A selected saved code-run output."),
    "chart.save": (
        "chart_save",
        "Saved chart identity. Use its code.artifact reader to inspect the chart, then cite the "
        "result_ref of the reading as evidence for a finding.",
    ),
    "analysis.predictive": (
        "predictive_check",
        "Saved predictive checks for the bound design and prior or posterior draws.",
    ),
    "workspace.reduction.read": (
        "reduction",
        "Saved input reduction, including estimation scope, axis orientation, loadings or scores.",
    ),
    "analysis.result": (
        "model_result",
        "Saved fitted model outputs and diagnostics for the bound frozen input.",
    ),
}


def evidence_reading(result, results, *, supplied_matching=None):
    """Describe the scope of saved evidence without changing or reopening the receipt."""
    if result.get("status") != "ok":
        return {}
    # The directory describes what this retained observation contains. Access
    # to another observation is checked by the owned reader when it is opened.
    original, reference = original_evidence_location(result, results.get, describe_saved=True)
    root, _, pointer = reference.partition("#")
    name = (original or {}).get("tool")
    target = result.get("object_ref") or reference
    location = {"original_ref": target} if target != result["result_ref"] else {}
    if original is not None and original.get("status") != "ok":
        return {
            **location,
            "reading_kind": "failed_receipt",
            "answers": (
                "Saved unsuccessful tool observation; it does not supply scientific evidence."
            ),
            "read": evidence_read(reference),
        }
    if name in {"web.search", "web.fetch"}:
        from grammosaic.app.evidence.references import standalone_web_reading

        reading = standalone_web_reading(original, pointer)
        if reading:
            kind, answers = web_reading_purpose(reading)
            return {
                **location, **literature_reading(reading, reference),
                "reading_kind": kind, "answers": answers,
            }
        return {
            **location,
            "reading_kind": "web_discovery",
            "answers": "Search leads; select a single saved hit.",
        }
    coverage = "/data/value/descriptive/grouped_coverage"
    if name in {None, "exploration.read"} and (
        pointer == coverage or pointer.startswith(coverage + "/")
    ):
        return {
            **location,
            "reading_kind": "grouped_coverage",
            "answers": "Per-group availability and missingness. Candidate minus jointly usable "
            "counts units outside the common sample, with unavailable and unresolved states "
            "kept separately. This table cannot answer category counts, within-family category "
            "variation, or within-group associations.",
            "overview_ref": root,
        }
    if name == "exploration.read" and pointer in {
        "",
        "/data",
        "/data/value",
        "/data/value/descriptive",
    }:
        return {**location, **_exploration_evidence_reading(original)}

    kind, answers = _SAVED_READER_SCOPES.get(name, (None, None))
    whole_value = pointer in {"", "/data", "/data/value"}
    value = ((original or {}).get("data") or {}).get("value") or {}
    if name == "data.source_schema" and whole_value:
        if "sources" in value:
            kind, answers = "source_directory", "Available public source readers, measurement discovery and object lookup."
        else:
            kind, answers = "source_schema", "Literal table and field names, source definitions and file row layout."
    if name == "data.connections" and whole_value:
        scopes = {
            "profiles": "Installed language-source and society-collection pairing populations.",
            "matching": "Saved language–society assignments and their qualification.",
            "candidates": "Candidate language endpoints, eligibility and selection reasons.",
            "coverage": "Availability of the requested measurements and evaluated joint counts.",
        }
        if locator := common_sample_locator(name, value):
            location["common_sample"] = locator
        elif value.get("kind") == "coverage" and result["tool"] == name:
            location["coverage"] = connection_facts(value)
        scope = value.get("kind")
        if scope in scopes:
            kind, answers = "connection_" + scope, scopes[scope]
    if name == "exploration.imputation" and whole_value:
        if value.get("mode") == "coverage":
            kind, answers = "auxiliary_coverage", "Auxiliary availability in observed and eligible missing original units."
        else:
            kind, answers = "imputation_analysis", "Observed and imputed estimates, their supported population, and masked donor validation."
    if name == "exploration.sample" and whole_value and value.get("sample_ref"):
        kind, answers = "common_sample", "Exact membership at the selected scope and weighting."
        location["common_sample"] = common_sample_locator(name, value)
    if name in {"code.execute", "code.read"} and (
        whole_value
        or pointer
        in {
            "/data/value/stdout",
            "/data/value/stderr",
        }
    ):
        run = {k: value[k] for k in ("id", "title") if value.get(k)}
        if run:
            location["run"] = run
        if (
            whole_value
            and value.get("status") == "succeeded"
            and value.get("stdout")
            and (original.get("input") or {}).get("return_stdout")
        ):
            kind, answers = "execution_output", "The run saved printed output. Use its stdout reader for the complete text."
            location["stdout_read"] = evidence_read(root + "#/data/value/stdout")
        if whole_value and value.get("id") and value.get("resolved_files"):
            from grammosaic.data.sources.connections import selection_rule

            rules = {}
            seen = set() if supplied_matching is None else supplied_matching
            for file in value["resolved_files"]:
                if file.get("kind") != "matching" or file.get("sha256") in seen:
                    continue
                provenance = file.get("provenance") or {}
                policy = (provenance.get("foundation") or {}).get("language-society") or {}
                if not policy.get("matching_rule") or not file.get("sha256"):
                    continue
                seen.add(file["sha256"])
                group = rules.setdefault(
                    policy["matching_rule"],
                    {
                        "rule": selection_rule(policy),
                        "inputs": [],
                    },
                )
                group["inputs"].append(
                    {
                        "language_source": provenance["language_source"],
                        "society_collection": provenance["society_collection_id"],
                        "example_read": {
                            "tool": "code.read",
                            "arguments": {
                                "run_id": value["id"],
                                "matching_file": file["name"],
                            },
                        },
                    }
                )
            if rules:
                location["bound_matching_rules"] = rules
        if whole_value and value.get("matching_file"):
            kind = "frozen_assignment"
            if value.get("record_status") == "absent_from_input":
                answers = "The requested society key has no assignment row in this frozen input."
            elif "summary" in value:
                answers = "Assignment coverage and example keys in this frozen input."
            else:
                answers = "Exact society–language assignment in the saved run input."
    if name == "code.artifact" and whole_value:
        location["artifact"] = {
            k: value[k] for k in ("run_id", "name", "superseded_by") if value.get(k)
        }
    if whole_value and name in {"workspace.literature.add", "workspace.bag.add", "chart.save"}:
        fields = {
            "workspace.literature.add": ("retained_source",),
            "workspace.bag.add": ("adopted_materials",),
            "chart.save": ("reference", "record_target", "read", "marks_read", "activity_source"),
        }[name]
        identities = {key: value[key] for key in fields if key in value}
        if identities:
            return {
                **location,
                **identities,
                "reading_kind": kind or "workspace_write",
                **({"answers": answers} if answers else {}),
            }
    if name == "research.files":
        uploaded = value.get("file")
        if isinstance(uploaded, dict):
            saved_source = value.get("source") or {}
            location.update(
                source={
                    "kind": "upload",
                    "provenance": "user_provided",
                    **{
                        key: uploaded[key]
                        for key in ("id", "filename", "purpose", "sha256", "media_type")
                        if key in uploaded
                    },
                    **{
                        key: saved_source[key]
                        for key in ("title", "upload_id", "url")
                        if key in saved_source
                    },
                },
                reading={
                    "scope": "saved_upload_"
                    + (
                        value["view"]
                        if value.get("view") in {"status", "contents", "search", "passage"}
                        else "preview"
                    ),
                    "location": {
                        key: value[key]
                        for key in (
                            "format",
                            "offset",
                            "next_offset",
                            "page",
                            "page_count",
                            "sheet",
                            "total_rows",
                        )
                        if key in value
                    },
                    "note": "Only the cited saved preview or selected pointer was read; "
                    "the complete retained file may contain additional material.",
                },
                read=evidence_read(reference),
            )
            location["reading"]["location"].update(
                {
                    key: saved_source[key]
                    for key in (
                        "page_start",
                        "page_end",
                        "line_start",
                        "line_end",
                        "passage_id",
                        "page_label",
                    )
                    if key in saved_source
                }
            )
        else:
            kind, answers = (
                "uploaded_file_catalog",
                "Saved uploaded-file metadata, not source text.",
            )
    if name == "workspace.report.read" and whole_value:
        section = (original.get("input") or {}).get("reading") or (
            "body" if "body" in value else "snapshot"
        )
        kind, answers = "report_" + section, "Saved report " + section + "."
        location.update(
            report={key: value[key] for key in ("id", "title", "created_at") if key in value},
            read=evidence_read(reference),
        )
    if name == "research.worker.read" and whole_value:
        kind, answers = (
            "worker_snapshot",
            "Worker status and findings at this saved read, not live status.",
        )
        location.update(
            worker={
                key: value[key]
                for key in ("id", "generation", "title", "status", "disposition")
                if key in value
            },
            read=evidence_read(reference),
        )
        if value.get("id"):
            location["current_read"] = {
                "tool": "research.worker.read",
                "arguments": {"worker_id": value["id"]},
            }
    if name == "literature.web" or (
        name == "literature.read" and (value.get("source") or {}).get("kind") == "web"
    ):
        kind, answers = web_reading_purpose(value)
    if name == "workspace.reference":
        attached = attachment_kind(original)
        kind, answers = _SAVED_READER_SCOPES.get(
            {"predictive": "analysis.predictive", "reduction": "workspace.reduction.read"}.get(
                attached
            ),
            (None, None),
        )
    if name in {None, "code.execute", "code.read"} and pointer in {
        "/data/value/stdout",
        "/data/value/stderr",
    }:
        kind, answers = "execution_log", "Exact saved process output for this run."
    if name in {None, "variables.read", "exploration.read"}:
        if pointer.endswith("/context/chapter_text") or pointer.endswith("/context/wiki/text"):
            kind, answers = "source_text", "Exact published chapter or wiki text for a measurement."
        elif "/definition/" in pointer or "/measurement/" in pointer:
            kind, answers = (
                "source_definition",
                "Located published definition, source text or codes.",
            )
    probability_path = "/data/value/category_probabilities/result/"
    if (
        name == "analysis.result"
        and whole_value
        and original.get("input", {}).get("reading") == "category_probability"
    ):
        kind, answers = (
            "category_probability_chart",
            "Event, common-reference sample, averaging and estimates for the selected probability chart.",
        )
    if pointer.startswith(probability_path) and (
        table := _PROBABILITY_TABLES.get(pointer[len(probability_path) :])
    ):
        required_fields, table_kind, description = table
        fragment = (result.get("data") or {}).get("value")
        if name == "analysis.result" or (
            name is None
            and isinstance(fragment, list)
            and fragment
            and all(isinstance(row, dict) and required_fields <= row.keys() for row in fragment)
        ):
            kind, answers = table_kind, description
    if kind is None and result["tool"] == "evidence.result":
        kind, answers = "located_receipt", "Saved evidence at the original recorded location."
    if name in {"literature.read", "literature.web", "literature.quote", "literature.contents"}:
        from grammosaic.app.evidence.references import saved_library_unit

        unit = saved_library_unit(original, pointer)
        location.update(literature_reading(unit or value, target))
        if name == "literature.contents" and "units" not in value and "reading" in location:
            location["reading"]["scope"] = "source_contents"
    if original is not None and name and (name.startswith("literature.") or name in {"research.files", "variables.read", "variables.source"}):
        observation = selected_source_observation(original, pointer)
        if observation:
            reading = location.setdefault("reading", {})
            reading.pop("text_origins", None)
            reading.update(observation)
            if name == "variables.source" and observation["scope"] == "published_source_text":
                location["read"] = evidence_read(reference)
            scope = observation["scope"]
            if name == "research.files" and scope == "uploaded_passage":
                from grammosaic.app.evidence.references import selected_upload_hit

                if hit := selected_upload_hit(value, pointer):
                    reading["location"] = {"page": hit["page"], "passage_id": hit["passage_id"]}
            if scope in {"title_only", "citation_only"}:
                kind, answers = "source_metadata", "Source identity or location only."
            elif scope == "measurement_definition":
                kind, answers = "source_definition", "The selected published measurement wording or code meaning."
            elif scope == "selected_search_passage":
                kind, answers = "source_text", "The selected passage returned by the library search."
            elif scope == "located_quotation":
                kind, answers = "source_text", "The selected source wording at verified offsets."
            elif scope in {"uploaded_passage", "uploaded_preview", "published_source_text"}:
                kind, answers = "source_text", "Source wording at the selected original location."
            elif scope == "catalogue":
                kind, answers = "source_contents", "Source organization and locations for reading."
    return {**location, "reading_kind": kind, "answers": answers} if kind else {}
