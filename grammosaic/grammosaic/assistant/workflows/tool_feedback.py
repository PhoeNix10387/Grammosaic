"""Loss-explicit model-facing views; full authoritative results stay addressable by result_ref."""

import json
import re

from research_literature.reading.chunks import navigation_kind

from grammosaic.assistant.tools.types import CODE_WRITES
from grammosaic.assistant.workflows.analysis_evidence import evidence_read
from grammosaic.assistant.workflows.code_feedback import chart_selection_reading
from grammosaic.assistant.workflows.literature_feedback import (
    citation_preview,
    document_directory,
    literature_catalogue_view,
    literature_reading,
    literature_search_view,
    literature_units_view,
    measurement_sources,
    passage_matches_view,
    pdf_layout_info,
    search_passage,
    selected_wording,
    source_block,
    source_context,
)
from grammosaic.assistant.workflows.report_reading import report_feedback

from . import sample_validation_feedback
from .bulk_feedback import BULK_READS, bulk_feedback, bulk_parent
from .code_feedback import (
    artifact_text_overview,
    code_run_feedback,
    code_target_reads,
    trace_selection,
)
from .evidence_directory import attachment_kind
from .evidence_directory import evidence_reading as evidence_reading
from .object_facts import frozen_sample_read
from .operation_feedback import transform_comparison_view
from .sample_feedback import (
    candidate_card_view,
    candidate_definition_summaries,
    exploration_feedback,
    matrix_location,
    sample_comparison_feedback,
    variable_read_view,
    variable_search_feedback,
)
from .tabular_feedback import compact_table, tabular_overview, uploaded_page

# Allow room for the envelope in a 1,048,576-character CLI turn. An explicit
# content reference is independent of the much smaller default preview.
_EXPLICIT_CONTENT_LIMIT = 1_000_000


def fields(value, *keys):
    return {key: value[key] for key in keys if key in value}


