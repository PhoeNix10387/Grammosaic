"""Scientific facts that remain useful when a detailed reading leaves the current turn."""

from grammosaic.assistant.project_readings import project_reader
from grammosaic.assistant.tools.types import CODE_WRITES

from .tabular_feedback import compact_table


def fields(value, *names):
    return {name: value[name] for name in names if value.get(name) is not None}


def upload_access(item, request):
    """Locate the captured view and its entire original separately, regardless of filename."""
    from grammosaic.research.code_inputs import upload_location, upload_mount

    if request.get("row_indices"):
        from grammosaic.research.cited_objects import original_reader

        read = original_reader({
            **upload_location(item), **fields(request, "row_indices", "column"),
        })
    else:
        read = {"tool": "research.files", "arguments": fields(request, "file_id", "sheet")}
    return {"read": read, "complete_file": upload_mount(item)}


def workspace_import(run_id, code_writes):
    if "code.workspace" not in code_writes:
        return {}
    return {"workspace_import": {
        "tool": "code.workspace",
        "arguments": {"action": "fork", "from_run_id": run_id},
        "required": "name",
    }}


def artifact_access(run_id, name, row_indices=None, *, code_writes=CODE_WRITES, project=None):
    """Carry the original coordinates through screen, citation and retained readings."""
    from grammosaic.research.cited_objects import original_reader
    from grammosaic.research.code_inputs import artifact_bindings

    target = {"kind": "code", "id": run_id, "artifact_name": name}
    if row_indices:
        target["row_indices"] = row_indices
    return {
        **artifact_bindings(run_id, name, row_indices),
        "read": original_reader(target),
        "run_read": {"tool": "code.read", "arguments": {"run_id": run_id}},
        **(
            {"project_read": project_reader(project["project_id"], project["revision"])}
            if project else workspace_import(run_id, code_writes)
        ),
    }


def large_table_position(target):
    """A chart member and a directly selected source both need an ordered reader."""
    if target.get("kind") == "upload":
        if (rows := target.get("row_indices")) and not compact_table(rows):
            return {**{k: v for k, v in target.items() if k != "row_indices"}, "records": len(rows)}
        return None
    return large_code_position(target)


def large_code_position(target):
    """Report counts and role separately from an address. Never emit a widened locator."""
    if target.get("kind", "code") != "code":
        return None
    group = target.get("member_focus") or {}
    rows = group.get("row_indices") if group else target.get("row_indices")
    reference = group.get("reference_rows")
    marks = target.get("selection_ids")
    if all(not values or compact_table(values) for values in (rows, reference, marks)):
        return None
    position = {
        k: v for k, v in target.items() if k not in {"member_focus", "row_indices", "selection_ids"}
    }
    if rows is not None:
        position["records"] = len(rows)
    if marks:
        if compact_table(marks):
            position["selection_ids"] = marks
        else:
            position["marks"] = len(marks)
    if group:
        position["role"] = group["role"]
        position["source"] = fields(group, "run_id", "artifact_name", "upload")
    if reference:
        position["reference_records"] = len(reference)
    return position


def condition_value(value):
    if isinstance(value, list) and not compact_table(value):
        return {"item_count": len(value), "detail_view": "overview"}
    return value


def sample_scope(selection):
    # An empty inclusion set excludes everything. An empty exclusion has no effect.
    return {
        key: condition_value(value)
        for key, value in (selection or {}).items()
        if value not in (None, {})
        and not (value == [] and key in {"excluded_family_roots", "excluded_society_areas"})
    }


def matching_summary(match):
    return fields(
        match, "language_source", "society_collection_id", "matching_id", "selection",
        "reused_from", "outside_table",
    )


