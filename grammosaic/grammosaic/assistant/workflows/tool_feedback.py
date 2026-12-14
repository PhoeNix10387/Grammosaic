"""Loss-explicit model-facing views; full authoritative results stay addressable by result_ref."""

from grammosaic.assistant.workflows.analysis_evidence import evidence_read
from grammosaic.assistant.workflows.code_feedback import chart_selection_reading
from grammosaic.assistant.workflows.literature_feedback import (
    literature_catalogue_view,
    document_directory,
    literature_reading,
    literature_search_view,
    search_passage,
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

from . import sample_validation_feedback
from .bulk_feedback import BULK_READS, bulk_feedback, bulk_parent
from .tabular_feedback import tabular_overview
from .code_feedback import code_run_feedback, code_target_reads
from .evidence_directory import attachment_kind
from .evidence_directory import evidence_reading as evidence_reading
from .model_feedback import (
    model_comparison_feedback,
    model_input_feedback,
    model_plan_feedback,
    model_result_feedback,
    model_sample_feedback,
)
from .operation_feedback import execution_receipt_view, transform_comparison_view
from .sample_feedback import (
    candidate_card_view,
    candidate_definition_summaries,
    exploration_feedback,
    sample_comparison_feedback,
    variable_search_feedback,
    variable_read_view,
)


def fields(value, *keys):
    return {key: value[key] for key in keys if key in value}


def review_feedback(result, *, result_lookup=None):
    """Scientific overview for the Reviewer. The saved receipt keeps its exact evidence."""
    if result.get("status") != "ok":
        return compact(result, candidate_read=True, result_lookup=result_lookup)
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
        view = compact(result, candidate_read=True, result_lookup=result_lookup)
        return fields(view, "tool", "status", "result_ref", "object_ref", "data")
    return {**fields(result, "tool", "status", "result_ref"), "data": overview}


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
_PARENT_READS = _EXECUTION_RECEIPTS | BULK_READS | sample_validation_feedback.READERS | {
    "exploration.missing_records",
    "code.read",
    "code.execute",
    "research.files",
    "code.artifact",
    "analysis.measurement",
    "workspace.transform.read",
    "literature.catalogue",
    "research.record.read",
    "research.record.save",
    "variables.source",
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
    from research_methods.method_references import method_references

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
    if method.get("algorithm") in {"pca", "mca", "famd"}:
        method["method_references"] = method_references(
            "factor-methods", *(["famd"] if method["algorithm"] == "famd" else [])
        )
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


def _saved_passage_index(original):
    """Locate text in the saved edition. Indices are local to this receipt."""
    page = (original.get("data") or {}).get("value") or {}
    name = original["tool"]
    if name == "web.fetch" and (page.get("locations") or any(
        len(s) > 3000 and "\n" in s.strip() for s in page.get("passages", [])
    )):
        return {**compact(original)["data"]["value"],
                "full_read_ref": original["result_ref"] + "#/data/value/passages"}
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
        "locate_text": {"tool": "evidence.find_passages", "result_ref": original["result_ref"]},
        **{k: page[k] for k in ("offset", "total", "reading_scope") if k in page},
        "full_read_ref": base,
        "reading_note": (
            "Index of saved text. Read first_text_ref for a passage, or append "
            f"{selector} to full_read_ref using an index between first and last. "
            "The full_read_ref itself returns the entire saved selection."
        ),
    }


def _evidence_parent(reference, raw_value, result_lookup, original=None):
    """Apply the original reader's view at named containers, keeping deep reads exact."""
    root, _, pointer = reference.partition("#")
    if not pointer:
        if isinstance(raw_value, dict) and (
            raw_value.get("tool") in _PARENT_READS | {"evidence.result"}
            or attachment_kind(raw_value) == "reduction"
        ):
            return compact(raw_value, result_lookup=result_lookup), {}
        return None
    original = original if original is not None else result_lookup(root)
    name = original["tool"]
    if name in {"analysis.result", "analysis.model_comparison", "workspace.reference"}:
        from grammosaic.research.quantity_readings import cited_quantities

        readings = cited_quantities(reference, original, pointer)
        if readings and (not isinstance(raw_value, dict) or "posterior" in raw_value
                         or raw_value.keys() <= {"mean", "median", "q025", "q975", "sd"}):
            return raw_value, {"quantity_readings": [q.model_dump(mode="json") for q in readings]}
    if name in sample_validation_feedback.READERS:
        view = sample_validation_feedback.detail_view(original["data"]["value"], pointer, root + "#/data/value")
        return (raw_value if view is None else view), {}
    if name == "exploration.missing_records":
        from .sample_feedback import missing_records_reading

        value = original["data"]["value"]
        if pointer in {"/data", "/data/value", "/data/value/members"}:
            view = missing_records_reading(value, root + "#/data/value")
            return ({"value": view} if pointer == "/data" else view), {}
        return raw_value, {}
    if name in {"workspace.reference", "workspace.visualization.read"}:
        value = (original.get("data") or {}).get("value") or {}
        if (isinstance(value, dict) and isinstance(value.get("members"), dict)
                and value["members"].get("missing_diagnosis")
                and pointer in {"/data", "/data/value", "/data/value/members"}):
            from .sample_feedback import selected_exploration_reading

            return selected_exploration_reading(value, root + "#/data/value/members"), {}
    if name in BULK_READS:
        return bulk_parent(name, original, pointer, raw_value, reference), {}
    if name in {"code.read", "code.execute"} and pointer.startswith("/data/value/"):
        return raw_value, {}
    if name == "variables.read" and pointer.startswith("/data/items/") and pointer[len("/data/items/"):].isdecimal():
        return raw_value, {"projection": "selected_measurement_definition"}
    if name == "analysis.measurement":
        if pointer in {"/data", "/data/value"}:
            view = _measurement_view(original["data"]["value"], root + "#/data/value")
            return ({**original["data"], "value": view} if pointer == "/data" else view), {}
        # A selected definition, derivation or array is an explicit exact read.
        return raw_value, {}
    if attachment_kind(original) == "reduction" and pointer in {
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
    if name in {"literature.read", "literature.web", "research.files"} and pointer in {"/data", "/data/value"}:
        if document_directory(original):
            view = compact(original)["data"]
            return (view if pointer == "/data" else view["value"]), {}
    if name in {"literature.contents", "web.fetch"} and pointer in {"/data", "/data/value"}:
        index = _saved_passage_index(original)
        if index is not None:
            return ({"value": index} if pointer == "/data" else index), {}

    if name in {"literature.keyword", "literature.hybrid"}:
        if pointer in {"/data", "/data/items"}:
            return literature_search_view(original), {}
        parts = pointer.split("/")
        if len(parts) == 4 and parts[1:3] == ["data", "items"] and parts[3].isdecimal():
            release = (original.get("resource_versions") or {}).get("literature")
            return search_passage(raw_value, reference, release=release), {"projection": "selected_search_passage"}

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
    predictive_reference = attachment_kind(original) == "predictive"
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
        if name == "analysis.predictive" and original["data"]["value"].get("edition"):
            base = "/original"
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
    plans, results = [], []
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
        original_jobs = plan.get("jobs", [])
        for job in original_jobs:
            entry = {
                **fields(job, "id", "revision", "kind", "status", "updated_at", "error",
                         "input_job_id", "input_id", "result_handle", "content_result_id"),
                "read": {"tool": "analysis.job", "arguments": {"job_id": job["id"]}},
            }
            if job.get("kind") == "run" and job.get("result_handle"):
                result = {
                    "plan_id": plan["id"],
                    "run_id": job["id"],
                    **fields(job, "revision", "input_job_id", "input_id", "content_result_id"),
                    "read": {
                        "tool": "analysis.result",
                        "arguments": {"result_id": job["result_handle"], "reading": "findings"},
                    },
                }
                if job.get("revision") == plan["revision"]:
                    result.update(fields(directory_plan, "title"))
                results.append(result)
                for key in ("input_job_id", "input_id", "content_result_id", "result_handle"):
                    entry.pop(key, None)
            jobs.append(entry)
        current_jobs = [job for job in original_jobs if job.get("revision") == plan["revision"]]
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
        **({"saved_results": results, "relationship_plans": plans} if "relationship_plans" in data else {}),
        **fields(data, "analyses", "reports", "visualizations"),
    }


def compact(result, *, candidate_read=False, result_lookup=None):
    name, data = result["tool"], result["data"]
    if name in {"code.workspace", "code.edit"}:
        return {key: value for key, value in result.items() if key != "input"}
    # Rejected reads carry public issues rather than the successful reader shape.
    if result.get("status") == "error" or data is None:
        return result
    if (
        name == "code.list"
        and result.get("status") == "no_matches"
        and (result.get("input") or {}).get("view") == "pairings"
    ):
        return {
            **result,
            "reading_note": (
                "No current pairing-table outputs were found. For frozen assignments mounted as "
                "inputs, use code.list(view='runs') to find a run, then code.read(run_id=...) "
                "to find its source-scoped assignment_read in resolved_files. Open that input "
                "with code.read(run_id=..., matching_file=...)."
            ),
        }
    if name == "evidence.sources" and data.get("items"):
        from grammosaic.assistant.workflows.literature_feedback import source_directory_view

        return {**result, "data": {"items": source_directory_view(data["items"])}}
    if name == "evidence.find_passages" and "matched_passages" in data["value"]:
        # Keep text next to its address. Handles are encoded in values, never in JSON keys.
        page = data["value"]
        hits = [
            {"source_ref": ref, "location": where,
             **({"text": page["original_text"][ref]} if "original_text" in page else {})}
            for ref, where in zip(page["matched_passages"], page["locations"], strict=True)
        ]
        info = {k: v for k, v in page.items() if k not in {"matched_passages", "locations", "original_text"}}
        return {**result, "data": {"value": {**info, "passages": hits}}}
    if name in sample_validation_feedback.READERS:
        view = sample_validation_feedback.overview(data["value"], result["result_ref"] + "#/data/value")
        return {**result, "data": {"value": view}}
    if name in BULK_READS:
        return bulk_feedback(result)
    if name == "exploration.missing_records":
        from .sample_feedback import missing_records_reading

        return {**result, "data": {"value": missing_records_reading(
            data["value"], result["result_ref"] + "#/data/value")}}
    if name == "code.artifact" and (data.get("value") or {}).get("visual_selection"):
        value = data["value"]
        table = tabular_overview(result) or value
        return {**result, "data": {**data, "value": {**table, "visual_selection":
            chart_selection_reading(value["visual_selection"], result["result_ref"] + "#/data/value/visual_selection",
                                    run_id=value.get("run_id"), artifact_name=value.get("name"))
        }}}
    if name in {"literature.contents", "literature.read", "research.files", "literature.web"}:
        directory = document_directory(result)
        if directory:
            page = data["value"]
            origin = (result.get("input") or {}).get("source_ref")
            if name == "literature.read" and origin and result_lookup:
                root, _, path = origin.partition("#")
                if path in {"", "/data/value", "/data/value/passages"} and page.get("source", {}).get("kind") == "web":
                    saved = result_lookup(root)
                    if saved and saved.get("tool") == "web.fetch":
                        view = compact(saved)["data"]["value"]
                        return {**result, "data": {"value": {**view, "source": page["source"], "reading": page.get("reading")}}}
            metadata = {k: page[k] for k in ("source", "reading", "total", "offset", "next_offset", "view",
                                              "file", "missing_page_count") if k in page}
            suffix = "/units" if name == "literature.contents" else ""
            if name in {"literature.read", "literature.web"}:
                content = page["content"]
                field = next(k for k in ("hit", "passages", "text", "content") if content.get(k))
                suffix = "/content/" + field
            if name == "research.files":
                suffix = "/items" if page.get("view") == "search" else "/text"
            return {**result, "data": {"value": {**metadata, **directory,
                    "full_read_ref": result["result_ref"] + "#/data/value" + suffix}}}
    if name in {"research.files", "code.artifact"}:
        table = tabular_overview(result)
        if table is not None:
            return {**result, "data": {**data, "value": table}}
    if name == "variables.source" and isinstance(data.get("items"), list):
        return {**result, "data": {**data, "items": [
            {**item, "source_ref": f"{result['result_ref']}#/data/items/{index}"}
            for index, item in enumerate(data["items"])
        ]}}
    if name == "web.fetch":
        page = data["value"]
        base = result["result_ref"] + "#/data/value"
        passages = page["passages"]
        from grammosaic.app.evidence.references import public_document_reading

        scope = page.get("reading_scope")
        if not scope:
            reading = public_document_reading(result, "")
            scope = "title_only" if reading and reading["reading"]["scope"] == "title_only" else "returned_page_text"
        overview = {"title": page["title"], "url": page["url"], "returned_text_ref": base + "/passages",
                    "reading_scope": scope, "passage_count": len(passages)}
        overview.update({k: page[k] for k in ("format", "page_count", "missing_text_pages", "sha256", "final_url") if k in page})
        if sum(map(len, passages)) <= 3000:
            overview["passages"] = [
                {"text": block, "passage_ref": f"{base}/passages/{index}",
                 **(page["locations"][index] if page.get("locations") else {})}
                for index, block in enumerate(passages)
            ]
        else:
            overview.update(document_directory(result) or {})
        return {**result, "data": {"value": overview}}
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
        code_reads = code_target_reads([*value.get("evidence_objects", []), *value.get("targets", [])])
        return {
            **{key: item for key, item in result.items() if key != "input"},
            "data": {**data, "value": view},
            "projection": "saved_record_receipt" if name.endswith("save") else "record_text",
            **({"detail_reads": details} if details else {}),
            **({"code_reads": code_reads} if code_reads else {}),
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
    if name == "workspace.path.read":
        nodes = [value.get("node") or {}, *value.get("nodes", [])]
        if reads := code_target_reads(node.get("target") or {} for node in nodes):
            return {**result, "code_reads": reads}
    if name == "code.read" and (
        value.get("matching_file") or value.get("input_file") or value.get("text_field")
    ):
        return result
    if name in {"code.execute", "code.read"}:
        return code_run_feedback(result, name, data, value)
    if name == "exploration.compare":
        return sample_comparison_feedback(result, data, value)
    if name == "exploration.read":
        return exploration_feedback(result, data, value)
    if name == "evidence.result":
        from grammosaic.app.evidence.references import resolve_reading_source

        requested = (result.get("input") or {}).get("result_ref", "")
        root, _, pointer = requested.partition("#")
        # Whole snapshots already contain the authorized source. A selected field
        # can only be interpreted using the identity of its stored parent.
        parent = None
        if not pointer and isinstance(value, dict) and value.get("result_ref") == root:
            parent = value
        elif pointer and result_lookup is not None:
            parent = result_lookup(root)
        reference = requested
        if not result.get("object_ref"):
            parent, reference, value = resolve_reading_source(parent, result_lookup, requested, value)
        if reference != requested:
            result = {**result, "input": {"result_ref": reference}, "data": {**data, "value": value}}
            data = result["data"]
        whole = not reference.partition("#")[2] and isinstance(value, dict) and value.get("result_ref") == reference
        if whole and value.get("tool") in {"literature.read", "literature.web", "research.files"} and document_directory(value):
            return {**result, "data": {**data, "value": compact(value)["data"]["value"]}}
        if whole and value.get("tool") in {"literature.contents", "web.fetch"}:
            index = _saved_passage_index(value)
            if index is not None:
                return {**result, "data": {**data, "value": index}}
        if result_lookup is not None and (reference.partition("#")[2] or reference != requested):
            reading = _evidence_parent(reference, value, result_lookup, parent)
            if reading is not None:
                selected, context = reading
                return {**result, "data": {**data, "value": selected}, **context}
        if whole and value.get("tool") in BULK_READS | sample_validation_feedback.READERS:
            return {**result, "data": {**data, "value": compact(value)}}
        if attachment_kind(value) in {"predictive", "reduction"}:
            return {**result, "data": {**data, "value": compact(value)}}
        # Rereading a saved collection gives a directory. Explicit definition
        # reads retain the measurement and its current semantic interpretation.
        definition_note = (
            "Read each selected definition_ref with evidence.result for the original "
            "definition, codes and source context."
        )
        if (
            whole and value.get("tool") == "variables.read"
        ):
            return {
                **result,
                "data": {
                    **data,
                    "value": {**value, "data": variable_read_view(value, directory=True)},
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
            summaries = candidate_definition_summaries(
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
        directory = compact_workspace(data, result["result_ref"])
        reading = data["reading"]
        if "analyses" in directory and directory["analyses"] == reading.get("analyses"):
            reading = {key: value for key, value in reading.items() if key != "analyses"}
        return {
            **result,
            "data": {
                **directory,
                "research" if name == "research.context" else "value": reading,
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
    if name == "workspace.reference" and value.get("kind") == "common_sample":
        from .object_facts import common_sample_locator

        located = common_sample_locator("exploration.sample", value["value"])
        focus = (value.get("request") or {}).get("sample_reading")
        if located and focus:
            located["sample_reading"] = focus
            if focus.get("member_index") is not None:
                located["members"] = value["value"].get("members")
        return {**result, "data": {"kind": "common_sample", "value": located},
                "original_read": evidence_read(result["result_ref"] + "#/data/value")}
    if name in {"workspace.reference", "workspace.visualization.read"} and value.get("kind") in {"exploration", "visualization"}:
        if value.get("members") is not None:
            from .sample_feedback import selected_exploration_reading

            return {
                **{key: item for key, item in result.items() if key != "input"},
                "data": {"kind": value["kind"], **fields(value, "analysis", "deliver"),
                         **selected_exploration_reading(value, result["result_ref"] + "#/data/value/members"),
                         **({"members_read": evidence_read(result["result_ref"] + "#/data/value/members")}
                            if not value["members"].get("missing_diagnosis") else {})},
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
    if name == "workspace.reference" and value.get("kind") == "report":
        view = report_feedback(result, value["value"], value_ref=result["result_ref"] + "#/data/value/value")
        return {**result, "data": {"value": {**value, "value": view["data"]["value"]}}}
    if name == "workspace.reference" and value.get("kind") == "comparison":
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
        if owned.get("scope") == "selection":
            from grammosaic.assistant.workflows.result_reading import selected_result_reading

            return {**{k: v for k, v in result.items() if k != "input"}, "data": {"value": {
                "kind": "result", "request": value["request"],
                "selection": selected_result_reading(value, root),
            }}}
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
            from grammosaic.assistant.workflows.result_reading import saved_quantity_semantics

            meaning = saved_quantity_semantics(scientific, (scientific.get("category_probabilities") or {}).get("result") or {})
            selection["category_differences"] = {
                "variable_id": variable_id,
                "direction": "target (column) minus reference (row)",
                "standardization": {
                    key: meaning.get("category_probability_difference", {}).get(key)
                    for key in ("aggregation", "reference_population", "direction", "display_unit", "display_multiplier")
                },
                "posterior_summary": meaning.get("posterior_summary"),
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
        execution = fields(run, "id", "title", "status", "artifacts")
        if name_selected := value["request"].get("artifact_name"):
            execution["artifacts"] = [
                fields(a, "name", "media_type", "size", "sha256")
                for a in run["artifacts"]
                if a["name"] == name_selected
            ]
        return {
            **result,
            "data": {
                "value": {
                    "kind": "code",
                    "request": value["request"],
                    "selection": value.get("selection"),
                    "visual_selection": chart_selection_reading(
                        value.get("visual_selection"),
                        result["result_ref"] + "#/data/value/visual_selection",
                        run_id=value["request"].get("run_id"),
                        artifact_name=value["request"].get("artifact_name"),
                    ),
                    "execution": execution,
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
                **({"preparation": overview["preparation"]} if part != "overview" else {}),
                "analysis": data.get("analysis"),
            },
            "projection": {"kind": "saved_plan_" + part},
            "expand": {
                "tool": "evidence.result",
                "arguments": {"result_ref": result["result_ref"] + "#/data/value"},
            },
        }
    if name in {"variables.keyword", "variables.semantic", "variables.source.search"}:
        return variable_search_feedback(result, data)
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
                **variable_read_view(result),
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
        return model_result_feedback(result, data, value)
    elif name == "analysis.plan":
        return model_plan_feedback(result, value)
    elif name in {"analysis.input", "analysis.support"}:
        return model_input_feedback(result, name, data, value)
    elif name in {"data.wide_summary", "data.availability", "inclusion.result"}:
        return model_sample_feedback(result, name, value)
    elif name == "analysis.model_comparison":
        return model_comparison_feedback(result, data, value)
    elif name == "analysis.predictive":
        return {**result, "data": predictive_overview(value, result["result_ref"] + "#/data/value")}
    elif name == "literature.read":
        if value["source"].get("kind") in {"web", "upload"}:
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