_PARENT_READS = (
    BULK_READS
    | sample_validation_feedback.READERS
    | {
        "exploration.missing_records",
        "code.read",
        "code.execute",
        "research.files",
        "research.review",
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
_VARIABLE_SEARCHES = {"variables.keyword", "variables.semantic", "variables.source.search"}
_WHOLE_READS = _PARENT_READS | _VARIABLE_SEARCHES | {
    "research.memory",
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
_DEFINITION_NOTE = (
    "Read each selected definition_ref with evidence.result for the original "
    "definition, codes and source context."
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


def _judgment_feedback(receipt):
    """Keep each original with the finding it supports, including an unlinked table."""
    from grammosaic.research.cited_objects import original_reader

    from .object_facts import large_table_position

    data = receipt["data"]
    view = data["judgments"]
    answers = []
    for index, answer in enumerate(view["answers"]):
        targets = answer.get("evidence")
        objections = answer.get("record_objections")
        if not targets and not answer.get("evidence_roles") and not objections:
            answers.append(answer)
            continue
        shown = {k: v for k, v in answer.items() if k != "evidence"}
        root = f"{receipt['result_ref']}#/data/judgments/answers/{index}"
        # Reopen a long selection at its exact position in this immutable receipt.
        # Dropping the rows from an artifact reader would change the comparison.
        if targets:
            shown["evidence_reads"] = [
                evidence_read(f"{root}/evidence/{i}") if large_table_position(t)
                else original_reader(t)
                for i, t in enumerate(targets)
            ]
        if objections:
            shown["record_objections"] = [
                {**item, "read": {
                    "tool": "research.record.read", "arguments": {"record_id": item["record_id"]}
                }}
                for item in objections
            ]
        if roles := answer.get("evidence_roles"):
            shown["evidence_roles"] = [
                {
                    **{k: v for k, v in item.items() if k != "source"},
                    "read": evidence_read(f"{root}/evidence_roles/{i}/source")
                    if large_table_position(item["source"]) else original_reader(item["source"]),
                }
                for i, item in enumerate(roles)
            ]
        answers.append(shown)
    return {**receipt, "data": {**data, "judgments": {**view, "answers": answers}}}


def _inquiry_feedback(receipt):
    """Question uses retain their issued reader even when the case list is very large."""
    from grammosaic.assistant.tasks.discussion_scope import analysis_use

    from .object_facts import large_table_position

    def project(item, path):
        content = item.get("content") or {}
        if content.get("kind") != "question" or not content.get("uses"):
            return item
        uses = [
            analysis_use(use, item["id"], item["version"], index, include_short=True)
            for index, use in enumerate(content["uses"])
        ]
        if uses == content["uses"]:
            return item
        return {
            **item,
            "content": {**content, "uses": uses},
            "uses_read": evidence_read(path + "/content/uses"),
        }

    data, base = receipt["data"], receipt["result_ref"] + "#/data"
    if receipt["tool"] == "workspace.inquiry.save":
        value = project(data["value"], base + "/value")
        if value is data["value"]:
            return receipt
        return {
            **{k: v for k, v in receipt.items() if k != "input"},
            "data": {**data, "value": value},
        }
    inquiry = dict(data["inquiry"])
    for key in ("items", "findings"):
        if not inquiry.get(key):
            continue
        rows = []
        for index, item in enumerate(inquiry[key]):
            path = f"{base}/inquiry/{key}/{index}"
            if key == "items":
                item = project(item, path)
            elif any(large_table_position(t) for t in item.get("readings", [])):
                item = {
                    **{k: v for k, v in item.items() if k != "readings"},
                    "readings_read": evidence_read(path + "/readings"),
                }
            rows.append(item)
        inquiry[key] = rows
    return {**receipt, "data": {**data, "inquiry": inquiry}}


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
            is_text = bool(item.get("text")) and not navigation_kind(item)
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


def _evidence_parent(reference, raw_value, original, code_writes):
    """Apply the original reader's view at named containers, keeping deep reads exact."""
    root, _, pointer = reference.partition("#")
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
        view = sample_validation_feedback.detail_view(
            original["data"]["value"], pointer, root + "#/data/value"
        )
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
    if name == "research.files" and pointer == "/data/value/rows" and isinstance(raw_value, list):
        return uploaded_page(original, reference)
    if (name == "code.artifact" and pointer == "/data/value/content"
            and isinstance(raw_value, str)):
        # Drawing commands and CSV cells can grow considerably when JSON-escaped.
        if (
            len(raw_value) <= _EXPLICIT_CONTENT_LIMIT
            and len(json.dumps(raw_value, ensure_ascii=False)) <= _EXPLICIT_CONTENT_LIMIT
        ):
            return raw_value, {}
        view = compact(original)["data"]["value"]
        if "content" not in view:
            return view, {"projection": "artifact_overview"}
    if name in {"code.read", "code.execute"} and pointer.startswith("/data/value/"):
        return raw_value, {}
    if name == "variables.read" and re.fullmatch(r"/data/items/[0-9]+", pointer):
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
    if (
        name in {"literature.read", "literature.web", "research.files"}
        and pointer in {"/data", "/data/value"}
        and document_directory(original)
    ):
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
            passage = search_passage(raw_value, reference, release=release)
            scope = "citation_only" if passage.get("navigation") else "selected_search_passage"
            return passage, {"projection": scope}

    if name == "literature.catalogue" and pointer in {"/data", "/data/items"}:
        # Collection reads retain their semantic view; selected item paths stay exact.
        projected = literature_catalogue_view(original, all_items=pointer == "/data/items")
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

    projected = compact(original, code_writes=code_writes)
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


def _evidence_feedback(result, *, candidate_read, result_lookup, code_writes):
    """Select a view by the issuing reader and original location, never by payload keys."""
    from grammosaic.research.evidence_readings import resolve_reading_source

    requested = result.get("object_ref") or (result.get("input") or {}).get("result_ref")
    if not requested:
        return result
    data = result["data"]
    value = data["value"]
    root, _, pointer = requested.partition("#")
    if pointer:
        parent = result_lookup(root) if result_lookup else None
    else:
        # A whole receipt is already authorized. Do not load it a second time.
        parent = value if isinstance(value, dict) and value.get("result_ref") == root else None
    reference = requested
    if not result.get("object_ref"):
        parent, reference, value = resolve_reading_source(parent, result_lookup, requested, value)
    if reference != requested:
        data = {**data, "value": value}
        result = {**result, "input": {"result_ref": reference}, "data": data}

    root, _, pointer = reference.partition("#")
    if not parent or parent.get("result_ref") != root or parent.get("status") != "ok":
        return result
    tool = parent["tool"]
    if source := frozen_sample_read(parent, pointer):
        # A scalar has no coordinates of its own. Carry only the authorized
        # parent identity, never the question's mutable choice or the full page.
        result = {**result, "frozen_sample": source}

    def reading(selected, **details):
        return {**result, "data": {**data, "value": selected, **details}}

    if tool == "literature.read" and pointer in {"", "/data", "/data/value", "/data/value/content"}:
        content = parent["data"]["value"].get("content")
        if isinstance(content, dict) and "locations" in content and "passages" in content:
            view = compact(parent)["data"]
            if pointer == "/data":
                return reading(view)
            page = view["value"]
            return reading(page.get("content", page) if pointer == "/data/value/content" else page)

    if not pointer:
        if tool in {"literature.read", "literature.web", "research.files"} and document_directory(
            parent
        ):
            return reading(compact(parent)["data"]["value"])
        if tool in {"literature.contents", "web.fetch"}:
            index = _saved_passage_index(parent)
            if index is not None:
                return reading(index)
        if tool == "variables.read":
            return reading(
                {**parent, "data": variable_read_view(parent, directory=True)},
                reading_note=_DEFINITION_NOTE,
            )
        if tool in _WHOLE_READS or attachment_kind(parent) == "reduction":
            return reading(
                compact(
                    parent, candidate_read=candidate_read, result_lookup=result_lookup,
                    code_writes=code_writes,
                )
            )
        return result

    if tool == "variables.read" and pointer in {"/data", "/data/items"}:
        items = value["items"] if pointer == "/data" else value
        summaries = candidate_definition_summaries(items, root + "#/data/items", directory=True)
        selected = {**value, "items": summaries} if pointer == "/data" else summaries
        return reading(selected, reading_note=_DEFINITION_NOTE)
    if candidate_read and tool in _VARIABLE_SEARCHES and isinstance(value, dict):
        if re.fullmatch(r"/data/items/[0-9]+", pointer) and isinstance(value.get("card"), dict):
            return reading(candidate_card_view(value, reference))
        if re.fullmatch(r"/data/items/[0-9]+/card", pointer) and {
            "parameter", "codes", "context"
        } <= value.keys():
            projected = candidate_card_view({"card": value}, reference, card_reference=reference)
            return reading(projected["card"], reading_note=projected["reading_note"])
    if tool == "analysis.result" and pointer == "/data/value/facts":
        # Archived analysis observations carry fact addresses relative to the result.
        return reading([{**fact, "id": root + "#/data/value" + fact["pointer"]} for fact in value])

    view = _evidence_parent(reference, value, parent, code_writes)
    if view is None:
        return result
    selected, context = view
    # The source reader establishes which directories in this projection the host
    # authored. A raw fragment never establishes that by containing a "tool" key.
    if selected is not value:
        context = {**context, "reading_tool": tool}
    return {**reading(selected), **context}


def _member_list_hint(snapshot, result_ref):
    request = snapshot.get("request") or {}
    if snapshot["kind"] == "exploration":
        if not request.get("common_sample_ref") or not request.get("object_keys"):
            return {}
        intersection = ""
    elif snapshot["kind"] == "code":
        marks = (snapshot.get("visual_selection") or {}).get("items", [])
        if not any(
            source.get("sample_members")
            and (source.get("language_key_column") or source.get("society_key_column"))
            for mark in marks for source in mark["sources"]
        ):
            return {}
        intersection = " For intersections, set command.alongside_ref to the other result_ref."
    else:
        return {}
    return {
        "reuse_selection": (
            "To keep these originals across measurements, use exploration.lists.save with "
            f"command.source_ref={result_ref} and command.title.{intersection} "
            "Pass the saved ref as query.member_list_ref in exploration.read."
        )
    }


def _selected_table_feedback(result, table):
    """Link projections to immutable receipt coordinates, including when rows are deferred."""
    value = result["data"].get("value") or {}
    rows = (value.get("selection") or {}).get("row_indices")
    if result["tool"] == "code.artifact" and rows and not compact_table(rows):
        root = result["result_ref"]
        mount = table.get("selected_file") or {}
        if (
            mount.get("kind") == "artifact" and mount.get("run_id") == table.get("run_id")
            and mount.get("artifact_name") == table.get("name") and mount.get("row_indices") == rows
        ):
            selector = {"selection_ref": root + "#/data/value/selection/row_indices"}
            table = {**table, "selected_file": {**mount, "row_indices": selector}}
            basis = table.get("basis_read") or {}
            args = basis.get("arguments") or {}
            target = args.get("target") or {}
            if (
                "rows" not in table["selection"] and target.get("kind") == "code"
                and target.get("id") == table["run_id"]
                and target.get("artifact_name") == table["name"]
                and target.get("row_indices") == rows
            ):
                table["basis_read"] = {
                    **basis, "arguments": {**args, "target": {
                        "selection_ref": root + "#/data/value/basis_read/arguments/target"
                    }},
                }
        if (result.get("input") or {}).get("row_indices") == rows:
            result = {k: v for k, v in result.items() if k != "input"}
            result["input_read"] = evidence_read(root + "#/input")
    return {**result, "data": {**result["data"], "value": table}}


def _review_feedback(result):
    """Keep dissent and its anchors together. Reopen the separate computation on demand."""
    value = result["data"]["value"]
    root = result["result_ref"]
    view = fields(value, "mode", "scope", "assessment")
    view["sources"] = [
        fields(source, "id", "result_ref", "scope", "truncated", "same_original_bytes_as")
        for source in value["sources"]
    ]
    if run := value.get("calculation"):
        view["calculation"] = {
            **fields(
                run, "language", "status", "returncode", "stdout_truncated", "stderr_truncated"
            ),
            "read": evidence_read(root + "#/data/value/calculation"),
        }
    return {
        **{k: v for k, v in result.items() if k != "input"},
        "data": {**result["data"], "value": view},
        "input_read": evidence_read(root + "#/input"),
    }


def compact(result, *, candidate_read=False, result_lookup=None, code_writes=CODE_WRITES):
    name, data = result["tool"], result["data"]
    if name in {"project.edit", "project.inspect"} and result.get("status") == "ok":
        # A patch or a search term may itself contain a long program. Reopen its
        # saved input on demand, never echo it beside the new revision or matches.
        return {key: value for key, value in result.items() if key != "input"}
    if name in {"code.workspace", "code.edit"}:
        if "code.execute" not in code_writes and (value := (data or {}).get("value")):
            def without_execution(item):
                return {key: value for key, value in item.items() if key != "execute"}

            view = without_execution(value)
            if view.get("working_runs"):
                view["working_runs"] = [without_execution(item) for item in view["working_runs"]]
            result = {**result, "data": {**data, "value": view}}
        return {key: value for key, value in result.items() if key != "input"}
    # Rejected reads carry public issues rather than the successful reader shape.
    if result.get("status") == "error" or data is None:
        return result
    if name == "research.review" and result.get("result_ref") and data.get("value"):
        return _review_feedback(result)
    if name == "workspace.read" and data.get("evidence") and result.get("result_ref"):
        return trace_selection(result, code_writes=code_writes)
    if name == "workspace.read" and data.get("judgments") and result.get("result_ref"):
        return _judgment_feedback(result)
    if result.get("result_ref") and (
        (name == "workspace.read" and data.get("inquiry"))
        or (name == "workspace.inquiry.save" and data.get("value"))
    ):
        return _inquiry_feedback(result)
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
        view = sample_validation_feedback.overview(
            data["value"], result["result_ref"] + "#/data/value"
        )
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
            chart_selection_reading(
                value["visual_selection"],
                result["result_ref"] + "#/data/value/visual_selection",
                run_id=value.get("run_id"), artifact_name=value.get("name"),
            )
        }}}
    if name == "research.files" and (page := data.get("value")) and page.get("project"):
        from grammosaic.assistant.project_readings import directory_page

        view = directory_page(page) if "members" in page else page
        if "code.execute" not in code_writes:
            view = {key: value for key, value in view.items() if key != "complete_file"}
        return {**{k: v for k, v in result.items() if k != "input"}, "data": {"value": view}}
    if name in {"literature.contents", "literature.read", "research.files", "literature.web"}:
        directory = document_directory(result)
        if directory:
            page = data["value"]
            origin = (result.get("input") or {}).get("source_ref")
            if name == "literature.read" and origin and result_lookup:
                root, _, path = origin.partition("#")
                if (
                    path in {"", "/data/value", "/data/value/passages"}
                    and page.get("source", {}).get("kind") == "web"
                ):
                    saved = result_lookup(root)
                    if saved and saved.get("tool") == "web.fetch":
                        view = compact(saved)["data"]["value"]
                        return {**result, "data": {"value": {
                            **view, "source": page["source"], "reading": page.get("reading")
                        }}}
            metadata = {k: page[k] for k in (
                "source", "reading", "total", "offset", "next_offset", "view",
                "file", "missing_page_count", "visual_gap",
            ) if k in page}
            suffix = "/units" if name == "literature.contents" else ""
            if name == "literature.contents":
                directory.update(selected_wording(page, result["result_ref"]))
            if name in {"literature.read", "literature.web"}:
                content = page["content"]
                field = next(k for k in ("hit", "passages", "text", "content") if content.get(k))
                suffix = "/content/" + field
            if name == "research.files":
                suffix = "/items" if page.get("view") == "search" else "/text"
                metadata.update(pdf_layout_info(page, result["result_ref"]))
                if (page.get("file") or {}).get("sha256"):
                    metadata["attach_ref"] = result["result_ref"] + "#/data/value/file"
            return {**result, "data": {"value": {**metadata, **directory,
                    "full_read_ref": result["result_ref"] + "#/data/value" + suffix}}}
        if name == "literature.read":
            page = data["value"]
            content = page.get("content")
            if isinstance(content, dict) and "locations" in content and "passages" in content:
                shown = {k: v for k, v in content.items() if k != "locations"}
                return {**result, "data": {**data, "value": {**page, "content": shown}}}
    if name in {"research.files", "code.artifact"}:
        if name == "research.files" and (data.get("value") or {}).get("format") == "pdf":
            page = data["value"]
            if info := pdf_layout_info(page, result["result_ref"]):
                return {**result, "data": {"value": {**page, **info}}}
        table = tabular_overview(result)
        if table is not None:
            return _selected_table_feedback(result, table)
        if name == "code.artifact" and (view := artifact_text_overview(result)):
            return {**result, "data": {**data, "value": view}}
    if name == "measurement.read" and data.get("value"):
        # The API's adoption flag describes the stored interpretation. Only the
        # question's material use establishes whether this version was chosen.
        info = dict(data["value"])
        if "adopted" in info:
            info["interpretation_saved"] = info.pop("adopted")
        if publication := info.get("publication"):
            from .literature_feedback import publication_view

            info["publication"] = publication_view(publication)
        return {**result, "data": {**data, "value": info}}
    if name == "variables.source" and isinstance(data.get("items"), list):
        return measurement_sources(result)
    if name == "web.fetch":
        from grammosaic.research.evidence_readings import public_document_reading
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
            scope = (
                "title_only" if reading and reading["reading"]["scope"] == "title_only"
                else "returned_page_text"
            )
        overview = {
            "title": page["title"], "url": page["url"],
            "reading_scope": scope, "passage_count": len(passages),
        }
        overview.update({
            k: page[k]
            for k in ("format", "page_count", "missing_text_pages", "sha256", "final_url")
            if k in page
        })
        if page.get("format") == "pdf":
            overview.update(pdf_layout_info(page, result["result_ref"]))
        for key in ("data_links", "reading_links", "external_links"):
            if links := page.get(key):
                overview[key] = links[:12]
                overview[key + "_total"] = len(links)
                overview[key + "_ref"] = base + "/" + key
        if page.get("next_page"):
            overview["next_page"] = page["next_page"]
        if page.get("format") == "json":
            overview["metadata_ref"] = base + "/metadata"
        if citation := page.get("citation"):
            overview["citation"] = citation_preview(citation)
            if "authors_total" in overview["citation"]:
                overview["authors_ref"] = base + "/citation/authors"
            if page.get("resource_type"):
                overview["resource_type"] = page["resource_type"]
        if not passages or scope == "links_only":
            # A catalogue record, index or scan alone provides no wording.
            return {**result, "data": {"value": overview}}
        overview["returned_text_ref"] = base + "/passages"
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
        code_reads = code_target_reads(
            [*value.get("evidence_objects", []), *value.get("targets", [])]
        )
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
        if (
            value.get("text_field") in {"stdout", "stderr"} and value.get("text")
            and value.get("run_status") in {"failed", "timed_out", "stopped"}
        ):
            return {
                **result,
                "diagnostic_ref": result["result_ref"] + "#/data/value/text",
                "reading_note": "Cite this page for the diagnostic only, never for an estimate.",
            }
        return result
    if name in {"code.execute", "code.read"}:
        return code_run_feedback(result, name, data, value, code_writes=code_writes)
    if name == "exploration.compare":
        return sample_comparison_feedback(result, data, value)
    if name == "exploration.read":
        return exploration_feedback(result, data, value)
    if name == "evidence.result":
        return _evidence_feedback(
            result, candidate_read=candidate_read, result_lookup=result_lookup,
            code_writes=code_writes,
        )
    if "reading" in data:
        # Shared object reads and write receipts use the same domain directory.
        # Keep the original artifact addressable, including saved material versions.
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
    if name == "workspace.reference" and value.get("kind") == "project":
        from grammosaic.assistant.project_readings import project_location

        view = {"kind": "project", **project_location(value["value"])}
        return {**{k: v for k, v in result.items() if k != "input"}, "data": {"value": view}}
    if name == "workspace.reference" and value.get("kind") == "upload":
        from .object_facts import upload_access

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

        located = common_sample_locator("exploration.sample", value["value"], include_source=True)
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
    if name in {"workspace.reference", "workspace.visualization.read"} and value.get("kind") in {
        "exploration",
        "visualization",
    }:
        if (
            value.get("members") is None and (value.get("request") or {}).get("matrix_base")
            and (query := value.get("read_query"))
        ):
            return {
                **{k: v for k, v in result.items() if k != "input"},
                "data": {
                    "kind": value["kind"],
                    **fields(value, "analysis", "deliver"),
                    **matrix_location(value["request"], query),
                    "columns": {m["id"]: m["name"] for m in query.get("input_materials") or ()},
                    "original_read": evidence_read(result["result_ref"] + "#/data/value"),
                },
            }
        if value.get("members") is not None:
            from .sample_feedback import selected_exploration_reading

            return {
                **{key: item for key, item in result.items() if key != "input"},
                "data": {"kind": value["kind"], **fields(value, "analysis", "deliver"),
                         **selected_exploration_reading(
                             value, result["result_ref"] + "#/data/value/members"
                         ),
                         **_member_list_hint(value, result["result_ref"]),
                         **({"members_read": evidence_read(
                                result["result_ref"] + "#/data/value/members"
                            )}
                            if not value["members"].get("missing_diagnosis") else {})},
            }
    if name == "workspace.reference" and value.get("kind") == "reduction":
        view, context = _reduction_view(value["value"], result["result_ref"] + "#/data/value/value")
        return {**result, "data": {"value": {**value, "value": view}}, **context}
    if name == "workspace.reference" and value.get("kind") == "report":
        view = report_feedback(
            result, value["value"], value_ref=result["result_ref"] + "#/data/value/value"
        )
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
                    value["request"]["run_id"], name_selected, value["request"].get("row_indices"),
                    code_writes=code_writes, project=run.get("project"),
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
                    **_member_list_hint(value, result["result_ref"]),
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
    if name in _VARIABLE_SEARCHES:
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
                "reading_note": (
                    "Use definition_ref for the field and provenance. A publication "
                    "locates the original table and scoped sections. Read the relevant wording "
                    "before relying on coding rules or exceptions."
                ),
            },
        }
    if name == "research.memory":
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
            **({"reading": value["reading"]} if value.get("reading") else {}),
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
