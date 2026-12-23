"""Loss-explicit model-facing views; full authoritative results stay addressable by result_ref."""

from grammosaic.assistant.workflows.analysis_evidence import evidence_read
from grammosaic.assistant.workflows.code_feedback import chart_selection_reading
from grammosaic.assistant.workflows.literature_feedback import (
    document_directory,
    literature_catalogue_view,
    literature_reading,
    literature_search_view,
    literature_units_view,
    measurement_sources,
    passage_matches_view,
    search_passage,
    selected_wording,
    source_block,
    source_context,
)
from grammosaic.assistant.workflows.report_reading import report_feedback

from . import sample_validation_feedback
from .bulk_feedback import BULK_READS, bulk_feedback, bulk_parent
from .code_feedback import code_run_feedback, code_target_reads
from .evidence_directory import attachment_kind
from .evidence_directory import evidence_reading as evidence_reading
from .operation_feedback import transform_comparison_view
from .sample_feedback import (
    candidate_card_view,
    candidate_definition_summaries,
    exploration_feedback,
    sample_comparison_feedback,
    variable_read_view,
    variable_search_feedback,
)
from .tabular_feedback import tabular_overview


def fields(value, *keys):
    return {key: value[key] for key in keys if key in value}


def review_feedback(result, *, result_lookup=None):
    """Scientific overview for the Reviewer. The saved receipt keeps its exact evidence."""
    view = compact(result, candidate_read=True, result_lookup=result_lookup)
    return fields(view, "tool", "status", "result_ref", "object_ref", "data")


