"""Loss-explicit model-facing views; full authoritative results stay addressable by result_ref."""

from grammosaic.app.evidence.references import original_evidence_location
from grammosaic.assistant.workflows.analysis_evidence import evidence_read
from grammosaic.assistant.workflows.literature_feedback import (
    literature_catalogue_view,
    literature_reading,
    literature_search_view,
    literature_units_view,
    source_block,
    source_context,
)
from grammosaic.assistant.workflows.predictive_feedback import (
    is_predictive_group,
    predictive_check_summary,
    predictive_group_summary,
    predictive_overview,
)
from grammosaic.assistant.workflows.report_reading import report_feedback


def fields(value, *keys):
    return {key: value[key] for key in keys if key in value}


def review_feedback(result):
    """Scientific overview for the Reviewer. The saved receipt keeps its exact evidence."""
    if result.get("status") != "ok":
        return compact(result, candidate_read=True)
    name = result["tool"]
    data = result["data"]

    def study_input(value, pointer):
        return {
            **fields(
                value, "input_id", "outcome", "sample", "phylogeny", "geography", "limitations"
            ),
            "model": execution_receipt_view(
                fields(
                    value["specification"],
                    "observation_model",
                    "society_collection_id",
                    "scope",
                    "family_heterogeneity",
                    "family_decomposition",
                ),
                result["result_ref"] + pointer + "/specification",
            ),
            "terms": [fields(term, "variable_id", "kind") for term in value.get("terms", [])],
        }

    if name == "analysis.input":
        overview = study_input(data["value"]["value"], "#/data/value/value")
    elif name == "analysis.measurement":
        value = _measurement_view(data["value"], result.get("result_ref", "") + "#/data/value")
        overview = {
            **fields(
                value,
                "input_id",
                "source",
                "derivation",
                "measurement_ref",
                "interpretations",
                "interpretation_refs",
                "numeric",
                "adoption",
                "preparation_binding",
            ),
            "variable": value["variable"],
        }
    elif name == "analysis.plan":
        overview = {
            **fields(data["value"], "support_check", "limitations"),
            "method": fields(
                data["method"], "observation_model", "enabled_components", "observation"
            ),
        }
    elif name == "analysis.result":
        value = data["value"]
        probabilities = value.get("category_probabilities") or {}
        estimates = probabilities.get("result") or {}
        counts = {}
        for row in estimates.get("differences", []):
            count = counts.setdefault(
                row["variable_id"], {"directions": 0, "intervals_containing_zero": 0}
            )
            count["directions"] += 1
            posterior = row["posterior"]
            count["intervals_containing_zero"] += posterior["q025"] <= 0 <= posterior["q975"]
        loo = value.get("loo") or {}
        overview = {
            "input": study_input(value["input"], "#/data/value/input"),
            **fields(value, "result_id", "quantity_semantics", "diagnostics"),
            "ess": fields(value.get("ess") or {}, "status", "reason"),
            "loo": {
                **fields(loo, "status", "reason"),
                **fields(
                    loo.get("result") or loo,
                    "reliable",
                    "looic",
                    "bad_pareto_k_count",
                    "nonfinite_pareto_k_count",
                ),
            },
            "probability_summary": {
                **fields(probabilities, "status", "reason"),
                **fields(estimates, "reference", "interval", "limitations", "unavailable"),
                "category_contrasts": counts,
                "continuous_contrasts": [
                    fields(
                        item,
                        "variable_id",
                        "estimand",
                        "unit",
                        "q25",
                        "q75",
                        "difference",
                        "difference_reason",
                    )
                    for item in estimates.get("continuous", [])
                ],
            },
        }
    elif name == "analysis.predictive":
        value = data["value"]
        overview = fields(value, "input_id", "result_handle", "content_result_id", "kind", "status")
        if check := value.get("value"):
            directory = predictive_overview(value, result["result_ref"] + "#/data/value")["value"]
            overview.update(
                fields(check, "model_scope", "draw_count", "language_count", "warnings"),
                overall_event_fraction=[
                    fields(group["event_fraction"], "observed", "median", "interval")
                    for group in directory["groups"]
                ],
                grouped_checks={
                    key: fields(
                        item,
                        "group_count",
                        "outside_saved_interval_count",
                        "wide_interval_group_count",
                    )
                    for key, item in directory["group_overview"].items()
                },
                check_overview=directory["check_overview"],
                group_dispersion=[
                    fields(row, "label", "unit", "highlight")
                    for row in directory["checks"]
                    if row["kind"] == "group_dispersion" and "highlight" in row
                ],
            )
    else:
        view = compact(result, candidate_read=True)
        return fields(view, "tool", "status", "result_ref", "data")
    return {**fields(result, "tool", "status", "result_ref"), "data": overview}


def transform_comparison_view(value, base):
    """Summarize every saved comparison row without repeating observation bodies."""
    from collections import Counter

    rows = value["rows"]
    output = value["variable_id"]
    transitions, undefined = {}, {}
    for variable in value["variables"]:
        identity = variable["variable_id"]
        reasons = Counter(
            observation["transform_reason"]
            for row in rows
            for observation in row["values"][identity]["observations"]
            if observation.get("transform_reason") is not None
        )
        if reasons:
            undefined[identity] = dict(reasons)
        if identity != output:
            pairs = Counter(
                (row["values"][identity]["reason"], row["values"][output]["reason"]) for row in rows
            )
            transitions[identity] = [
                {"input_reason": before, "output_reason": after, "object_count": count}
                for (before, after), count in sorted(pairs.items())
            ]
    return {
        **{key: item for key, item in value.items() if key != "rows"},
        "row_count": len(rows),
        "availability_transitions": transitions,
        "observation_transform_reason_counts": undefined,
        "rows_read": evidence_read(base + "/rows"),
        "definition_parameters_and_membership_read": {
            "tool": "workspace.transform.read",
            "arguments": {"variable_id": output, "reading": "overview"},
        },
        "reading_note": (
            "Distributions retain every variable's original-object counts, exclusions and "
            "saved before/after summaries. Availability transitions count aligned original "
            "objects; transform-reason counts count recorded observations. rows_read opens "
            "the complete object directory with exact row reads for values, raw codes and "
            "observation composition. Comparison scope is the recorded application population, "
            "not parameter-estimation membership. Read the saved overview for definitions, "
            "interpretations, fixed parameters and declared estimation/application counts."
        ),
    }


def execution_receipt_view(value, base):
    """Keep execution facts while deferring compiled classification membership."""
    if not isinstance(value, dict):
        return value
    view = dict(value)
    scope = value.get("scope")
    if isinstance(scope, dict) and isinstance(scope.get("glottocodes"), list):
        view["scope"] = {
            **scope,
            "glottocodes": {
                "state": "not_expanded",
                "classification_node_count": len(scope["glottocodes"]),
                "read": evidence_read(base + "/scope/glottocodes"),
                "meaning": (
                    "Compiled permitted classification nodes, not observed languages or "
                    "the model sample. Original material/workspace scope rules remain separate."
                ),
            },
        }
    for key in (
        "preparation",
        "plan",
        "job",
        "input",
        "execution_input",
        "parameters",
        "specification",
    ):
        if isinstance(value.get(key), dict):
            view[key] = execution_receipt_view(value[key], base + "/" + key)
    if isinstance(value.get("preparations"), list):
        view["preparations"] = [
            execution_receipt_view(item, base + f"/preparations/{index}")
            for index, item in enumerate(value["preparations"])
        ]
    return view


def candidate_card_summary(card):
    """Source metadata for triage; operational definitions stay at the original card."""
    if "variable_id" in card and "parameter" not in card:
        # The normalized descriptor already contains exactly the issued source facts.
        return dict(card)

    from grammosaic.data.variables.definitions import measurement_semantics

    parameter = card["parameter"]
    documentation = card.get("documentation", {})
    return {
        **{
            key: card[key]
            for key in (
                "database",
                "source_snapshot",
                "source_table",
                "unit_of_record",
                "field_role",
            )
            if key in card
        },
        "title": parameter.get("Name"),
        "source_scale": measurement_semantics(card)["source_scale"],
        "definition_status": documentation.get("definition_status"),
        "code_count": len(card["codes"]) if "codes" in card else None,
        **({"warnings": documentation["warnings"]} if documentation.get("warnings") else {}),
    }


def _candidate_definition_summaries(items, items_ref, *, directory=False):
    summaries = []
    for index, item in enumerate(items):
        definition = item["definition"]
        shown = {
            key: definition[key]
            for key in ("id", "name", "definition", "object_kind", "observation_unit", "value_domain")
            if key in definition
        }
        if directory:
            summaries.append({
                "measurement": item["measurement"],
                "definition": {k: shown[k] for k in ("id", "name", "object_kind", "observation_unit") if k in shown},
                "definition_ref": items_ref + f"/{index}",
            })
            continue
        domain = shown.get("value_domain")
        if isinstance(domain, dict) and isinstance(domain.get("categories"), list):
            shown["value_domain"] = {
                **domain,
                "categories": [
                    {key: value for key, value in category.items() if key != "evidence"}
                    for category in domain["categories"]
                ],
            }
        summaries.append({
            "measurement": item["measurement"],
            "definition": shown,
            **({"source_directory_read": {
                "tool": "variables.source", "arguments": {"ids": [item["measurement"]["id"]]}
            }} if not shown.get("definition") else {}),
            "interpretations": [
                {k: v for k, v in reading.items() if k not in {"evidence", "measurement", "research_id"}}
                for reading in item.get("interpretations", [])
            ],
            "definition_ref": items_ref + f"/{index}",
        })
    return summaries