def frozen_sample_read(receipt, pointer=""):
    """Identify a frozen population only at positions owned by its issuing reader."""
    if receipt.get("status") != "ok":
        return None
    tool = receipt.get("tool")
    data = receipt.get("data") or {}
    if tool == "evidence.result":
        return receipt.get("frozen_sample")
    value = data.get("value")
    base = "/data/value"
    if tool == "workspace.read":
        target = (data.get("evidence") or {}).get("target") or {}
        if target.get("kind") != "common_sample":
            return None
        base = "/data/evidence/original"
        value = {"sample_ref": target["id"]}
    elif not isinstance(value, dict):
        return None
    elif tool == "workspace.reference":
        if "kind" in data:
            if data["kind"] != "common_sample":
                return None
        else:
            if value.get("kind") != "common_sample":
                return None
            value = value.get("value")
            base += "/value"
    elif tool == "exploration.pairing":
        if value.get("view") not in {"quality", "evidence", "languages"}:
            return None  # A scenario or a comparison has its own basis.
    elif tool == "exploration.read":
        value = value.get("descriptive")
        base += "/descriptive"
    elif tool == "data.connections":
        value = (value.get("summary") or {}).get("matched_sample")
        base += "/summary/matched_sample"
    elif tool not in {"exploration.sample", "exploration.diagnose"} or not value.get("matching"):
        return None
    if pointer and not ((base + "/").startswith(pointer + "/") or pointer.startswith(base + "/")):
        return None
    if not isinstance(value, dict) or not value.get("sample_ref"):
        return None
    if tool == "exploration.pairing" and value.get("selected_scenario"):
        return {"sample_ref": value["sample_ref"], "scenario_ref": value["selected_scenario"]}
    prior = (value.get("matching") or {}).get("reused_from") or {}
    return {"sample_ref": value["sample_ref"], **fields(prior, "scenario_ref")}