_PARENT_READS = (
    BULK_READS
    | sample_validation_feedback.READERS
    | {
        "exploration.missing_records",
        "code.read",
        "code.execute",
        "research.files",
        "code.artifact",
        "workspace.transform.read",
        "literature.catalogue",
        "research.record.read",
        "research.record.save",
        "variables.source",
        "exploration.read",
        "exploration.compare",
        "workspace.report.read",
        "workspace.reduction.read",
        "literature.keyword",
        "literature.hybrid",
    }
)
_INNER_OVERVIEW_PATHS = {
    "exploration.compare": {"/left", "/right"},
    "exploration.read": {
        "/descriptive",
        "/descriptive/pair",
        "/descriptive/grouped_coverage",
        "/topology",
    },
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
        **{k: page[k] for k in ("offset", "total", "next_offset", "reading_scope") if k in page},
        "full_read_ref": base,
        "reading_note": (
            "Index of saved text. Read first_text_ref for a passage, or append "
            f"{selector} to full_read_ref using an index between first and last. "
            "The full_read_ref itself returns the entire saved selection."
        ),
        **(selected_wording(page, original["result_ref"]) if field == "units" else {}),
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
    if name in {
        "code.artifact", "research.record.read", "research.record.save",
        "exploration.sample", "workspace.reference", "data.connections",
    }:
        from grammosaic.research.quantity_readings import cited_quantities

        readings = cited_quantities(reference, original, pointer)
        if readings and not isinstance(raw_value, (dict, list)):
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
    if name not in _PARENT_READS:
        return None
    path = pointer.removeprefix("/data/value")
    grouped_coverage = (
        name == "exploration.read" and path.rpartition("/")[0] == "/descriptive/grouped_coverage"
    )
    if (
        pointer not in {"/data", "/data/value"}
        and path not in _INNER_OVERVIEW_PATHS.get(name, ())
        and not grouped_coverage
    ):
        return None

    projected = compact(original)
    data = projected["data"]
    context = {key: item for key, item in projected.items() if key not in original}
    if pointer == "/data":
        return data, context
    if path.startswith("/value/") or path == "/value":
        owned = data["value"]
        context["owned_context"] = {key: item for key, item in owned.items() if key != "value"}
    value = data["value"]
    for key in path.split("/")[1:]:
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value, context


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
        return passage_matches_view(result)
    if name in sample_validation_feedback.READERS:
        view = sample_validation_feedback.overview(data["value"], result["result_ref"] + "#/data/value")
        return {**result, "data": {"value": view}}
    if name in BULK_READS:
        return bulk_feedback(result)
    if name == "exploration.missing_records":
        from .sample_feedback import missing_records_reading

        return {**result, "data": {"value": missing_records_reading(
            data["value"], result["result_ref"] + "#/data/value")}}
    if name == "code.artifact" and (data.get("value") or {}).get("array_bundle"):
        value = {key: v for key, v in data["value"].items() if key != "content"}
        value["full_read_ref"] = result["result_ref"] + "#/data/value/content"
        return {**result, "data": {**data, "value": value}}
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
            if name == "literature.contents":
                directory.update(selected_wording(page, result["result_ref"]))
            if name in {"literature.read", "literature.web"}:
                content = page["content"]
                field = next(k for k in ("hit", "passages", "text", "content") if content.get(k))
                suffix = "/content/" + field
            if name == "research.files":
                suffix = "/items" if page.get("view") == "search" else "/text"
                if (page.get("file") or {}).get("sha256"):
                    metadata["attach_ref"] = result["result_ref"] + "#/data/value/file"
            return {**result, "data": {"value": {**metadata, **directory,
                    "full_read_ref": result["result_ref"] + "#/data/value" + suffix}}}
    if name in {"research.files", "code.artifact"}:
        table = tabular_overview(result)
        if table is not None:
            return {**result, "data": {**data, "value": table}}
    if name == "measurement.read" and (data.get("value") or {}).get("publication"):
        from .literature_feedback import publication_view

        info = data["value"]
        return {**result, "data": {**data, "value": {
            **info, "publication": publication_view(info["publication"]),
        }}}
    if name == "variables.source" and isinstance(data.get("items"), list):
        return measurement_sources(result)
    if name == "web.fetch":
        from grammosaic.app.evidence.references import public_document_reading
        from grammosaic.research.passages import verification_only

        page = data["value"]
        if verification_only(page):
            return {**result, "data": {"value": {
                "url": page["url"], "reading_scope": "browser_challenge", "passage_count": 0,
            }}}
        base = result["result_ref"] + "#/data/value"
        passages = page["passages"]

        scope = page.get("reading_scope")
        if not scope:
            reading = public_document_reading(result, "")
            scope = "title_only" if reading and reading["reading"]["scope"] == "title_only" else "returned_page_text"
        overview = {"title": page["title"], "url": page["url"], "returned_text_ref": base + "/passages",
                    "reading_scope": scope, "passage_count": len(passages)}
        overview.update({k: page[k] for k in ("format", "page_count", "missing_text_pages", "sha256", "final_url") if k in page})
        if links := page.get("data_links"):
            overview.update(data_links=links[:12], data_links_total=len(links),
                            data_links_ref=base + "/data_links")
            if page.get("next_page"):
                overview["next_page"] = page["next_page"]
        if page.get("format") == "json":
            # File names and links are leads. No listed dataset has been read yet.
            overview.pop("returned_text_ref")
            overview["metadata_ref"] = base + "/metadata"
            return {**result, "data": {"value": overview}}
        if sum(map(len, passages)) <= 3000:
            overview["passages"] = [
                {"text": block, "passage_ref": f"{base}/passages/{index}",
                 **(page["locations"][index] if page.get("locations") else {})}
                for index, block in enumerate(passages)
            ]
        else:
            overview.update(document_directory(result) or {})
        return {**result, "data": {"value": overview}}
    value = data.get("value", {})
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
        if attachment_kind(value) == "reduction":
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
    if "reading" in data:
        # Shared object reads and write receipts use the same domain directory.
        # Keep the original artifact addressable, including editable trial content.
        directory = fields(data, "analyses", "reports", "visualizations")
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
    if name == "workspace.reference" and value.get("kind") == "upload":
        from .object_facts import compact_table, upload_access

        item = value["value"]
        request = value["request"]
        view = {**value, **upload_access(item, request)}
        if header := value.get("header"):
            columns = header["columns"]
            if not compact_table([columns]):
                view["header"] = {
                    **fields(header, "format", "encoding"),
                    "column_count": len(columns),
                    "columns_read": evidence_read(
                        result["result_ref"] + "#/data/value/header/columns"
                    ),
                }
        return {**{k: v for k, v in result.items() if k != "input"}, "data": {"value": view}}
    if name == "workspace.reference" and value.get("kind") == "common_sample":
        from .object_facts import cell_actions, common_sample_locator

        located = common_sample_locator("exploration.sample", value["value"])
        focus = (value.get("request") or {}).get("sample_reading")
        if located and focus:
            located["sample_reading"] = focus
            if focus.get("member_index") is not None:
                located["members"] = value["value"].get("members")
        return {
            **result,
            "data": {"kind": "common_sample", "value": located},
            **cell_actions(located, result["result_ref"] + "#/data/value/value"),
            "original_read": evidence_read(result["result_ref"] + "#/data/value"),
        }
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
    if name == "workspace.reference" and value.get("kind") == "reduction":
        view, context = _reduction_view(value["value"], result["result_ref"] + "#/data/value/value")
        return {**result, "data": {"value": {**value, "value": view}}, **context}
    if name == "workspace.reference" and value.get("kind") == "report":
        view = report_feedback(result, value["value"], value_ref=result["result_ref"] + "#/data/value/value")
        return {**result, "data": {"value": {**value, "value": view["data"]["value"]}}}
    if name == "workspace.reference" and value.get("kind") == "code":
        run = value["value"]
        execution = fields(run, "id", "title", "status", "artifacts")
        access = {}
        if name_selected := value["request"].get("artifact_name"):
            execution["artifacts"] = [
                fields(a, "name", "media_type", "size", "sha256")
                for a in run["artifacts"]
                if a["name"] == name_selected
            ]
            if execution["artifacts"] and not value.get("visual_selection"):
                from .object_facts import artifact_access

                access = artifact_access(
                    value["request"]["run_id"], name_selected, value["request"].get("row_indices")
                )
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
                        member_focus=value["request"].get("member_focus"),
                    ),
                    "execution": execution,
                    **access,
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
                "reading_note": "Use definition_ref for the field and provenance. A publication locates the original table and scoped sections. Read the relevant wording before relying on coding rules or exceptions.",
            },
        }
    if (
        name == "evidence.result"
        and isinstance(value, dict)
        and value.get("tool")
        in {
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
            "workspace.literature.add",
            "workspace.literature.remove",
            "workspace.bag.add",
            "workspace.bag.remove",
            "workspace.material.exclude",
            "workspace.material.rename",
            "workspace.exclusion.restore",
            "materials.reduction.select",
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