def candidate_card_view(item, reference, *, card_reference=None):
    """Field definitions/codes once; full source chapters remain at their saved locations."""
    card = item["card"]
    if "variable_id" in card and "parameter" not in card:
        return {
            **item,
            "card": dict(card),
            "reading_note": "Source variable metadata and codes are visible. This remains a "
            "search descriptor; use variables.read for the measurement definition and "
            "its source evidence. Read source documents for full chapters when needed.",
        }
    card_reference = card_reference or reference + "/card"
    context = dict(card.get("context", {}))
    if "chapter_text" in context:
        context.pop("chapter_text")
        context["chapter_read"] = card_reference + "/context/chapter_text"
    if isinstance(context.get("wiki"), dict) and "text" in context["wiki"]:
        context["wiki"] = {key: value for key, value in context["wiki"].items() if key != "text"}
        context["wiki"]["text_read"] = card_reference + "/context/wiki/text"
    return {
        **item,
        "card": {**card, "context": context},
        "semantics": {
            key: value for key, value in item.get("semantics", {}).items() if key != "codes"
        },
        "reading_note": "Original field definition and codes are visible; full chapter/wiki "
        "bodies are not expanded. For a source without a field definition, the title and "
        "code descriptions are the visible facts, not a full operational definition. "
        "Use the chapter_read/text_read with evidence.result when needed. Do not infer "
        "exceptions, coverage or author claims from an unexpanded chapter.",
    }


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
    "literature.web": (
        "web_source",
        "Saved native web source with actual search snippet or page-reading scope; "
        "read through literature.read(source_ref) or evidence.result. "
        "A provider page receipt is not stored full text.",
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
    original, reference = original_evidence_location(result, results.get)
    root, _, pointer = reference.partition("#")
    name = (original or {}).get("tool")
    location = {"original_ref": reference} if reference != result["result_ref"] else {}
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
            return {**location, **literature_reading(reading, reference),
                    "reading_kind": "web_source", "answers": "Saved source at its stated reading scope."}
        return {**location, "reading_kind": "web_discovery", "answers": "Search leads; select a single saved hit."}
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
    if name == "data.connections" and whole_value:
        scopes = {
            "profiles": "Installed language-source and society-collection pairing populations.",
            "matching": "Saved language–society assignments and their qualification.",
            "candidates": "Candidate language endpoints, eligibility and selection reasons.",
            "coverage": "Availability of the requested measurements and evaluated joint counts.",
        }
        scope = value.get("kind")
        if scope in scopes:
            kind, answers = "connection_" + scope, scopes[scope]
    if name in {"code.execute", "code.read"} and (whole_value or pointer in {
        "/data/value/stdout", "/data/value/stderr",
    }):
        run = {k: value[k] for k in ("id", "title") if value.get(k)}
        if run:
            location["run"] = run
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
                group = rules.setdefault(policy["matching_rule"], {
                    "rule": selection_rule(policy), "inputs": [],
                })
                group["inputs"].append({
                    "language_source": provenance["language_source"],
                    "society_collection": provenance["society_collection_id"],
                    "example_read": {"tool": "code.read", "arguments": {
                        "run_id": value["id"], "matching_file": file["name"],
                    }},
                })
            if rules:
                location["bound_matching_rules"] = rules
        if whole_value and value.get("matching_file"):
            kind, answers = (
                "frozen_assignment", "Exact society–language assignment in the saved run input."
            )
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
                    "scope": "saved_upload_" + (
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
                        "page_start", "page_end", "line_start", "line_end", "passage_id", "page_label"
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
    if name == "literature.read" and (
        ((original or {}).get("data") or {}).get("value", {}).get("source", {}).get("kind") == "web"
    ):
        kind, answers = _SAVED_READER_SCOPES["literature.web"]
    if name == "workspace.reference":
        attached = _attachment_kind(original)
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
    if kind is None and result["tool"] == "evidence.result":
        kind, answers = "located_receipt", "Saved evidence at the original recorded location."
    if name in {"literature.read", "literature.web", "literature.contents"}:
        from grammosaic.app.evidence.references import saved_library_unit

        unit = saved_library_unit(original, pointer)
        location.update(literature_reading(unit or value, reference))
        if name == "literature.contents" and "units" not in value and "reading" in location:
            location["reading"]["scope"] = "source_contents"
    return {**location, "reading_kind": kind, "answers": answers} if kind else {}


def _exploration_variable(variable, reference):
    """Keep column meaning and counts; locate full scientific declarations once."""
    deferred = {
        "definition",
        "measurement",
        "object_binding",
        "interpretation",
        "adopted_interpretations",
    }
    view = {key: value for key, value in variable.items() if key not in deferred}
    view["column_read"] = evidence_read(reference)
    if "source_code_counts" in variable:
        view["source_code_counts_read"] = evidence_read(reference + "/source_code_counts")
    for field in ("measurement", "object_binding", "interpretation", "adopted_interpretations"):
        if variable.get(field) is not None:
            view[field + "_read"] = evidence_read(reference + "/" + field)
    measurement = variable.get("measurement")
    if measurement:
        view["measurement"] = {
            key: item
            for key, item in measurement.items()
            if key not in {"definition", "evidence", "bindings", "derivation"}
        }
        domain = measurement.get("value_domain") or {}
        view["measurement"]["value_domain"] = {
            **domain,
            "categories": [
                {key: item for key, item in category.items() if key != "evidence"}
                for category in domain.get("categories", [])
            ],
        }
    # Interpretations are ordered declarations. Keep their scientific statements
    # and limitations, but show each effective category rule only once, after
    # later adopted declarations have replaced earlier rules for that JSON code.
    import json

    interpretations = []
    default = variable.get("interpretation")
    adopted = variable.get("adopted_interpretations") or []
    if default and default not in adopted:
        interpretations.append(default)
    interpretations.extend(adopted)
    rules = {}
    view["interpretation_summary"] = []
    for interpretation in interpretations:
        view["interpretation_summary"].append(
            {
                key: item
                for key, item in interpretation.items()
                if key not in {"evidence", "category_rules", "author", "research_id"}
                and item is not None
            }
        )
        for rule in interpretation.get("category_rules", []):
            rules[json.dumps(rule["code"], sort_keys=True)] = {
                key: item for key, item in rule.items() if key != "evidence" and item is not None
            }
    view["effective_category_rules"] = list(rules.values())
    return view


def _result_directories(view, result_ref, detail_reads):
    """Keep derived directory counts and locate only actual saved arrays."""
    pair_reads = {
        pointer: detail_reads[pointer]
        for pointer in ("/contrasts", "/category_probabilities/result/differences")
        if pointer in detail_reads
    }
    for group in view["category_comparisons"]:
        # Endpoint estimates already appear with their observed support under
        # category_probabilities. The comparison directory adds pair coverage.
        group.pop("category_probabilities")
        group["pairs"] = {
            "state": "not_expanded",
            "records": len(group["pairs"]),
            "reads": pair_reads,
        }
    reference = result_ref + "#/data/value/facts"
    view["facts"] = {
        "state": "not_expanded",
        "records": len(view["facts"]),
        "evidence_ref": reference,
    }
    detail_reads["/facts"] = evidence_read(reference)


def _analysis_source_reads(input_view, input_job_id, *, result_id=None, preparation=None):
    """Locate existing owned readers from actual handles, never from content hashes."""
    if input_job_id is None:
        return {}
    reads = {
        "input": {
            "tool": "analysis.input",
            "arguments": {"input_job_id": input_job_id},
            "returns": "Frozen specification, scope, event coding, sample totals and exclusion "
            "reasons in data.value; original population_id/matching_id in data.value.bindings; "
            "preparation identity in data.plan.preparation. Preserve these binding IDs before "
            "reading installed matching profiles; current installation is not automatically "
            "the original input's evidence. Exclusion "
            "reason counts may overlap and are not a sequential sample flow.",
        },
        "measurements": [
            {
                "variable_id": measurement["variable_id"],
                "tool": "analysis.measurement",
                "arguments": {
                    "input_job_id": input_job_id,
                    "variable_id": measurement["variable_id"],
                },
                "returns": "data.value.variable is the exact frozen MeasurementDefinition: name, "
                "definition, value_domain (original categories, labels, descriptions and unit), "
                "source evidence and derivation. interpretations records the meanings actually "
                "adopted for this input. Read these before explaining categories; current "
                "material interpretations do not relabel this input.",
            }
            for measurement in input_view.get("measurements", [])
        ],
        "contributions": {
            "tool": "analysis.contributions",
            "arguments": {"input_job_id": input_job_id, "offset": 0, "limit": 20, "scope": None},
            "returns": "data.value.coverage summarizes all final frozen contributions before "
            "pagination by family and society Area. coverage.by_family retains original root "
            "keys and frozen labels (null when no unique recorded name is available). Rows "
            "retain original language/society identities, values, 1/n_societies weights and "
            "source locators. These are the "
            "modeled sample, not the exploratory pairwise sample or independent society outcomes.",
        },
        "prior_predictive": {
            "tool": "analysis.predictive",
            "arguments": {"input_job_id": input_job_id, "kind": "prior", "result_id": None},
            "returns": "Saved prior check or explicit not_performed; no calculation.",
        },
    }
    if result_id is not None:
        reads["posterior_predictive"] = {
            "tool": "analysis.predictive",
            "arguments": {
                "input_job_id": input_job_id,
                "kind": "posterior",
                "result_id": result_id,
            },
            "returns": "data.value.groups gives the overall observed rate and predictive "
            "intervals. group_overview and check_overview show coverage and highlights. "
            "Use group_detail_read or a selected check's detail_read for original local "
            "statistics and denominators. not_performed means there is no saved check.",
        }
    if preparation is not None:
        specification = input_view["specification"]
        reads["source_provenance"] = {
            "tool": "data.wide_schema",
            "arguments": {
                "preparation_job_id": preparation["preparation_job_id"],
                "query": {},
            },
            "returns": "data.value.value retains the original wide header's sources, "
            "population_id, matching_id, society_collection_id and y_rule. To inspect a "
            "matching profile through code.execute files kind=matching, first retain these "
            "original IDs and the input's bindings; verify returned population.id and matching.id "
            "equal them before using installed profile rules, candidates or source metadata. "
            "An unmatched installed identity is not evidence for this saved input; do not "
            "re-pair or substitute current assets. This schema read does not run matching.",
        }
        reads["source_population"] = {
            "tool": "data.wide_summary",
            "arguments": {
                "preparation_job_id": preparation["preparation_job_id"],
                "query": {
                    "variable_ids": [
                        specification["y_id"],
                        *[term["variable_id"] for term in specification["terms"]],
                    ],
                    "scope": specification["scope"],
                },
            },
            "returns": "Prepared population, pairing and per-variable/joint availability within "
            "the adopted model scope before model validation. Read its denominator: the prepared "
            "population is already conditioned on usable Y, not the whole source database. "
            "Compare with the frozen final sample; these are different populations.",
        }
    return reads


_EXECUTION_RECEIPTS = {
    "research.actions",
    "workspace.plan.prepare",
    "workspace.plan.start",
    "workspace.plan.compare_start",
    "workspace.plan.freeze_observations",
    "analysis.start",
    "analysis.job",
    "analysis.stop_job",
}
_EXECUTION_CONTAINER_PATHS = {
    prefix + suffix
    for prefix in ("", "/preparation", "/plan", "/job")
    for suffix in (
        "",
        "/input",
        "/input/execution_input",
        "/input/execution_input/parameters",
        "/input/execution_input/parameters/scope",
        "/specification",
        "/specification/scope",
    )
}
_PARENT_READS = _EXECUTION_RECEIPTS | {
    "code.read",
    "code.execute",
    "analysis.measurement",
    "workspace.transform.read",
    "literature.catalogue",
    "research.record.read",
    "research.record.save",
    "exploration.read",
    "exploration.compare",
    "analysis.input",
    "analysis.support",
    "analysis.result",
    "analysis.predictive",
    "data.wide_summary",
    "data.availability",
    "inclusion.result",
    "workspace.report.read",
    "workspace.reduction.read",
    "literature.keyword",
    "literature.hybrid",
}
_OWNED_DATA_VIEWS = {
    "analysis.input",
    "analysis.predictive",
    "data.wide_summary",
    "data.availability",
    "inclusion.result",
}
_INPUT_OVERVIEW_PATHS = {"/value", "/value/design", "/value/design/family_decomposition"}
_INNER_OVERVIEW_PATHS = {
    "exploration.compare": {"/left", "/right"},
    "exploration.read": {
        "/descriptive",
        "/descriptive/pair",
        "/descriptive/grouped_coverage",
        "/topology",
    },
    "analysis.input": _INPUT_OVERVIEW_PATHS,
    "analysis.support": _INPUT_OVERVIEW_PATHS,
    "analysis.result": {
        "/input",
        "/input/specification",
        "/input/specification/scope",
        "/input/design",
        "/input/design/family_decomposition",
        "/category_probabilities",
        "/category_probabilities/result",
    },
    "analysis.predictive": {
        "/value",
        "/value/extreme_probability_share",
        "/value/probability_histogram",
    },
    "data.wide_summary": {"/value"},
    "data.availability": {"/value"},
    "inclusion.result": {"/value"},
}


def _reduction_view(value, base):
    deferred = {
        "input_definitions",
        "input_interpretations",
        "fixed_parameters",
        "estimation_members",
        "application_members",
        "scores",
        "observations",
        "operation_chain",
    }
    settings = value.get("fixed_parameters") or {}
    method = {
        key: settings[key]
        for key in (
            "algorithm",
            "weighting",
            "scaling",
            "inertia",
            "estimation_basis",
            "sign_orientation",
            "tied_eigenvalue_axes",
        )
        if key in settings
    }
    overview = {key: item for key, item in value.items() if key not in deferred}
    for field in ("estimation", "application"):
        members = value.get(field + "_members")
        overview[field + "_object_count"] = len(members) if members is not None else None
    return overview, {
        "method_overview": method,
        "detail_reads": {key: evidence_read(base + "/" + key) for key in value if key in deferred},
    }


def _measurement_view(value, base):
    """Keep the frozen scientific definition; locate complete object-level evidence."""
    derivation = value.get("derivation")
    if not isinstance(derivation, dict):
        return value
    projected = dict(derivation)
    meanings = {
        "estimation_members": (
            "Objects used to estimate the fixed transformation; distinct from application coverage."
        ),
        "application_members": (
            "Objects to which the frozen transformation was applied; "
            "membership does not imply an observed output."
        ),
        "observations": "Complete saved output observations, including declared missing values.",
        "scores": "Complete saved transformation scores.",
    }
    for field, meaning in meanings.items():
        if field in derivation:
            items = derivation[field]
            projected[field] = {
                "state": "not_expanded" if items is not None else "not_declared",
                "count": len(items) if items is not None else None,
                "meaning": meaning,
                "read": evidence_read(base + "/derivation/" + field),
            }
    return {**value, "derivation": projected}


def _attachment_kind(result):
    if isinstance(result, dict) and result.get("tool") == "workspace.reference":
        return ((result.get("data") or {}).get("value") or {}).get("kind")
    return None


def _saved_passage_index(original):
    """Locate text in the saved edition. Indices are local to this receipt."""
    page = (original.get("data") or {}).get("value") or {}
    name = original["tool"]
    if name == "literature.contents" and isinstance(page.get("units"), list):
        field = "units"
        source = literature_reading(page, original["result_ref"])["source"]
    elif name == "web.fetch" and isinstance(page.get("passages"), list):
        if sum(map(len, page["passages"])) <= 3000:
            return compact(original)["data"]["value"]
        field = "passages"
        source = {key: page[key] for key in ("url", "title")}
    else:
        return None

    base = original["result_ref"] + "#/data/value/" + field
    sections = []
    heading = ()
    for index, item in enumerate(page[field]):
        if field == "units":
            heading = tuple(item.get("section_path") or ())
            page_number = item.get("page")
            is_text = (
                bool(item.get("text"))
                and item.get("role") != "marginal"
                and item.get("kind") != "paragraph_title"
            )
            pointer = f"{base}/{index}/text"
        else:
            is_heading = item.lstrip().startswith("#")
            if is_heading:
                heading = (item.strip().splitlines()[0],)
            is_text = bool(item.strip()) and not is_heading
            page_number = None
            pointer = f"{base}/{index}"
        if not sections or sections[-1]["section"] != list(heading):
            sections.append({"section": list(heading), "first": index})
        section = sections[-1]
        section["last"] = index
        if page_number is not None:
            pages = section.setdefault("pages", [])
            if page_number not in pages:
                pages.append(page_number)
        if is_text:
            section.setdefault("first_text_ref", pointer)
    selector = "/INDEX/text" if field == "units" else "/INDEX"
    return {
        "source": source, "sections": sections, "count": len(page[field]),
        **{k: page[k] for k in ("offset", "total", "reading_scope") if k in page},
        "full_read_ref": base,
        "reading_note": (
            "Index of saved text. Read first_text_ref for a passage, or append "
            f"{selector} to full_read_ref using an index between first and last. "
            "The full_read_ref itself returns the entire saved selection."
        ),
    }


def _evidence_parent(reference, raw_value, result_lookup):
    """Apply the original reader's view at named containers, keeping deep reads exact."""
    root, _, pointer = reference.partition("#")
    if not pointer:
        if isinstance(raw_value, dict) and (
            raw_value.get("tool") in _PARENT_READS | {"evidence.result"}
            or _attachment_kind(raw_value) == "reduction"
        ):
            return compact(raw_value, result_lookup=result_lookup), {}
        return None
    original = result_lookup(root)
    name = original["tool"]
    if name in {"code.read", "code.execute"} and pointer.startswith("/data/value/"):
        return raw_value, {}
    if name == "analysis.measurement":
        if pointer in {"/data", "/data/value"}:
            view = _measurement_view(original["data"]["value"], root + "#/data/value")
            return ({**original["data"], "value": view} if pointer == "/data" else view), {}
        # A selected definition, derivation or array is an explicit exact read.
        return raw_value, {}
    if _attachment_kind(original) == "reduction" and pointer in {
        "/data",
        "/data/value",
        "/data/value/value",
    }:
        attachment = original["data"]["value"]
        view, context = _reduction_view(attachment["value"], root + "#/data/value/value")
        if pointer == "/data/value/value":
            return view, context
        projected = {**attachment, "value": view}
        return ({"value": projected} if pointer == "/data" else projected), context
    if name == "evidence.result":
        upstream = original["input"]["result_ref"]
        if pointer == "/data":
            reading = _evidence_parent(upstream, raw_value["value"], result_lookup)
            if reading is not None:
                value, context = reading
                return {**raw_value, "value": value}, context
        elif pointer == "/data/value" or pointer.startswith("/data/value/"):
            upstream_root, _, upstream_pointer = upstream.partition("#")
            return _evidence_parent(
                upstream_root + "#" + upstream_pointer + pointer[len("/data/value") :],
                raw_value,
                result_lookup,
            )
        return None

    if name in {"literature.contents", "web.fetch"} and pointer in {"/data", "/data/value"}:
        index = _saved_passage_index(original)
        if index is not None:
            return ({"value": index} if pointer == "/data" else index), {}

    if name == "literature.catalogue" and pointer in {"/data", "/data/items"}:
        # Collection reads retain their semantic view; selected item paths stay exact.
        projected = literature_catalogue_view(original)
        if pointer == "/data/items" and "items" in projected:
            return projected["items"], {"reading_note": projected["reading_note"]}
        return projected, {}

    if (
        name == "workspace.transform.read"
        and original.get("input", {}).get("reading") == "comparison"
        and pointer == "/data/value/rows"
    ):
        return [
            {
                **{key: row[key] for key in ("object_key", "name", "unit")},
                "row_read": evidence_read(reference + f"/{index}"),
            }
            for index, row in enumerate(raw_value)
        ], {}

    if name in {"exploration.read", "exploration.compare"}:
        containers = (
            ("/data/value/variables",)
            if name == "exploration.read"
            else ("/data/value/left/columns", "/data/value/right/columns")
        )
        if any(pointer == path or pointer.startswith(path + "/") for path in containers):
            # Explicit column reads, including a whole column, are exact evidence.
            return raw_value, {}
    predictive_reference = _attachment_kind(original) == "predictive"
    if name == "analysis.predictive" or predictive_reference:
        base = "/data/value/value" if name == "analysis.predictive" else "/data/value/value/value"
        if predictive_reference and pointer in {
            "/data",
            "/data/value",
            "/data/value/value",
            base,
            base + "/extreme_probability_share",
            base + "/probability_histogram",
        }:
            wrapper = compact(original)["data"]
            owned = wrapper["value"]["value"]
            if pointer == "/data":
                return wrapper, {}
            if pointer == "/data/value":
                return wrapper["value"], {}
            if pointer == "/data/value/value":
                return owned, {}
            view = owned["value"]
            return (
                view if pointer == base else view[pointer.rsplit("/", 1)[1]],
                {"owned_context": {k: v for k, v in owned.items() if k != "value"}},
            )
        check_base = base + "/checks"
        if pointer == check_base:
            return [
                predictive_check_summary(item, reference + f"/{i}")
                for i, item in enumerate(raw_value)
            ], {}
        parent, _, field = pointer.rpartition("/")
        if parent == check_base:
            return predictive_check_summary(raw_value, reference), {}
        if (
            raw_value
            and (
                (field == "statistic" and parent.rpartition("/")[0] == check_base)
                or (field == "event_fraction" and parent.rpartition("/")[0] == base + "/groups")
            )
            and "draws" in raw_value
        ):
            return (
                {key: item for key, item in raw_value.items() if key != "draws"},
                {"draws_read": evidence_read(reference + "/draws")},
            )

    if name not in _PARENT_READS:
        return None
    if name == "analysis.result" and pointer == "/data/value/input/specification":
        # This is the overview's explicit frozen-definition reader, not another
        # request for the result overview. Preserve all model terms and priors;
        # only compiled classification membership uses its own exact reader.
        return execution_receipt_view(raw_value, reference), {}
    path = pointer.removeprefix("/data/value")
    preparation_path = path.removeprefix("/preparations/").partition("/")
    action_preparation_container = name == "research.actions" and (
        path == "/preparations"
        or (
            path.startswith("/preparations/")
            and preparation_path[0].isdigit()
            and ("/" + preparation_path[2] if preparation_path[1] else "")
            in _EXECUTION_CONTAINER_PATHS
        )
    )
    grouped_coverage = (
        name == "exploration.read" and path.rpartition("/")[0] == "/descriptive/grouped_coverage"
    )
    if (
        pointer not in {"/data", "/data/value"}
        and path not in _INNER_OVERVIEW_PATHS.get(name, ())
        and not (name in _EXECUTION_RECEIPTS and path in _EXECUTION_CONTAINER_PATHS)
        and not action_preparation_container
        and not grouped_coverage
    ):
        return None

    projected = compact(original)
    data = projected["data"]
    context = {key: item for key, item in projected.items() if key not in original}
    if name in _OWNED_DATA_VIEWS or name == "analysis.result":
        data = {"value": data}
    if name == "analysis.result" and "binding" in projected:
        data["binding"] = projected["binding"]
    if pointer == "/data":
        return data, context
    if path.startswith("/value/") or path == "/value":
        owned = data["value"]
        context["owned_context"] = {key: item for key, item in owned.items() if key != "value"}
    value = data["value"]
    for key in path.split("/")[1:]:
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value, context


def compact_workspace(data, result_ref):
    """Discover saved analyses without expanding compiled membership or specifications."""
    adopted = {plan["id"]: plan for plan in data.get("reading", {}).get("plans", [])}
    plans = []
    for index, plan in enumerate(data.get("relationship_plans", [])):
        workspace = plan.get("workspace_plan") or {}
        overview = adopted.get(workspace.get("id"))
        if overview and overview.get("version") != workspace.get("version"):
            overview = None
        directory_plan = overview or workspace
        owners = [
            {key: analysis[key] for key in ("id", "title", "question") if key in analysis}
            for analysis in data.get("analyses", [])
            if plan["id"] in analysis.get("relationship_plan_ids", [])
        ]
        jobs = []
        for job in plan.get("jobs", []):
            entry = {
                **fields(job, "id", "revision", "kind", "status", "updated_at", "error",
                         "input_job_id", "input_id", "result_handle", "content_result_id"),
                "read": {"tool": "analysis.job", "arguments": {"job_id": job["id"]}},
            }
            if job.get("result_handle"):
                entry["result_read"] = {
                    "tool": "analysis.result",
                    "arguments": {"result_id": job["result_handle"]},
                }
            jobs.append(entry)
        current_jobs = [job for job in jobs if job.get("revision") == plan["revision"]]
        latest = max(current_jobs, key=lambda job: job.get("updated_at", ""), default=None)
        plans.append(
            {
                **{
                    key: plan[key]
                    for key in (
                        "id",
                        "revision",
                        "research_version",
                        "preparation",
                        "created_at",
                        "updated_at",
                    )
                    if key in plan
                },
                "analysis": owners,
                "workspace_plan": {
                    **fields(directory_plan, "id", "version", "title", "question"),
                    "variables": [
                        fields(v, "id", "material_id", "name", "role") |
                        ({"measurement": {"id": v["measurement"]["id"]}}
                         if (v.get("measurement") or {}).get("id") else {})
                        for v in directory_plan.get("variables", [])
                    ],
                },
                "status": latest["status"]
                if latest
                else ("not_started" if "jobs" in plan else "not_read"),
                "jobs": jobs,
                "read": {
                    "specification": {
                        "tool": "analysis.plan",
                        "arguments": {"plan_id": plan["id"], "revision": plan["revision"]},
                    },
                    **(
                        {
                            "workspace": {
                                "tool": "workspace.plan.read",
                                "arguments": {"plan_id": workspace["id"]},
                            }
                        }
                        if workspace.get("id")
                        else {}
                    ),
                    "captured": evidence_read(
                        result_ref + "#/data/relationship_plans/" + str(index)
                    ),
                },
            }
        )
    return {
        key: plans if key == "relationship_plans" else data[key]
        for key in ("analyses", "relationship_plans", "reports", "visualizations")
        if key in data
    }


def segment_feedback(result, *, context, supplied, call_id=None, arguments=None):
    """Reference exact content already supplied in this reading segment.

    Only the outgoing view changes. Explicit evidence reads and saved originals
    stay complete; context references refer to the state before this tool call.
    """
    import json

    def same(left, right):
        return json.dumps(left, sort_keys=True, ensure_ascii=False) == json.dumps(
            right, sort_keys=True, ensure_ascii=False
        )

    if result.get("status") != "ok":
        return result
    if (
        call_id is not None
        and arguments is not None
        and "input" in result
        and same(result["input"], arguments)
    ):
        # Native call arguments are already immediately above this receipt. Only
        # an exact echo is redundant: normalized/defaulted inputs stay visible.
        result = {
            **{key: item for key, item in result.items() if key != "input"},
            "input_from_call": call_id,
            "input_read": evidence_read(result["result_ref"] + "#/input"),
        }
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
            if entry["id"] in known and same(observed, known[entry["id"]]):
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
            known = _exploration_variable(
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


def _chart_member_overview(selection, root):
    if not selection:
        return selection
    items = []
    for i, item in enumerate(selection["items"]):
        sources = []
        for j, source in enumerate(item["sources"]):
            if not source.get("sample_members"):
                sources.append(source)
                continue
            pointer = f"{root}/items/{i}/sources/{j}"
            table = source["selection"]
            columns = table["columns"]
            language = columns.index("glottocode")
            codes = {row[language].strip() for row in table["rows"]}
            sources.append({
                "sample_members": True,
                **fields(source, "member_group"),
                **fields(source["reference"], "run_id", "artifact_name"),
                "records": len(table["rows"]),
                "distinct_identified_languages": len(codes - {""}),
                "columns": columns,
                "exact_reference": evidence_read(pointer + "/reference"),
                "records_read": evidence_read(pointer + "/selection"),
            })
        items.append({**item, "sources": sources})
    return {**selection, "items": items}


def compact(result, *, candidate_read=False, result_lookup=None):
    name, data = result["tool"], result["data"]
    # Rejected reads carry public issues rather than the successful reader shape.
    if result.get("status") == "error" or data is None:
        return result
    if name == "web.search":
        return {**result, "data": {"items": [
            {**{k: v for k, v in item.items() if k != "summary"},
             "source_ref": f"{result['result_ref']}#/data/items/{index}",
             "summary_ref": f"{result['result_ref']}#/data/items/{index}/summary"}
            for index, item in enumerate(data["items"])
        ]}}
    if name == "web.fetch":
        page = data["value"]
        base = result["result_ref"] + "#/data/value"
        passages = page["passages"]
        from grammosaic.app.evidence.references import standalone_web_reading

        scope = page.get("reading_scope")
        if not scope:
            reading = standalone_web_reading(result, "")
            scope = "title_only" if reading and reading["reading"]["scope"] == "title_only" else "returned_page_text"
        overview = {"title": page["title"], "url": page["url"], "returned_text_ref": base + "/passages",
                    "reading_scope": scope, "passage_count": len(passages)}
        if sum(map(len, passages)) <= 3000:
            overview["text"] = "".join(passages)
        else:
            overview["headings"] = [
                {"title": block.splitlines()[0], "read": f"{base}/passages/{i}"}
                for i, block in enumerate(passages) if block.startswith("#")
            ]
        return {**result, "data": {"value": overview}}
    if name == "code.artifact" and (data.get("value") or {}).get("visual_selection"):
        value = data["value"]
        return {**result, "data": {**data, "value": {**value, "visual_selection":
            _chart_member_overview(value["visual_selection"], result["result_ref"] + "#/data/value/visual_selection")
        }}}
    if name == "analysis.measurement":
        return {
            **result,
            "data": {
                **data,
                "value": _measurement_view(data["value"], result["result_ref"] + "#/data/value"),
            },
        }
    # Only actual preparation envelopes carry this basis. Avoid traversing or
    # copying unrelated scientific tables and code artifacts on every tool call.
    if name not in {"evidence.result", "research.record.read"}:

        def preparation_basis_view(node, pointer):
            if not isinstance(node, dict):
                return node
            inputs = node.get("input")
            basis = inputs.get("operation_basis") if isinstance(inputs, dict) else None
            if not basis or "execution_input" not in inputs:
                return node
            return {
                **node,
                "input": {
                    **inputs,
                    "operation_basis": {
                        "reason": basis.get("reason", ""),
                        "read": {
                            "tool": "evidence.result",
                            "arguments": {
                                "result_ref": result["result_ref"]
                                + pointer
                                + "/input/operation_basis",
                            },
                        },
                    },
                },
            }

        projected = preparation_basis_view(data.get("value"), "#/data/value")
        if isinstance(projected, dict) and "preparation" in projected:
            projected = {
                **projected,
                "preparation": preparation_basis_view(
                    projected["preparation"],
                    "#/data/value/preparation",
                ),
            }
        if projected is not data.get("value"):
            data = {**data, "value": projected}
        if "preparation" in data:
            data = {
                **data,
                "preparation": preparation_basis_view(
                    data["preparation"],
                    "#/data/preparation",
                ),
            }
        result = {**result, "data": data}
    value = data.get("value", {})
    if name in _EXECUTION_RECEIPTS:
        return {
            **result,
            "data": {
                **data,
                "value": execution_receipt_view(value, result["result_ref"] + "#/data/value"),
            },
        }
    if name in {"research.record.save", "research.record.read"}:
        view = dict(value)
        details = {}
        operation = view.get("operation") or {}
        if operation.get("name") == "material_adoption_changed" and "readings" in operation:
            from grammosaic.research.memory_contracts import MATERIAL_ASPECTS

            readings = operation["readings"]
            before, after = readings["before"]["adoption"], readings["after"]["adoption"]
            # Adoption omits included_codes when there is no category restriction.
            before = {"included_codes": None, **before}
            after = {"included_codes": None, **after}
            changed = operation["changed_aspects"]
            view["operation"] = {
                **{key: item for key, item in operation.items() if key != "readings"},
                "changed_values": {
                    field: {"before": before[field], "after": after[field]} for field in changed
                },
                "unchanged_aspects": [field for field in MATERIAL_ASPECTS if field not in changed],
                "reading_note": "These are saved adoption changes, not recomputed sample counts "
                "or revised scientific conclusions. included_codes changes eligibility only; "
                "null means no category restriction and [] includes none. Category meanings "
                "and source missingness remain in the adopted definition and interpretations. "
                "Full before/after readings are available in detail_reads.",
            }
            details["operation.readings"] = evidence_read(
                result["result_ref"] + "#/data/value/operation/readings"
            )
        # text can carry an additional applicability explanation. Only identical
        # aliases may be collapsed; provenance and correction fields stay visible.
        if "content" in view and view.get("text") == view["content"]:
            view.pop("text")
        if name == "research.record.save" and "content" in view:
            view.pop("content")
            details["content"] = {
                "tool": "evidence.result",
                "arguments": {"result_ref": result["result_ref"] + "#/data/value/content"},
            }
        return {
            **{key: item for key, item in result.items() if key != "input"},
            "data": {**data, "value": view},
            "projection": "saved_record_receipt" if name.endswith("save") else "record_text",
            **({"citation_update": "Retire earlier current-claim citations to the superseded record. "
                                   "Use record_read for this revision when citing the updated finding."}
               if name.endswith("save") and value.get("supersedes") else {}),
            **({"detail_reads": details} if details else {}),
            "record_read": {
                "tool": "research.record.read",
                "arguments": {"record_id": value["id"]},
            },
            "activity_source": {"kind": "record", "id": value["id"]},
            **(
                {"activity_relation_basis": {"record_id": value["id"]}}
                if value.get("record_type") in {"finding", "reason", "expert_guidance"}
                else {}
            ),
        }
    if name in {"research.ask", "workspace.requirement.save", "workspace.requirement.remove"}:
        # The saved question/options or changed guidance are the receipt. Keep
        # their actual status and domain metadata, without echoing the command.
        result = {key: item for key, item in result.items() if key != "input"}
    if name == "workspace.requirement.save" and value.get("requirements"):
        # These pointers address the saved records themselves, including their selections.
        refs = {
            item["record_id"]: f"{result['result_ref']}#/data/value/requirements/{index}"
            for index, item in enumerate(value["requirements"])
            if item.get("record_id")
        }
        if refs:
            result["guidance_input_refs"] = refs
    out = None
    if name in {"code.execute", "code.read"}:
        # Execution is a receipt, not another copy of the files supplied to code.
        # Preserve errors immediately; stdout can contain entire printed datasets.
        view = dict(value)
        details = {}
        deferred_fields = (
            ("inputs", "input_manifest", "stdout", "code", "resolved_operation_basis")
            if name == "code.execute" or value.get("status") == "succeeded"
            else ("inputs", "input_manifest", "stdout", "resolved_operation_basis")
        )
        for field in deferred_fields:
            if field not in view:
                continue
            original = view.pop(field)
            if not original:
                view[field] = original
                continue
            details[field] = {
                "tool": "evidence.result",
                "arguments": {"result_ref": result["result_ref"] + "#/data/value/" + field},
            }
            if field == "stdout":
                details[field].update(characters=len(original), lines=len(original.splitlines()))
            elif field == "inputs":
                view["input_names"] = list(original)
            elif field == "input_manifest" and "input_names" not in view:
                view["input_names"] = [item["name"] for item in original]
        if name == "code.execute" and (result.get("input") or {}).get("code"):
            details["code"] = evidence_read(result["result_ref"] + "#/input/code")
        base = result["result_ref"] + "#/data/value"
        if "resolved_files" in view:
            view["resolved_files"] = [
                {
                    **{k: v for k, v in item.items() if k not in {"provenance", "layout", "read_examples"}},
                    **(
                        {
                            "source_table": {
                                key: item["provenance"][key]
                                for key in ("source", "table", "tables", "columns")
                                if key in item["provenance"]
                            }
                        }
                        if item.get("kind") == "source_table"
                        else {}
                    ),
                    **({"layout_read": evidence_read(base + f"/resolved_files/{i}/layout")}
                       if "layout" in item else {}),
                    **({"mount_again": {"kind": "run_input", "name": item["name"], "run_id": value["id"]}}
                       if value.get("id") and item.get("name") and item.get("sha256") else {}),
                    "file_read": evidence_read(base + f"/resolved_files/{i}"),
                    "provenance_read": evidence_read(base + f"/resolved_files/{i}/provenance"),
                }
                for i, item in enumerate(value["resolved_files"])
            ]
        return {
            **{key: item for key, item in result.items() if key != "input"},
            "data": {**data, "value": view},
            "projection": "code_execution_receipt",
            **(
                {"run_read": {"tool": "code.read", "arguments": {"run_id": value["id"]}}}
                if value.get("id") and "status" in value else {}
            ),
            **(
                {"artifact_reads": [
                    {
                        "tool": "code.artifact",
                        "arguments": {"run_id": value["id"], "name": item["name"]},
                    }
                    for item in value["artifacts"]
                ]}
                if value.get("id") and value.get("artifacts") else {}
            ),
            **({"figure_from_table": "Use chart.save with this run and saved CSV when the researcher needs to see a comparison or distribution. A lookup table alone needs no figure."}
               if name == "code.execute" and view.get("status") == "succeeded"
               and any(str(item.get("name", "")).lower().endswith(".csv") for item in view.get("artifacts", []))
               and not any(item.get("view") for item in view.get("artifacts", [])) else {}),
            **({"input_read": evidence_read(result["result_ref"] + "#/input")} if "input" in result else {}),
            "detail_reads": details,
            "reading_note": "Status, errors and output files are visible; stdout and input "
            "bodies remain saved and are not expanded here. Execution receipts do not echo "
            "the submitted script; use detail_reads for the script and full input manifest. "
            "Read a text log through its detail reference. "
            "For datasets or long structured output, pass the original reference directly "
            "to code.execute input_refs and compute the needed summary, without copying "
            "the full data through the conversation. Scientific choices are author declarations; "
            "an undeclared choice is not a verified choice. A successful exit is not a finding.",
        }
    if name == "exploration.compare":
        view = dict(value)
        base = result["result_ref"] + "#/data/value"
        for side in ("left", "right"):
            if isinstance(value.get(side), dict) and "columns" in value[side]:
                view[side] = {
                    **value[side],
                    "columns": [
                        _exploration_variable(column, base + f"/{side}/columns/{index}")
                        for index, column in enumerate(value[side]["columns"])
                    ],
                }
        return {
            **result,
            "data": {**data, "value": view},
            "projection": "sample_comparison",
            "reading_note": "Each side retains its adopted column meanings, scope, coverage "
            "and sample counts. Effective category rules apply later adopted declarations "
            "after the source reading; actual value validity is reported in counts and reasons. "
            "Full definitions, provenance and interpretation "
            "declarations are saved at each column's detail reads; column_read retrieves "
            "the complete original column. Comparison counts, weights and differences "
            "retain their original counting basis.",
        }
    if name == "exploration.read":
        from copy import deepcopy

        view = deepcopy(value)
        details = {}
        descriptive = view["descriptive"]
        for parent, field, pointer in (
            (view, "observations", "/observations"),
            (view.get("topology"), "roots", "/topology/roots"),
            (descriptive, "sample_sites", "/descriptive/sample_sites"),
            (descriptive, "common_member_keys", "/descriptive/common_member_keys"),
            (descriptive.get("pair"), "points", "/descriptive/pair/points"),
        ):
            if parent is not None and field in parent:
                rows = parent.pop(field)
                details[pointer] = {
                    "records": len(rows),
                    "tool": "evidence.result",
                    "arguments": {"result_ref": result["result_ref"] + "#/data/value" + pointer},
                }
        base = result["result_ref"] + "#/data/value"
        if "variables" in value:
            view["variables"] = [
                _exploration_variable(variable, base + f"/variables/{i}")
                for i, variable in enumerate(value["variables"])
            ]
        if len(view.get("variables", [])) > 1:
            for column in view["variables"]:
                column.pop("source_code_counts", None)
            for index, distribution in enumerate(descriptive.get("variables", [])):
                for field in ("categories", "histogram"):
                    if distribution.get(field):
                        distribution.pop(field)
                        distribution[field + "_read"] = evidence_read(
                            base + f"/descriptive/variables/{index}/{field}"
                        )
        if "cells" in (descriptive.get("pair") or {}):
            pointer = "/descriptive/pair/cells"
            details[pointer] = {
                "records": len(descriptive["pair"]["cells"]),
                **evidence_read(base + pointer),
            }
        # Composition rows enumerate the joint sample, not candidate availability.
        # Keep its extent and counting weights visible without repeating every
        # named family and Area. Explicit list reads remain exact saved evidence.
        for field, group_key in (("family_composition", "root"), ("area_composition", "area")):
            if field not in descriptive:
                continue
            rows = descriptive.pop(field)
            pointer = "/descriptive/" + field
            read = {"records": len(rows), **evidence_read(base + pointer)}
            details[pointer] = read
            named = [row for row in rows if row.get(group_key) is not None]
            unassigned = [row for row in rows if row.get(group_key) is None]
            summary = {
                "groups": len(rows),
                "named_groups": len(named),
                "named_units": sum(row["units"] for row in named),
                "unassigned_units": sum(row["units"] for row in unassigned),
                "rows_read": read,
            }
            units = sum(row["units"] for row in rows)
            largest_units = max((row["units"] for row in named), default=0)
            summary["largest_named_group_units"] = largest_units
            summary["largest_named_group_unit_share"] = largest_units / units if units else None
            if all("weight" in row for row in rows):
                summary["named_weight"] = sum(row["weight"] for row in named)
                summary["unassigned_weight"] = sum(row["weight"] for row in unassigned)
                weight = sum(row["weight"] for row in rows)
                largest_weight = max((row["weight"] for row in named), default=0)
                summary["largest_named_group_weight"] = largest_weight
                summary["largest_named_group_weight_share"] = (
                    largest_weight / weight if weight else None
                )
            descriptive[field + "_summary"] = summary
        # Overall missing patterns and category counts remain visible. Per-group
        # missingness cells are a separate reading from common-sample composition.
        for i, dimension in enumerate(descriptive.get("grouped_coverage", [])):
            if "rows" not in dimension:
                continue
            rows = dimension.pop("rows")
            pointer = f"/descriptive/grouped_coverage/{i}/rows"
            read = {
                "tool": "evidence.result",
                "arguments": {"result_ref": result["result_ref"] + "#/data/value" + pointer},
            }
            dimension["groups"] = len(rows)
            dimension["named_groups_with_common_units"] = sum(
                row["key"] is not None and row["common_count"] > 0 for row in rows
            )
            dimension["unassigned_common_units"] = sum(
                row["common_count"] for row in rows if row["key"] is None
            )
            dimension["rows_read"] = read
            details[pointer] = read
        return {
            **result,
            "data": {**data, "value": view},
            "projection": "descriptive_statistics",
            "detail_reads": details,
            "reading_note": "descriptive.sample_column_ids identifies the adopted columns required "
            "for this common descriptive sample; sample_variables retains source measurement IDs. "
            "Column summaries retain category labels, effective category rules and interpretation "
            "statements and limitations; later adopted rules replace earlier declarations for "
            "the same code; actual value validity is reported in counts and reasons. "
            "Joint readings link to marginal frequencies and histograms. Full definitions and interpretations remain "
            "at each column's detail reads; column_read retrieves the exact original column. "
            "Use column_id to distinguish readings and original object keys to count samples. "
            "pair.cells retains category numerators "
            "(weight) and row/column proportions. descriptive.basis, common_units and "
            "contribution_count state its units. family_composition_summary and "
            "area_composition_summary describe named and unassigned joint-sample membership "
            "and weights; largest named group shares divide by all composition units or weights, "
            "including unassigned, and unit and weight maxima may refer to different groups. "
            "rows_read retrieves every saved composition row. Family units count "
            "original languages when language columns are present, otherwise original societies; "
            "Area units count original societies. These are distinct from candidate availability "
            "in grouped_coverage. common_language_categories, when present, counts "
            "the saved codes once per original language in this joint sample and summarizes "
            "whether multiple observed codes coexist within named families. This is descriptive "
            "support, independent of any model event coding. If further within-family checks "
            "are needed, use mixed_family_roots to target query.family_roots or a calculation "
            "on saved sample inputs. grouped_coverage rows give "
            "availability and missingness by group, without code counts or within-group "
            "association estimates. Observations are a saved "
            "page: total/offset/limit/has_more retain "
            "its pagination, not a complete dataset. Read that page through detail_reads or "
            "request another page with exploration.read. Source chapter/wiki bodies, original "
            "members, topology roots and points remain readable at their references. Pass "
            "large detail references to code.execute input_refs for targeted summaries. This "
            "descriptive sample can differ from a model requiring additional covariates, "
            "classification or positions.",
        }
    if name == "evidence.result":
        from grammosaic.app.evidence.references import original_read

        requested = (result.get("input") or {}).get("result_ref", "")
        canonical, selected = original_read(requested, value)
        if canonical != requested:
            return compact(
                {**result, "input": {"result_ref": canonical}, "data": {"value": selected}},
                candidate_read=candidate_read, result_lookup=result_lookup,
            )
        if isinstance(value, dict) and value.get("tool") in {"literature.contents", "web.fetch"} and value.get("result_ref"):
            index = _saved_passage_index(value)
            if index is not None:
                return {**result, "data": {**data, "value": index}}
        reference = result.get("input", {}).get("result_ref", "")
        if result_lookup is not None and reference.partition("#")[2]:
            reading = _evidence_parent(reference, value, result_lookup)
            if reading is not None:
                selected, context = reading
                return {**result, "data": {**data, "value": selected}, **context}
        if _attachment_kind(value) in {"predictive", "reduction"}:
            return {**result, "data": {**data, "value": compact(value)}}
        # Rereading a saved collection gives a directory. Explicit definition
        # reads retain the measurement and its current semantic interpretation.
        definition_note = (
            "Read each selected definition_ref with evidence.result for the original "
            "definition, codes and source context."
        )
        if (
            isinstance(value, dict)
            and value.get("tool") == "variables.read"
            and value.get("result_ref")
        ):
            original = value["data"]
            summaries = _candidate_definition_summaries(
                original["items"], value["result_ref"] + "#/data/items", directory=True
            )
            return {
                **result,
                "data": {
                    **data,
                    "value": {**value, "data": {**original, "items": summaries}},
                    "reading_note": definition_note,
                },
            }
        items = value.get("items") if isinstance(value, dict) else value
        if (
            isinstance(items, list)
            and items
            and all(
                isinstance(item, dict) and {"measurement", "definition"} <= item.keys()
                for item in items
            )
        ):
            summaries = _candidate_definition_summaries(
                items, reference + "/items" if isinstance(value, dict) else reference, directory=True
            )
            view = {**value, "items": summaries} if isinstance(value, dict) else summaries
            return {
                **result,
                "data": {
                    **data,
                    "value": view,
                    "reading_note": definition_note,
                },
            }
        # A subtree read is still a scientific reading. Keep the same group
        # summary when groups are reached directly or inside another saved read;
        # explicit member/draw array reads retain their original values.
        if is_predictive_group(value):
            return {
                **result,
                "data": {**data, "value": predictive_group_summary(value, reference)},
            }
        if isinstance(value, list) and value and all(is_predictive_group(g) for g in value):
            dimensions = {}
            for group in value:
                dimension = group["dimension"]
                dimensions[dimension] = dimensions.get(dimension, 0) + 1
            return {
                **result,
                "data": {
                    **data,
                    "value": {
                        "group_count": len(value),
                        "dimensions": dimensions,
                        "groups": [
                            predictive_group_summary(group, reference + f"/{i}")
                            for i, group in enumerate(value)
                        ],
                    },
                },
            }
        if isinstance(value, dict) and value.get("version") == "relationship-result-view-v3":
            # The current evidence artifact saves this exact subtree at /data/value.
            # Anchor its reads there, including when it came from a comparison or
            # another evidence read rather than an analysis.result root.
            projected = compact(
                {
                    "tool": "analysis.result",
                    "status": "ok",
                    "result_ref": result["result_ref"],
                    "data": {"value": value},
                }
            )
            return {
                **result,
                "data": {**data, "value": projected["data"]},
                **{
                    key: projected[key]
                    for key in ("projection", "detail_reads", "reading_note", "source_reads")
                },
            }
    if "reading" in data and name not in {"workspace.plan.read", "workspace.plan.save"}:
        # Shared object reads and write receipts use the same domain directory.
        # Keep the original artifact addressable, including editable trial content.
        return {
            **result,
            "data": {
                "research" if name == "research.context" else "value": data["reading"],
                **compact_workspace(data, result["result_ref"]),
            },
            "projection": "research_object_directory",
            "expand": {
                "tool": "evidence.result",
                "arguments": {
                    "result_ref": result["result_ref"]
                    + ("#/data/value/research" if name == "research.context" else "#/data/value")
                },
            },
        }
    if name == "workspace.reference" and value.get("kind") in {"exploration", "visualization"}:
        members = value.get("members") or {}
        pattern = members.get("missing_pattern")
        if pattern:
            sample = members.get("sample") or value.get("sample") or {}
            return {
                **result,
                "data": {
                    "kind": value["kind"],
                    "selected_missing_pattern": pattern,
                    "unit": sample.get("missing_pattern_unit"),
                    "query_counts": {
                        k: sample[k] for k in ("candidate_units", "common_units") if k in sample
                    },
                    "columns": {
                        v.get("column_id") or v["variable_id"]: v.get("column_name")
                        or v.get("name")
                        for v in members["variables"]
                    },
                    "members_read": evidence_read(result["result_ref"] + "#/data/value/members"),
                },
            }
    if name == "workspace.reference" and value.get("kind") == "predictive":
        base = result["result_ref"] + "#/data/value/value"
        owned = predictive_overview(value["value"], base)
        captured = value["value"].get("value")
        selected = None
        if captured is not None:
            check_id = value.get("selected_check_id")
            if check_id is not None:
                index = next(
                    i
                    for i, item in enumerate(captured.get("checks", []))
                    if item["check_id"] == check_id
                )
                selected = {
                    **predictive_check_summary(
                        captured["checks"][index], base + f"/value/checks/{index}"
                    ),
                    "selection_kind": "check",
                }
            elif value.get("selected_group_index") is not None:
                index = value["selected_group_index"]
                group = captured["groups"][index]
                selected = {
                    "selection_kind": "group",
                    **{
                        k: v
                        for k, v in group.items()
                        if k
                        not in {
                            "language_object_keys",
                            "society_object_keys",
                            "contribution_indices",
                            "event_fraction",
                        }
                    },
                    "event_fraction": {
                        k: v for k, v in group["event_fraction"].items() if k != "draws"
                    },
                    "language_count": len(group["language_object_keys"]),
                    "society_count": len(group["society_object_keys"]),
                    "detail_read": {
                        "tool": "evidence.result",
                        "arguments": {"result_ref": base + f"/value/groups/{index}"},
                    },
                }
        return {
            **result,
            "data": {**data, "value": {**value, "value": owned, "selected": selected}},
        }
    if name == "workspace.reference" and value.get("kind") == "reduction":
        view, context = _reduction_view(value["value"], result["result_ref"] + "#/data/value/value")
        return {**result, "data": {"value": {**value, "value": view}}, **context}
    if name == "workspace.reference" and value.get("kind") in {"report", "comparison"}:
        return {
            **result,
            "data": {"value": {"kind": value["kind"], "request": value["request"]}},
            "expand": {
                "tool": "evidence.result",
                "arguments": {"result_ref": result["result_ref"] + "#/data/value"},
            },
        }
    if name == "workspace.reference" and value.get("kind") == "result":
        owned = value["value"]
        root = result["result_ref"] + "#/data/value"
        selection = {}
        index = value["request"].get("contrast_index")
        if index is not None:
            from grammosaic.assistant.workflows.result_reading import matched_probability_difference

            scientific = owned["value"]
            contrast = scientific["contrasts"][index]
            selection["contrast"] = {
                "value": contrast,
                "read": evidence_read(root + f"/value/value/contrasts/{index}"),
            }
            probabilities = (scientific.get("category_probabilities") or {}).get("result") or {}
            match = matched_probability_difference(probabilities, contrast["definition"])
            if match is not None:
                difference_index, difference = match
                path = "/value/value/category_probabilities/result/differences"
                selection["probability_difference"] = {
                    "value": difference,
                    "quantity_semantics": scientific.get("quantity_semantics", {}).get(
                        "category_probability_difference"
                    ),
                    "read": evidence_read(root + path + f"/{difference_index}"),
                }
        if value.get("family_comparison") is not None:
            selection["family_comparison"] = {
                "value": value["family_comparison"],
                "read": {
                    "tool": "evidence.result",
                    "arguments": {
                        "result_ref": root + "/family_comparison",
                    },
                },
            }
        if value.get("category_differences") is not None:
            scientific = owned["value"]
            variable_id = value["request"]["category_difference_selection"]["variable_id"]
            term = next(
                term for term in scientific["input"]["terms"] if term["variable_id"] == variable_id
            )
            labels = {level["code_id"]: level.get("label") or level["code_id"] for level in term["levels"]}
            selection["category_differences"] = {
                "variable_id": variable_id,
                "direction": "target (column) minus reference (row)",
                "unit": "probability difference (multiply by 100 for percentage points)",
                "interval": "pointwise 95% equal-tail posterior interval",
                "cells": [
                    {
                        "value": difference,
                        "reference_label": labels[difference["from_code_id"]],
                        "target_label": labels[difference["to_code_id"]],
                        "read": evidence_read(root + f"/category_differences/{index}"),
                    }
                    for index, difference in enumerate(value["category_differences"])
                ],
            }
        return {
            **result,
            "data": {
                "value": {
                    "kind": "result",
                    "request": value["request"],
                    "selection": selection,
                    "result_read": {
                        "tool": "analysis.result",
                        "arguments": {"result_id": owned["id"], "reading": "findings"},
                    },
                }
            },
            "expand": {"tool": "evidence.result", "arguments": {"result_ref": root}},
        }
    if name == "workspace.reference" and value.get("kind") == "code":
        run = value["value"]
        return {
            **result,
            "data": {
                "value": {
                    "kind": "code",
                    "request": value["request"],
                    "selection": value.get("selection"),
                    "visual_selection": _chart_member_overview(
                        value.get("visual_selection"), result["result_ref"] + "#/data/value/visual_selection"
                    ),
                    "execution": {key: run[key] for key in ("id", "title", "status", "artifacts")},
                }
            },
            "expand": {
                "tool": "evidence.result",
                "arguments": {"result_ref": result["result_ref"] + "#/data/value"},
            },
        }
    if name == "workspace.report.read":
        return report_feedback(result, value)
    if name == "workspace.reduction.read":
        view, context = _reduction_view(value, result["result_ref"] + "#/data/value")
        return {
            **result,
            "data": {**data, "value": view},
            "projection": "saved_reduction_overview",
            **context,
        }
    if name in {"workspace.plan.read", "workspace.plan.save"}:
        from grammosaic.research.reading import plan_overview

        part = result.get("input", {}).get("part", "overview")
        overview = plan_overview(value, data["reading"])
        selected = (
            {
                "plan": {key: value[key] for key in ("id", "title", "version")},
                "method": data["method"],
                "variables": overview["variables"],
                "scope": overview["scope"],
                "planned_outputs": overview["planned_outputs"],
            }
            if part == "method"
            else {"value": value}
            if part == "definition"
            else {"value": overview}
        )
        return {
            **result,
            "data": {
                **selected,
                "method_readiness": data["method_readiness"],
                "analysis": data.get("analysis"),
            },
            "projection": {"kind": "saved_plan_" + part},
            "expand": {
                "tool": "evidence.result",
                "arguments": {"result_ref": result["result_ref"] + "#/data/value"},
            },
        }
    if name in {"variables.keyword", "variables.semantic", "variables.source.search"}:
        return {
            **result,
            "data": {
                **data,
                "items": [
                    {
                        **item,
                        "card": candidate_card_summary(item["card"]),
                        "card_evidence_ref": result["result_ref"] + f"#/data/items/{index}/card",
                    }
                    for index, item in enumerate(data["items"])
                ],
                "reading_note": "Read card_evidence_ref with evidence.result or use variables.read "
                "for the original definition and codes before assessing a match. Read selectors "
                "open exact source sections directly. Default search ranks basic definitions. "
                "Full-source keyword matches are supplementary; check their applicability "
                "to the selected measurement before using them as evidence.",
            },
        }
    if (
        name == "workspace.transform.read"
        and result.get("input", {}).get("reading") == "comparison"
    ):
        return {
            **result,
            "data": {
                **data,
                "value": transform_comparison_view(value, result["result_ref"] + "#/data/value"),
            },
        }
    if name == "literature.contents" and isinstance(value.get("units"), list):
        return literature_units_view(result)
    if name == "literature.catalogue":
        return {**result, "data": literature_catalogue_view(result)}
    if name in {"literature.keyword", "literature.hybrid"}:
        return {**result, "data": literature_search_view(result)}
    if name == "variables.read" and data.get("items") and all(
        isinstance(item.get("definition"), dict) for item in data["items"]
    ):
        return {
            **result,
            "data": {
                **data,
                "items": _candidate_definition_summaries(data["items"], result["result_ref"] + "#/data/items"),
                "reading_note": "Use definition_ref for the original field and provenance. When field prose is absent, source_directory_read locates linked source sections. Verify coding scope there before interpreting examples or exclusions.",
            },
        }
    if (
        name == "evidence.result"
        and isinstance(value, dict)
        and value.get("tool")
        in {
            "analysis.model_comparison",
            "code.execute",
            "code.read",
            "variables.keyword",
            "variables.semantic",
            "research.memory",
            "research.record.save",
            "research.record.read",
            "research.ask",
            "evidence.result",
            "research.context",
            "workspace.read",
            "workspace.plan.read",
            "workspace.plan.save",
            "workspace.literature.add",
            "workspace.literature.remove",
            "workspace.bag.add",
            "workspace.bag.remove",
            "workspace.material.exclude",
            "workspace.material.rename",
            "workspace.exclusion.restore",
            "workspace.reduction.select",
            "workspace.requirement.save",
            "workspace.requirement.remove",
            "workspace.goal.save",
            "workspace.delegation.start",
            "workspace.proposal.resolve",
        }
        | _PARENT_READS
        and value.get("result_ref")
    ):
        return {
            **result,
            "data": {
                **data,
                "value": compact(value, candidate_read=candidate_read, result_lookup=result_lookup),
            },
        }
    elif (
        name == "evidence.result"
        and result.get("input", {}).get("result_ref", "").partition("#")[2] == "/data/value/facts"
        and isinstance(value, list)
    ):
        root = result["input"]["result_ref"].partition("#")[0]
        return {
            **result,
            "data": {
                **data,
                "value": [
                    {**fact, "id": root + "#/data/value" + fact["pointer"]} for fact in value
                ],
            },
        }
    elif name == "evidence.result" and candidate_read and isinstance(value, dict):
        if "measurement" in value and "card" in value:
            return {
                **result,
                "data": {
                    **data,
                    "value": candidate_card_view(value, result["result_ref"] + "#/data/value"),
                },
            }
        if {"parameter", "codes", "context"} <= value.keys():
            projected = candidate_card_view(
                {"card": value},
                result["result_ref"] + "#/data/value",
                card_reference=result["result_ref"] + "#/data/value",
            )
            return {
                **result,
                "data": {
                    **data,
                    "value": projected["card"],
                    "reading_note": projected["reading_note"],
                },
            }
    elif name == "research.memory":
        from grammosaic.assistant.tasks.memory import directory

        return {
            **result,
            "data": {
                **data,
                "value": {
                    "version": value.get("version"),
                    "entries": [
                        {**entry, "entry_read": result["result_ref"] + f"#/data/value/entries/{i}"}
                        for i, entry in enumerate(directory(value.get("entries", [])))
                    ],
                    "note": "Current shared judgments, not a tool log or authorization. "
                    "Status describes the judgment; applicability describes its relation to "
                    "this discussion. Read a record for current full text; entry_read preserves "
                    "this snapshot. Ordinary calls and candidate details remain in "
                    "research.history.",
                },
            },
        }
    elif name == "analysis.result":
        if data.get("findings") is not None:
            return {
                **result, "data": data["findings"], "binding": data["binding"],
                "full_result_read": {"tool": "analysis.result", "arguments": {
                    "result_id": data["binding"]["analysis_result"], "reading": "detail",
                }},
            }
        from grammosaic.assistant.workflows.result_reading import model_result

        view = model_result(value, result["result_ref"])
        detail_reads = {}
        base = result["result_ref"] + "#/data/value"

        def defer(parent, field, pointer, *, collection=list):
            if not isinstance(parent.get(field), collection):
                return
            reference = base + pointer
            parent[field] = {
                "state": "not_expanded",
                "records": len(parent[field]),
                "evidence_ref": reference,
            }
            detail_reads[pointer] = evidence_read(reference)

        frozen = view["input"]
        specification = frozen.get("specification")
        if specification is not None:
            # Result readers already have the outcome, bindings and resolved terms.
            frozen["specification"] = execution_receipt_view(
                {
                    key: specification[key]
                    for key in (
                        "observation_model",
                        "society_collection_id",
                        "scope",
                        "intercept_prior",
                        "parameters",
                        "family_heterogeneity",
                        "family_decomposition",
                    )
                    if key in specification
                },
                base + "/input/specification",
            )
            detail_reads["/input/specification"] = evidence_read(base + "/input/specification")
        for index, term in enumerate(frozen.get("terms", [])):
            pointer = f"/input/terms/{index}"
            if "levels" in term:
                term["levels"] = [
                    {key: level[key] for key in ("code_id", "label") if key in level}
                    for level in term["levels"]
                ]
                detail_reads[pointer + "/levels"] = evidence_read(base + pointer + "/levels")
            for support_index, support in enumerate(term.get("category_support", [])):
                defer(
                    support,
                    "contribution_indices",
                    pointer + f"/category_support/{support_index}/contribution_indices",
                )
            defer(
                term.get("centered_prior", {}), "covariance", pointer + "/centered_prior/covariance"
            )
            defer(term.get("distribution", {}), "points", pointer + "/distribution/points")

        # Point-level numerical arrays are original evidence, not useful default
        # overview context. Preserve their scope/count and exact expansion paths.
        for parent, field, pointer in (
            (view["input"], "planned_contrasts", "/input/planned_contrasts"),
            (view, "contrasts", "/contrasts"),
            (
                view["input"].get("design", {}),
                "fixed_part_prior_predictive",
                "/input/design/fixed_part_prior_predictive",
            ),
            (
                (view.get("ess") or {}).get("conditions", {}),
                "language_points",
                "/ess/conditions/language_points",
            ),
            (view.get("ess") or {}, "estimates", "/ess/estimates"),
            (view.get("ess") or {}, "parameter_estimates", "/ess/parameter_estimates"),
            (view.get("ess") or {}, "targets", "/ess/targets"),
        ):
            defer(parent, field, pointer)
        probabilities = (view.get("category_probabilities") or {}).get("result") or {}
        difference_pointer = "/category_probabilities/result/differences"
        differences = probabilities.get("differences")
        if isinstance(differences, list):
            defer(probabilities, "differences", difference_pointer)
            direction_fields = ["variable_id", "from_code_id", "to_code_id"]
            probabilities["differences"].update(
                direction_fields=direction_fields,
                directions=[[row[key] for key in direction_fields] for row in differences],
            )
        defer(
            probabilities,
            "provenance",
            "/category_probabilities/result/provenance",
            collection=dict,
        )
        for section, support_key in (
            ("categories", "observation_support"),
            ("continuous", "contrast_support"),
        ):
            for index, item in enumerate(probabilities.get(section, [])):
                support = item.get(support_key) or {}
                pointer = f"/category_probabilities/result/{section}/{index}"
                for group in ("by_family", "by_society_area"):
                    defer(support, group, f"{pointer}/{support_key}/{group}", collection=dict)
                if section == "continuous":
                    for field in ("points", "reference_language_keys"):
                        defer(item, field, pointer + "/" + field)
        _result_directories(view, result["result_ref"], detail_reads)
        heterogeneity = view.get("family_heterogeneity")
        if isinstance(heterogeneity, dict):
            defer(heterogeneity, "support", "/family_heterogeneity/support")
        # Keep ranks, parameter directions, scales and support limitations visible;
        # row matrices and member identities remain exact saved evidence on demand.
        for parent, pointer in (
            (
                view["input"].get("design", {}).get("family_decomposition"),
                "/input/design/family_decomposition",
            ),
            (
                (view.get("family_decomposition") or {}).get("support"),
                "/family_decomposition/support",
            ),
        ):
            if not isinstance(parent, dict):
                continue
            for field in (
                "between_values",
                "within_values",
                "language_values",
                "language_keys",
                "language_family_roots",
                "family_support",
            ):
                defer(parent, field, pointer + "/" + field)
        decomposition = view.get("family_decomposition")
        if isinstance(decomposition, dict):
            # The same joint estimates, directions and identification warnings
            # are already shown in decomposition_readout.contrast_readouts.
            # Keep one numeric representation and the exact saved array reader.
            defer(decomposition, "contrasts", "/family_decomposition/contrasts")
            defer(
                decomposition,
                "reference_language_keys",
                "/family_decomposition/reference_language_keys",
            )
        return {
            **result,
            "data": view,
            **({"binding": data["binding"]} if "binding" in data else {}),
            "projection": "analysis_result_overview",
            "detail_reads": detail_reads,
            "reading_note": "The overview shows endpoint probability summaries, diagnostics, "
            "and the adopted input's identity, sample, outcome and design. Use detail_reads for "
            "the full frozen specification, support, contrasts, probability differences, ESS "
            "and original facts with their citation IDs. Entries in differences.directions "
            "follow the original array order. Append the zero-based entry index to "
            "differences.evidence_ref to read the saved estimate for that direction. "
            "quantity_semantics defines the saved statistic, comparison direction, units "
            "and reference population; use the original collection pointers as code.execute "
            "input_refs instead of transcribing values into code. Native report figures "
            "derive their numerical captions from these same definitions. "
            "Unexpanded or unavailable estimates do not mean no association.",
            **(
                {
                    "method_read": {
                        "tool": "evidence.result",
                        "arguments": {"result_ref": result["result_ref"] + "#/data/method"},
                    }
                }
                if "method" in data
                else {}
            ),
            "source_reads": _analysis_source_reads(
                value["input"],
                data.get("binding", {}).get("analysis_input_job"),
                result_id=data.get("binding", {}).get("analysis_result"),
            ),
        }
    elif name == "analysis.plan":
        return {
            **result,
            "data": value,
            "method_read": {
                "tool": "evidence.result",
                "arguments": {"result_ref": result["result_ref"] + "#/data/method"},
            },
        }
    elif name in {"analysis.input", "analysis.support"}:
        from copy import deepcopy

        owned = deepcopy(value)
        view = owned["value"]
        detail_reads = {}

        def defer(parent, field, pointer):
            if not isinstance(parent, dict) or not isinstance(parent.get(field), list):
                return
            reference = result["result_ref"] + "#/data/value/value" + pointer
            parent[field] = {
                "state": "not_expanded",
                "records": len(parent[field]),
                "evidence_ref": reference,
            }
            detail_reads[pointer] = {
                "tool": "evidence.result",
                "arguments": {"result_ref": reference},
            }

        # Support decisions need the actual counts, ranks, priors and limitations,
        # not every row of the unchanged design or every possible contrast at once.
        # Keep the full original artifact; explicit detail reads return it unchanged.
        design = view.get("design")
        defer(design, "fixed_part_prior_predictive", "/design/fixed_part_prior_predictive")
        defer(view, "planned_contrasts", "/planned_contrasts")
        decomposition = design.get("family_decomposition") if isinstance(design, dict) else None
        for field in (
            "between_values",
            "within_values",
            "language_values",
            "language_keys",
            "language_family_roots",
            "family_support",
        ):
            defer(decomposition, field, "/design/family_decomposition/" + field)
        return {
            **result,
            "data": owned if name == "analysis.input" else {**data, "value": owned},
            "projection": "analysis_input_overview",
            "detail_reads": detail_reads,
            "source_reads": _analysis_source_reads(
                view,
                owned.get("job", {}).get("id"),
                preparation=owned.get("plan", {}).get("preparation"),
            )
            if name == "analysis.input"
            else {},
        }
    elif name in {"data.wide_summary", "data.availability", "inclusion.result"}:
        owned = dict(value)
        brief = dict(owned["value"])
        fields = {
            "data.wide_summary": ("family_languages", "area_societies"),
            "data.availability": ("pairs", "languages"),
            "inclusion.result": ("by_family", "by_area"),
        }[name]
        additional_reads = []
        for field in fields:
            if field in brief:
                records = brief.pop(field)
                additional_reads.append(
                    {
                        "content": field,
                        "records": len(records),
                        "tool": "evidence.result",
                        "arguments": {
                            "result_ref": result["result_ref"] + "#/data/value/value/" + field
                        },
                    }
                )
        if name == "data.availability":
            additional_reads.insert(
                0,
                {
                    "content": "Population counts by variable status and joint availability",
                    "tool": "data.wide_summary",
                    "arguments": result.get("input", {}),
                },
            )
        owned["value"] = brief
        return {**result, "data": owned, "additional_reads": additional_reads}
    elif name == "analysis.model_comparison":
        owned = dict(value)
        comparison = dict(owned["value"])
        detail_reads = {}
        for side in ("old", "new"):
            saved = comparison[side]
            overview = {
                k: v
                for k, v in saved.items()
                if k
                in {
                    "version",
                    "result_id",
                    "diagnostics",
                    "loo",
                    "parameters",
                    "read_only",
                    "new_calculation",
                    "authorization_record_matches_input",
                }
            }
            if "input" in saved:
                overview["input"] = {
                    k: v
                    for k, v in saved["input"].items()
                    if k
                    in {
                        "version",
                        "input_id",
                        "contract",
                        "specification",
                        "bindings",
                        "outcome",
                        "sample",
                        "limitations",
                    }
                }
            decomposition = saved.get("family_decomposition")
            if decomposition is not None:
                overview["family_decomposition"] = {
                    k: v
                    for k, v in decomposition.items()
                    if k not in {"support", "reference_language_keys"}
                }
                if "support" in decomposition:
                    overview["family_decomposition"]["support"] = {
                        k: v
                        for k, v in decomposition["support"].items()
                        if k
                        not in {
                            "between_values",
                            "within_values",
                            "language_values",
                            "language_keys",
                            "language_family_roots",
                            "family_support",
                        }
                    }
            comparison[side] = overview
            detail_reads[side] = {
                "tool": "evidence.result",
                "arguments": {"result_ref": result["result_ref"] + "#/data/value/value/" + side},
            }
        if "pointwise" in comparison:
            points = comparison.pop("pointwise")
            detail_reads["pointwise"] = {
                "records": len(points),
                "tool": "evidence.result",
                "arguments": {"result_ref": result["result_ref"] + "#/data/value/value/pointwise"},
            }
        owned["value"] = comparison
        return {**result, "data": {**data, "value": owned}, "detail_reads": detail_reads}
    elif name == "analysis.predictive":
        return {**result, "data": predictive_overview(value, result["result_ref"] + "#/data/value")}
    elif name == "literature.read":
        if value["source"].get("kind") == "web":
            return result
        content = value["content"]
        out = {
            "source": value["source"],
            "content": source_block(content) if "hit" not in content else source_context(content),
        }
    if out is None:
        return result
    return {
        **result,
        "data": out,
        "presentation": (
            "compact; omitted reading_span/chunks text requires expansion before reading"
            if name == "literature.read"
            else "compact; source/member fields omitted, no new selection or counts computed"
        ),
        "expand": {"tool": "evidence.result", "arguments": {"result_ref": result["result_ref"]}},
    }