def common_sample_locator(tool, value, *, include_source=False):
    """The frozen population is shared. A table also identifies its axes and weighting."""
    if not isinstance(value, dict):
        return None
    if tool == "data.connections":
        sample = (value.get("summary") or {}).get("matched_sample") or {}
        columns = sample.get("column_ids") or []
        names = sample.get("column_names", {})
        variables = []
        unit = sample.get("unit")
        selection = {}
    elif tool == "exploration.read":
        sample = value.get("descriptive") or {}
        columns = sample.get("sample_column_ids") or []
        variables = value.get("variables") or []
        names = {
            v.get("column_id", v.get("variable_id")): v.get("column_name")
            or (v.get("measurement") or {}).get("name")
            for v in variables
        }
        unit = sample.get("candidate_unit")
        selection = fields(
            value.get("query") or {},
            "family_roots",
            "excluded_family_roots",
            "society_areas",
            "excluded_society_areas",
            "glottocodes",
            "society_collection_id",
            "matching_language_source",
        )
        if member_list := value.get("member_list"):
            selection["member_list_ref"] = member_list["ref"]
    elif tool == "exploration.sample":
        sample = value
        columns = list(sample.get("columns") or {})
        variables = [dict(v, column_id=k) for k, v in sample.get("columns", {}).items()]
        names = {v["column_id"]: v["name"] for v in variables}
        unit = sample.get("unit")
        selection = sample.get("selection")
    else:
        return None
    if not sample.get("sample_ref"):
        return None
    result = {
        "sample_ref": sample["sample_ref"],
        "count": sample.get("count", sample.get("common_units")),
        "unit": "language_society_pair" if sample.get("matching") else unit,
        "column_ids": columns,
        "column_names": [names.get(c) or c for c in columns],
        "reader": "exploration.sample",
    }
    for unit_count, source_count in (
        ("language_count", "languages"),
        ("society_count", "societies"),
    ):
        count = sample.get(unit_count, sample.get(source_count))
        if count is not None:
            result[unit_count] = count
    # A source may include dialects and families. Only the joint population
    # describes these counts, never the candidate population or a parent set.
    if not any(sample.get(k) for k in ("match_filter", "estimate", "diagnosis")):
        stages = (sample.get("formation") or {}).get("stages", ())
        joint = next((s for s in stages if s["stage"] == "joint_usable"), None)
        if joint and joint.get("language_count") == result.get("language_count"):
            result.update(fields(joint, "language_object_levels"))
    if match := sample.get("matching"):
        result["matching"] = matching_summary(match)
    if scope := sample_scope(selection):
        result["selection"] = scope
    for v in variables:
        key = v.get("column_id", v.get("variable_id"))
        if key not in columns:
            continue
        conditions = {}
        if v.get("included_codes") is not None:
            conditions["included_codes"] = condition_value(v["included_codes"])
        if scope := sample_scope(v.get("scope")):
            conditions["scope"] = scope
        if conditions:
            result.setdefault("column_conditions", {})[key] = conditions
    result.update(
        fields(
            sample,
            "match_filter",
            "weighting",
            "total_weight",
            "selected_cell",
            "sample_reading",
            "comparison",
        )
    )
    from grammosaic.research.sample_table import descriptive_table
    table_read = sample.get("table_read") or descriptive_table(sample)
    if table_read:
        result["table_read"] = {"tool":"exploration.sample", "arguments":table_read}
    if sample.get("diagnosis"):
        result["diagnosis"] = diagnosis_locator(sample["diagnosis"])
    evidence = sample.get("observation_evidence") or {}
    if evidence.get("scope") == "frozen_source_record":
        from grammosaic.research.cited_objects import original_reader

        result["source_record"] = evidence["target"]["source_record"]
        result["source_read"] = original_reader(evidence["target"])
        # Earlier turns need the exact locator, not another copy of the coding notes.
        if include_source:
            item, = evidence["observations"]
            result["selected_source"] = {
                **fields(evidence, "label", "selected_candidates", "selected_joint"),
                **fields(
                    item, "measurement_id", "raw_code", "category_label", "raw_value",
                    "value", "physical_state", "status", "semantic", "source",
                    "source_notes", "source_citations", "source_works", "reported_scope",
                    "location", "uploaded_file", "execution_ref", "exclusions",
                ),
            }
    if sample.get("design_refs"):
        result["designs"] = [
            {"tool": "exploration.form", "arguments": {"mode": "read", "design_ref": ref}}
            for ref in sample["design_refs"]
        ]
    if tool == "data.connections":
        result["source_coverage"] = column_coverage(value["summary"])
    if table := sample.get("table"):
        axes = table["axes"]
        weighting = sample["weighting"]
        cells = table["cells"]
        reading = {"axes": axes, "weighting": weighting, "cell_count": len(cells)}
        if compact_table(cells) and compact_table([table["row_labels"], table["column_labels"]]):
            reading.update(fields(table, "row_labels", "column_labels"))
            reading["cells"] = [
                fields(cell, "row", "column", "members", "weight") for cell in cells
            ]
        result["tables"] = [reading]
        if not (sample.get("sample_reading") or {}).get("cell"):
            result["table_read"] = {"tool":"exploration.sample", "arguments":{
                "sample_ref":sample["sample_ref"],"view":"table","weighting":weighting,"column_ids":axes,
                **fields(sample.get("sample_reading") or {},"design"),
            }}
    return result


def diagnosis_locator(value):
    args = {"sample_ref": value["sample_ref"], "audit": value["audit"]}
    return {
        **fields(
            value, "sample_ref", "base", "selected", "conditions", "within_group", "unit",
            "outcome", "group_sources", "group_count", "base_group_count",
        ),
        "records": {"tool": "exploration.diagnose", "arguments": {**args, "view": "records"}},
        "code_input": {"kind": "common_sample", "name": "candidates.json", **args},
    }


def cell_actions(sample, reference):
    """Routes for the exact saved reading, without copying the table into later turns."""
    focus = sample.get("sample_reading") or {}
    if sample.get("source_record"):
        return {
            "selected_ref": reference + "/observation_evidence",
            **({"diagnosis_ref": reference + "/diagnosis"} if sample.get("diagnosis") else {}),
        }
    if focus.get("estimate"):
        args = {
            "sample_ref": sample["sample_ref"],
            **fields(focus,"design","weighting","estimate"),
        }
        return {
            "selected_ref": reference + "/estimate",
            "members_read": {"tool":"exploration.sample", "arguments":{**args, "view":"members"}},
            "code_file":{"kind":"common_sample","name":"sample.json",**args},
        }
    if not focus.get("cell"):
        return {}
    args = {
        "sample_ref": sample["sample_ref"],
        "weighting": focus["weighting"],
        **fields(focus, "design"),
        "column_ids": focus["axes"],
        "cell": focus["cell"],
    }
    pointer = reference + "/selected_cell"
    if focus.get("metric") in {"row_proportion", "column_proportion", "joint_proportion"}:
        args["metric"] = focus["metric"]
        pointer += "/" + focus["metric"]
    return {
        "selected_ref": pointer,
        "members_read": {"tool": "exploration.sample", "arguments": {**args, "view": "members"}},
        **(
            {
                "denominator_read": {
                    "tool": "exploration.sample",
                    "arguments": {
                        **args,
                        "view": "members",
                        "member_scope": "denominator",
                    },
                }
            }
            if "metric" in args
            else {}
        ),
        "code_file": {"kind": "common_sample", "name": "sample.json", **args},
    }


def column_coverage(summary):
    return [
        fields(
            col,
            "column_id",
            "unit",
            "usable_objects",
            "source_observed_objects",
            "usable_objects_with_glottocode",
            "distinct_usable_glottocodes",
        )
        for col in summary.get("columns", [])
    ]


def measurement_meaning(item, *, include_codes):
    definition = item["definition"]
    meaning = fields(definition, "id", "name", "observation_unit", "object_kind")
    domain = definition.get("value_domain") or {}
    meaning.update(fields(domain, "unit", "missing_markers"))
    categories = domain.get("categories", [])
    if include_codes and categories:
        coding = [fields(c, "code", "label", "description") for c in categories]
        for c in coding:
            if c.get("label") == c.get("description"):
                c.pop("description", None)
        if compact_table(coding):
            meaning["coding"] = coding
    if item.get("definition_ref"):
        meaning["definition_ref"] = item["definition_ref"]
    return meaning


def connection_facts(value):
    summary = value.get("summary") or {}
    if value.get("kind") == "coverage" and "columns" in summary:
        facts = {"source_coverage": column_coverage(summary)}
        joint = summary.get("matched_sample")
        if joint is None:
            facts["joint_sample_evaluated"] = False
        else:
            facts["joint_sample"] = fields(
                joint, "column_ids", "common_units", "languages", "societies", "unit", "sample_ref",
                "language_alignment", "not_frozen",
            )
            if match := joint.get("matching"):
                facts["joint_sample"].update(
                    unit="language_society_pair",
                    matching=matching_summary(match),
                )
        return facts
    if value.get("kind") == "object_features" and summary.get("object"):
        return {
            "source_object": fields(summary["object"], "name", "object_id", "collection_id"),
            **fields(summary, "feature_counts"),
        }
    return None


def pairing_locator(tool, value):
    if tool in {"exploration.pairing", "exploration.pairing_compare"} and value.get("scenario_ref"):
        return {
            **fields(value, "scenario_ref", "sample_ref", "kind", "exact_only", "mount"),
            "read": {"tool": "exploration.pairing", "arguments": {
                "scenario_ref": value["scenario_ref"], "view": "overview"
            }},
        }
    return None


def saved_code_facts(receipt):
    """Keep usable locations and scope when a printed or selected body retires."""
    tool = receipt.get("tool")
    value = (receipt.get("data") or {}).get("value")
    if not isinstance(value, dict):
        return {}
    if tool == "workspace.reference" and value.get("kind") != "code":
        return {}
    if tool in {"code.artifact", "workspace.reference"}:
        facts = fields(value, "run_id", "name", "selected_file", "complete_file", "read",
                       "adopted_read", "superseded_by")
        if chart := value.get("visual_selection"):
            facts["selected_marks"] = fields(
                chart,
                "title",
                "encoding",
                "member_input",
                "focus",
                "marks_without_declared_members",
            )
        return facts
    if tool in {"code.read", "code.execute"}:
        facts = fields(receipt, "run_read", "table_mounts")
        if bindings := [
            f["mount_again"] for f in value.get("resolved_files") or [] if f.get("mount_again")
        ]:
            facts["frozen_inputs"] = bindings
        if value.get("mount_again"):
            facts.update(fields(value, "input_file", "format", "mount_again", "borrowed"))
        return facts
    if tool in {"code.edit", "code.workspace"} and value.get("revision"):
        return fields(
            value, "name", "revision", "read", "execute", "working_runs", "source_run_read"
        )
    return {}


def scientific_facts(receipt):
    """Only recognized producer shapes contribute facts. Reopening a locator need not copy them."""
    tool = receipt.get("tool")
    data = receipt.get("data") or {}
    value = data.get("value") or {}
    if code := saved_code_facts(receipt):
        return {"saved_code": code}
    if tool == "variables.source":
        sources = []
        for item in data.get("items", []):
            details = item.get("source_details") or {}
            if details.get("text_read"):
                sources.append({
                    **fields(item, "measurement", "source_ref"),
                    **fields(details, "bibliography", "text_read"),
                    **fields(details.get("section") or {}, "heading_path", "content_role"),
                })
        if sources:
            return {"published_sources": sources}
    if tool == "data.connections":
        if sample := common_sample_locator(tool, value):
            return {"common_sample": sample}
        if value.get("kind") in {"classification", "phylogeny", "edge_matches", "objects"}:
            args = receipt.get("input") or {}
            scope = {}
            for key, selected in args.items():
                if key in {"kind", "offset", "limit"} or selected is None or selected is False:
                    continue
                field = condition_value(selected)
                if (
                    isinstance(selected, list) and isinstance(field, dict)
                    and receipt.get("result_ref")
                ):
                    field["detail_ref"] = receipt["result_ref"] + "#/input/" + key
                scope[key] = field
            scope.update(fields(value.get("summary") or {}, "glottocode", "scope", "unit"))
            return {"connection_reading": {"kind": value["kind"], **scope,
                    **fields(value, "total", "offset")}}
        return connection_facts(value)
    if tool == "research.files" and isinstance(value, dict) and value.get("file"):
        source = value.get("source") or {}
        return {"uploaded_source": {**fields(value["file"], "id", "filename", "purpose"),
                **fields(source, "sha256", "passage_id", "page_start", "page_end"),
                **fields(value, "view", "sheet", "page", "complete_file")}}
    if tool == "evidence.result" and receipt.get("projection") == "selected_measurement_definition":
        return {"measurement": measurement_meaning(value, include_codes=True)}
    if tool == "variables.read":
        items = data.get("items", [])
        if items and all(isinstance(item.get("definition"), dict) for item in items):
            return {
                "source_measurements": [
                    measurement_meaning(item, include_codes=len(items) == 1) for item in items
                ]
            }
    if tool == "exploration.diagnose" and value.get("sample_ref"):
        return {"sample_diagnosis": diagnosis_locator(value)}
    if tool == "exploration.form" and value.get("design_ref"):
        return {
            "sample_design": {
                **fields(value, "design_ref", "target_population"),
                "uses": [
                    fields(use, "label", "selection", "target", "weighting")
                    for use in value.get("uses", [])
                ],
                "joint": fields(
                    value["joint"],
                    "sample_ref",
                    "unit",
                    "members",
                    "languages",
                    "societies",
                    "weighting",
                    "total_weight",
                ),
                "read": {
                    "tool": "exploration.form",
                    "arguments": {
                        "mode": "read",
                        "design_ref": value["design_ref"],
                    },
                },
            }
        }
    if located := pairing_locator(tool, value):
        return {"pairing_scenario": located}
    if tool in {"exploration.sample", "exploration.read"}:
        sample = common_sample_locator(tool, value)
        if sample:
            return {"common_sample": sample}
    return None
